"""Inspect synthetic media frames, packets, clocks and exported streams."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.fixtures import RenderCase  # noqa: E402
from voicedub import media, pipeline  # noqa: E402
from voicedub.subtitles import Cue  # noqa: E402


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def source(self, name, seconds, *options, rate=25):
        video = self.root / name
        source = f"color=black:s=320x240:r={rate}:d={seconds}"
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            source,
            *options,
            "-fps_mode",
            "vfr",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            video,
        ]
        try:
            media.run(cmd)
        except RuntimeError as error:
            if "fps_mode" not in str(error):
                raise
            cmd[cmd.index("-fps_mode")] = "-vsync"  # FFmpeg 4.4
            media.run(cmd)
        return video

    def export(self, video, mode, rows, preview=False, start=0):
        info = media.probe(video)
        folder = self.root / (mode + ("-preview" if preview else ""))
        folder.mkdir()
        audio = folder / "mix.wav"
        dest = folder / "out.mp4"
        ms = info["ms"] - start
        tone = f"sine=r=48000:d={ms / 1000}"
        media.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", tone, audio])
        media.video_export(
            video, dest, rows, audio, mode, info, start, ms, preview, lambda p: None, lambda: None
        )
        return dest

    def test_held_frame_at_tail(self):
        video = self.source("tail.mp4", 5, "-vf", r"select=lt(t\,1)+eq(n\,124)")
        self.assertEqual(media.probe(video)["ms"], 5000)
        for mode in ("burn", "keep"):
            out = self.export(video, mode, [Cue(2100, 2900, "Last hold", "test")])
            result = media.probe(out)
            self.assertEqual(result["ms"], 5000)
            self.assertAlmostEqual(result["audio_end"], 5000, delta=30)

    def test_preview_starts_on_held_picture(self):
        filters = r"drawbox=c=white:t=fill:enable=gte(t\,4),select=lt(t\,1)+gte(t\,4)"
        video = self.source("hold.mp4", 5, "-vf", filters)
        for mode in ("burn", "keep", "soft"):
            with self.subTest(mode=mode):
                out = self.export(video, mode, [Cue(500, 900, "Intro", "test")], preview=True, start=1500)
                # At one frame per second the cut from black to white should be 2.5 s into the preview.
                frames = media.run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-i",
                        out,
                        "-vf",
                        "fps=1,scale=1:1",
                        "-pix_fmt",
                        "gray",
                        "-f",
                        "rawvideo",
                        "-",
                    ]
                )
                self.assertLess(frames[0], 20)
                self.assertLess(frames[1], 20)
                self.assertGreater(frames[-1], 200)

    def test_burn_between_video_frames(self):
        video = self.source("vfr.mp4", 5, "-vf", r"select=lt(t\,1)+gt(t\,4)", rate=60)
        out = self.export(video, "burn", [Cue(1500, 2500, "Held frame", "test")])
        self.assertEqual(media.probe(out)["fps"], 60)
        for time, expected in (("0.5", False), ("2.0", True), ("3.0", False)):
            frame = media.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-ss",
                    time,
                    "-i",
                    out,
                    "-frames:v",
                    "1",
                    "-pix_fmt",
                    "gray",
                    "-f",
                    "rawvideo",
                    "-",
                ]
            )
            self.assertEqual(max(frame) > 180, expected, time)

    def test_soft_preserves_literal_text(self):
        video = self.source("clip.mp4", 2)
        text = "代码<abc>段落</abc>\n" + r"D:\NewFolder\newfile & {test}"
        out = self.export(video, "soft", [Cue(250, 1250, text, "test")])
        packet = media.run(
            ["ffmpeg", "-v", "error", "-i", out, "-map", "0:s", "-c", "copy", "-f", "data", "-"]
        )
        # mov_text packets begin with a big-endian text length. Skip empty gap packets.
        while packet.startswith(b"\0\0"):
            packet = packet[2:]
        size = int.from_bytes(packet[:2], "big")
        self.assertEqual(packet[2 : 2 + size].decode(), text)

    def test_delayed_video_track(self):
        source = self.source("source.mp4", 2)
        video = self.root / "delay.mp4"
        media.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-itsoffset",
                "1",
                "-i",
                source,
                "-f",
                "lavfi",
                "-i",
                "sine=d=3",
                "-c:v",
                "copy",
                video,
            ]
        )
        info = media.probe(video)
        self.assertEqual((info["video_start"], info["ms"]), (1000, 3000))
        for mode, preview in (
            ("keep", False),
            ("soft", False),
            ("burn", False),
            ("keep", True),
            ("soft", True),
        ):
            with self.subTest(mode=mode, preview=preview):
                out = self.export(video, mode, [Cue(2200, 2700, "Last line", "test")], preview)
                result = media.probe(out)
                self.assertEqual(result["ms"], 3000)
                self.assertEqual(result["video_start"], 0 if mode == "burn" or preview else 1000)
                self.assertAlmostEqual(result["audio_end"], 3000, delta=30)

    def test_mkv_audio_tail(self):
        video = self.source("tail.mkv", 2, "-f", "lavfi", "-i", "sine=d=3", "-c:a", "pcm_s16le")
        self.assertEqual(media.probe(video)["ms"], 2000)
        out = self.export(video, "keep", [Cue(200, 800, "Line", "test")])
        self.assertEqual(media.probe(out)["ms"], 2000)

    def test_untagged_mkv_video_end(self):
        video = self.source("live.mkv", 2, "-f", "lavfi", "-i", "sine=d=3", "-c:a", "pcm_s16le", "-live", "1")
        self.assertEqual(media.probe(video)["ms"], 2000)


class ExportTests(RenderCase):
    def test_export_modes_and_no_overwrite(self):
        a = self.render("keep")
        b = self.render("keep")
        self.assertNotEqual(a, b)
        self.assertTrue(a.exists())
        self.assertTrue(a.with_suffix(".tsv").exists())

        def bits(p):
            return media.run(
                ["ffmpeg", "-v", "error", "-i", p, "-map", "0:v", "-c", "copy", "-f", "hash", "-"]
            )

        self.assertEqual(bits(a), bits(self.video))
        self.assertEqual(media.probe(a)["ms"], 2800)
        soft = self.render("soft")
        self.assertEqual(bits(soft), bits(a))
        self.assertIn(
            b"mov_text", media.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", soft])
        )
        burn = self.render("burn")
        raster = media.run(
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
        self.assertEqual((media.probe(burn)["w"], media.probe(burn)["h"]), (360, 640))
        self.assertTrue(media._rotated({"side_data_list": [{"rotation": -90}]}))
        self.assertTrue(media._rotated({"tags": {"rotate": "270"}}))
        self.assertFalse(media._rotated({"tags": {"rotate": "180"}}))
        rotated = self.root / "rotated.mp4"
        try:
            media.run(
                ["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", self.video, "-c", "copy", rotated]
            )
        except RuntimeError:
            media.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    self.video,
                    "-c",
                    "copy",
                    "-metadata:s:v:0",
                    "rotate=90",
                    rotated,
                ]
            )
        self.assertEqual((media.probe(rotated)["w"], media.probe(rotated)["h"]), (640, 360))

    def test_longer_export(self):
        # Cover a second silence after the last cue and a full loudness analysis window.
        video = self.root / "四秒 片段.mp4"
        media.run(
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
        self.assertEqual(media.probe(self.render("keep"))["ms"], 4000)

    def test_encoder_can_cancel_before_first_progress(self):
        import time

        start = time.monotonic()

        def cancel():
            raise pipeline.Stopped()

        with tempfile.TemporaryDirectory(dir=self.root) as tmp, self.assertRaises(pipeline.Stopped):
            media._encode(
                [sys.executable, "-c", "import time;time.sleep(30)"], Path(tmp), 4000, lambda n: None, cancel
            )
        self.assertLess(time.monotonic() - start, 10)

    def test_windows_mono_aac_with_pauses(self):
        with patch.object(media, "WINDOWS", True):
            out = self.render("keep")
        buf = media.run(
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
