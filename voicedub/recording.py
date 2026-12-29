"""Local reference audio. All editor positions are 10 ms frames at 24 kHz."""

import tempfile

import numpy as np

from .i18n import tr

RATE = 24000
FRAME = RATE // 100
MIN = 300
MAX = 3000


def decode_args(path, start=0, duration=None):
    """Decode the same local reference PCM for GUI trimming and direct voice imports."""
    args = ["-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe"]
    if start:
        args += ["-ss", str(start)]
    args += ["-i", str(path.resolve())]
    if duration is not None:
        args += ["-t", str(duration)]
    return args + ["-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"]


def suggest(rms):
    """Find sustained audio, keep 120 ms of context and leave internal gaps alone."""
    n = len(rms)
    if n < MIN:
        raise ValueError(tr("有效录音不足 3 秒，请重新选择片段。"))
    # A conservative threshold avoids removing soft syllables in a noisy room.
    floor, loud = np.percentile(rms, [10, 95])
    threshold = max(32, loud * 0.016, min(floor * 3, loud * 0.14))
    active = rms > threshold
    sustained = np.flatnonzero(np.convolve(active.astype(int), np.ones(5), "valid") >= 3)
    if not len(sustained):
        raise ValueError(tr("参考音量过低或为静音。"))
    a = max(0, int(sustained[0]) - 12)
    b = min(n, int(sustained[-1]) + 5 + 12)
    if b - a < MIN:
        a = min(a, n - MIN)
        b = a + MIN
    if b - a > MAX:
        # Prefer the last quiet break in the last six seconds of the initial window.
        b = a + MAX
        gaps = np.flatnonzero(np.convolve(active[b - 600 : b].astype(int), np.ones(20), "valid") == 0)
        if len(gaps):
            b = b - 600 + int(gaps[-1]) + 10
    return a, b


class Recording:
    """Keep short clips in memory. Longer recordings spill into an anonymous temporary file."""

    def __init__(self):
        self.file = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
        self.tail = b""
        self.levels = []

    def append(self, raw):
        self.file.write(raw)
        data = self.tail + raw
        size = len(data) // (FRAME * 2) * FRAME * 2
        self.tail = data[size:]
        if size:
            frames = np.frombuffer(data[:size], dtype="<i2").reshape(-1, FRAME).astype(np.float32)
            self.levels.append(np.sqrt(np.mean(frames * frames, axis=1)))

    def finish(self, auto=True):
        if self.tail:
            # Pad the analysis frame only. Playback and export retain the exact original length.
            y = np.frombuffer(self.tail, dtype="<i2").astype(np.float32)
            self.levels.append(np.array([np.sqrt(np.mean(y * y))]))
        levels = np.concatenate(self.levels) if self.levels else np.empty(0)
        self.levels.clear()
        return levels, suggest(levels) if auto else (0, len(levels))

    def read(self, a, b):
        self.file.seek(a * FRAME * 2)
        return self.file.read((b - a) * FRAME * 2)

    def close(self):
        self.file.close()
