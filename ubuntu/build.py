"""Build an x86-64 portable tarball on Ubuntu 22.04, preserving executable bits."""

import argparse
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

UBUNTU = Path(__file__).resolve().parent
ROOT = UBUNTU.parent
sys.path.insert(0, str(ROOT))
from bundle_common import APP_FILES, QT_MODULES, files_digest, get_package  # noqa: E402

NAME = "VoiceDubStudio"
ARCHIVE = "VoiceDubStudio-1.2.0-Ubuntu22.04-x86_64.tar.gz"
SITE = "runtime/lib/python3.12/site-packages"
SOURCES = ("launcher.c", "engine.lock", "desktop.lock", "build.py", "notices.txt", "quickstart.txt")
# These small XCB helpers are often missing on a fresh GNOME desktop.
XCB = {
    "libbz2-1.0": "libbz2.so.1",
    "libxcb-cursor0": "libxcb-cursor.so.0",
    "libxcb-icccm4": "libxcb-icccm.so.4",
    "libxcb-image0": "libxcb-image.so.0",
    "libxcb-keysyms1": "libxcb-keysyms.so.1",
    "libxcb-render-util0": "libxcb-render-util.so.0",
    "libxcb-util1": "libxcb-util.so.1",
    "libxcb-xinerama0": "libxcb-xinerama.so.0",
    "libxcb-xinput0": "libxcb-xinput.so.0",
    "libxcb-xkb1": "libxcb-xkb.so.1",
    "libxkbcommon-x11-0": "libxkbcommon-x11.so.0",
}


def copy_data(content, dest, executable=False):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("wb") as out:
        shutil.copyfileobj(content, out, 1024 * 1024)
    dest.chmod(0o755 if executable else 0o644)


def tar_destination(kind, rel, dest):
    if kind == "python":
        if rel in ("bin/python3.12", "lib/libpython3.12.so.1.0", "lib/libpython3.so"):
            return dest / "runtime" / rel
        if rel.startswith("lib/python3.12/"):
            part = rel.removeprefix("lib/python3.12/")
            if "__pycache__" not in PurePosixPath(part).parts and not part.startswith(
                ("site-packages/", "idlelib/", "tkinter/", "ensurepip/", "test/")
            ):
                return dest / "runtime" / rel
    if kind == "sox":
        if rel.startswith("sox/") and rel.endswith(".py"):
            return dest / SITE / rel
        if rel == "LICENSE":
            return dest / "licenses/pysox.txt"
    if kind == "ffmpeg":
        if rel in ("ffprobe", "ffmpeg"):
            return dest / "media" / rel
        if rel in ("GPLv3.txt", "readme.txt"):
            return dest / "licenses" / rel
    return None


def keep_wheel(kind, name):
    if ".dist-info/" in name or kind in ("numpy", "pyqt6-sip"):
        return True
    if kind == "PyQt6":
        return name == "PyQt6/__init__.py" or name in {"PyQt6/Qt" + m + ".abi3.so" for m in QT_MODULES}
    rel = name.removeprefix("PyQt6/Qt6/")
    if rel.startswith("lib/"):
        modules = (
            *QT_MODULES,
            "DBus",
            "XcbQpa",
            "WaylandClient",
            "WaylandEglClientHwIntegration",
            "WlShellIntegration",
            "Quick",
            "Qml",
            "QmlModels",
            "QmlMeta",
            "QmlWorkerScript",
        )
        return rel in {"lib/libQt6" + m + ".so.6" for m in modules} or rel.startswith(
            ("lib/libicu", "lib/libav", "lib/libsw", "lib/libQt6FFmpegStub-")
        )
    return rel.startswith(
        (
            "plugins/multimedia/libffmpeg",
            "plugins/iconengines/",
            "plugins/xcbglintegrations/",
            "plugins/platforms/libqxcb",
            "plugins/platforms/libqoffscreen",
            "plugins/platforms/libqwayland",
            "plugins/wayland-",
            "plugins/imageformats/libqjpeg",
            "plugins/imageformats/libqsvg",
            "plugins/tls/",
            "translations/qtbase_zh_CN",
        )
    )


def unpack(kind, path, dest):
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as z:
            for member in z.infolist():
                name = member.filename
                if member.is_dir() or not keep_wheel(kind, name):
                    continue
                if PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts:
                    raise ValueError(name)
                with z.open(member) as data:
                    copy_data(data, dest / SITE / name)
        return
    with tarfile.open(path, "r|*") as z:
        for m in z:
            if not m.isfile():
                continue
            rel = m.name.partition("/")[2]
            if PurePosixPath(rel).is_absolute() or ".." in PurePosixPath(rel).parts:
                raise ValueError(m.name)
            out = tar_destination(kind, rel, dest)
            if out:
                with z.extractfile(m) as data:
                    copy_data(data, out, rel in ("bin/python3.12", "ffmpeg", "ffprobe"))


def desktop_helpers(dest):
    licenses = dest / "licenses/ubuntu"
    licenses.mkdir(parents=True)
    versions = []
    for package in (*XCB, "fonts-noto-cjk"):
        package_info = subprocess.run(
            ["dpkg-query", "-W", "-f=${Package} ${Version}", package], capture_output=True, text=True
        )
        if package_info.returncode == 0:
            versions.append(package_info.stdout)
        else:
            versions.append(package + " (unversioned build host)")
        shutil.copyfile(Path("/usr/share/doc") / package / "copyright", licenses / (package + ".txt"))
        if package in XCB:
            src = Path("/usr/lib/x86_64-linux-gnu") / XCB[package]
            # The Qt FFmpeg libraries request the .so.1 spelling on Linux.
            if package == "libbz2-1.0":
                src = src.with_name("libbz2.so.1.0")
            with src.open("rb") as data:
                copy_data(data, dest / "native" / XCB[package])
    (licenses / "versions.txt").write_text("\n".join(versions) + "\n", encoding="utf-8")
    font = Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    with font.open("rb") as data:
        copy_data(data, dest / "fonts" / font.name)


def build(dest, cache):
    dest.mkdir(parents=True)
    cache.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "cc",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fPIE",
            "-pie",
            "-Wl,-z,relro,-z,now",
            "-o",
            str(dest / NAME),
            str(UBUNTU / "launcher.c"),
        ],
        check=True,
    )
    for row in (UBUNTU / "desktop.lock").read_text(encoding="utf-8").splitlines():
        kind, size, sha, url = row.split()
        unpack(kind, get_package(cache, url, int(size), sha), dest)
    desktop_helpers(dest)
    for name in (*APP_FILES, "README.md", "tests/verify_inference.py", *("ubuntu/" + p for p in SOURCES)):
        out = dest / "app" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, out)
    shutil.copyfile(UBUNTU / "quickstart.txt", dest / "使用说明.txt")
    shutil.copyfile(UBUNTU / "notices.txt", dest / "licenses/ThirdParty.txt")
    for f in (NAME, "media/ffmpeg", "media/ffprobe", "runtime/bin/python3.12"):
        if not os.access(dest / f, os.X_OK):
            raise FileNotFoundError(f)
    qt = dest / SITE / "PyQt6/Qt6"
    plugins = [*qt.glob("plugins/*/*.so"), *qt.parent.glob("Qt*.abi3.so")]
    for plugin in plugins:
        check = subprocess.check_output(
            ["ldd", str(plugin)],
            env={**os.environ, "LD_LIBRARY_PATH": str(dest / "native")},
            text=True,
        )
        for line in check.splitlines():
            if "not found" in line or (line.strip().startswith("libQt6") and str(qt) not in line):
                raise RuntimeError(f"Incomplete portable runtime for {plugin}\n{line}")
    # Include no symlinks or developer paths. Keep the archive usable in a read-only folder.
    for p in dest.rglob("*"):
        if p.is_symlink() or not (p.is_dir() or p.is_file()):
            raise ValueError(p)


def pack(dest):
    archive = dest.parent / ARCHIVE

    def clean(info):
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        info.mode = 0o755 if info.isdir() or info.mode & 0o111 else 0o644
        return info

    with tarfile.open(archive, "w:gz", compresslevel=5) as tar:
        tar.add(dest, arcname=NAME, filter=clean)
    sha = files_digest(archive)
    archive.with_suffix(".gz.sha256").write_text(sha + "  " + archive.name + "\n", encoding="ascii")
    print(archive, archive.stat().st_size, sha, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument("--cache", type=Path, default=ROOT / ".setup/ubuntu")
    opts = parser.parse_args()
    base = opts.output.resolve() / NAME
    if base.exists():
        raise SystemExit(f"Choose a fresh output directory, {base} already exists.")
    build(base, opts.cache.resolve())
    pack(base)
