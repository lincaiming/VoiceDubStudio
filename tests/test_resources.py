"""Resource selection, storage estimates and portable app coverage."""

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.fixtures import HomeCase  # noqa: E402
from voicedub import paths  # noqa: E402
from voicedub.models import model_path, ready  # noqa: E402


class ResourceTests(HomeCase):
    def test_project_does_not_import_rendering_or_qt(self):
        code = (
            "import sys, voicedub.project; "
            "assert not {'voicedub.pipeline', 'voicedub.audio', 'PyQt6', 'torch'} & sys.modules.keys()"
        )
        subprocess.run([sys.executable, "-B", "-c", code], cwd=paths.ROOT, check=True)

    def test_legacy_settings_and_first_cpu_launch(self):
        from voicedub import settings

        marker = self.root / ".venv/.ready"
        marker.parent.mkdir()
        marker.write_text("cpu\n", encoding="utf-8")
        with patch.object(settings, "ROOT", self.root):
            self.assertEqual(settings.load_settings()["device"], "cpu")
            paths.write_json(paths.SETTINGS, dict(size="1.7B", mode="invalid", device="cuda", models=" "))
            restored = settings.load_settings()
            self.assertEqual((restored["size"], restored["device"]), ("1.7B", "cuda"))
            for key in ("mode", "models", "engines"):
                self.assertEqual(restored[key], settings.DEFAULTS[key])

    def test_size_selection(self):
        root = self.root / "models"
        x = model_path(root, "0.6B")
        y = model_path(x, "1.7B")
        self.assertNotEqual(x, y)
        self.assertEqual(y.parent, root)
        self.assertFalse(ready(y))
        with self.assertRaises(ValueError):
            model_path(root, "other")

    def test_preflight_combines_same_disk(self):
        from voicedub.resources import download_prompt

        opt = self.opt | dict(engines=str(self.root / "engine"), models=str(self.root / "model"), size="0.6B")
        with patch("shutil.disk_usage") as usage:
            usage.return_value.free = 4_000_000_000
            for stage in ("setup", "download"):
                self.assertTrue(download_prompt(opt, (stage,))[1])
            self.assertFalse(download_prompt(opt, ("setup", "download"))[1])
            usage.return_value.free = 20_000_000_000
            message, ok = download_prompt(opt, ("setup", "download"))
            self.assertTrue(ok)
            self.assertIn(opt["models"], message)
            self.assertIn(opt["engines"], message)

    def test_resource_plan(self):
        from voicedub import resources

        options = self.opt | dict(source="ms")
        with (
            patch.object(resources, "BUNDLED", True),
            patch.object(resources.engine, "installed") as eng,
            patch.object(resources, "ready") as model,
        ):
            for installed in (False, True):
                for present in (False, True):
                    eng.return_value = installed
                    model.return_value = present
                    needed = (() if installed else ("setup",)) + (() if present else ("download",))
                    self.assertEqual(resources.plan(options, "download"), needed)
                    self.assertEqual(resources.plan(options, "full"), needed + ("full",))
                    if needed:
                        with self.assertRaises(ValueError):
                            resources.plan(options | dict(source="offline"), "line")
                    else:
                        self.assertEqual(resources.plan(options | dict(source="offline"), "line"), ("line",))
                    eng.assert_called_with(options["device"], options["engines"])

    def test_output_excludes_engine_installations(self):
        from voicedub.engine import engine_dir

        base = self.root / "custom"
        target = engine_dir("cpu", base)
        for path in (
            target,
            target / "output",
            base / (".vds-install-" + target.name),
            base / ".vds-downloads",
            base / "cuda-123456789abc",
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                paths.output_folder(path)
        self.assertEqual(paths.output_folder(base / "output"), base / "output")

    def test_offline_guard(self):
        code = 'from voicedub.offline import isolate;isolate();print("ready")'
        out = subprocess.check_output([sys.executable, "-c", code], cwd=paths.ROOT)
        self.assertIn(b"ready", out)

    def test_portable_manifest_contains_app_and_tests(self):
        from bundle_common import APP_FILES

        files = {
            p.relative_to(paths.ROOT).as_posix()
            for package in ("voicedub", "tests")
            for p in (paths.ROOT / package).rglob("*.py")
        }
        self.assertFalse(files.difference(APP_FILES))
