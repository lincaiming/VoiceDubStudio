"""Verified third-party inputs and explicit file list shared by both portable builds."""

import hashlib
import shutil
import time
import urllib.request
import zipfile
from pathlib import Path

from voicedub import __version__

ROOT = Path(__file__).resolve().parent
VERSION = __version__
APP_FILES = (
    "studio.py",
    "worker.py",
    "portable_boot.py",
    "style.qss",
    "icon.svg",
    "bundle_common.py",
    "README.md",
    "docs/first-run.png",
    "docs/voice-editor.png",
    "ARCHITECTURE.md",
    "voicedub/__init__.py",
    "voicedub/audio.py",
    "voicedub/engine.py",
    "voicedub/english.py",
    "voicedub/i18n.py",
    "voicedub/library.py",
    "voicedub/media.py",
    "voicedub/models.py",
    "voicedub/offline.py",
    "voicedub/paths.py",
    "voicedub/pipeline.py",
    "voicedub/project.py",
    "voicedub/qwen.py",
    "voicedub/resources.py",
    "voicedub/settings.py",
    "voicedub/subtitles.py",
    "voicedub/ui/__init__.py",
    "voicedub/recording.py",
    "voicedub/ui/waveform.py",
    "voicedub/ui/clip.py",
    "voicedub/ui/dialogs.py",
    "voicedub/ui/layout.py",
    "voicedub/ui/player.py",
    "voicedub/ui/runner.py",
    "voicedub/ui/theme.py",
    "voicedub/ui/timeline.py",
    "voicedub/ui/widgets.py",
    "voicedub/ui/window.py",
    "tests/__init__.py",
    "tests/fixtures.py",
    "tests/test_audio.py",
    "tests/test_i18n.py",
    "tests/test_library.py",
    "tests/test_media.py",
    "tests/test_pipeline.py",
    "tests/test_portable.py",
    "tests/test_project.py",
    "tests/test_resources.py",
    "tests/test_subtitles.py",
    "tests/test_ui.py",
    "tests/verify_inference.py",
    "ubuntu/build.py",
    "ubuntu/desktop.lock",
    "ubuntu/engine.lock",
    "ubuntu/launcher.c",
    "ubuntu/notices.txt",
    "ubuntu/quickstart.txt",
    "windows/app.ico",
    "windows/app.manifest",
    "windows/build.py",
    "windows/desktop.lock",
    "windows/engine.lock",
    "windows/launcher.c",
    "windows/launcher.rc",
    "windows/notices.txt",
    "windows/quickstart.txt",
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


def app_sources():
    """All portable downloads use the same app/ payload, independent of the OS."""
    for name in APP_FILES:
        source = ROOT / name
        if source.is_symlink() or not source.is_file():
            raise ValueError(name)
        yield source, name


def copy_app(dest):
    for source, name in app_sources():
        out = dest / name
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, out)


def pack_app(folder):
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"VoiceDubStudio-{VERSION}-App.zip"
    with zipfile.ZipFile(out, "x", compression=zipfile.ZIP_DEFLATED) as package:
        for source, name in app_sources():
            package.write(source, "app/" + name)
    with zipfile.ZipFile(out) as package:
        if package.testzip() or len(package.namelist()) != len(set(APP_FILES)):
            raise ValueError("Invalid application package")
    out.with_suffix(".zip.sha256").write_text(files_digest(out) + "  " + out.name + "\n", encoding="ascii")
    print(out, out.stat().st_size)


if __name__ == "__main__":
    pack_app(ROOT / "dist")
