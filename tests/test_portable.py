"""Package and bootstrap contracts, runnable on either OS without downloading models."""

import hashlib
import io
import os
import socket
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_fallback_home = None


def setUpModule():
    global _fallback_home
    if "DUBBING_HOME" not in os.environ:
        _fallback_home = tempfile.TemporaryDirectory(prefix="vds-portable-")
        os.environ["DUBBING_HOME"] = _fallback_home.name


def tearDownModule():
    if _fallback_home is not None:
        _fallback_home.cleanup()


class Response(io.BytesIO):
    def __init__(self, data, offset=None):
        super().__init__(data)
        self.status = 200 if offset is None else 206
        self.headers = (
            {} if offset is None else {"Content-Range": f"bytes {offset}-{offset + len(data) - 1}/9"}
        )


class PortableTests(unittest.TestCase):
    def setUp(self):
        # Load modules only after test_studio has had a chance to set its temporary data path.
        from voicedub import engine as portable_engine

        self.engine = portable_engine
        temp = tempfile.TemporaryDirectory(prefix="VDS 中文 ")
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.source = "https://files.pythonhosted.org/packages/alpha.whl"
        self.dest = self.temp / "alpha.whl"
        self.sha = hashlib.sha256(b"123456789").hexdigest()

    def download(self):
        self.engine.fetch(self.source, self.dest, 9, self.sha, lambda n: None)

    def test_resume_and_reuse(self):
        self.dest.with_suffix(".part").write_bytes(b"123")
        with patch("urllib.request.urlopen", return_value=Response(b"456789", 3)) as open_url:
            self.download()
            self.download()
            self.assertEqual(open_url.call_count, 1)
            self.assertEqual(open_url.call_args.args[0].get_header("Range"), "bytes=3-")
            self.assertEqual(self.dest.read_bytes(), b"123456789")

    def test_restart_ignored_range(self):
        self.dest.with_suffix(".part").write_bytes(b"123")
        with patch("urllib.request.urlopen", return_value=Response(b"123456789")):
            self.download()
        self.assertEqual(self.dest.read_bytes(), b"123456789")

    def test_reject_corruption_and_external_url(self):
        with (
            patch("urllib.request.urlopen", side_effect=lambda *a, **kw: Response(b"123456780")),
            patch("time.sleep"),
        ):
            with self.assertRaises(RuntimeError):
                self.download()
        self.assertFalse(self.dest.exists())
        self.source = "http://example.invalid/file"
        with self.assertRaises(ValueError):
            self.download()

    def test_wheel_paths(self):
        with zipfile.ZipFile(self.dest, "w") as z:
            z.writestr("pkg/__init__.py", "")
            z.writestr("pkg.data/scripts/unused", "")
            z.writestr("../outside", "")
        with self.assertRaises(ValueError):
            self.engine.unpack(self.dest, self.temp / "inside")
        self.assertFalse((self.temp / "outside").exists())
        self.assertTrue((self.temp / "inside/pkg/__init__.py").exists())
        self.assertFalse((self.temp / "inside/pkg.data").exists())

    def test_download_manifest(self):
        w = self.engine
        self.assertTrue(300 < w.download_mb("cpu") < 400)
        self.assertTrue(2900 < w.download_mb("cuda") < 3800)
        for device in ["cpu", "cuda"]:
            rows = list(w.specs(device))
            self.assertEqual(len(rows), len({u.split("/")[-1] for _, _, u in rows}))
            for size, sha, url in rows:
                self.assertGreater(size, 0)
                self.assertRegex(sha, "^[0-9a-f]{64}$")
                self.assertTrue(url.endswith(".whl"))
                self.assertRegex(
                    url, r"^https://(files\.pythonhosted\.org/packages|download-r2\.pytorch\.org/whl)/"
                )
            for name in ("torch-", "torchaudio-", "qwen_tts-"):
                matches = [url for _, _, url in rows if url.rsplit("/", 1)[1].startswith(name)]
                self.assertEqual(len(matches), 1)
                if name != "qwen_tts-":
                    self.assertEqual("cu126" in matches[0], device == "cuda")
        with self.assertRaises(ValueError):
            w.engine_dir("bad")
        self.assertNotEqual(w.engine_dir("cpu"), w.engine_dir("cuda"))
        cpu_dir = w.engine_dir("cpu", self.temp / "engines")
        self.assertEqual(w.engine_dir("cpu", cpu_dir), cpu_dir)
        self.assertEqual(w.engine_dir("cuda", cpu_dir), w.engine_dir("cuda", self.temp / "engines"))

    def test_python_network_guard(self):
        from voicedub.offline import _deny_outbound

        for family in (socket.AF_INET, socket.AF_INET6):
            with self.assertRaises(PermissionError):
                _deny_outbound("socket.__new__", (None, family, 1, 0))
        with self.assertRaises(PermissionError):
            _deny_outbound("socket.getaddrinfo", ())
        _deny_outbound("open", ())

    def test_bundle_paths(self):
        from voicedub import paths as core

        for win in (False, True):
            with (
                self.subTest(windows=win),
                patch.object(core, "BUNDLED", True),
                patch.object(core, "WINDOWS", win),
                patch.object(core, "ROOT", self.temp / "app"),
            ):
                for name in ("ffmpeg", "ffprobe"):
                    binary = name + ".exe" if win else name
                    self.assertEqual(Path(core.executable(name)), self.temp / "media" / binary)
                exe = "python.exe" if win else "bin/python3.12"
                self.assertEqual(Path(core.worker_exe()), self.temp / "runtime" / exe)

    def test_platform_specific_wheels(self):
        for dev in ("cpu", "cuda"):
            names = [url.rsplit("/", 1)[-1] for _, _, url in self.engine.specs(dev)]
            if os.name == "nt":
                self.assertTrue(all(s.endswith(("win_amd64.whl", "-any.whl")) for s in names))
            else:
                self.assertTrue(all(s.endswith(("x86_64.whl", "-any.whl")) for s in names))
                for pkg in ("nvidia_cudnn_", "nvidia_cublas_", "triton-"):
                    self.assertEqual(any(s.startswith(pkg) for s in names), dev == "cuda")

    @unittest.skipIf(os.name == "nt", "POSIX tools only")
    def test_executable_bits(self):
        info = zipfile.ZipInfo("triton/bin/tool")
        info.external_attr = 0o100755 << 16
        with zipfile.ZipFile(self.dest, "w") as z:
            z.writestr(info, "test")
            z.writestr("pkg/example.txt", "test")
        self.engine.unpack(self.dest, self.temp)
        self.assertTrue(os.access(self.temp / "triton/bin/tool", os.X_OK))
        self.assertFalse(os.access(self.temp / "pkg/example.txt", os.X_OK))

    def test_setup_does_not_read_user_projects(self):
        from voicedub import paths as core

        program = """import os
import studio
from voicedub import resources
from voicedub.ui import window
from unittest.mock import patch
from PyQt6.QtCore import QProcess
app=studio.app_create()
with patch.object(resources,"BUNDLED",True), patch.object(window,"BUNDLED",True), patch.object(window,"device_label",return_value=None), patch.object(window,"msg",return_value=True):
    w=studio.Window()
    assert w.opt["device"]=="cpu"
    w.opt["source"]="offline"
    with patch.object(w.runner,"start") as launch:
        w.prepare("full")
        launch.assert_not_called()
        w.opt["source"]="ms"
        w.opt["device"]="cuda"
        w.prepare("download")
        launch.assert_not_called()
        w.opt["device"]="cpu"
    with patch("shutil.disk_usage") as disk, patch.object(QProcess,"start") as run:
        disk.return_value.free = 50_000_000_000
        w.prepare("download")
        args=run.call_args.args[1]
        assert args[-2:]==["setup","cpu"] and w.runner.jobfile is None and not list((studio.HOME/"jobs").iterdir())
        w.runner.process=None
    w.close()
"""
        subprocess.run(
            [sys.executable, "-X", "utf8", "-c", program],
            cwd=core.ROOT,
            timeout=45,
            check=True,
            env=dict(os.environ, DUBBING_HOME=str(self.temp), QT_QPA_PLATFORM="offscreen"),
        )
