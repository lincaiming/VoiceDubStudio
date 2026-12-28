"""Inspect the encoded frames, packets and clocks of synthetic media."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class MediaTests(unittest.TestCase):
    def setUp(self):
        from voicedub import media

        self.media = media
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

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
            self.media.run(cmd)
        except RuntimeError as error:
            if "fps_mode" not in str(error):
                raise
            cmd[cmd.index("-fps_mode")] = "-vsync"  # FFmpeg 4.4
            self.media.run(cmd)
        return video

    def export(self, video, mode, rows, preview=False, start=0):
        info = self.media.probe(video)
        folder = self.root / (mode + ("-preview" if preview else ""))
        folder.mkdir()
        audio = folder / "mix.wav"
        dest = folder / "out.mp4"
        ms = info["ms"] - start
        tone = f"sine=r=48000:d={ms / 1000}"
        self.media.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", tone, audio])
        self.media.video_export(
            video, dest, rows, audio, mode, info, start, ms, preview, lambda p: None, lambda: None
        )
        return dest

    def test_held_frame_at_tail(self):
        from voicedub.subtitles import Cue

        video = self.source("tail.mp4", 5, "-vf", r"select=lt(t\,1)+eq(n\,124)")
        self.assertEqual(self.media.probe(video)["ms"], 5000)
        for mode in ("burn", "keep"):
            out = self.export(video, mode, [Cue(2100, 2900, "Last hold", "test")])
            result = self.media.probe(out)
            self.assertEqual(result["ms"], 5000)
            self.assertAlmostEqual(result["audio_end"], 5000, delta=30)

    def test_preview_starts_on_held_picture(self):
        from voicedub.subtitles import Cue

        filters = r"drawbox=c=white:t=fill:enable=gte(t\,4),select=lt(t\,1)+gte(t\,4)"
        video = self.source("hold.mp4", 5, "-vf", filters)
        for mode in ("burn", "keep", "soft"):
            with self.subTest(mode=mode):
                out = self.export(video, mode, [Cue(500, 900, "Intro", "test")], preview=True, start=1500)
                # At one frame per second the cut from black to white should be 2.5 s into the preview.
                frames = self.media.run(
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
        from voicedub.subtitles import Cue

        video = self.source("vfr.mp4", 5, "-vf", r"select=lt(t\,1)+gt(t\,4)", rate=60)
        out = self.export(video, "burn", [Cue(1500, 2500, "Held frame", "test")])
        self.assertEqual(self.media.probe(out)["fps"], 60)
        for time, expected in (("0.5", False), ("2.0", True), ("3.0", False)):
            frame = self.media.run(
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
        from voicedub.subtitles import Cue

        video = self.source("clip.mp4", 2)
        text = "代码<abc>段落</abc>\n" + r"D:\NewFolder\newfile & {test}"
        out = self.export(video, "soft", [Cue(250, 1250, text, "test")])
        packet = self.media.run(
            ["ffmpeg", "-v", "error", "-i", out, "-map", "0:s", "-c", "copy", "-f", "data", "-"]
        )
        # mov_text packets begin with a big-endian text length. Skip empty gap packets.
        while packet.startswith(b"\0\0"):
            packet = packet[2:]
        size = int.from_bytes(packet[:2], "big")
        self.assertEqual(packet[2 : 2 + size].decode(), text)

    def test_delayed_video_track(self):
        from voicedub.subtitles import Cue

        source = self.source("source.mp4", 2)
        video = self.root / "delay.mp4"
        self.media.run(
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
        info = self.media.probe(video)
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
                result = self.media.probe(out)
                self.assertEqual(result["ms"], 3000)
                self.assertEqual(result["video_start"], 0 if mode == "burn" or preview else 1000)
                self.assertAlmostEqual(result["audio_end"], 3000, delta=30)

    def test_mkv_audio_tail(self):
        from voicedub.subtitles import Cue

        video = self.source("tail.mkv", 2, "-f", "lavfi", "-i", "sine=d=3", "-c:a", "pcm_s16le")
        self.assertEqual(self.media.probe(video)["ms"], 2000)
        out = self.export(video, "keep", [Cue(200, 800, "Line", "test")])
        self.assertEqual(self.media.probe(out)["ms"], 2000)

    def test_untagged_mkv_video_end(self):
        video = self.source("live.mkv", 2, "-f", "lavfi", "-i", "sine=d=3", "-c:a", "pcm_s16le", "-live", "1")
        self.assertEqual(self.media.probe(video)["ms"], 2000)
