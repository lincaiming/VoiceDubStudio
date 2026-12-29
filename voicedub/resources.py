"""Plan only missing resources. No network, GUI or inference at import time."""

import shutil
from dataclasses import dataclass

from . import engine
from .i18n import tr
from .models import model_path, model_space, ready
from .paths import BUNDLED


@dataclass(frozen=True)
class Availability:
    engine: bool
    models: dict[str, bool]

    @property
    def ready(self):
        return self.engine and all(self.models.values())


def availability(options, sizes=None):
    return Availability(
        not BUNDLED or engine.installed(options["device"], options["engines"]),
        {s: ready(model_path(options["models"], s)) for s in sizes or (options["size"],)},
    )


def plan(options, action, *, cached=False):
    """Return the ordered worker stages. A download-only request never renders a project."""
    if cached and action in ("line", "preview", "full"):
        return (action,)
    status = availability(options)
    stages = []
    if not status.engine:
        stages.append("setup")
    if not status.models[options["size"]]:
        stages.append("download")
    if stages and options["source"] == "offline":
        raise ValueError(tr("本地资源不完整。请在设置中选择已有目录，或选择联网来源后下载。"))
    if action != "download":
        stages.append(action)
    return tuple(stages)


def download_prompt(options, stages):
    parts, disks, free = [], {}, {}
    total = 0

    def reserve(folder, required):
        parent = next((p for p in (folder, *folder.parents) if p.exists()), None)
        if parent is None or not parent.is_dir():
            raise ValueError(tr("无法访问 {folder}，请检查存储设备或更换目录。", folder=folder))
        disk = parent.stat().st_dev
        disks[disk] = disks.get(disk, 0) + required
        free[disk] = shutil.disk_usage(parent).free
        return tr("磁盘 {n} · ", n=list(disks).index(disk) + 1)

    if "setup" in stages:
        device = options["device"]
        folder = engine.engine_dir(device, options["engines"]).parent
        disk = engine.disk_plan(device, folder)
        drive = reserve(disk.cache, disk.reservation)
        total += disk.download
        label = tr(
            "{device} 引擎 · {gb:.2f} GB", device="NVIDIA" if device == "cuda" else "CPU", gb=total / 1e9
        )
        parts.append(label + "\n" + drive + str(folder))
    if "download" in stages:
        size = options["size"]
        folder = model_path(options["models"], size)
        amount, required = model_space(folder, size)
        drive = reserve(folder, required)
        if amount is None:
            total = None
            label = tr("{size} 模型 · 仅配置或词表文件", size=size)
        else:
            total += amount
            label = tr("{size} 模型 · {gb:.2f} GB", size=size, gb=amount / 1e9)
        parts.append(label + "\n" + drive + str(folder.parent))
    if not parts:
        return "", True
    ok = all(free[k] >= need for k, need in disks.items())
    for n, (k, need) in enumerate(disks.items(), 1):
        parts.append(
            tr(
                "磁盘 {n} · 建议预留 {need:.2f} GB · 可用 {free:.2f} GB",
                n=n,
                need=need / 1e9,
                free=free[k] / 1e9,
            )
        )
    if total is not None:
        parts.insert(0, tr("预计下载 {gb:.2f} GB，已就绪的资源会自动复用。", gb=total / 1e9))
    parts.append(
        tr("下载进程不会读取录音、台词或视频。继续下载？" if ok else "空间不足，请更换目录或清理磁盘。")
    )
    return "\n\n".join(parts), ok
