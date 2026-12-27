"""Audio I/O, pause trimming, time fitting and mixing. No Qt or model imports."""

import os
import uuid
import wave
from pathlib import Path

import numpy as np

from .i18n import tr
from .media import run

RATE = 48000


def write_clip(path, samples, rate):
    path = Path(path)
    tmp = path.with_name(uuid.uuid4().hex + ".tmp")
    try:
        peak = float(np.max(abs(samples)))
        if peak > 0.98:
            samples = samples * (0.98 / peak)
        with wave.open(str(tmp), "wb") as f:
            f.setparams((1, 2, int(rate), 0, "NONE", "NONE"))
            f.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def load_clip(path):
    with wave.open(str(path), "rb") as f:
        if f.getnchannels() != 1 or f.getsampwidth() != 2:
            raise ValueError(tr("音频缓存格式异常。"))
        rate = f.getframerate()
        y = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype(np.float32) / 32768.0
    if rate != RATE:
        from math import gcd

        try:
            from scipy.signal import resample_poly
        except ModuleNotFoundError:
            # The portable desktop can play and align cached lines before the AI engine is installed.
            return np.frombuffer(
                run(
                    ["ffmpeg", "-v", "error", "-i", path, "-ar", RATE, "-ac", 1, "-f", "f32le", "pipe:1"],
                    timeout=45,
                ),
                "<f4",
            ).copy()

        g = gcd(RATE, rate)
        y = resample_poly(y, RATE // g, rate // g).astype("float32")
    return y


def levels(y):
    count = len(y) // 480
    if count < 1:
        raise ValueError(tr("语音过短。"))
    return np.sqrt((y[: count * 480].reshape(-1, 480) ** 2).mean(axis=1))


def trim(y):
    """Use sustained activity, not just a single transient, to locate the first phoneme."""
    if not y.size:
        raise ValueError(tr("收到空音频。"))
    k = np.flatnonzero(abs(y) > max(0.0004, 0.011 * np.max(abs(y))))
    if not k.size:
        raise ValueError(tr("语音为静音，请检查录音或重配该句。"))
    rms = levels(y)
    active = rms > np.max(rms) * 0.028
    solid = np.flatnonzero(np.convolve(active.astype(int), np.ones(9), mode="same") >= 5)
    start = max(0, k[0] - int(0.048 * RATE))
    end = min(len(y), k[-1] + int(0.07 * RATE))
    if solid.size:
        left = max(0, solid[0] - 16)
        right = min(len(rms), solid[-1] + 20)
        if left > 12 and active[:left].sum() <= 6:
            start = max(start, left * 480)
        if right < len(rms) - 12 and active[right:].sum() <= 6:
            end = min(end, right * 480)
    return y[start:end].copy()


def shorten_pauses(y, n):
    if len(y) <= n:
        return y
    rms = levels(y)
    low = rms < np.max(rms) * 0.028
    edges = np.diff(np.r_[0, low, 0])
    runs = list(zip(np.where(edges == 1)[0], np.where(edges == -1)[0]))
    # Keep 90 ms on either side of a long internal pause. Join on a short crossfade.
    for a, b in reversed(runs):
        if b - a < 24 or a < 3 or b > len(rms) - 3:
            continue
        remove = min((b - a - 18) * 480, len(y) - n)
        if remove < 480:
            continue
        offset = int((a + 9) * 480)
        fade = 240
        weight = np.linspace(0, 1, fade, endpoint=False, dtype=np.float32)
        blend = (
            y[offset : offset + fade] * (1 - weight) + y[offset + remove : offset + remove + fade] * weight
        )
        y = np.concatenate((y[:offset], blend, y[offset + remove + fade :]))
    return y


def tempo(y, speed):
    if abs(speed - 1) < 0.0005:
        return y
    parts = []
    while speed > 2:
        parts.append("atempo=2")
        speed /= 2
    parts.append(f"atempo={speed:.7f}")
    # Trailing zeros let the final WSOLA window flush. Trim only the padded silence.
    buf = np.pad(y, (0, int(0.18 * RATE))).astype("<f4").tobytes()
    raw = run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "f32le",
            "-ar",
            RATE,
            "-ac",
            1,
            "-i",
            "pipe:0",
            "-af",
            ",".join(parts),
            "-c:a",
            "pcm_f32le",
            "-f",
            "f32le",
            "pipe:1",
        ],
        input=buf,
        timeout=90,
    )
    return np.frombuffer(raw, "<f4").copy()


def fit(y, ms):
    n = int(ms * RATE // 1000)
    original = trim(y)
    src = shorten_pauses(original, n)
    if n < 4800:
        raise ValueError(tr("字幕时间不足 0.1 秒，请延长时间窗。"))
    speed = 1.0
    if len(src) > n:
        speed = (len(src) + 0.024 * RATE) / n
    elif len(src) < n * 0.93:
        speed = 0.94
    for _ in range(4):
        a = tempo(src, speed)
        audible = np.flatnonzero(abs(a) > max(0.0004, 0.011 * np.max(abs(a))))
        if not audible.size:
            raise ValueError(tr("配音时间过短，请延长该句。"))
        if audible[-1] < n:
            a = a[: min(n, audible[-1] + int(0.06 * RATE))].copy()
            break
        speed *= audible[-1] / n + 0.03
    else:
        raise ValueError(tr("语速调整无法容纳完整句子，请缩短朗读稿。"))
    rms = float(np.sqrt(np.mean(a * a)))
    a *= min(0.123 / max(0.0001, rms), 0.89 / max(0.0001, np.max(abs(a))))
    fade = min(360, len(a) // 4)
    ramp = np.sin(np.linspace(0, np.pi * 0.5, fade)) ** 2
    if fade:
        a[:fade] *= ramp
        a[-fade:] *= ramp[::-1]
    note = "fast" if speed > 1.2 else ("pause" if len(a) < 0.52 * n else "")
    return a, len(original) / RATE, speed, note


def mix(path, segments, total_ms):
    pos = 0

    def silence(f, count):
        if count < 0:
            raise ValueError(tr("配音时段重叠。"))
        while count:
            block = min(count, RATE * 3)
            f.writeframesraw(bytes(block * 2))
            count -= block

    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, RATE, 0, "NONE", "NONE"))
        for c, audio in segments:
            a = load_clip(audio)
            left, right = c.start * 48, c.end * 48
            if len(a) > right - left or right > total_ms * 48:
                raise ValueError(tr("语音超出对应字幕时段。"))
            start = left + min(int(0.12 * RATE), (right - left - len(a)) // 4)
            silence(f, start - pos)
            f.writeframesraw((np.clip(a, -1, 1) * 32767).astype("<i2").tobytes())
            pos = start + len(a)
        silence(f, total_ms * 48 - pos)
