"""Local voice profiles, reference audio and generated line cache."""

import json
import re
import shutil
import uuid
import wave
from pathlib import Path

from .i18n import tr
from .media import run
from .paths import CACHE, PREV, REFDIR, digest, read_json, write_json


def recognize(src):
    src = Path(src)
    text = src.with_suffix(".txt")
    if text.is_file() and text.stat().st_size < 20000:
        return text.read_text(encoding="utf-8-sig").strip()
    return ""


def voicefile(v):
    ident = v["id"]
    if not re.fullmatch("[a-f0-9]{32}", ident):
        raise ValueError(tr("音色编号无效。"))
    return REFDIR / ident / "voice.wav"


def voices():
    result = []
    for p in REFDIR.glob("*/info.json"):
        v = read_json(p, {})
        if (
            isinstance(v, dict)
            and re.fullmatch("[a-f0-9]{32}", p.parent.name)
            and v.get("id") == p.parent.name
            and (p.parent / "voice.wav").is_file()
            and all(k in v for k in ("name", "text", "signature", "duration"))
        ):
            result.append(v)
    return sorted(result, key=lambda item: item["name"])


def save_voice(src, name, transcript, start=0, limit=30):
    if start < 0 or not 3 <= limit <= 30:
        raise ValueError(tr("请选择 3 至 30 秒的单人录音。"))
    src = Path(src).resolve()
    if not src.is_file():
        raise ValueError(tr("请选择本地录音。"))
    raw = run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-protocol_whitelist",
            "file,pipe",
            "-ss",
            str(start),
            "-i",
            src,
            "-t",
            str(limit + 0.1),
            "-map",
            "0:a:0",
            "-vn",
            "-ac",
            "1",
            "-ar",
            "24000",
            "-f",
            "s16le",
            "-",
        ],
        timeout=45,
    )
    if len(raw) > 48000 * (limit + 0.05) and limit == 30 and start == 0:
        raise ValueError(tr("音频超过 30 秒，请指定起点和截取长度，并只填写对应片段的原文。"))
    return save_pcm(raw[: round(limit * 24000) * 2], name, transcript)


def save_pcm(raw, name, transcript):
    """Persist the exact 24 kHz mono PCM bytes heard in the editor."""
    if len(raw) > 30 * 48000 or len(raw) % 2:
        raise ValueError(tr("请选择 3 至 30 秒的单人录音。"))
    name = name.strip()
    transcript = transcript.strip()
    if not name or not transcript:
        raise ValueError(tr("请补充音色名称和与录音一致的文字。"))
    if any(v["name"] == name for v in voices()):
        raise ValueError(tr("音色名称已存在，请换一个名称。"))
    ident = uuid.uuid4().hex
    tmp = REFDIR / ("." + ident)
    tmp.mkdir(mode=0o700)
    try:
        sec = len(raw) / 48000
        if sec < 2.98:
            raise ValueError(tr("有效录音不足 3 秒，请重新选择片段。"))
        import numpy as np

        y = np.frombuffer(raw, dtype="<i2").astype("float32")
        if np.std(y) < 30 or np.count_nonzero(abs(y) > 200) < 1500:
            raise ValueError(tr("参考音量过低或为静音。"))
        with wave.open(str(tmp / "voice.wav"), "wb") as f:
            f.setparams((1, 2, 24000, 0, "NONE", "NONE"))
            f.writeframes(raw)
        data = dict(
            id=ident,
            name=name,
            text=transcript,
            duration=round(sec, 3),
            signature=digest(raw + transcript.encode()),
        )
        write_json(tmp / "info.json", data)
        tmp.rename(REFDIR / ident)
        return data
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)


def cache_file(v, opt, c):
    parts = ["vds-1", v["signature"], opt["size"], c.duration, c.spoken]
    return CACHE / v["id"] / opt["size"] / (digest(json.dumps(parts, ensure_ascii=False).encode()) + ".wav")


def existing(path):
    try:
        with wave.open(str(path), "rb") as f:
            n = f.getnframes()
            return (
                n > 2000 and f.getsampwidth() == 2 and f.getnchannels() == 1 and len(f.readframes(n)) == 2 * n
            )
    except (OSError, wave.Error, EOFError):
        return False


def delete_voice(voice):
    folder = voicefile(voice).parent
    for path in (CACHE / folder.name, PREV / folder.name, folder):
        if path.exists():
            shutil.rmtree(path)


def clear_cache():
    for path in (CACHE, PREV):
        if path.exists():
            shutil.rmtree(path)
        path.mkdir(mode=0o700)
