"""Plan only missing resources. No network, GUI or inference at import time."""

from . import engine
from .i18n import tr
from .models import MODEL_GB, model_path, ready
from .paths import BUNDLED


def plan(options, action):
    """Return the ordered worker stages. A download-only request never renders a project."""
    stages = []
    if BUNDLED and not engine.installed(options["device"], options["engines"]):
        stages.append("setup")
    if not ready(model_path(options["models"], options["size"])):
        stages.append("download")
    if stages and options["source"] == "offline":
        raise ValueError(tr("本地资源不完整。请在设置中选择已有目录，或选择联网来源后下载。"))
    if action != "download":
        stages.append(action)
    return tuple(stages)


def download_prompt(options, stages):
    parts = []
    if "setup" in stages:
        device = options["device"]
        parts.append(
            tr(
                "{device} 配音引擎，约 {mb} MB",
                device="NVIDIA" if device == "cuda" else "CPU",
                mb=engine.download_mb(device),
            )
        )
    if "download" in stages:
        size = options["size"]
        parts.append(tr("{size} 模型，约 {gb} GB", size=size, gb=MODEL_GB[size]))
    if not parts:
        return ""
    return "\n".join(parts) + "\n\n" + tr("下载进程不会读取录音、台词或视频。继续下载？")
