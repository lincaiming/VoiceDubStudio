"""Portable binaries and per-user storage. Keep the existing on-disk paths stable."""

import hashlib
import json
import os
import re
import subprocess
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
RUNTIME = ROOT.parent / "runtime"
BUNDLED = (
    (RUNTIME / "python312._pth").is_file()
    if WINDOWS
    else (ROOT / "ubuntu/engine.lock").is_file() and (RUNTIME / "bin/python3.12").is_file()
)
DATA_ROOT = (
    Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData/Local")) / "VoiceDubStudio"
    if WINDOWS
    else Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local/share")) / "DubbingStudio"
)
NO_CONSOLE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FONT = "Microsoft YaHei" if WINDOWS else "Noto Sans CJK SC"


def executable(name):
    if BUNDLED and name in ("ffmpeg", "ffprobe"):
        return str(ROOT.parent / "media" / (name + ".exe" if WINDOWS else name))
    if WINDOWS and name == "nvidia-smi":
        # Avoid resolving an executable from the current working directory.
        paths = [
            Path(os.getenv("SystemRoot", r"C:\Windows")) / "System32/nvidia-smi.exe",
            Path(os.getenv("ProgramFiles", r"C:\Program Files")) / "NVIDIA Corporation/NVSMI/nvidia-smi.exe",
        ]
        return str(next((p for p in paths if p.is_file()), paths[0]))
    return name


def worker_exe():
    import sys

    if BUNDLED:
        return str(ROOT.parent / "runtime" / ("python.exe" if WINDOWS else "bin/python3.12"))
    return sys.executable


HOME = Path(os.getenv("DUBBING_HOME", DATA_ROOT)).expanduser().resolve()
VIDEO = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
CAPTIONS = {".srt", ".vtt"}
AUDIO = {".wav", ".m4a", ".aac", ".flac", ".mp3", ".opus", ".ogg", ".3gp", ".amr", ".caf"}
REFDIR = HOME / "voices"
CACHE = HOME / "cache"
PREV = HOME / "previews"
SETTINGS = HOME / "settings.json"
DEFAULTS = dict(
    size="0.6B",
    engines=str(HOME / "engines"),
    theme="dark",
    language="zh",
    source="ms",
    device="cuda",
    voice="",
    models=str(HOME / "models"),
    folder=str(Path.home() / "Videos" / "配音成片"),
    mode="burn",
    video="",
    subs="",
)


def init():
    os.umask(0o077)
    for d in (HOME, REFDIR, CACHE, PREV, HOME / "jobs", HOME / "edits"):
        d.mkdir(parents=True, exist_ok=True, mode=0o700)


def output_folder(path):
    from .i18n import tr

    folder = Path(path).expanduser().resolve()
    if any(folder.is_relative_to(root.resolve()) for root in (CACHE, PREV, REFDIR)):
        raise ValueError(tr("成片不能保存到缓存、试听或音色目录，请选择其他目录。"))
    for part in folder.parts:
        if re.fullmatch(r"(?:cpu|cuda)-[a-f0-9]{12}|\.vds-install-.*|\.vds-downloads", part, re.I):
            raise ValueError(tr("请选择引擎安装和下载目录以外的成片目录。"))
    return folder


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, data):
    path = Path(path)
    tmp = path.with_name("." + uuid.uuid4().hex + ".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_settings():
    data = read_json(SETTINGS, {})
    options = DEFAULTS.copy()
    if isinstance(data, dict):
        options.update({key: data[key] for key in DEFAULTS if isinstance(data.get(key), str)})
    from .models import SIZES

    for key, valid in (
        ("size", SIZES),
        ("source", ("hf", "ms", "offline")),
        ("device", ("cpu", "cuda")),
        ("mode", ("soft", "keep", "burn")),
    ):
        if options[key] not in valid:
            options[key] = DEFAULTS[key]
    for key in ("models", "folder", "engines"):
        if not options[key].strip():
            options[key] = DEFAULTS[key]
    return options
