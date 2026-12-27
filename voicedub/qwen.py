"""Qwen3-TTS backend. Executed only in the worker process."""

import math
import os
from pathlib import Path

from .i18n import tr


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
                raise RuntimeError(tr("CUDA 无法使用。请检查 NVIDIA 驱动和 PyTorch，或在设置中选择 CPU。"))
            device = "cuda:0"
            dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
            notify(tr("正在加载模型 · ") + torch.cuda.get_device_name(0))
        elif device == "cpu":
            torch.set_num_threads(min(8, os.cpu_count() or 4))
            dtype = (
                torch.bfloat16
                if os.name == "posix"
                and Path("/proc/cpuinfo").is_file()
                and "avx512_bf16" in Path("/proc/cpuinfo").read_text(errors="replace")
                else torch.float32
            )
            notify(tr("正在加载模型 · CPU"))
        else:
            raise ValueError(tr("未知计算设备。"))
        self.model = Qwen3TTSModel.from_pretrained(
            str(folder), device_map=device, dtype=dtype, attn_implementation="sdpa", local_files_only=True
        )
        notify(tr("正在读取本地音色"))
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
            raise ValueError(tr("语音模型返回的句数与请求不符。"))
        result = []
        for wave in waves:
            x = np.asarray(wave, dtype=np.float32).reshape(-1)
            if len(x) < 0.18 * sr or not np.isfinite(x).all() or np.max(abs(x)) < 0.0005:
                raise ValueError(tr("音频过短或无效，请检查参考音频及朗读稿。"))
            result.append((x, int(sr)))
        return result
