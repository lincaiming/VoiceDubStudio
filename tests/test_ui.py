"""Qt playback, script editing, settings, profiles and task lifecycle."""

import os
import sys
import unittest
import wave
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PyQt6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.fixtures import HomeCase, RenderCase  # noqa: E402
from voicedub import audio, library, media, paths, pipeline, subtitles  # noqa: E402
from voicedub.i18n import language, set_language  # noqa: E402


def wait_for_import(win):
    from PyQt6.QtCore import QEventLoop, QTimer

    if win.loading:
        loop = QEventLoop()
        win.loaded.connect(loop.quit)
        QTimer.singleShot(10000, loop.quit)
        loop.exec()
        win.loaded.disconnect(loop.quit)
    if win.loading:
        raise AssertionError("Import timed out")


class WindowTests(HomeCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(set_language, language())
        self.enterContext(patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"))
        self.app = QApplication.instance() or QApplication([])

    def window(self, real_media=False):
        from voicedub.ui import window

        self.enterContext(patch.object(window, "SETTINGS", self.root / "settings.json"))
        self.enterContext(patch.object(window, "load_settings", return_value=self.opt.copy()))
        self.enterContext(patch.object(window, "device_label", return_value=None))
        self.enterContext(patch.object(window, "voices", return_value=[]))
        self.enterContext(patch("voicedub.ui.player.QAudioOutput", return_value=None))
        if not real_media:
            self.enterContext(patch("voicedub.project.probe", return_value={"ms": 5000}))
            self.enterContext(patch.object(window.Window, "display"))
        win = window.Window()
        wait_for_import(win)
        self.addCleanup(win.close)
        return win

    def test_inaccessible_previous_video_keeps_window_usable(self):
        from voicedub.paths import read_json

        video = self.root / "private.mp4"
        self.opt.update(video=str(video))
        is_file = Path.is_file

        def denied(path):
            if path == video:
                raise PermissionError(str(video))
            return is_file(path)

        with patch.object(Path, "is_file", denied):
            win = self.window()
        self.assertIsNone(win.project.video)
        self.assertIn(video.name, win.state.full)
        win.save()
        self.assertEqual(read_json(self.root / "settings.json")["video"], str(video))

    def test_reimport_finds_new_subtitle_without_replacing_explicit_choice(self):
        win = self.window()
        video = self.root / "ep.mp4"
        video.touch()
        win.import_paths([video])
        wait_for_import(win)
        self.assertIsNone(win.project.subtitle)
        sub = video.with_suffix(".srt")
        sub.write_text("1\n00:00:00,000 --> 00:00:01,000\nTest", encoding="utf-8")
        win.import_paths([video])
        wait_for_import(win)
        self.assertEqual(win.project.subtitle, sub)
        custom = self.root / "custom.srt"
        custom.write_bytes(sub.read_bytes())
        win.import_paths([video, custom])
        wait_for_import(win)
        win.import_paths([video])
        wait_for_import(win)
        self.assertEqual(win.project.subtitle, custom)

    def test_script_id_uses_the_parsed_bytes(self):
        from voicedub.paths import digest

        win = self.window()
        sub = self.root / "ep.srt"
        original = b"1\n00:00:00,000 --> 00:00:01,000\nOriginal"
        with patch.object(Path, "read_bytes", side_effect=[original, original + b" updated"]):
            win.import_paths([sub])
            wait_for_import(win)
        self.assertEqual(win.project.rows[0].text, "Original")
        self.assertEqual(win.project.script_id, digest(str(sub.resolve()).encode() + b"\0" + original))

    def test_latest_import_wins_and_does_not_block_the_ui(self):
        from threading import Event

        from PyQt6.QtCore import QThreadPool

        win = self.window()
        first, second = self.root / "slow.mp4", self.root / "new.mp4"
        first.touch()
        second.touch()
        started, release = Event(), Event()

        def probe(path):
            if path == first:
                started.set()
                release.wait(5)
            return {"ms": 5000}

        with patch("voicedub.project.probe", side_effect=probe):
            try:
                win.import_paths([first])
                self.wait_for(started.is_set)
                self.assertTrue(win.loading)
                self.assertFalse(win.full.isEnabled())
                win.import_paths([second])
            finally:
                release.set()
            self.assertTrue(QThreadPool.globalInstance().waitForDone(5000))
            self.app.processEvents()
        self.assertFalse(win.loading)
        self.assertEqual(win.project.video, second)
        self.assertEqual(win.opt["video"], str(second))

    def test_failed_background_import_keeps_previous_project(self):
        win = self.window()
        video = self.root / "old.mp4"
        video.touch()
        win.import_paths([video])
        wait_for_import(win)
        previous = win.project
        broken = self.root / "new.srt"
        broken.write_text("invalid", encoding="utf-8")
        with patch("voicedub.ui.window.msg") as notify:
            win.import_paths([broken])
            wait_for_import(win)
            notify.assert_called_once()
        self.assertIs(win.project, previous)
        self.assertTrue(win.settings.isEnabled())
        self.assertEqual(win.opt["video"], str(video))

    def test_close_during_import_discards_late_result(self):
        from PyQt6.QtCore import QThreadPool

        win = self.window()
        video = self.root / "never-applied.mp4"
        video.touch()
        win.import_paths([video])
        win.close()
        self.assertTrue(QThreadPool.globalInstance().waitForDone(5000))
        self.app.processEvents()
        self.assertIsNone(win.project.video)
        self.assertFalse(win.loading)

    def test_long_cache_scan_never_launches_a_superseded_project(self):
        from threading import Event

        from PyQt6.QtCore import QThreadPool

        win = self.window()
        win.profile = [dict(id="a" * 32, signature="b" * 64)]
        win.opt["voice"] = win.profile[0]["id"]
        win.project.video = self.root / "old.mp4"
        win.project.info = dict(ms=600000, w=320, h=240, fps=25, audio=False)
        win.project.rows = [subtitles.Cue(i * 1000, i * 1000 + 900, "A", "B") for i in range(600)]
        win.timeline.populate(win.project.rows)
        win.reset_states()
        self.assertTrue(win.loading)
        wait_for_import(win)
        self.assertTrue(win.full.isEnabled())
        self.assertEqual(win.timeline.states[-1][0], "new")
        started, release = Event(), Event()

        def slow_check(*args):
            started.set()
            return release.wait(5)

        sub = self.root / "next.srt"
        sub.write_text("1\n00:00:00,000 --> 00:00:01,000\nNext", encoding="utf-8")
        with patch.object(win.project, "cached", slow_check), patch.object(win.runner, "start") as launch:
            try:
                win.start("full")
                self.wait_for(started.is_set)
                self.assertTrue(win.loading)
                win.project.subtitle = self.root / "old.srt"
                with patch("voicedub.ui.window.choose_episode", return_value="new"):
                    win.import_paths([sub])
            finally:
                release.set()
            self.assertTrue(QThreadPool.globalInstance().waitForDone(5000))
            self.app.processEvents()
            launch.assert_not_called()
        self.assertEqual(win.project.subtitle, sub)
        self.assertFalse(win.loading)

    def test_long_script_flag_matches_job_validation(self):
        win = self.window()
        video = self.root / "ep.mp4"
        video.touch()
        sub = video.with_suffix(".srt")
        sub.write_text("1\n00:00:00,000 --> 00:00:01,000\nTest", encoding="utf-8")
        win.import_paths([video])
        wait_for_import(win)
        win.timeline.words.setPlainText("x" * 401)
        self.assertEqual(win.timeline.states[0][0], "invalid")
        win.timeline.filter.setChecked(True)
        self.assertEqual(win.timeline.current, 0)
        with self.assertRaisesRegex(ValueError, "400"):
            win.project.job("line", win.opt, 0)
        win.timeline.words.setPlainText("x" * 400)
        self.assertEqual(win.timeline.states[0][0], "updated")
        win.project.job("line", win.opt, 0)

    def video(self, name, seconds):
        from voicedub.media import run

        video = self.root / name
        color = f"color=s=240x160:r=25:d={seconds}"
        run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", color, "-c:v", "libx264", video])
        return video

    def wait_for(self, condition):
        from PyQt6.QtCore import QEventLoop, QTimer

        loop = QEventLoop()
        poll = QTimer(loop)
        poll.timeout.connect(lambda: loop.quit() if condition() else None)
        poll.start(20)
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        self.assertTrue(condition())

    @unittest.skipIf(os.name == "nt", "Replacing an open file is not supported by Windows")
    def test_same_url_reload_uses_replaced_file(self):
        win = self.window(real_media=True)
        original = self.video("episode.mp4", 2)
        replacement = self.video("replacement.mp4", 4)
        win.import_paths([original])
        wait_for_import(win)
        self.wait_for(lambda: win.view.media.duration() == 2000)
        replacement.replace(original)
        win.import_paths([original])
        wait_for_import(win)
        self.wait_for(lambda: win.view.media.duration() == 4000)

    def test_seek_from_playing_preview_to_later_line(self):
        win = self.window(real_media=True)
        video = self.video("episode.mp4", 20)
        preview = self.video("preview.mp4", 15)
        sub = video.with_suffix(".srt")
        sub.write_text(
            "1\n00:00:00,000 --> 00:00:01,000\nFirst\n\n2\n00:00:17,000 --> 00:00:18,000\nLast",
            encoding="utf-8",
        )
        win.import_paths([video])
        wait_for_import(win)
        win.last_result = dict(action="preview", path=str(preview), duration=15000, start=0)
        win.display("preview", True)
        self.wait_for(lambda: win.view.media.position() > 0)
        win.timeline.table.setCurrentIndex(win.timeline.model.index(1, 2))
        win.seek_to(1)
        self.wait_for(lambda: win.view.media.position() == 17000)
        self.assertEqual(win.timeline.current, 1)
        self.assertEqual(win.view.source, video)

    def test_missing_previous_video_does_not_supply_next_subtitles(self):
        old = self.root / "old.srt"
        old.write_text("1\n00:00:00,000 --> 00:00:01,000\nFirst", encoding="utf-8")
        video = self.root / "next.mp4"
        video.touch()
        video.with_suffix(".srt").write_bytes(old.read_bytes())
        self.opt.update(video=str(old.with_suffix(".mp4")), subs=str(old))
        win = self.window()
        self.assertIsNone(win.project.subtitle)
        self.assertIn("old.mp4", win.state.full)
        win.import_paths([video])
        wait_for_import(win)
        self.assertEqual(win.project.subtitle, video.with_suffix(".srt"))

    def test_explicit_subtitle_only_selection_is_restored(self):
        sub = self.root / "custom.srt"
        sub.write_text("1\n00:00:00,000 --> 00:00:01,000\nCustom", encoding="utf-8")
        self.opt.update(subs=str(sub))
        win = self.window()
        self.assertEqual(win.project.subtitle, sub)
        self.assertIsNone(win.project.video)

    def test_batched_edits_flush_before_switch_and_close(self):
        from voicedub.paths import read_json

        win = self.window()
        first = self.root / "first.srt"
        second = self.root / "second.srt"
        for sub in (first, second):
            sub.write_text("1\n00:00:00,000 --> 00:00:01,000\nTest", encoding="utf-8")
        win.import_paths([first])
        wait_for_import(win)
        win.timeline.words.setPlainText("one")
        win.timeline.words.setPlainText("one changed")
        edits = win.project.edits
        self.assertTrue(win.project.dirty)
        win.import_paths([second])
        wait_for_import(win)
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

    def test_settings_coalesces_folder_edits_and_checks_current_device(self):
        from voicedub import resources
        from voicedub.ui import dialogs

        with (
            patch.object(dialogs, "BUNDLED", True),
            patch.object(resources, "availability", wraps=resources.availability) as check,
        ):
            dialog = dialogs.Settings(None, self.opt)
            self.addCleanup(dialog.close)
            check.assert_called_once()
            check.reset_mock()
            for i in range(10):
                dialog.path.setText(str(self.root / f"models{i}"))
                dialog.engine_path.setText(str(self.root / f"engines{i}"))
            check.assert_not_called()
            self.wait_for(lambda: check.called)
            check.assert_called_once()
            options = check.call_args.args[0]
            self.assertEqual(options["models"], dialog.path.text())
            self.assertEqual(options["engines"], dialog.engine_path.text())

            check.reset_mock()
            dialog.path.setText(str(self.root / "new"))
            dialog.device.setCurrentIndex(dialog.device.findData("cuda"))
            check.assert_called_once()
            self.assertEqual(check.call_args.args[0]["device"], "cuda")

    def test_closed_settings_drops_pending_folder_check(self):
        from PyQt6.QtCore import QEventLoop, QTimer

        from voicedub.ui import dialogs

        dialog = dialogs.Settings(None, self.opt)
        with patch("voicedub.resources.availability") as check:
            dialog.path.setText(str(self.root / "new"))
            dialog.commit()
            self.assertEqual(dialog.opt["models"], str(self.root / "new"))
            loop = QEventLoop()
            QTimer.singleShot(400, loop.quit)
            loop.exec()
            check.assert_not_called()

    def test_invalid_folder_on_preview_and_save(self):
        from voicedub.i18n import tr
        from voicedub.ui import dialogs

        # Windows may expand ~name without checking whether that account exists.
        original = Path.expanduser

        def expanduser(path):
            if str(path) == "~unknown":
                raise RuntimeError("Could not determine home directory.")
            return original(path)

        with (
            patch.object(dialogs, "BUNDLED", True),
            patch("voicedub.resources.BUNDLED", True),
            patch.object(Path, "expanduser", expanduser),
        ):
            dialog = dialogs.Settings(None, self.opt)
            self.addCleanup(dialog.close)
            for field in (dialog.path, dialog.engine_path):
                previous = field.text()
                with self.subTest(field=previous), patch.object(dialogs, "msg") as notify:
                    field.setText("~unknown")
                    dialog.commit()
                    notify.assert_called_once()
                    self.assertEqual(dialog.opt, self.opt)
                    self.assertEqual(dialog.result(), 0)
                    self.wait_for(lambda: dialog.info.text() == tr("路径不可用"))
                    field.setText(previous)

    def test_cancel_around_final_done_and_between_stages(self):
        from voicedub.ui import runner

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
                task.start(stages, self.opt, {})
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

    def test_appearance_does_not_probe_resources(self):
        win = self.window()
        with patch("voicedub.resources.ready") as check, patch("voicedub.engine.installed") as installed:
            win.theme.setCurrentIndex(win.theme.findData("light"))
            win.language.setCurrentIndex(win.language.findData("en"))
            check.assert_not_called()
            installed.assert_not_called()

    def test_long_timeline_formats_on_demand_and_keeps_source_indices(self):
        from voicedub.ui import timeline

        view = timeline.Timeline()
        self.addCleanup(view.close)
        rows = [subtitles.Cue(i * 1000, i * 1000 + 900, f"Line {i}", f"Read {i}") for i in range(6000)]
        with patch.object(timeline, "clock", wraps=timeline.clock) as format_time:
            view.populate(rows)
            view.refresh()
            self.assertLess(format_time.call_count, 100)
        view.set_states(["cached"] * 5999 + ["outside"])
        view.filter.setChecked(True)
        model = view.table.model()
        self.assertEqual(model.rowCount(), 1)
        self.assertEqual(model.index(0, 0).data(), "6000")
        self.assertEqual(view.words.toPlainText(), "Read 5999")
        seeks, edits = [], []
        view.seek.connect(seeks.append)
        view.edited.connect(lambda i, text: edits.append((i, text)))
        view.table.clicked.emit(model.index(0, 2))
        view.words.setPlainText("Changed")
        self.assertEqual(seeks, [5999])
        self.assertEqual(edits, [(5999, "Changed")])
        view.filter.setChecked(False)
        view.follow(rows[-2].start)
        self.assertEqual(view.current, 5998)
        self.assertEqual(view.table.currentIndex().data(), "Line 5998")

    def test_setup_does_not_read_user_projects(self):
        self.opt["device"] = "cuda"
        with (
            patch("voicedub.resources.BUNDLED", True),
            patch("voicedub.ui.window.BUNDLED", True),
            patch("voicedub.ui.window.msg", return_value=True) as confirm,
            patch("voicedub.ui.runner.QProcess") as process,
        ):
            win = self.window()
            self.assertEqual(win.opt["device"], "cpu")
            win.opt["source"] = "offline"
            win.prepare("full")
            win.opt.update(source="ms", device="cuda")
            win.prepare("download")
            process.assert_not_called()
            win.opt["device"] = "cpu"
            confirm.reset_mock()
            win.prepare("download")
            proc = process.return_value
            self.assertEqual(
                proc.start.call_args.args[1][-6:],
                ["preflight", "cpu", win.opt["models"], win.opt["size"], "setup", "download"],
            )
            confirm.assert_not_called()
            proc.readAllStandardOutput.return_value = (
                b'@@VDS {"event":"done","action":"preflight","enough":true,"prompt":"check"}\n'
            )
            proc.readAllStandardError.return_value = b""
            win.runner._finish(0)
            confirm.assert_called_once()
            self.assertEqual(proc.start.call_args.args[1][-2:], ["setup", "cpu"])
            self.assertIsNone(win.runner.jobfile)
            self.assertFalse(list((self.root / "jobs").iterdir()))
            win.runner.process = None

    def test_declined_preflight_never_starts_download(self):
        win = self.window()
        with (
            patch("voicedub.ui.window.msg", return_value=False) as confirm,
            patch("voicedub.engine.disk_plan", side_effect=AssertionError("GUI read the wheel cache")),
            patch("voicedub.resources.BUNDLED", True),
        ):
            win.prepare("download")
            self.assertTrue(win.busy)
            self.wait_for(lambda: not win.busy)
            confirm.assert_called_once()
            self.assertTrue(confirm.call_args.kwargs["directories"])
            self.assertIn(win.opt["models"], confirm.call_args.args[1])
            self.assertFalse((self.root / "engines").exists())

    def test_cancel_preflight_preserves_last_result(self):
        win = self.window()
        previous = dict(action="full", path="previous.mp4", duration=2000, start=0, count=2, warnings=0)
        win.completed(previous)
        with patch("voicedub.ui.window.msg") as confirm:
            win.prepare("download")
            win.cancel()
            self.wait_for(lambda: not win.busy)
            confirm.assert_not_called()
        self.assertIs(win.last_result, previous)
        self.assertTrue(win.settings.isEnabled())

    def test_completed_uses_worker_duration(self):
        win = self.window(real_media=True)
        video = self.video("final.mp4", 2)
        with patch.object(media, "run", wraps=media.run) as run:
            win.completed(dict(action="full", path=str(video), duration=2000, start=0, warnings=0, count=2))
        self.assertEqual(win.view.length, 2000)
        self.assertFalse(any(call.args[0][0] == "ffprobe" for call in run.call_args_list))

    def test_paused_preview_uses_current_qt_frame_without_external_decoder(self):
        view = self.window(real_media=True).view
        black = self.video("black.mp4", 2)
        white = self.root / "white.mp4"
        source = "color=white:s=240x160:r=25:d=2"
        media.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-c:v", "libx264", white])
        with patch.object(media, "run", wraps=media.run) as run:
            view.set_source(black, 2000)
            self.wait_for(lambda: not view.video.image.isNull())
            self.assertLess(view.video.image.pixelColor(0, 0).red(), 20)
            view.set_source(black, 2000)
            view.set_source(white, 2000)
            view.seek(1000)
            self.wait_for(lambda: not view.video.image.isNull() and view.media.position() == 1000)
            self.assertGreater(view.video.image.pixelColor(0, 0).red(), 230)
            self.assertFalse(view.media.isPlaying())
            run.assert_not_called()

    def test_unplayable_preview_reports_failure_and_clears_on_reset(self):
        view = self.window(real_media=True).view
        failures = []
        view.failed.connect(failures.append)
        view.set_source(self.root / "missing.mp4", 1000)
        self.wait_for(lambda: bool(failures))
        self.assertEqual(view.video.message, "视频预览不可用")
        view.set_source(None)
        self.assertFalse(view.video.message)


class DesktopTests(RenderCase):
    def setUp(self):
        from PyQt6.QtWidgets import QMessageBox

        from voicedub.ui import runner, window

        super().setUp()
        self.addCleanup(set_language, language())
        self.enterContext(patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"))
        self.enterContext(patch.object(window, "SETTINGS", paths.SETTINGS))
        self.enterContext(patch.object(runner, "HOME", self.root))
        self.enterContext(
            patch.object(
                QMessageBox,
                "exec",
                autospec=True,
                side_effect=lambda box: self.fail(f"Unexpected modal message box: {box.text()}"),
            )
        )

    def test_offline_cached_gui_skips_device_and_model(self):
        from studio import Window, app_create

        app = app_create()
        self.opt.update(source="offline", mode="keep")
        paths.write_json(paths.SETTINGS, self.opt)
        win = Window(restore=False)
        self.addCleanup(lambda app=app: win.close())
        sub = self.root / "offline.srt"
        sub.write_bytes(self.sub.read_bytes())
        win.import_paths([self.video, sub])
        wait_for_import(win)
        win.opt["device"] = "cuda"
        win.project.edit(0, "离线缓存测试")
        win.project.edit(1, "尚未生成的句子")
        pipeline.work(win.project.job("line", win.opt, 0), lambda: None, self.tone)
        with (
            patch.object(win.runner, "start") as launch,
            patch.object(win, "ensure_device", return_value=False) as device,
            patch("voicedub.resources.ready") as ready_check,
        ):
            win.start("line")
            self.assertEqual(launch.call_args.args[0], ("line",))
            device.assert_not_called()
            ready_check.assert_not_called()
            for action in ("redo", "preview", "full"):
                win.start(action)
            self.assertEqual(device.call_count, 3)
            launch.assert_called_once()

    def test_guide_footer_and_cancel(self):
        from studio import Window, app_create
        from voicedub.ui.dialogs import Settings, VoiceDialog

        app = app_create()
        paths.write_json(paths.SETTINGS, self.opt)
        win = Window()
        wait_for_import(win)
        self.addCleanup(lambda app=app: win.close())
        win.show()
        app.processEvents()
        self.assertTrue(win.timeline.guide.isVisible())
        win.import_paths([self.video, self.sub])
        wait_for_import(win)
        self.assertFalse(win.timeline.guide.isVisible())
        for size in ((1093, 614), (912, 512)):
            win.resize(*size)
            app.processEvents()
            for b in (win.full, win.preview):
                self.assertTrue(b.visibleRegion().contains(b.rect().center()))
        win.timeline.cue_status(0, "fast", 1.34)
        win.completed(dict(action="full", path=str(self.video), duration=2800, start=0, warnings=1, count=2))
        for cls, fn in ((Settings, win.preferences), (VoiceDialog, win.voices_dialog)):
            with patch.object(cls, "exec", return_value=0):
                fn()
            self.assertEqual(win.last, "full")
            self.assertTrue(win.result.isEnabled())
            self.assertEqual(win.timeline.states[0], ("fast", 1.34))

    def test_phone_editor(self):
        import io

        from PyQt6.QtCore import QEvent, QEventLoop, QPointF, Qt, QTimer
        from PyQt6.QtGui import QMouseEvent

        from studio import app_create
        from voicedub.ui import dialogs

        app = app_create()
        path = self.root / "录音.m4a"
        samples = np.zeros(8 * 24000)
        samples[24000:72000] = np.sin(np.arange(48000) * 0.09) * 0.22
        samples[96000:168000] = np.sin(np.arange(72000) * 0.13) * 0.17
        audio.write_clip(path.with_suffix(".wav"), samples, 24000)
        media.run(["ffmpeg", "-v", "error", "-i", path.with_suffix(".wav"), "-ar", "44100", "-ac", "2", path])
        original = path.read_bytes()
        dialog = dialogs.VoiceDialog(None, "")
        dialog.new()
        dialog.show()
        app.processEvents()
        editor = dialog.clip
        loop = QEventLoop()
        dialog.use_file(path)
        editor.valid.connect(loop.quit)
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        w = editor.wave
        self.assertTrue(dialog.save.isEnabled(), editor.info.text())
        self.assertTrue(80 <= w.start <= 95 and 705 <= w.end <= 720)
        suggestion = w.start, w.end
        for kind, t in [(QEvent.Type.MouseButtonPress, 550), (QEvent.Type.MouseButtonRelease, 150)]:
            point = QPointF(w.x(t), 44)
            left = Qt.MouseButton.LeftButton
            app.sendEvent(w, QMouseEvent(kind, point, point, left, left, Qt.KeyboardModifier.NoModifier))
        self.assertAlmostEqual(editor.length.value(), 4, delta=0.05)
        editor.auto.click()
        self.assertEqual((w.start, w.end), suggestion)
        editor.length.setValue(2)
        self.assertFalse(dialog.save.isEnabled())
        editor.start.setValue(1.2)
        editor.length.setValue(5.3)
        editor.loop.setChecked(True)
        editor.play()
        self.assertEqual(editor.player.loops(), -1)
        with wave.open(io.BytesIO(bytes(editor.buffer.data())), "rb") as preview:
            pcm = preview.readframes(preview.getnframes())
        editor.stop()
        self.assertEqual(len(pcm), 530 * 480)
        self.assertEqual(pcm, editor.recording.read(120, 650))
        dialog.name.setText("录音测试")
        dialog.text.setPlainText("测试片段")
        with patch.object(dialogs, "msg", return_value=True):
            dialog.commit()
        voice = next(v for v in library.voices() if v["id"] == dialog.current)
        self.addCleanup(library.delete_voice, voice)
        with wave.open(str(library.voicefile(voice)), "rb") as saved:
            self.assertEqual(saved.readframes(saved.getnframes()), pcm)
        self.assertEqual(original, path.read_bytes())

    def test_trim_confirmation(self):
        from studio import app_create
        from voicedub.ui import dialogs

        app = app_create()
        dialog = dialogs.VoiceDialog(None, "")
        dialog.new()
        dialog.use_file(self.root / "sample.wav")
        dialog.text.setPlainText("完整原文")
        from PyQt6.QtCore import QEventLoop, QTimer

        loop = QEventLoop()
        dialog.clip.valid.connect(loop.quit)
        QTimer.singleShot(5000, loop.quit)
        if dialog.clip.process:
            loop.exec()
        self.assertTrue(dialog.save.isEnabled())
        dialog.clip.length.setValue(3)
        with patch.object(dialogs, "msg", return_value=False), patch.object(dialogs, "save_pcm") as save:
            dialog.commit()
            save.assert_not_called()
            self.assertEqual(dialog.text.toPlainText(), "完整原文")
        dialog.close()
        app.processEvents()

    def test_gui_roundtrip(self):
        from studio import Window, app_create
        from voicedub.ui.dialogs import Settings, VoiceDialog

        app = app_create()
        paths.write_json(paths.SETTINGS, self.opt)
        win = Window()
        wait_for_import(win)
        win.show()
        app.processEvents()
        win.import_paths([self.video])
        wait_for_import(win)
        app.processEvents()
        self.assertEqual(win.timeline.model.rowCount(), 2)
        if paths.BUNDLED:
            # Verify the packaged player can decode a frame.
            from PyQt6.QtCore import QEventLoop, QTimer
            from PyQt6.QtMultimedia import QMediaPlayer

            loop = QEventLoop()
            win.view.sink.videoFrameChanged.connect(lambda frame: loop.quit() if frame.isValid() else None)
            win.view.media.play()
            if not win.view.sink.videoFrame().isValid():
                QTimer.singleShot(9000, loop.quit)
                loop.exec()
            win.view.media.pause()
            self.assertEqual(win.view.media.error(), QMediaPlayer.Error.NoError)
            self.assertTrue(win.view.sink.videoFrame().isValid())
        win.sizes["1.7B"].click()
        self.assertEqual(win.opt["size"], "1.7B")
        win.timeline.words.setPlainText("第一句。")
        self.assertEqual(win.project.rows[0].text, "今天 23°C。")
        win.close()
        app.processEvents()
        win = Window()
        wait_for_import(win)
        self.assertEqual(win.project.rows[0].spoken, "第一句。")
        self.assertEqual(win.opt["voice"], self.v["id"])
        self.assertEqual(win.opt["size"], "1.7B")
        fresh = Window(restore=False)
        self.assertIsNone(fresh.project.video)
        self.assertEqual(fresh.timeline.model.rowCount(), 0)
        fresh.close()
        d = VoiceDialog(win, self.v["id"])
        self.assertEqual(d.name.text(), self.v["name"])
        d.new()
        self.assertFalse(d.name.isReadOnly())
        d.close()
        settings = Settings(win, win.opt)
        self.assertEqual(settings.device.currentData(), "cpu")
        settings.close()
        win.close()
        app.processEvents()

    def test_theme_language_roundtrip(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QPalette

        from studio import Window, app_create
        from voicedub.i18n import LANGUAGES, set_language
        from voicedub.ui.dialogs import Settings, VoiceDialog
        from voicedub.ui.theme import THEMES, palette_for

        app = app_create()
        old_options = {k: v for k, v in self.opt.items() if k not in ("theme", "language", "engines")}
        paths.write_json(paths.SETTINGS, old_options)
        win = Window()
        wait_for_import(win)
        self.addCleanup(set_language, "zh")
        win.show()
        win.resize(1020, 680)
        self.assertEqual((win.theme.currentData(), win.language.currentData()), ("dark", "zh"))
        self.assertEqual(win.opt["engines"], str(self.root / "engines"))
        sub = self.root / "Settings.srt"
        sub.write_text(
            "1\n00:00:00,010 --> 00:00:01,000\n设置\n\n2\n00:00:01,050 --> 00:00:02,300\n试听\n",
            encoding="utf-8",
        )
        win.import_paths([self.video, sub])
        wait_for_import(win)
        timeline = win.timeline
        timeline.table.setCurrentIndex(timeline.model.index(1, 2))
        timeline.words.setPlainText("设置")
        timeline.cue_status(1, "fast", 1.33)
        timeline.filter.setChecked(True)
        timeline.words.selectAll()
        win.voicelist.setItemText(win.voicelist.currentIndex(), "设置")
        source = win.view.media.source()
        saved = win.project.edits.read_bytes()
        for lang in LANGUAGES:
            win.language.setCurrentIndex(win.language.findData(lang))
            for name in THEMES:
                with self.subTest(theme=name, lang=lang):
                    win.theme.setCurrentIndex(win.theme.findData(name))
                    app.processEvents()
                    expected = palette_for(name, app.styleHints().colorScheme())
                    self.assertEqual(app.palette().color(QPalette.ColorRole.Window).name(), expected["bg"])
                    status = timeline.model.index(0, 3)
                    self.assertEqual(status.data(Qt.ItemDataRole.ForegroundRole).name(), expected["warning"])
                    self.assertEqual(status.data(), "Too fast" if lang == "en" else "语速偏快")
                    self.assertIn("1.33", status.data(Qt.ItemDataRole.ToolTipRole))
                    self.assertEqual(win.settings.text(), "Settings" if lang == "en" else "设置")
                    self.assertEqual(win.view.media.source(), source)
                    self.assertEqual(timeline.current, 1)
                    self.assertEqual(timeline.model.rowCount(), 1)
                    self.assertEqual(timeline.words.textCursor().selectedText(), "设置")
                    self.assertEqual(timeline.model.index(0, 2).data(), "试听")
                    self.assertEqual(win.voicelist.currentText(), "设置")
                    self.assertEqual(win.project.edits.read_bytes(), saved)
                    self.assertEqual(win.captions.currentData(), self.opt["mode"])
        self.assertEqual(
            palette_for("system", Qt.ColorScheme.Light), palette_for("light", Qt.ColorScheme.Light)
        )
        self.assertEqual(palette_for("system", Qt.ColorScheme.Dark), palette_for("dark", Qt.ColorScheme.Dark))
        for dialog, parameter, title in [
            (Settings, win.opt, "Dubbing settings"),
            (VoiceDialog, self.v["id"], "Voices"),
        ]:
            d = dialog(win, parameter)
            self.assertEqual(d.windowTitle(), title)
            d.close()
        win.theme.setCurrentIndex(win.theme.findData("atelier_porcelain"))
        win.close()
        restored = Window()
        wait_for_import(restored)
        self.assertEqual(
            (restored.theme.currentData(), restored.language.currentData()), ("atelier_porcelain", "en")
        )
        self.assertEqual(restored.project.rows[1].spoken, "设置")
        restored.close()
        app.processEvents()

    def test_worker_kill_removes_only_this_jobs_workspace(self):
        from PyQt6.QtCore import QEventLoop, QTimer

        from studio import app_create
        from voicedub.ui.runner import TaskRunner

        app = app_create()
        worker = TaskRunner(app)
        # Hold the worker open long enough to kill it after it writes the first fitted clip.
        self.job["action"] = "preview"
        self.job["rows"] = [asdict(subtitles.Cue(i * 120, i * 120 + 120, "测试", "测试")) for i in range(20)]
        cue = subtitles.Cue(**self.job["rows"][0])
        cached = library.cache_file(self.v, self.opt, cue)
        cached.parent.mkdir(exist_ok=True, parents=True)
        audio.write_clip(cached, *self.tone.generate([cue])[0])
        folder = paths.PREV / self.v["id"]
        other = folder / ".vds-not-this-job"
        other.mkdir(parents=True)
        (other / "0.wav").write_bytes(b"keep")
        loop = QEventLoop()
        interrupted = []

        def stop(index, state, speed):
            if index == 0 and speed and not interrupted:
                interrupted.extend(p for p in folder.glob(".vds-*") if p != other)
                worker.cancel()
                worker.process.kill()

        worker.cue.connect(stop)
        worker.cancelled.connect(loop.quit)
        worker.completed.connect(loop.quit)
        worker.failed.connect(loop.quit)
        QTimer.singleShot(25000, loop.quit)
        worker.start(["preview"], self.opt, self.job)
        loop.exec()
        self.assertFalse(worker.busy)
        self.assertEqual(len(interrupted), 1)
        self.assertFalse(interrupted[0].exists())
        self.assertEqual((other / "0.wav").read_bytes(), b"keep")
        self.assertTrue(library.existing(cached))

    def test_worker_error_language_and_cleanup(self):
        from PyQt6.QtCore import QEventLoop, QTimer

        from studio import app_create
        from voicedub.i18n import set_language
        from voicedub.ui.runner import TaskRunner

        app = app_create()
        self.addCleanup(set_language, "zh")
        set_language("en")
        worker = TaskRunner(app)
        errors = []
        loop = QEventLoop()
        worker.failed.connect(errors.append)
        worker.failed.connect(loop.quit)
        worker.completed.connect(loop.quit)
        timeout = QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        timeout.start(25000)
        worker.start(["run"], self.opt, {})
        jobfile = worker.jobfile
        self.assertTrue(jobfile.is_file())
        loop.exec()
        self.assertFalse(worker.busy)
        self.assertFalse(jobfile.exists())
        self.assertEqual(errors, ["Job file missing. Start dubbing again."])
