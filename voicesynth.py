"""Qwen3-TTS backend. Executed only in the worker process."""

import math
import os
from pathlib import Path

SIZES = ("0.6B", "1.7B")


def model_name(size):
    if size not in SIZES:
        raise ValueError("请选择 0.6B 或 1.7B。")
    return "Qwen3-TTS-12Hz-" + size + "-Base"


def model_path(root, size):
    base = Path(root).expanduser().resolve()
    name = model_name(size)
    # The settings dialog accepts either a model collection or a single official folder.
    if base.name in [model_name(s) for s in SIZES]:
        base = base.parent
    return base / name


def ready(folder):
    import json

    try:
        for part in (folder, folder / "speech_tokenizer"):
            for f in ("config.json", "preprocessor_config.json"):
                json.loads((part / f).read_text(encoding="utf-8"))
            with (part / "model.safetensors").open("rb") as fp:
                size = int.from_bytes(fp.read(8), "little")
                if not 16 <= size < 32_000_000:
                    return False
                fields = json.loads(fp.read(size))
                end = max(v["data_offsets"][1] for k, v in fields.items() if k != "__metadata__")
                if (part / "model.safetensors").stat().st_size != 8 + size + end:
                    return False
        return all(
            (folder / f).stat().st_size > 1
            for f in ["generation_config.json", "tokenizer_config.json", "merges.txt", "vocab.json"]
        )
    except (ValueError, KeyError, IndexError, TypeError, OSError, AttributeError):
        return False


def ensure_model(root, size, source, notify):
    folder = model_path(root, size)
    if ready(folder):
        return folder
    if source == "offline":
        raise RuntimeError(f"本地模型不完整。请核对 {folder} 和其中的 speech_tokenizer，或更换下载来源。")
    folder.mkdir(parents=True, exist_ok=True)
    import shutil

    needed = (2.8 if size == "0.6B" else 5.0) * 10**9
    already = sum(
        p.stat().st_size
        for p in (folder / "model.safetensors", folder / "speech_tokenizer" / "model.safetensors")
        if p.is_file()
    )
    if shutil.disk_usage(folder).free < max(0, needed - already):
        raise RuntimeError("模型目录可用空间不足。请在设置中选择空闲空间更大的磁盘。")
    repo = "Qwen/" + model_name(size)
    notify("正在下载 " + size + " 语音模型，请保持网络连接")
    if source == "ms":
        from modelscope import snapshot_download

        snapshot_download(repo, local_dir=str(folder))
    elif source == "hf":
        from huggingface_hub import snapshot_download

        snapshot_download(repo_id=repo, local_dir=str(folder), max_workers=3)
    else:
        raise ValueError("未知模型来源。")
    if not ready(folder):
        raise RuntimeError("模型下载未完成，请重试或切换模型来源。")
    return folder


class Narrator:
    def __init__(self, folder, ref_wav, ref_text, device, notify):
        os.environ.update(
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            MODELSCOPE_OFFLINE="1",
            GRADIO_ANALYTICS_ENABLED="False",
        )
        import onnxruntime

        onnxruntime.disable_telemetry_events()
        import torch
        from qwen_tts import Qwen3TTSModel

        self.torch = torch
        if device == "cuda":
            if not torch.cuda.is_available():
                raise RuntimeError("CUDA 无法使用。请检查 NVIDIA 驱动和 PyTorch，或在设置中选择 CPU。")
            device = "cuda:0"
            dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
            notify("正在加载模型 · " + torch.cuda.get_device_name(0))
        elif device == "cpu":
            torch.set_num_threads(min(8, os.cpu_count() or 4))
            dtype = (
                torch.bfloat16
                if os.name == "posix"
                and Path("/proc/cpuinfo").is_file()
                and "avx512_bf16" in Path("/proc/cpuinfo").read_text(errors="replace")
                else torch.float32
            )
            notify("正在加载模型 · CPU")
        else:
            raise ValueError("未知计算设备。")
        self.model = Qwen3TTSModel.from_pretrained(
            str(folder), device_map=device, dtype=dtype, attn_implementation="sdpa", local_files_only=True
        )
        notify("正在读取本地音色")
        import wave

        import numpy as np

        with wave.open(str(ref_wav), "rb") as f:
            sample = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype("float32") / 32768.0
            rate = f.getframerate()
        with torch.inference_mode():
            self.prompt = self.model.create_voice_clone_prompt(
                ref_audio=(sample, rate), ref_text=ref_text, x_vector_only_mode=False
            )

    def generate(self, items):
        """A single prompt can condition all cues in the same short batch."""
        import numpy as np

        budget = max(max(112, math.ceil(c.duration * 0.03), min(3000, len(c.spoken) * 6 + 32)) for c in items)
        with self.torch.inference_mode():
            waves, sr = self.model.generate_voice_clone(
                text=[c.spoken for c in items],
                language="Chinese",
                voice_clone_prompt=self.prompt,
                non_streaming_mode=True,
                max_new_tokens=budget,
            )
        if len(waves) != len(items):
            raise ValueError("语音模型返回的句数与请求不符。")
        result = []
        for wave in waves:
            x = np.asarray(wave, dtype=np.float32).reshape(-1)
            if len(x) < 0.18 * sr or not np.isfinite(x).all() or np.max(abs(x)) < 0.0005:
                raise ValueError("音频过短或无效，请检查参考音频及朗读稿。")
            result.append((x, int(sr)))
        return result
