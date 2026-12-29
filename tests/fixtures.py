"""Synthetic clips and per-test application storage, including child-process jobs."""

import os
import tempfile
import unittest
from dataclasses import asdict
from functools import cache
from pathlib import Path
from unittest.mock import patch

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
        import numpy as np

        self.requests.extend(x.spoken for x in rows)
        return [(np.sin(np.arange(18000) * 0.09) * 0.1, 24000) for x in rows]


class HomeCase(unittest.TestCase):
    def setUp(self):
        from voicedub import engine, library, paths, project, settings

        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="vds-test-"))).resolve()
        self.enterContext(patch.dict(os.environ, DUBBING_HOME=str(self.root)))
        self.addCleanup(os.umask, os.umask(0o077))
        # Imported paths and the environment passed to workers must refer to the same temporary home.
        folders = dict(REFDIR=self.root / "voices", CACHE=self.root / "cache", PREV=self.root / "previews")
        self.enterContext(
            patch.multiple(paths, HOME=self.root, SETTINGS=self.root / "settings.json", **folders)
        )
        self.enterContext(patch.multiple(library, **folders))
        self.enterContext(patch.object(engine, "HOME", self.root))
        self.enterContext(patch.multiple(project, HOME=self.root, PREV=paths.PREV))
        self.enterContext(patch.object(settings, "SETTINGS", paths.SETTINGS))
        self.enterContext(
            patch.dict(
                settings.DEFAULTS,
                engines=str(self.root / "engines"),
                models=str(self.root / "models"),
                folder=str(self.root / "输出"),
            )
        )
        paths.init()
        self.opt = settings.DEFAULTS | dict(device="cpu")


@cache
def sample_video():
    """Share immutable media bytes, never a writable file or cache directory."""
    from voicedub import media

    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "clip.mp4"
        media.run(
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
                dest,
            ]
        )
        return dest.read_bytes()


class RenderCase(HomeCase):
    def setUp(self):
        import numpy as np

        from voicedub import audio, library, subtitles

        super().setUp()
        self.video = self.root / "本地测试 [左] 甲.mp4"
        self.video.write_bytes(sample_video())
        self.sub = self.video.with_suffix(".srt")
        self.sub.write_text(TEXT, encoding="utf-8-sig")
        audio.write_clip(self.root / "sample.wav", np.sin(np.arange(4 * 24000) * 0.07) * 0.15, 24000)
        self.v = library.save_voice(self.root / "sample.wav", "本地测试", "这是测试。")
        self.rows = subtitles.parse(self.sub)
        self.opt["voice"] = self.v["id"]
        self.job = dict(
            action="full",
            options=self.opt,
            index=0,
            video=str(self.video),
            rows=[asdict(x) for x in self.rows],
        )
        self.tone = Tone()

    def render(self, mode="keep", action="full"):
        from voicedub import pipeline

        self.opt["mode"] = mode
        self.job["action"] = action
        return Path(pipeline.work(self.job, lambda: None, self.tone)["path"])
