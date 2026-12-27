"""Time-fit speech to subtitle windows, then mux video, captions and speech."""

import os
import shutil
import subprocess as sp
import time
import unicodedata
import uuid
import wave
from pathlib import Path

import numpy as np

from core import BUNDLED, FONT, NO_CONSOLE, ROOT, WINDOWS, executable, probe, run, srt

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
            raise ValueError("音频缓存格式异常。")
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
        raise ValueError("语音过短。")
    return np.sqrt((y[: count * 480].reshape(-1, 480) ** 2).mean(axis=1))


def trim(y):
    """Use sustained activity, not just a single transient, to locate the first phoneme."""
    if not y.size:
        raise ValueError("收到空音频。")
    k = np.flatnonzero(abs(y) > max(0.0004, 0.011 * np.max(abs(y))))
    if not k.size:
        raise ValueError("语音为静音，请检查录音或重配该句。")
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
        raise ValueError("字幕时间不足 0.1 秒，请延长时间窗。")
    speed = 1.0
    if len(src) > n:
        speed = (len(src) + 0.024 * RATE) / n
    elif len(src) < n * 0.93:
        speed = 0.94
    for _ in range(4):
        a = tempo(src, speed)
        audible = np.flatnonzero(abs(a) > max(0.0004, 0.011 * np.max(abs(a))))
        if not audible.size:
            raise ValueError("配音时间过短，请延长该句。")
        if audible[-1] < n:
            a = a[: min(n, audible[-1] + int(0.06 * RATE))].copy()
            break
        speed *= audible[-1] / n + 0.03
    else:
        raise ValueError("语速调整无法容纳完整句子，请缩短朗读稿。")
    rms = float(np.sqrt(np.mean(a * a)))
    a *= min(0.123 / max(0.0001, rms), 0.89 / max(0.0001, np.max(abs(a))))
    fade = min(360, len(a) // 4)
    ramp = np.sin(np.linspace(0, np.pi * 0.5, fade)) ** 2
    if fade:
        a[:fade] *= ramp
        a[-fade:] *= ramp[::-1]
    note = "语速偏快" if speed > 1.2 else ("停顿较长" if len(a) < 0.52 * n else "")
    return a, len(original) / RATE, speed, note


def mix(path, segments, total_ms):
    pos = 0

    def silence(f, count):
        if count < 0:
            raise ValueError("配音时段重叠。")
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
                raise ValueError("语音超出对应字幕时段。")
            start = left + min(int(0.12 * RATE), (right - left - len(a)) // 4)
            silence(f, start - pos)
            f.writeframesraw((np.clip(a, -1, 1) * 32767).astype("<i2").tobytes())
            pos = start + len(a)
        silence(f, total_ms * 48 - pos)


def ass_stamp(ms):
    t = (int(ms) + 5) // 10
    return f"{t // 360000}:{t // 6000 % 60:02}:{t // 100 % 60:02}.{t % 100:02}"


def caption_text(raw, limit):
    lines = []
    for row in raw.splitlines():
        line = ""
        length = 0.0
        for c in row.translate(str.maketrans({"{": "｛", "}": "｝", "\\": "＼"})):
            n = 1.0 if unicodedata.east_asian_width(c) in ("W", "F") else 0.57
            if length + n > limit and c not in "、，。！？：）》.,!?…":
                lines.append(line.strip())
                line = ""
                length = 0.0
            line += c
            length += n
        if line.strip():
            lines.append(line.strip())
    return r"\N".join(lines)


def burn_ass(rows, info):
    w, h = info["w"], info["h"]
    # ASS works in display coordinates after rotation.
    size = max(15, round(min(h * 0.052, w * 0.056)))
    margin = round(h * (0.088 if h > w else 0.058))
    outline = max(1.1, size * 0.055)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Main,{FONT},{size},&H00FFFFFF,&H00FFFFFF,&H00120F0B,&H90000000,-1,0,0,0,100,100,0,0,1,{outline:.1f},0,2,10,10,{margin},1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    return header + "".join(
        f"Dialogue: 0,{ass_stamp(c.start)},{ass_stamp(c.end)},Main,,0,0,0,,{caption_text(c.text, max(7, int(0.88 * w / size)))}\n"
        for c in rows
    )


def _encode(cmd, tmp, ms, progress, abort):
    """Keep the Windows console handles out of FFmpeg and never wait on a pipe for progress."""
    log = tmp / "ff.log"
    report = tmp / "encode.progress"
    timeout = max(45, min(300, ms / 1000))
    last_update = time.monotonic()
    position = -1
    expired = False
    with log.open("wb") as err:
        p = sp.Popen(cmd, creationflags=NO_CONSOLE, cwd=tmp, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=err)
        try:
            while True:
                abort()
                try:
                    p.wait(timeout=0.25)
                    break
                except sp.TimeoutExpired:
                    pass
                try:
                    with report.open("rb") as stream:
                        stream.seek(max(0, report.stat().st_size - 2048))
                        lines = stream.read().splitlines()
                except OSError:
                    lines = []
                for line in reversed(lines):
                    if line.startswith(b"out_time_us="):
                        try:
                            t = int(line.partition(b"=")[2])
                        except ValueError:
                            continue
                        if t > position:
                            position = t
                            last_update = time.monotonic()
                            progress(min(1.0, max(0.0, t / (ms * 1000))))
                        break
                if time.monotonic() - last_update > timeout:
                    expired = True
                    break
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
    if expired or p.returncode:
        reason = "导出进度停滞，已停止 FFmpeg。" if expired else f"FFmpeg 退出码 {p.returncode}。"
        detail = log.read_text(encoding="utf-8", errors="replace")[-650:]
        raise RuntimeError(reason + "\n" + detail)
    progress(1.0)


def video_export(src, dst, rows, mixpath, mode, info, start, ms, preview, progress, abort):
    """Assemble in an empty work directory: subtitle filenames never enter a filter expression."""
    if mode not in ("burn", "keep", "soft"):
        raise ValueError("请选择字幕显示方式。")
    tmp = mixpath.parent
    (tmp / "track.srt").write_text(srt(rows), encoding="utf-8")
    (tmp / "track.ass").write_text(burn_ass(rows, info), encoding="utf-8")
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostdin",
        "-v",
        "error",
        "-y",
        "-progress",
        "encode.progress",
        "-nostats",
    ]
    if start:
        cmd += ["-ss", f"{start / 1000:.3f}"]
    cmd += ["-i", str(src.resolve()), "-i", str(mixpath.resolve())]
    if mode == "soft":
        cmd += ["-i", "track.srt"]
    cmd += ["-map", "0:V:0", "-map", "1:a:0"]
    if mode == "soft":
        cmd += [
            "-map",
            "2:s:0",
            "-c:s",
            "mov_text",
            "-disposition:s:0",
            "default",
            "-metadata:s:s:0",
            "language=zho",
        ]
    if mode in ("keep", "soft") and not preview and info["codec"] in ("h264", "hevc"):
        cmd += ["-c:v", "copy"]
    else:
        filters = ["pad=ceil(iw/2)*2:ceil(ih/2)*2"]
        if mode == "burn":
            if BUNDLED and not WINDOWS:
                # Keep arbitrary user paths out of the FFmpeg filter expression.
                shutil.copytree(ROOT.parent / "fonts", tmp / "fonts")
                filters.append("ass=track.ass:fontsdir=fonts")
            else:
                filters.append("ass=track.ass")
        cmd += [
            "-vf",
            ",".join(filters),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "17",
            "-pix_fmt",
            "yuv420p",
            "-threads",
            "4",
        ]
    if preview:
        cmd += ["-t", f"{ms / 1000:.3f}"]
    # The Windows FFmpeg 9.1 two-loop AAC coder can stall on mono audio
    # interleaved with silence at 192 kb/s. Use the fast encoder on Windows.
    cmd += ["-c:a", "aac"]
    if WINDOWS:
        cmd += ["-aac_coder", "fast"]
    cmd += [
        "-af",
        "loudnorm=I=-16:TP=-1.8:LRA=8",
        "-b:a",
        "128k" if WINDOWS else "192k",
        "-ar",
        "48000",
        "-metadata:s:a:0",
        "language=zho",
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-movflags",
        "+faststart",
        str(dst.resolve()),
    ]
    cmd[0] = executable("ffmpeg")
    _encode(cmd, tmp, ms, progress, abort)
    abort()
    result = probe(dst)
    tolerance = max(90, round(1100 / max(1, info["fps"])))
    audio = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=duration",
            "-of",
            "csv=p=0",
            dst,
        ]
    )
    if (
        not result["audio"]
        or abs(result["ms"] - ms) > tolerance
        or abs(float(audio.strip()) * 1000 - ms) > tolerance
    ):
        raise ValueError("导出的音轨或画面时长异常，已保留原视频。")
