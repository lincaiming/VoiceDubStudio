"""Project restoration, settings failures and final worker events."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtWidgets import QApplication

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class UIRegressions(unittest.TestCase):
    def setUp(self):
        from voicedub.paths import DEFAULTS

        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.options = DEFAULTS | dict(models=str(self.root / "models"), engines=str(self.root / "engines"))

    def window(self):
        from voicedub.ui import window

        self.enterContext(patch.object(window, "SETTINGS", self.root / "settings.json"))
        self.enterContext(patch.object(window, "load_settings", return_value=self.options.copy()))
        self.enterContext(patch.object(window, "device_label", return_value=None))
        self.enterContext(patch.object(window, "voices", return_value=[]))
        self.enterContext(patch("voicedub.ui.player.QAudioOutput", return_value=None))
        self.enterContext(patch("voicedub.project.HOME", self.root))
        self.enterContext(patch("voicedub.project.probe", return_value={"ms": 5000}))
        self.enterContext(patch.object(window.Window, "display"))
        win = window.Window()
        self.addCleanup(win.close)
        return win

    def test_missing_previous_video_does_not_supply_next_subtitles(self):
        old = self.root / "old.srt"
        old.write_text("1\n00:00:00,000 --> 00:00:01,000\nFirst", encoding="utf-8")
        video = self.root / "next.mp4"
        video.touch()
        video.with_suffix(".srt").write_bytes(old.read_bytes())
        self.options.update(video=str(old.with_suffix(".mp4")), subs=str(old))
        win = self.window()
        self.assertIsNone(win.project.subtitle)
        self.assertIn("old.mp4", win.state.full)
        win.import_paths([video])
        self.assertEqual(win.project.subtitle, video.with_suffix(".srt"))

    def test_explicit_subtitle_only_selection_is_restored(self):
        sub = self.root / "custom.srt"
        sub.write_text("1\n00:00:00,000 --> 00:00:01,000\nCustom", encoding="utf-8")
        self.options.update(subs=str(sub))
        win = self.window()
        self.assertEqual(win.project.subtitle, sub)
        self.assertIsNone(win.project.video)

    def test_batched_edits_flush_before_switch_and_close(self):
        from voicedub.paths import read_json

        (self.root / "edits").mkdir()
        win = self.window()
        first = self.root / "first.srt"
        second = self.root / "second.srt"
        for sub in (first, second):
            sub.write_text("1\n00:00:00,000 --> 00:00:01,000\nTest", encoding="utf-8")
        win.import_paths([first])
        win.timeline.words.setPlainText("one")
        win.timeline.words.setPlainText("one changed")
        edits = win.project.edits
        self.assertTrue(win.project.dirty)
        win.import_paths([second])
        self.assertEqual(read_json(edits), {"0": "one changed"})
        win.timeline.words.setPlainText("two")
        win.timeline.words.setPlainText("two changed")
        win.close()
        self.assertEqual(read_json(win.project.edits), {"0": "two changed"})

    def test_failed_settings_write_preserves_session_and_can_retry(self):
        from voicedub.paths import read_json

        win = self.window()
        with (
            patch("voicedub.ui.window.write_json", side_effect=OSError("disk full")),
            patch("voicedub.ui.window.msg") as notify,
        ):
            win.sizes["1.7B"].click()
            self.assertIn("disk full", notify.call_args.args[1])
        self.assertEqual(win.opt["size"], "1.7B")
        win.save()
        self.assertEqual(read_json(self.root / "settings.json")["size"], "1.7B")

    def test_invalid_folder_on_preview_and_save(self):
        from voicedub.i18n import tr
        from voicedub.ui import dialogs

        # Windows may expand ~name without checking whether that account exists.
        original = Path.expanduser

        def expanduser(path):
            if str(path) == "~unknown":
                raise RuntimeError("Could not determine home directory.")
            return original(path)

        with patch.object(dialogs, "BUNDLED", True), patch.object(Path, "expanduser", expanduser):
            dialog = dialogs.Settings(None, self.options)
            self.addCleanup(dialog.close)
            for field in (dialog.path, dialog.engine_path):
                previous = field.text()
                with self.subTest(field=previous), patch.object(dialogs, "msg") as notify:
                    field.setText("~unknown")
                    self.assertEqual(dialog.info.text(), tr("路径不可用"))
                    dialog.commit()
                    notify.assert_called_once()
                    self.assertEqual(dialog.opt, self.options)
                    self.assertEqual(dialog.result(), 0)
                    field.setText(previous)

    def test_cancel_around_final_done_and_between_stages(self):
        from voicedub.ui import runner

        (self.root / "jobs").mkdir()
        for stages, cancel_first in [(["full"], False), (["full"], True), (["setup", "full"], False)]:
            with (
                self.subTest(stages=stages, cancel_first=cancel_first),
                patch.object(runner, "HOME", self.root),
                patch.object(runner, "QProcess") as process,
            ):
                task = runner.TaskRunner(None)
                events = []
                task.cancelled.connect(lambda: events.append("cancelled"))
                task.completed.connect(lambda reply: events.append(reply["action"]))
                task.start(stages, self.options, {})
                proc = process.return_value
                done = '@@VDS {"event":"done","action":"%s"}\n' % stages[0]
                proc.readAllStandardOutput.side_effect = [done.encode(), b""]
                proc.readAllStandardError.return_value = b""
                if cancel_first:
                    task.cancel()
                task._read()
                self.assertEqual(task.cancellable, len(stages) > 1)
                task.cancel()
                task._finish(0)
                self.assertEqual(events, ["full"] if len(stages) == 1 else ["cancelled"])
                self.assertFalse(task.busy)
                self.assertFalse(list((self.root / "jobs").iterdir()))
