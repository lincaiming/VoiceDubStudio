"""SRT/VTT parsing, Chinese reading rules and timeline validation, in milliseconds."""

import html
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .i18n import tr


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
FULLWIDTH = str.maketrans("０１２３４５６７８９．－", "0123456789.-")


def _zh_4(whole, lead=False, zero=False):
    s = ""
    for i, n in enumerate(whole):
        k = len(whole) - i - 1
        if n == "0":
            zero = True
            continue
        if zero and (s or lead):
            s += "零"
        zero = False
        if not (k == 1 and n == "1" and not (s or lead)):
            s += DIGITS[int(n)]
        s += ("", "十", "百", "千")[k]
    return s


def zh_num(num, cardinal=False):
    parts = num.split(".")
    whole = parts[0]
    if whole.startswith("0") or len(whole) > (8 if cardinal else 4):
        s = "".join(DIGITS[int(n)] for n in whole)
    elif len(whole) > 4:
        high, low = whole[:-4], whole[-4:]
        s = _zh_4(high) + "万" + _zh_4(low, lead=True, zero=high[-1] == "0")
    else:
        s = _zh_4(whole)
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
    r"(?<![A-Za-z0-9_.])([±+\-−]?)((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(?:\s*("
    + "|".join(map(re.escape, UNITS))
    + r")(?![A-Za-z0-9²³°/]))?"
)
QUANTIFIERS = re.compile(
    r"\s*(?:米|毫米|厘米|公里|千米|次|秒|个|分钟|小时|天|月|日|段|条|组|台|人|元|块|万|亿|吨|克|千克|公斤|升|毫升|帧|瓦|倍|层)"
)


def _digits(number):
    return "".join(DIGITS[int(n)] for n in number)


def _date(m):
    year, month, day = m.groups()
    try:
        d = date(int(year), int(month), int(day))
    except ValueError:
        return m[0]
    return f"{_digits(year)}年{zh_num(str(d.month))}月{zh_num(str(d.day))}日"


def narration(text):
    text = "，".join(line.strip() for line in text.splitlines() if line.strip())
    text = re.sub(r"([。？！、，,.!?；：])，", r"\1", text)
    if not re.search("[一-鿿]", text):
        return text
    text = text.translate(FULLWIDTH)
    text = re.sub(r"(?<![A-Za-z0-9])(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)", _date, text)
    text = re.sub(
        r"(?<!\d)(0\d{2,3})-(\d{7,8})(?!\d)",
        lambda m: _digits(m[1]) + "，" + _digits(m[2]),
        text,
    )
    text = re.sub(r"(?<=\d)\s*[-–—~～]\s*(?=\d)", "到", text)

    def convert(m):
        sign, n, u = m.groups()
        if not u and m.end() < len(m.string) and m.string[m.end()].isascii() and m.string[m.end()].isalpha():
            return m[0]
        if (
            u in ("s", "m")
            and not sign
            and not m[0][-2].isspace()
            and re.search(r"[A-Za-z][ -]$", m.string[: m.start()])
        ):
            return m[0]
        after = m.string[m.end() :]
        if not u and not sign and re.fullmatch(r"\d{4}", n) and after.lstrip().startswith("年"):
            return _digits(n)
        cardinal = bool(u or "." in n or "," in n or QUANTIFIERS.match(after))
        word = zh_num(n.replace(",", ""), cardinal=cardinal)
        unit = UNITS.get(u, "")
        if (
            n == "2"
            and (
                unit in ("米", "秒", "毫米", "厘米", "公里")
                or re.match(r"\s*(?:米|毫米|厘米|公里|次|秒|个|分钟|段|条|组)", after)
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
            raise ValueError(tr("第 {n} 段缺少字幕起止时间。", n=n))
        try:
            begin, finish = lines[i].split("-->")
            a = timecode(begin.strip())
            b = timecode(finish.strip().split()[0])
        except (AttributeError, ValueError, IndexError):
            raise ValueError(tr("第 {n} 段时间格式有误。", n=n)) from None
        t = "\n".join(x.strip() for x in lines[i + 1 :])
        if "-->" in t:
            raise ValueError(tr("第 {n} 段疑似缺少分隔空行。", n=n))
        t = html.unescape(re.sub(r"<(?:/?[A-Za-z][^>]*|\d{2}:[^>]+)>|\{\\[^}]*\}", "", t)).strip()
        if not t:
            continue
        out.append(Cue(a, b, t, narration(t)))
    validate(out)
    return out


def validate(rows, duration=None, indices=None):
    if not rows:
        raise ValueError(tr("未读到有效字幕。"))
    last = 0
    for i, c in enumerate(rows, 1):
        if c.start < last:
            raise ValueError(tr("第 {i} 句与前句重叠或顺序有误，请调整时间轴。", i=i))
        if c.end <= c.start:
            raise ValueError(tr("第 {i} 句结束时间须晚于开始时间。", i=i))
        if not c.text.strip() or ((indices is None or i - 1 in indices) and not c.spoken.strip()):
            raise ValueError(tr("第 {i} 句缺少文字。", i=i))
        if duration is not None and c.end > duration and (indices is None or i - 1 in indices):
            raise ValueError(
                tr("第 {i} 句超出视频 {seconds:.3f} 秒，请调整字幕。", i=i, seconds=(c.end - duration) / 1000)
            )
        last = c.end


def srt(rows):
    return (
        "\n\n".join(f"{i}\n{stamp(c.start)} --> {stamp(c.end)}\n{c.text}" for i, c in enumerate(rows, 1))
        + "\n"
    )


def validate_for_speech(rows, duration, indices=None):
    validate(rows, duration, indices)
    for i, cue in enumerate(rows, 1):
        if indices is not None and i - 1 not in indices:
            continue
        if cue.duration < 100:
            raise ValueError(tr("第 {i} 句的时间不足 0.1 秒。", i=i))
        if len(cue.spoken) > 400:
            raise ValueError(tr("第 {i} 句超过 400 字，请拆成多条字幕。", i=i))
