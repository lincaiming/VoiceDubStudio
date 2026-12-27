"""Local media, voice profiles and subtitle timing. All times are integer milliseconds."""

import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import uuid
import wave
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WINDOWS = os.name == "nt"
RUNTIME = ROOT.parent / "runtime"
BUNDLED = (
    (RUNTIME / "python312._pth").is_file()
    if WINDOWS
    else (ROOT / "ubuntu/engine.lock").is_file() and (RUNTIME / "bin/python3.12").is_file()
)
DATA_ROOT = (
    Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData/Local")) / "VoiceDubStudio"
    if WINDOWS
    else Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local/share")) / "DubbingStudio"
)
NO_CONSOLE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FONT = "Microsoft YaHei" if WINDOWS else "Noto Sans CJK SC"


def executable(name):
    if BUNDLED and name in ("ffmpeg", "ffprobe"):
        return str(ROOT.parent / "media" / (name + ".exe" if WINDOWS else name))
    if WINDOWS and name == "nvidia-smi":
        # Avoid resolving an executable from the current working directory.
        paths = [
            Path(os.getenv("SystemRoot", r"C:\Windows")) / "System32/nvidia-smi.exe",
            Path(os.getenv("ProgramFiles", r"C:\Program Files")) / "NVIDIA Corporation/NVSMI/nvidia-smi.exe",
        ]
        return str(next((p for p in paths if p.is_file()), paths[0]))
    return name


def worker_exe():
    import sys

    if BUNDLED:
        return str(ROOT.parent / "runtime" / ("python.exe" if WINDOWS else "bin/python3.12"))
    return sys.executable


HOME = Path(os.getenv("DUBBING_HOME", DATA_ROOT)).expanduser().resolve()
VIDEO = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
CAPTIONS = {".srt", ".vtt"}
AUDIO = {".wav", ".m4a", ".aac", ".flac", ".mp3", ".opus", ".ogg"}
REFDIR = HOME / "voices"
CACHE = HOME / "cache"
PREV = HOME / "previews"
SETTINGS = HOME / "settings.json"
DEFAULTS = dict(
    size="0.6B",
    source="ms",
    device="cuda",
    voice="",
    models=str(HOME / "models"),
    folder=str(Path.home() / "Videos" / "配音成片"),
    mode="burn",
    video="",
    subs="",
)


def init():
    os.umask(0o077)
    for d in (HOME, REFDIR, CACHE, PREV, HOME / "jobs", HOME / "edits"):
        d.mkdir(parents=True, exist_ok=True, mode=0o700)


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, data):
    path = Path(path)
    tmp = path.with_name("." + uuid.uuid4().hex + ".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run(cmd, **kwargs):
    r = subprocess.run(
        [executable(str(cmd[0])), *map(str, cmd[1:])],
        creationflags=NO_CONSOLE,
        stdin=subprocess.DEVNULL if "input" not in kwargs else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **kwargs,
    )
    if r.returncode:
        raise RuntimeError(r.stderr.decode("utf-8", "replace").strip()[-700:] or "媒体处理失败")
    return r.stdout


def probe(path):
    obj = json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type,codec_name,width,height,duration,avg_frame_rate:stream_disposition=attached_pic:stream_side_data=rotation",
                "-of",
                "json",
                Path(path).resolve(),
            ],
            timeout=15,
        )
    )
    vs = next(
        (
            v
            for v in obj["streams"]
            if v["codec_type"] == "video" and not v.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    if not vs:
        raise ValueError("找不到可播放的视频轨道。")
    dur = vs.get("duration", "N/A")
    if dur == "N/A":
        dur = obj.get("format", {}).get("duration", 0)
    ms = round(float(dur) * 1000)
    if ms <= 0:
        raise ValueError("无法识别视频时长。")
    w, h = vs["width"], vs["height"]
    if any(abs(s.get("rotation", 0)) % 180 == 90 for s in vs.get("side_data_list", [])):
        w, h = h, w
    r = vs.get("avg_frame_rate", "0/1").split("/")
    return dict(
        ms=ms,
        w=w,
        h=h,
        codec=vs["codec_name"],
        fps=round(float(r[0]) / max(1, float(r[-1])), 3),
        audio=any(s["codec_type"] == "audio" for s in obj["streams"]),
    )


def recognize(src):
    src = Path(src)
    text = src.with_suffix(".txt")
    if text.is_file() and text.stat().st_size < 20000:
        return text.read_text(encoding="utf-8-sig").strip()
    return ""


def voicefile(v):
    ident = v["id"]
    if not re.fullmatch("[a-f0-9]{32}", ident):
        raise ValueError("音色编号无效。")
    return REFDIR / ident / "voice.wav"


def voices():
    result = []
    for p in REFDIR.glob("*/info.json"):
        v = read_json(p, {})
        if v and v.get("id") == p.parent.name and (p.parent / "voice.wav").is_file():
            result.append(v)
    return sorted(result, key=lambda item: item["name"])


def save_voice(src, name, transcript, start=0, limit=30):
    name = name.strip()
    transcript = transcript.strip()
    if not name or not transcript:
        raise ValueError("请补充音色名称和与录音一致的文字。")
    if any(v["name"] == name for v in voices()):
        raise ValueError("音色名称已存在，请换一个名称。")
    if start < 0 or not 3 <= limit <= 30:
        raise ValueError("请选择 3 至 30 秒的单人录音。")
    src = Path(src).resolve()
    if not src.is_file():
        raise ValueError("请选择本地录音。")
    ident = uuid.uuid4().hex
    tmp = REFDIR / ("." + ident)
    tmp.mkdir(mode=0o700)
    try:
        raw = run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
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
            raise ValueError("音频超过 30 秒，请指定起点和截取长度，并只填写对应片段的原文。")
        raw = raw[: round(limit * 24000) * 2]
        sec = len(raw) / 48000
        if sec < 2.98:
            raise ValueError("有效录音不足 3 秒，请重新选择片段。")
        import numpy as np

        y = np.frombuffer(raw, dtype="<i2").astype("float32")
        if np.std(y) < 30 or np.count_nonzero(abs(y) > 200) < 1500:
            raise ValueError("参考音量过低或为静音。")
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


@dataclass
class Cue:
    start: int
    end: int
    text: str
    spoken: str

    @property
    def duration(self):
        return self.end - self.start


def stamp(ms, short=False):
    s, frac = divmod(max(int(ms), 0), 1000)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return (f"{h:02}:" if h or not short else "") + f"{m:02}:{s:02}" + ("" if short else f",{frac:03}")


def timecode(t):
    h, m, s, frac = re.match(r"^(?:(\d+):)?([0-5]\d):([0-5]\d)[.,](\d{1,3})$", t).groups()
    return ((int(h or 0) * 60 + int(m)) * 60 + int(s)) * 1000 + int(frac.ljust(3, "0"))


DIGITS = "零一二三四五六七八九"


def zh_num(num):
    parts = num.split(".")
    whole = parts[0]
    if len(whole) > 4 or whole.startswith("0"):
        s = "".join(DIGITS[int(n)] for n in whole)
    else:
        s = ""
        zero = False
        for i, n in enumerate(whole):
            k = len(whole) - i - 1
            if n == "0":
                zero = True
                continue
            if zero and s:
                s += "零"
            zero = False
            if not (k == 1 and n == "1" and not s):
                s += DIGITS[int(n)]
            s += ("", "十", "百", "千")[k]
    return s + ("点" + "".join(DIGITS[int(n)] for n in parts[1]) if len(parts) > 1 else "")


UNITS = {
    "km/h": "公里每小时",
    "m/s": "米每秒",
    "mm": "毫米",
    "cm": "厘米",
    "km": "公里",
    "m": "米",
    "kHz": "千赫兹",
    "Hz": "赫兹",
    "GHz": "吉赫兹",
    "MHz": "兆赫兹",
    "μs": "微秒",
    "µs": "微秒",
    "us": "微秒",
    "ms": "毫秒",
    "s": "秒",
    "°C": "摄氏度",
    "℃": "摄氏度",
    "°": "度",
    "dB": "分贝",
    "%": "%",
    "％": "%",
}
NUM = re.compile(
    r"(?<![A-Za-z0-9_.])([±+\-−]?)(\d+(?:\.\d+)?)(?:\s*("
    + "|".join(map(re.escape, UNITS))
    + r")(?![a-zA-Z]))?"
)


def narration(text):
    text = "，".join(line.strip() for line in text.splitlines() if line.strip())
    text = re.sub(r"([。？！、，,.!?；：])，", r"\1", text)
    if not re.search("[一-鿿]", text):
        return text
    text = re.sub(r"(?<=\d)\s*[-–—~～]\s*(?=\d)", "到", text)

    def convert(m):
        sign, n, u = m.groups()
        if not u and m.end() < len(m.string) and m.string[m.end()].isascii() and m.string[m.end()].isalpha():
            return m[0]
        if not u and m.end() < len(m.string) and m.string[m.end()] == "年" and len(n) == 4:
            return "".join(DIGITS[int(i)] for i in n)
        word = zh_num(n)
        unit = UNITS.get(u, "")
        if (
            n == "2"
            and (
                unit in ("米", "秒", "毫米", "厘米", "公里")
                or re.match(r"\s*(?:米|毫米|厘米|公里|次|秒|个|分钟|段|条|组)", m.string[m.end() :])
            )
            and not m.string[: m.start()].rstrip().endswith("第")
        ):
            word = "两"
        value = "百分之" + word if unit == "%" else word + unit
        return {"±": "正负", "-": "负", "−": "负", "+": "正", "": ""}[sign] + value

    text = NUM.sub(convert, text)
    return re.sub(r"(?<=[一-鿿])\s+(?=[一-鿿，。！？、：；])", "", text)


def parse(path):
    raw = Path(path).read_bytes()
    if raw.startswith((bytes.fromhex("fffe"), bytes.fromhex("feff"))):
        s = raw.decode("utf-16")
    else:
        try:
            s = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            s = raw.decode("gb18030")
    blocks = re.split(r"\n[ \t]*\n+", s.replace("\r\n", "\n").replace("\r", "\n").strip())
    out = []
    for n, block in enumerate(blocks, 1):
        lines = block.strip().splitlines()
        if not lines or re.match(r"^(WEBVTT|NOTE|STYLE|REGION)(?:\s|$)", lines[0]):
            continue
        i = 0 if "-->" in lines[0] else 1
        if len(lines) <= i or "-->" not in lines[i]:
            raise ValueError(f"第 {n} 段缺少字幕起止时间。")
        try:
            begin, finish = lines[i].split("-->")
            a = timecode(begin.strip())
            b = timecode(finish.strip().split()[0])
        except (AttributeError, ValueError, IndexError):
            raise ValueError(f"第 {n} 段时间格式有误。") from None
        t = "\n".join(x.strip() for x in lines[i + 1 :])
        if "-->" in t:
            raise ValueError(f"第 {n} 段疑似缺少分隔空行。")
        t = html.unescape(re.sub(r"<(?:/?[A-Za-z][^>]*|\d{2}:[^>]+)>|\{\\[^}]*\}", "", t)).strip()
        out.append(Cue(a, b, t, narration(t)))
    validate(out)
    return out


def validate(rows, duration=None):
    if not rows:
        raise ValueError("未读到有效字幕。")
    last = 0
    for i, c in enumerate(rows, 1):
        if c.start < last:
            raise ValueError(f"第 {i} 句与前句重叠或顺序有误，请调整时间轴。")
        if c.end <= c.start:
            raise ValueError(f"第 {i} 句结束时间须晚于开始时间。")
        if not c.text.strip() or not c.spoken.strip():
            raise ValueError(f"第 {i} 句缺少文字。")
        if duration is not None and c.end > duration:
            raise ValueError(f"第 {i} 句超出视频 {(c.end - duration) / 1000:.3f} 秒，请调整字幕。")
        last = c.end


def srt(rows):
    return (
        "\n\n".join(f"{i}\n{stamp(c.start)} --> {stamp(c.end)}\n{c.text}" for i, c in enumerate(rows, 1))
        + "\n"
    )


def editsfile(path):
    p = Path(path)
    return HOME / "edits" / (digest(str(p.resolve()).encode() + b"\0" + p.read_bytes()) + ".json")
