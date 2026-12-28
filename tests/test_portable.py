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
from types import SimpleNamespace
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

    def test_disk_plan_counts_only_missing_wheel_bytes(self):
        w = self.engine
        with patch.object(w, "specs", return_value=[(9, self.sha, self.source)]):
            cache, _, paths, amount, required = w.disk_plan("cpu", self.temp)
            self.assertEqual(amount, 9)
            cache.mkdir()
            partial = paths[0].with_suffix(".part")
            for data, missing in ((b"123", 6), (b"123456789", 0), (b"123456780", 9), (b"0123456789", 9)):
                partial.write_bytes(data)
                plan = w.disk_plan("cpu", self.temp)
                self.assertEqual(plan[3:], (missing, required - (9 - missing)))
            partial.unlink()
            paths[0].write_bytes(b"123456780")
            self.assertEqual(w.disk_plan("cpu", self.temp)[3:], (9, required))

    def test_unavailable_download_drive(self):
        from voicedub import resources

        options = dict(models=str(self.temp), size="0.6B")
        with patch.object(Path, "exists", return_value=False), self.assertRaises(ValueError):
            resources.download_prompt(options, ("download",))

    def test_damaged_engine_preserved_during_repair(self):
        w = self.engine
        with zipfile.ZipFile(self.dest, "w") as z:
            z.writestr("torch/__init__.py", "engine")
        data = self.dest.read_bytes()
        item = (len(data), hashlib.sha256(data).hexdigest(), self.source)
        with (
            patch.dict(os.environ, VDS_ENGINES=str(self.temp)),
            patch.object(w, "specs", return_value=[item]),
            patch("shutil.disk_usage", return_value=SimpleNamespace(free=10**10)),
            patch.object(w, "check_imports") as check,
        ):
            root = w.engine_dir("cpu")
            root.mkdir()
            (root / ".vds-install").touch()
            (root / ".ready").touch()
            video = root / "original.mp4"
            video.write_bytes(b"original")
            with patch.object(w, "fetch", side_effect=RuntimeError), self.assertRaises(RuntimeError):
                w.prepare("cpu", lambda *args: None)
            self.assertEqual(video.read_bytes(), b"original")
            _, _, files, _, _ = w.disk_plan("cpu")
            files[0].write_bytes(data)
            check.side_effect = RuntimeError
            with self.assertRaises(RuntimeError):
                w.prepare("cpu", lambda *args: None)
            self.assertEqual(video.read_bytes(), b"original")
            check.side_effect = None
            w.prepare("cpu", lambda *args: None)
            self.assertTrue((root / ".ready").exists())
            self.assertFalse((root / ".vds-install").exists())
            self.assertEqual([p.read_bytes() for p in self.temp.rglob("original.mp4")], [b"original"])

    def test_interrupted_unpack_counts_only_verified_members(self):
        w = self.engine
        with zipfile.ZipFile(self.dest, "w") as z:
            z.writestr("lib/a", b"a" * 8192)
            z.writestr("lib/b", b"b" * 8192)
        data = self.dest.read_bytes()
        item = (len(data), hashlib.sha256(data).hexdigest(), self.source)
        with (
            patch.dict(os.environ, VDS_ENGINES=str(self.temp)),
            patch.object(w, "specs", return_value=[item]),
            patch.object(w, "check_imports"),
        ):
            root = w.engine_dir("cpu")
            cache, _, files, _, _ = w.disk_plan("cpu")
            cache.mkdir()
            files[0].write_bytes(data)
            required = w.disk_plan("cpu")[-1]
            w.unpack(files[0], root)
            (root / ".vds-install").touch()
            (root / "lib/b").write_bytes(b"x" * 8192)
            self.assertEqual(w.disk_plan("cpu")[-1], required - 8192)
            with patch("shutil.disk_usage", return_value=SimpleNamespace(free=required)):
                w.prepare("cpu", lambda *args: None)
            self.assertEqual(len(list(self.temp.rglob("a"))), 1)
            self.assertCountEqual([p.read_bytes() for p in self.temp.rglob("b")], [b"x" * 8192, b"b" * 8192])

    def test_prepare_preserves_custom_downloads(self):
        w = self.engine
        for existing in (b"123456789", b"user data"):
            base = self.temp / existing.decode()
            original = base / "downloads" / "alpha.whl"
            original.parent.mkdir(parents=True)
            original.write_bytes(existing)
            partial = original.with_suffix(".part")
            partial.write_bytes(b"other data")
            with (
                patch.dict(os.environ, VDS_ENGINES=str(base)),
                patch.object(w, "specs", return_value=[(9, self.sha, self.source)]),
                patch("urllib.request.urlopen", return_value=Response(b"123456789")) as fetch,
                patch("shutil.disk_usage", return_value=SimpleNamespace(free=10**10)),
                patch.object(w, "unpack") as unpack,
                patch.object(w, "check_imports"),
                patch("voicedub.offline.isolate"),
                patch.object(sys, "path", sys.path.copy()),
            ):
                cache = w.disk_plan("cpu")[0]
                self.assertNotEqual(cache, original.parent)
                w.prepare("cpu", lambda *args: None)
                self.assertEqual(fetch.call_count, int(existing != b"123456789"))
                unpack.assert_called_once()
                self.assertEqual(original.read_bytes(), existing)
                self.assertEqual(partial.read_bytes(), b"other data")
                self.assertFalse((cache / original.name).exists())

    def test_model_json_integrity_and_repair(self):
        from voicedub import models

        root = models.model_path(self.temp, "0.6B")
        header = b'{"layer":{"data_offsets":[0,1]}}'
        for part in (root, root / "speech_tokenizer"):
            part.mkdir()
            for name in ("config.json", "preprocessor_config.json"):
                (part / name).write_text('{"test":1}', encoding="utf-8")
            (part / "model.safetensors").write_bytes(len(header).to_bytes(8, "little") + header + b"1")
        (root / "merges.txt").write_text("ab cd", encoding="utf-8")
        configs = ("generation_config.json", "tokenizer_config.json", "vocab.json")
        for name in configs:
            (root / name).write_text('{"test":1}', encoding="utf-8")
        self.assertTrue(models.ready(root))
        for name in configs:
            path = root / name
            for broken in ("not-json", "[]", "null"):
                path.write_text(broken, encoding="utf-8")
                self.assertFalse(models.ready(root), (name, broken))
            path.write_text('{"test":1}', encoding="utf-8")

        expected = {
            name: (root / name).read_bytes()
            for name in (
                "generation_config.json",
                "merges.txt",
                "model.safetensors",
                "speech_tokenizer/model.safetensors",
            )
        }

        def snapshot(repo, local_dir, allow_patterns=None, **kwargs):
            if allow_patterns:
                self.assertCountEqual(allow_patterns, list(expected))
                for name, content in expected.items():
                    target = Path(local_dir) / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)

        for source, module in (("hf", "huggingface_hub"), ("ms", "modelscope")):
            for name in expected:
                (root / name).write_bytes(b"" if name == "merges.txt" else expected[name][:-1])
            self.assertEqual(models.model_space(root, "0.6B"), models.MODEL_GB["0.6B"] * 1.1 * 10**9)
            with (
                patch.dict(sys.modules, {module: SimpleNamespace(snapshot_download=snapshot)}),
                patch("shutil.disk_usage", return_value=SimpleNamespace(free=10**10)),
            ):
                models.ensure_model(self.temp, "0.6B", source, lambda text: None)
            self.assertTrue(models.ready(root))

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
