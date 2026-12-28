"""Local voice profiles, reference audio and generated line cache."""

import json
import re
import shutil
import uuid
import wave
from pathlib import Path

from .i18n import tr
from .media import run
from .models import SIZES
from .paths import CACHE, PREV, REFDIR, digest, read_json, write_json


def recognize(src):
    src = Path(src)
    text = src.with_suffix(".txt")
    if text.is_file() and text.stat().st_size < 20000:
        return text.read_text(encoding="utf-8-sig").strip()
    return ""


def checked_voice_id(ident):
    if not isinstance(ident, str) or not re.fullmatch("[a-f0-9]{32}", ident):
        raise ValueError(tr("音色编号无效。"))
    return ident


def voicefile(v):
    return REFDIR / checked_voice_id(v["id"]) / "voice.wav"


def _valid_voice(folder, v):
    if not isinstance(v, dict) or v.get("id") != folder.name:
        return False
    if not all(isinstance(v.get(k), str) and v[k].strip() for k in ("name", "text", "signature")):
        return False
    duration = v.get("duration")
    if not isinstance(duration, (float, int)) or not 2.98 <= duration <= 30:
        return False
    try:
        with wave.open(str(folder / "voice.wav"), "rb") as f:
            if (f.getframerate(), f.getnchannels(), f.getsampwidth()) != (24000, 1, 2):
                return False
            if round(f.getnframes() / 24000, 3) != duration:
                return False
            f.setpos(f.getnframes() - 1)
            return len(f.readframes(1)) == 2
    except (OSError, EOFError, wave.Error):
        return False


def voices(invalid=None):
    result = []
    for p in REFDIR.glob("*/info.json"):
        folder = p.parent
        if not re.fullmatch("[a-f0-9]{32}", folder.name):
            continue
        v = read_json(p)
        if _valid_voice(folder, v):
            result.append(v)
        elif invalid is not None:
            invalid.append(folder.name)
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


def cache_file(v, opt, c, script=None, index=None, redo=False):
    parts = ["vds-1", v["signature"], opt["size"], c.duration, c.spoken]
    folder = CACHE / v["id"] / opt["size"]
    key = digest(json.dumps(parts, ensure_ascii=False).encode())
    if script is not None:
        # A manual retake belongs to this line of this script, even when other lines share the base clip.
        take = folder / (digest(f"{key}:{script}:{index}".encode()) + ".wav")
        if redo or take.is_file():
            return take
    return folder / (key + ".wav")


def existing(path):
    try:
        with wave.open(str(path), "rb") as f:
            n = f.getnframes()
            if n <= 2000 or f.getsampwidth() != 2 or f.getnchannels() != 1:
                return False
            # Detect truncation without reading every clip into the GUI during preflight.
            f.setpos(n - 1)
            return len(f.readframes(1)) == 2
    except (OSError, wave.Error, EOFError):
        return False


def _local_dir(path):
    return path.is_dir() and not path.is_symlink() and not path.is_junction()


def _remove_empty(folder):
    if not any(folder.iterdir()):
        folder.rmdir()


def _clear_generated(folder):
    if not re.fullmatch("[a-f0-9]{32}", folder.name) or not _local_dir(folder):
        return
    if folder.parent == CACHE:
        for size in SIZES:
            model = folder / size
            if _local_dir(model):
                for clip in model.iterdir():
                    if re.fullmatch(r"[a-f0-9]{64}\.wav", clip.name) and clip.is_file():
                        clip.unlink()
                _remove_empty(model)
    elif folder.parent == PREV:
        sizes = "|".join(map(re.escape, SIZES))
        pattern = re.compile(rf"preview-({sizes})\.mp4|line-({sizes})-[0-9]+\.wav")
        for clip in folder.iterdir():
            if pattern.fullmatch(clip.name) and clip.is_file():
                clip.unlink()
    _remove_empty(folder)


def delete_voice(voice):
    folder = voicefile(voice).parent
    for root in (CACHE, PREV):
        _clear_generated(root / folder.name)
    if _local_dir(folder):
        for name in ("voice.wav", "info.json"):
            (folder / name).unlink(missing_ok=True)
        _remove_empty(folder)


def clear_cache():
    for root in (CACHE, PREV):
        root.mkdir(mode=0o700, exist_ok=True)
        for folder in root.iterdir():
            _clear_generated(folder)
