"""Generated audio, timing and local recording analysis."""

import sys
import unittest
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.fixtures import RenderCase  # noqa: E402
from voicedub import audio  # noqa: E402


class AudioTests(unittest.TestCase):
    def test_pause_and_timing(self):
        a = np.sin(np.arange(48000) * 0.03).astype("float32")
        clip = np.r_[a, np.zeros(60000, "f"), a]
        aligned, seconds, speed, _ = audio.fit(clip, 2250)
        self.assertLessEqual(len(aligned), 2250 * 48)
        self.assertLess(speed, 1.05)
        self.assertGreater(seconds, 3.1)
        with self.assertRaises(ValueError):
            audio.fit(np.zeros(12000), 500)

    def test_recording_edges(self):
        from voicedub.recording import Recording, suggest

        for levels in (np.ones(299) * 900, np.zeros(700)):
            with self.assertRaises(ValueError):
                suggest(levels)
        levels = np.full(5000, 900.0)
        levels[2750:2800] = 0
        self.assertEqual(suggest(levels), (0, 2790))
        raw = np.full(98013, 900, dtype="<i2").tobytes()
        recording = Recording()
        self.addCleanup(recording.close)
        for chunk in (raw[:17], raw[17:6203], raw[6203:]):
            recording.append(chunk)
        _, (a, b) = recording.finish()
        self.assertEqual(recording.read(a, b), raw)


class MixTests(RenderCase):
    def test_audio_gaps(self):
        line = self.render("keep", "line")
        p = self.root / "test.wav"
        audio.mix(p, [(self.rows[0], line)], 2800)
        with wave.open(str(p)) as f:
            a = np.frombuffer(f.readframes(f.getnframes()), "<i2")
        self.assertFalse(a[: 200 * 48].any())
        self.assertTrue(a[200 * 48 : 1080 * 48].any())
        self.assertFalse(a[1080 * 48 :].any())
        self.assertEqual(len(a), 2800 * 48)
