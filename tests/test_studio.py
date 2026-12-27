"""Offline integration tests use generated tones and color bars only."""

import os
import subprocess
import sys
import tempfile
import unittest
import wave
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

import numpy as np

# Bind to a private temporary data root before importing the application.
scratch = tempfile.TemporaryDirectory(prefix="vds-test-")
os.environ["DUBBING_HOME"] = scratch.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core as c  # noqa: E402
import render as r  # noqa: E402
import worker as w  # noqa: E402
from voicesynth import model_path, ready  # noqa: E402

TEXT = """1
00:00:00,200 --> 00:00:01,080
<i>今天 23°C。</i>

2
00:00:01,380 --> 00:00:02,400
雨后的天空，
出现了彩虹。
"""


class Tone:
    def __init__(self):
        self.requests = []

    def generate(self, rows):
        self.requests.extend(x.spoken for x in rows)
        return [(np.sin(np.arange(18000) * 0.09) * 0.1, 24000) for x in rows]


def setUpModule():
    if c.HOME != Path(scratch.name).resolve():
        raise RuntimeError("Tests require isolated data storage.")
    c.init()
    p = c.HOME / "本地测试 [左] 甲.mp4"
    c.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x184040:s=360x640:r=25:d=2.8",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=2.8",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            p,
        ]
    )
    p.with_suffix(".srt").write_text(TEXT, encoding="utf-8-sig")
    r.write_clip(c.HOME / "sample.wav", np.sin(np.arange(4 * 24000) * 0.07) * 0.15, 24000)
    c.save_voice(c.HOME / "sample.wav", "本地测试", "这是测试。")


def tearDownModule():
    scratch.cleanup()


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.video = c.HOME / "本地测试 [左] 甲.mp4"
        self.sub = self.video.with_suffix(".srt")
        self.rows = c.parse(self.sub)
        self.v = c.voices()[0]
        self.opt = c.DEFAULTS | dict(voice=self.v["id"], folder=str(c.HOME / "输出"), device="cpu")
        self.job = dict(
            action="full",
            options=self.opt,
            index=0,
            video=str(self.video),
            rows=[asdict(x) for x in self.rows],
        )
        self.tone = Tone()
        self.cb = patch.object(w, "emit")
        self.cb.start()
        self.addCleanup(self.cb.stop)

    def render(self, mode="keep", action="full"):
        self.opt["mode"] = mode
        self.job["action"] = action
        return Path(w.work(self.job, lambda: None, self.tone)["path"])

    def test_normalize(self):
        self.assertEqual(c.narration("距离为 1.25 m，约 30%。"), "距离为一点二五米，约百分之三十。")
        self.assertEqual(c.narration("温度 23°C，周期 51.2 μs。"), "温度二十三摄氏度，周期五十一点二微秒。")
        self.assertEqual(c.narration("长度是 2 米。"), "长度是两米。")
        self.assertEqual(c.narration("第 2 次，1.08 秒。"), "第二次，一点零八秒。")

    def test_formats(self):
        self.assertEqual(self.rows[0].text, "今天 23°C。")
        self.assertEqual(self.rows[1].spoken, "雨后的天空，出现了彩虹。")
        x = c.HOME / "caption.vtt"
        x.write_text(
            "WEBVTT\n\nNOTE test\n\nA\n01:02.150 --> 01:03.000 align:center\nHello!", encoding="utf-8"
        )
        self.assertEqual(c.parse(x)[0].start, 62150)
        for codec in ["utf-16", "utf-8-sig", "gb18030"]:
            x.write_bytes(TEXT.encode(codec))
            self.assertEqual(c.parse(x), self.rows)

    def test_invalid_timing(self):
        with self.assertRaises(ValueError):
            c.validate(self.rows, 2200)
        for start, end in [(1020, 1900), (1090, 1080)]:
            self.rows[1].start = start
            self.rows[1].end = end
            with self.assertRaises(ValueError):
                c.validate(self.rows)
        with self.assertRaises(ValueError):
            c.validate([])
        with self.assertRaises(ValueError):
            c.validate([c.Cue(0, 20, "abc", "")])

    def test_voice_storage(self):
        self.assertTrue(c.voicefile(self.v).exists())
        with self.assertRaises(ValueError):
            c.save_voice(c.HOME / "sample.wav", self.v["name"], "测试")
        with self.assertRaises(ValueError):
            c.save_voice(c.HOME / "sample.wav", "新名字", "")
        self.assertEqual(self.v["duration"], 4.0)

    def test_cache_identity(self):
        key = w.cache_file(self.v, self.opt, self.rows[0])
        for change in [dict(spoken="新的读法"), dict(end=1100)]:
            cue = c.Cue(**(asdict(self.rows[0]) | change))
            self.assertNotEqual(key, w.cache_file(self.v, self.opt, cue))
        self.assertNotEqual(key, w.cache_file(self.v, self.opt | dict(size="1.7B"), self.rows[0]))
        self.assertNotEqual(key, w.cache_file(self.v | dict(signature="new"), self.opt, self.rows[0]))

    def test_size_selection(self):
        root = c.HOME / "models"
        x = model_path(root, "0.6B")
        y = model_path(x, "1.7B")
        self.assertNotEqual(x, y)
        self.assertEqual(y.parent, root)
        self.assertFalse(ready(y))
        with self.assertRaises(ValueError):
            model_path(root, "other")

    def test_offline_guard(self):
        code = 'from offline import isolate;isolate();print("ready")'
        out = subprocess.check_output([sys.executable, "-c", code], cwd=c.ROOT)
        self.assertIn(b"ready", out)

    def test_pause_and_timing(self):
        a = np.sin(np.arange(48000) * 0.03).astype("float32")
        clip = np.r_[a, np.zeros(60000, "f"), a]
        aligned, seconds, speed, _ = r.fit(clip, 2250)
        self.assertLessEqual(len(aligned), 2250 * 48)
        self.assertLess(speed, 1.05)
        self.assertGreater(seconds, 3.1)
        with self.assertRaises(ValueError):
            r.fit(np.zeros(12000), 500)

    def test_audio_gaps(self):
        self.render("keep", "line")
        p = c.HOME / "test.wav"
        r.mix(p, [(self.rows[0], next(c.PREV.glob("*/line-*.wav")))], 2800)
        with wave.open(str(p)) as f:
            a = np.frombuffer(f.readframes(f.getnframes()), "<i2")
        self.assertFalse(a[: 200 * 48].any())
        self.assertTrue(a[200 * 48 : 1080 * 48].any())
        self.assertFalse(a[1080 * 48 :].any())
        self.assertEqual(len(a), 2800 * 48)

    def test_export_modes_and_no_overwrite(self):
        a = self.render("keep")
        b = self.render("keep")
        self.assertNotEqual(a, b)
        self.assertTrue(a.exists())
        self.assertTrue(a.with_suffix(".tsv").exists())

        def bits(p):
            return c.run(["ffmpeg", "-v", "error", "-i", p, "-map", "0:v", "-c", "copy", "-f", "hash", "-"])

        self.assertEqual(bits(a), bits(self.video))
        self.assertEqual(c.probe(a)["ms"], 2800)
        soft = self.render("soft")
        self.assertEqual(bits(soft), bits(a))
        self.assertIn(
            b"mov_text", c.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", soft])
        )
        burn = self.render("burn")
        raster = c.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-ss",
                "0.65",
                "-i",
                burn,
                "-frames:v",
                "1",
                "-pix_fmt",
                "gray",
                "-f",
                "rawvideo",
                "-",
            ]
        )
        self.assertGreater(max(raster), 180)
        self.assertEqual((c.probe(burn)["w"], c.probe(burn)["h"]), (360, 640))

    def test_preview_redo_resume(self):
        self.render("keep", "preview")
        self.tone.requests.clear()
        self.render("keep", "line")
        self.assertEqual(self.tone.requests, [])
        self.render("keep", "redo")
        self.assertEqual(len(self.tone.requests), 1)

    def test_cancel(self):
        def abort():
            raise w.Stopped()

        with self.assertRaises(w.Stopped):
            w.work(self.job, abort, self.tone)

    def test_longer_export(self):
        # Cover a second silence after the last cue and a full loudness analysis window.
        video = c.HOME / "四秒 片段.mp4"
        c.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=480x270:r=30:d=4",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                video,
            ],
            timeout=30,
        )
        self.job["video"] = str(video)
        self.assertEqual(c.probe(self.render("keep"))["ms"], 4000)

    def test_encoder_can_cancel_before_first_progress(self):
        import time

        start = time.monotonic()

        def cancel():
            raise w.Stopped()

        with tempfile.TemporaryDirectory(dir=c.HOME) as tmp, self.assertRaises(w.Stopped):
            r._encode(
                [sys.executable, "-c", "import time;time.sleep(30)"], Path(tmp), 4000, lambda n: None, cancel
            )
        self.assertLess(time.monotonic() - start, 10)

    def test_windows_mono_aac_with_pauses(self):
        with patch.object(r, "WINDOWS", True):
            out = self.render("keep")
        buf = c.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                out,
                "-map",
                "0:a:0",
                "-ar",
                "16000",
                "-ac",
                "1",
                "-f",
                "s16le",
                "-",
            ],
            timeout=20,
        )
        samples = np.frombuffer(buf, dtype="<i2")
        self.assertLess(abs(len(samples) / 16000 - 2.8), 0.05)
        for cue in self.rows:
            self.assertGreater(np.std(samples[cue.start * 16 : cue.end * 16]), 100)
        self.assertLess(np.std(samples[:1800]), 20)

    def test_gui_roundtrip(self):
        from dialogs import Settings, VoiceDialog
        from studio import Window, app_create

        app = app_create()
        c.write_json(c.SETTINGS, self.opt)
        win = Window()
        win.show()
        app.processEvents()
        win.import_paths([self.video])
        app.processEvents()
        self.assertEqual(win.table.rowCount(), 2)
        if c.BUNDLED:
            # Verify Qt can really decode a frame, not only show the FFmpeg CLI poster.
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
        win.words.setPlainText("第一句。")
        self.assertEqual(win.rows[0].text, "今天 23°C。")
        win.close()
        app.processEvents()
        win = Window()
        self.assertEqual(win.rows[0].spoken, "第一句。")
        self.assertEqual(win.opt["voice"], self.v["id"])
        self.assertEqual(win.opt["size"], "1.7B")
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


if __name__ == "__main__":
    unittest.main()
