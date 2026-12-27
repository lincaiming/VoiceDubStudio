"""Verified third-party inputs and explicit file list shared by both portable builds."""

import hashlib
import shutil
import time
import urllib.request

APP_FILES = (
    "core.py",
    "dialogs.py",
    "offline.py",
    "render.py",
    "studio.py",
    "style.qss",
    "icon.svg",
    "ui_parts.py",
    "voicesynth.py",
    "portable_engine.py",
    "worker.py",
    "bundle_common.py",
    "portable_boot.py",
    "tests/test_studio.py",
    "tests/test_portable.py",
)
QT_MODULES = ("Core", "Gui", "Widgets", "Network", "Multimedia", "Svg", "OpenGL", "Concurrent", "Xml")


def files_digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def get_package(cache, url, size, expected):
    path = cache / url.rsplit("/", 1)[1]
    for i in range(3):
        if path.is_file() and path.stat().st_size == size and files_digest(path) == expected:
            return path
        try:
            print("Fetching", path.name, flush=True)
            with urllib.request.urlopen(url, timeout=140) as response, path.open("wb") as out:
                shutil.copyfileobj(response, out, 1024 * 1024)
            if path.stat().st_size != size or files_digest(path) != expected:
                raise ValueError(f"Hash or size mismatch for {path.name}")
            return path
        except (OSError, ValueError):
            if i == 2:
                raise
            time.sleep(2)
