"""Model catalog and integrity checks shared by desktop and workers."""

from pathlib import Path
from tempfile import TemporaryDirectory

from .i18n import tr
from .paths import read_json

MODEL_GB = {"0.6B": 2.52, "1.7B": 4.54}
SIZES = tuple(MODEL_GB)
MODEL_JSON = (
    "config.json",
    "preprocessor_config.json",
    "speech_tokenizer/config.json",
    "speech_tokenizer/preprocessor_config.json",
    "generation_config.json",
    "tokenizer_config.json",
    "vocab.json",
)


def model_name(size):
    if size not in SIZES:
        raise ValueError(tr("请选择 0.6B 或 1.7B。"))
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
        if not all(isinstance(read_json(folder / name), dict) for name in MODEL_JSON):
            return False
        for part in (folder, folder / "speech_tokenizer"):
            with (part / "model.safetensors").open("rb") as fp:
                size = int.from_bytes(fp.read(8), "little")
                if not 16 <= size < 32_000_000:
                    return False
                fields = json.loads(fp.read(size))
                end = max(v["data_offsets"][1] for k, v in fields.items() if k != "__metadata__")
                if (part / "model.safetensors").stat().st_size != 8 + size + end:
                    return False
        merges = folder / "merges.txt"
        return merges.is_file() and merges.stat().st_size > 1
    except (ValueError, KeyError, IndexError, TypeError, OSError, AttributeError):
        return False


def model_space(folder, size):
    needed = MODEL_GB[size] * 1.1 * 10**9
    already = sum(
        p.stat().st_size
        for p in (folder / "model.safetensors", folder / "speech_tokenizer" / "model.safetensors")
        if p.is_file()
    )
    return max(0, needed - already)


def ensure_model(root, size, source, notify):
    folder = model_path(root, size)
    if ready(folder):
        return folder
    if source == "offline":
        raise RuntimeError(
            tr("本地模型不完整。请核对 {folder} 和其中的 speech_tokenizer，或更换下载来源。", folder=folder)
        )
    folder.mkdir(parents=True, exist_ok=True)
    import shutil

    if shutil.disk_usage(folder).free < model_space(folder, size):
        raise RuntimeError(tr("模型目录可用空间不足。请在设置中选择空闲空间更大的磁盘。"))
    repo = "Qwen/" + model_name(size)
    notify(tr("正在下载 {size} 语音模型，请保持网络连接", size=size))
    if source == "ms":
        from modelscope import snapshot_download

        options = {}
    elif source == "hf":
        from huggingface_hub import snapshot_download

        options = {"max_workers": 3}
    else:
        raise ValueError(tr("未知模型来源。"))
    snapshot_download(repo, local_dir=str(folder), **options)
    # SDK metadata can mark damaged local JSON as up-to-date. Refresh just those files separately.
    broken = [
        name
        for name in MODEL_JSON
        if (folder / name).is_file() and not isinstance(read_json(folder / name), dict)
    ]
    if broken:
        with TemporaryDirectory(dir=folder) as tmp:
            snapshot_download(repo, local_dir=tmp, allow_patterns=broken, **options)
            for name in broken:
                replacement = Path(tmp) / name
                if isinstance(read_json(replacement), dict):
                    replacement.replace(folder / name)
    if not ready(folder):
        raise RuntimeError(tr("模型下载未完成，请重试或切换模型来源。"))
    return folder
