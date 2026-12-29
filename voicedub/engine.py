"""Versioned, per-user engine for both portable desktops. No system pip, PATH edits or build tools."""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .i18n import tr
from .paths import HOME, NO_CONSOLE, ROOT, WINDOWS, executable, worker_exe

MANIFEST = ROOT / ("windows" if WINDOWS else "ubuntu") / "engine.lock"


def device_label():
    try:
        gpu = subprocess.check_output(
            [executable("nvidia-smi"), "--query-gpu=name", "--format=csv,noheader"],
            timeout=4,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=NO_CONSOLE,
        )
        return gpu.decode().splitlines()[0].replace("NVIDIA GeForce ", "")
    except (OSError, subprocess.SubprocessError, UnicodeError, IndexError):
        return None


def specs(device):
    if device not in ("cpu", "cuda"):
        raise ValueError(tr("请选择显卡或 CPU。"))
    for row in MANIFEST.read_text(encoding="utf-8-sig").splitlines():
        mode, size, sha, url = row.split()
        if mode in ("any", device):
            yield int(size), sha, url


def download_mb(device):
    return round(sum(size for size, _, _ in specs(device)) / 1e6)


def _tag(device):
    key = hashlib.sha256("".join(sha for _, sha, _ in specs(device)).encode()).hexdigest()[:12]
    return f"{device}-{key}"


def engine_dir(device, directory=None):
    base = Path(directory or os.getenv("VDS_ENGINES") or HOME / "engines").expanduser().resolve()
    name = _tag(device)
    if base.name in (_tag("cpu"), _tag("cuda")):
        base = base.parent
    return base / name


def installed(device, directory=None):
    root = engine_dir(device, directory)
    return all(
        (root / name).is_file()
        for name in (
            ".ready",
            "torch/__init__.py",
            "qwen_tts/__init__.py",
            "transformers/__init__.py",
            "modelscope/__init__.py",
        )
    )


def activate(device):
    if not installed(device):
        raise RuntimeError(tr("本地配音引擎尚未下载完整，请再次点击合成。"))
    sys.path.insert(0, str(engine_dir(device)))


def verified(path, size, sha):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == sha


def fetch(url, path, size, sha, update):
    """Resume only on a matching range response, then verify the whole wheel."""
    if not url.startswith(("https://files.pythonhosted.org/", "https://download-r2.pytorch.org/whl/")):
        raise ValueError(tr("引擎来源不在清单中。"))
    if verified(path, size, sha):
        update(size)
        return
    partial = path.with_suffix(".part")
    for attempt in range(3):
        try:
            if verified(partial, size, sha):
                partial.replace(path)
                update(size)
                return
            start = partial.stat().st_size if partial.is_file() else 0
            if start >= size:
                partial.unlink()
                start = 0
            headers = {"Accept-Encoding": "identity"}
            if start:
                headers["Range"] = f"bytes={start}-"
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=60) as res:
                if res.status == 200:
                    start = 0
                elif res.status != 206 or not res.headers.get("Content-Range", "").startswith(
                    f"bytes {start}-"
                ):
                    raise OSError(tr("服务器返回了错误的下载位置。"))
                with partial.open("ab" if start else "wb") as out:
                    while block := res.read(1024 * 1024):
                        start += len(block)
                        if start > size:
                            raise OSError(tr("下载长度不正确。"))
                        out.write(block)
                        update(start)
            if not verified(partial, size, sha):
                raise OSError(tr("文件校验未通过。"))
            partial.replace(path)
            return
        except (OSError, urllib.error.URLError) as exc:
            if attempt == 2:
                raise RuntimeError(
                    tr(
                        "{name} 下载未完成。请检查网络与磁盘后重试，已下载的部分会保留。\n{error}",
                        name=path.name,
                        error=exc,
                    )
                ) from exc
            time.sleep(1 + attempt)


def unpack(wheel, root):
    # The locked wheels store all importable packages at their top level.
    # CLI scripts and manuals in .data/ aren't part of the desktop runtime.
    with zipfile.ZipFile(wheel) as z:
        for member in z.infolist():
            p = PurePosixPath(member.filename)
            if (
                not p.parts
                or p.is_absolute()
                or ".." in p.parts
                or ":" in member.filename
                or "\\" in member.filename
            ):
                raise ValueError(tr("引擎包中含有无效文件名。"))
            if member.is_dir() or p.parts[0].endswith(".data"):
                continue
            dest = root.joinpath(*p.parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(member) as source, dest.open("wb") as target:
                shutil.copyfileobj(source, target, 1024 * 1024)
            if not WINDOWS and (member.external_attr >> 16) & 0o111:
                dest.chmod(0o700)


def _probe(device, folder):
    from .offline import isolate

    isolate()
    sys.path.insert(0, folder)
    import onnxruntime

    onnxruntime.disable_telemetry_events()
    import torch
    import torchaudio
    from qwen_tts import Qwen3TTSModel
    from scipy.signal import resample_poly

    if not Qwen3TTSModel or not resample_poly or not torchaudio.__version__:
        raise RuntimeError(tr("配音引擎加载失败。"))
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError(tr("显卡运行库无法使用。请更新 NVIDIA 驱动程序，或到设置中选择 CPU。"))
    try:
        a = torch.ones((8, 8), device=device)
        if (a @ a)[0, 0].item() != 8:
            raise ValueError(tr("运算结果异常"))
    except RuntimeError as exc:
        raise RuntimeError(tr("计算设备检查失败。请检查显卡驱动或在设置中改用 CPU。\n") + str(exc)) from exc


def check_imports(device, folder):
    # The probe must release its DLL handles before the validated tree moves on Windows.
    result = subprocess.run(
        [
            worker_exe(),
            "-B",
            "-X",
            "utf8",
            "-c",
            "import sys; from voicedub.engine import _probe; _probe(*sys.argv[1:])",
            device,
            str(folder),
        ],
        cwd=ROOT,
        creationflags=NO_CONSOLE,
        capture_output=True,
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", "replace").strip()[-700:]
        raise RuntimeError(tr("配音引擎加载失败。") + "\n" + detail)


def _interrupted_files(root, wheels):
    # Old installs also kept .vds-install after success. Never reclaim a published engine.
    for folder in (root, *root.parent.glob(f".vds-install-{root.name}-*")):
        if not (folder / ".vds-install").is_file() or (folder / ".ready").exists():
            continue
        for wheel in wheels:
            with zipfile.ZipFile(wheel) as z:
                for entry in z.infolist():
                    if entry.is_dir() or entry.filename.partition("/")[0].endswith(".data"):
                        continue
                    path = folder / entry.filename
                    if not path.is_relative_to(folder) or not path.is_file():
                        continue
                    stat = path.stat()
                    if stat.st_size != entry.file_size or stat.st_nlink != 1 or path.resolve() != path:
                        continue
                    # Only reclaim intact members of verified wheels, leaving foreign files untouched.
                    crc = 0
                    with path.open("rb") as f:
                        while block := f.read(1024 * 1024):
                            crc = zlib.crc32(block, crc)
                    if crc == entry.CRC:
                        yield path


@dataclass(frozen=True)
class DiskPlan:
    cache: Path
    wheels: dict[Path, tuple[int, str, str]]
    verified: set[Path]
    interrupted: dict[Path, int]
    download: int
    required: int

    @property
    def reservation(self):
        """Space needed before reclaiming intact files from an interrupted unpack."""
        return max(self.download, self.required - sum(self.interrupted.values()))


def disk_plan(device, directory=None):
    root = engine_dir(device, directory)
    custom = root.parent != HOME / "engines"
    cache = root.parent / ".vds-downloads" if custom else HOME / "downloads"
    if cache.resolve() != cache:
        raise ValueError(tr("引擎目录异常，请移走后重试。\n{root}", root=cache))
    wheels = {}
    cached = set()
    extra = 0
    for size, sha, url in specs(device):
        path = cache / url.rsplit("/", 1)[-1].replace("%2B", "+")
        legacy = root.parent / "downloads" / path.name
        # A custom root's old downloads/ may contain the user's own files. Only read verified wheels.
        if custom and verified(legacy, size, sha):
            path = legacy
        wheels[path] = (size, sha, url)
        if path == legacy or verified(path, size, sha):
            cached.add(path)
            continue
        partial = path.with_suffix(".part")
        present = partial.stat().st_size if partial.is_file() else 0
        if present < size:
            extra += size - present
        elif not verified(partial, size, sha):
            extra += size
    unpacked = (8 if WINDOWS else 10) if device == "cuda" else 2.3
    interrupted = {p: p.stat().st_size for p in _interrupted_files(root, cached)}
    return DiskPlan(cache, wheels, cached, interrupted, extra, int(unpacked * 1e9) + extra)


def prepare(device, notify):
    root = engine_dir(device)
    if installed(device):
        return root
    if root.exists() and (
        root.resolve() != root or not any((root / name).is_file() for name in (".vds-install", ".ready"))
    ):
        raise ValueError(tr("引擎目录异常，请移走后重试。\n{root}", root=root))
    plan = disk_plan(device)
    plan.cache.mkdir(parents=True, exist_ok=True)
    for path in plan.interrupted:
        path.unlink()
    if shutil.disk_usage(plan.cache).free < plan.required:
        raise ValueError(
            tr(
                "请先在 {folder} 所在磁盘为引擎预留约 {gb:.1f} GB 空间。",
                folder=root.parent,
                gb=plan.required / 1e9,
            )
        )
    total = sum(size for size, _, _ in plan.wheels.values())
    done = 0
    last = -1
    for path, (size, sha, url) in plan.wheels.items():

        def tick(n):
            nonlocal last
            pct = int(75 * (done + n) / total)
            if pct != last:
                notify(
                    tr(
                        "下载配音引擎  ·  {done:.0f} / {total:.0f} MB",
                        done=(done + n) / 1e6,
                        total=total / 1e6,
                    ),
                    pct,
                )
                last = pct

        if path in plan.verified:
            tick(size)
        else:
            fetch(url, path, size, sha, tick)
        done += size
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".vds-install-{root.name}-", dir=root.parent) as tmp:
        stage = Path(tmp)
        (stage / ".vds-install").touch()
        count = len(plan.wheels)
        for i, p in enumerate(plan.wheels):
            notify(tr("解压配音引擎  ·  {n} / {total}", n=i + 1, total=count), 75 + int(21 * i / count))
            unpack(p, stage)
        notify(tr("正在检查本地推理和计算设备"), 97)
        check_imports(device, stage)
        (stage / ".vds-install").rename(stage / ".ready")
        # A damaged installation may also contain user files. Preserve it even after a successful repair.
        backup = root.with_name(f"{root.name}.previous-{uuid.uuid4().hex}")
        if root.exists():
            root.rename(backup)
        try:
            stage.rename(root)
        except OSError:
            if backup.exists():
                backup.rename(root)
            raise
    for p in plan.wheels:
        if p.parent != plan.cache:
            continue
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass
    return root
