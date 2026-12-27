"""Build a Windows x64 portable folder from pinned binaries, on Linux or Windows.

The builder includes only the explicit product file list. It never packages a working
directory, user profile, example, recorded voice, model, pip cache or repository history.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

WIN = Path(__file__).resolve().parent
ROOT = WIN.parent
NAME = "VoiceDubStudio"
ZIP = NAME + "-1.2.0-Win64.zip"
sys.path.insert(0, str(ROOT))
from bundle_common import APP_FILES, QT_MODULES, files_digest, get_package  # noqa: E402

SOURCES = (
    "launcher.c",
    "app.ico",
    "launcher.rc",
    "app.manifest",
    "desktop.lock",
    "build.py",
    "notices.txt",
    "quickstart.txt",
)


def destination(kind, name, dest):
    py = dest / "runtime"
    site = py / "Lib/site-packages"
    if name.endswith("/qpdf.dll"):
        return None
    if kind == "python":
        if name.startswith("tools/") and not name.startswith(
            (
                "tools/Lib/site-packages/",
                "tools/Lib/ensurepip/",
                "tools/libs/",
                "tools/include/",
                "tools/Scripts/",
                "tools/Tools/",
                "tools/Lib/idlelib/",
                "tools/Lib/tkinter/",
            )
        ):
            return py / name[6:]
    elif kind == "ffmpeg":
        if name.endswith(("/bin/ffmpeg.exe", "/bin/ffprobe.exe", "/LICENSE", "/README.txt")):
            return dest / "media" / Path(name).name
    elif kind == "msvc-runtime":
        if name.endswith(".dll") and ".data/data/" in name and "/Scripts/" not in name:
            return py / Path(name).name
        if name.endswith("/LICENSE"):
            return dest / "licenses/msvc-runtime.txt"
    elif kind == "PyQt6-Qt6":
        if ".dist-info/" in name or name.startswith(
            (
                "PyQt6/Qt6/plugins/platforms/",
                "PyQt6/Qt6/plugins/multimedia/",
                "PyQt6/Qt6/plugins/imageformats/",
                "PyQt6/Qt6/plugins/iconengines/",
                "PyQt6/Qt6/plugins/styles/",
                "PyQt6/Qt6/plugins/tls/",
                "PyQt6/Qt6/translations/qtbase_zh_CN",
            )
        ):
            return site / name
        if name.startswith("PyQt6/Qt6/bin/"):
            dll = Path(name).name
            if dll in {"Qt6" + x + ".dll" for x in QT_MODULES} or dll.startswith(
                ("av", "sw", "d3d", "opengl")
            ):
                return site / name
    elif kind == "PyQt6":
        if (
            ".dist-info/" in name
            or name == "PyQt6/__init__.py"
            or name in {"PyQt6/Qt" + x + ".pyd" for x in QT_MODULES}
        ):
            return site / name
    elif kind in ("pyqt6-sip", "numpy"):
        return site / name
    return None


def unpack(pkg, kind, dest):
    if kind == "sox":
        # Qwen's optional 25 Hz tokenizer imports this wrapper at module import time.
        with tarfile.open(pkg) as z:
            for m in z:
                rel = m.name.partition("/")[2]
                if rel == "LICENSE":
                    out = dest / "licenses/pysox.txt"
                elif rel.startswith("sox/") and rel.endswith(".py"):
                    out = dest / "runtime/Lib/site-packages" / rel
                else:
                    continue
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(z.extractfile(m).read())
        return
    with zipfile.ZipFile(pkg) as z:
        for m in z.infolist():
            if m.is_dir():
                continue
            out = destination(kind, m.filename, dest)
            if out:
                if not out.resolve().is_relative_to(dest.resolve()):
                    raise ValueError(m.filename)
                out.parent.mkdir(parents=True, exist_ok=True)
                with z.open(m) as src, out.open("wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)


def launcher(dest, zig):
    program = dest / "VoiceDubStudio.exe"
    with tempfile.TemporaryDirectory() as t:
        res = Path(t) / "launcher.res"
        subprocess.run([zig, "rc", "/fo", str(res), "launcher.rc"], cwd=WIN, check=True)
        subprocess.run(
            [
                zig,
                "cc",
                "-target",
                "x86_64-windows-gnu",
                "-Os",
                "-s",
                "-municode",
                "-Wl,--subsystem,windows",
                "launcher.c",
                str(res),
                "-luser32",
                "-o",
                str(program),
            ],
            check=True,
            cwd=WIN,
        )
    b = program.read_bytes()
    pe = int.from_bytes(b[60:64], "little")
    if b[pe : pe + 6] != b"PE\0\0d\x86" or b[pe + 92 : pe + 94] != b"\x02\0":
        raise ValueError("Expected a Windows x86-64 GUI executable.")


def build(dest, cache, zig):
    cache.mkdir(parents=True, exist_ok=True)
    dest.mkdir(parents=True)
    launcher(dest, zig)
    for row in (WIN / "desktop.lock").read_text(encoding="utf-8").splitlines():
        kind, size, sha, url = row.split()
        unpack(get_package(cache, url, int(size), sha), kind, dest)
    (dest / "runtime/python312._pth").write_text(
        ".\nDLLs\nLib\nLib/site-packages\n../app\nimport site\n", encoding="ascii"
    )
    for name in APP_FILES:
        out = dest / "app" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, out)
    (dest / "app/windows").mkdir(exist_ok=True)
    shutil.copyfile(WIN / "engine.lock", dest / "app/windows/engine.lock")
    shutil.copyfile(ROOT / "README.md", dest / "app/README.md")
    for name in SOURCES:
        shutil.copyfile(WIN / name, dest / "app/windows" / name)
    (dest / "使用说明.txt").write_text(
        (WIN / "quickstart.txt").read_text(encoding="utf-8"), encoding="utf-8-sig"
    )
    shutil.copyfile(WIN / "notices.txt", dest / "licenses/ThirdParty.txt")
    shutil.copyfile(dest / "media/LICENSE", dest / "licenses/GPL-3.0.txt")
    for name in (
        "runtime/python.exe",
        "runtime/pythonw.exe",
        "runtime/python312.dll",
        "runtime/msvcp140.dll",
        "runtime/vcruntime140.dll",
        "media/ffmpeg.exe",
        "media/ffprobe.exe",
        "runtime/Lib/site-packages/PyQt6/Qt6/plugins/platforms/qwindows.dll",
    ):
        if not (dest / name).is_file():
            raise FileNotFoundError(name)


def pack(dest):
    archive = dest.parent / ZIP
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(dest.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(dest.parent).as_posix())
    with zipfile.ZipFile(archive) as z:
        if z.testzip():
            raise ValueError("Invalid archive.")
    sha = files_digest(archive)
    archive.with_suffix(".zip.sha256").write_text(sha + "  " + archive.name + "\n", encoding="ascii")
    print(archive, archive.stat().st_size, sha, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument("--cache", type=Path, default=ROOT / ".setup/windows")
    parser.add_argument("--zig", default=os.getenv("ZIG", "zig"))
    args = parser.parse_args()
    dest = args.output.resolve() / NAME
    if dest.exists():
        raise SystemExit(f"Choose a fresh output directory, {dest} already exists.")
    build(dest, args.cache.resolve(), args.zig)
    pack(dest)
