"""Process-local FFmpeg commands, media probing and MP4 export."""

import json
import subprocess as sp
import time
import unicodedata
from fractions import Fraction
from pathlib import Path

from .i18n import tr
from .paths import BUNDLED, FONT, NO_CONSOLE, ROOT, WINDOWS, executable
from .subtitles import srt


def run(cmd, **kwargs):
    r = sp.run(
        [executable(str(cmd[0])), *map(str, cmd[1:])],
        creationflags=NO_CONSOLE,
        stdin=sp.DEVNULL if "input" not in kwargs else None,
        stdout=sp.PIPE,
        stderr=sp.PIPE,
        **kwargs,
    )
    if r.returncode:
        raise RuntimeError(r.stderr.decode("utf-8", "replace").strip()[-700:] or tr("媒体处理失败"))
    return r.stdout


def _rotated(vs):
    values = [s.get("rotation", 0) for s in vs.get("side_data_list", [])]
    if "rotate" in vs.get("tags", {}):
        values.append(vs["tags"]["rotate"])
    for val in values:
        try:
            if abs(round(float(val))) % 180 == 90:
                return True
        except (TypeError, ValueError):
            pass
    return False


def _rate(value):
    return Fraction(value) if value and value != "0/0" else 0


def _packet_times(path, start=None, count=8192):
    # FFprobe 7.0.2 can return no packets for an open-ended "<start>%" interval.
    interval = [] if start is None else ["-read_intervals", f"{start:.6f}%+#{count}"]
    packets = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "V:0",
            *interval,
            "-show_entries",
            "packet=pts_time,duration_time,flags",
            "-of",
            "csv=p=0",
            Path(path).resolve(),
        ],
        timeout=15,
    )
    for line in packets.splitlines():
        parts = line.split(b",", 3)
        if len(parts) >= 3 and parts[0] != b"N/A" and b"D" not in parts[2]:
            yield float(parts[0]), float(parts[1]) if parts[1] != b"N/A" else 0


def _video_end(path, video, container, fps):
    """Check presentation timestamps: stream.duration can omit a long final VFR hold."""
    origin = float(container.get("start_time", 0))
    end = 0
    if video.get("duration", "N/A") != "N/A":
        end = float(video.get("start_time", origin)) + float(video["duration"])
    else:
        # FFmpeg writes the end timestamp in Matroska's per-stream DURATION tag.
        try:
            h, m, s = video["tags"]["DURATION"].split(":")
            end = int(h) * 3600 + int(m) * 60 + float(s)
        except (KeyError, ValueError):
            pass
    # Seek close to the end instead of scanning a long movie. Audio may outlast the video.
    hint = end or origin + float(container.get("duration", 0))
    start = max(origin, hint - 2) if hint > origin else None
    last = max(_packet_times(path, start), default=None)
    if last is None and not end and start is not None:
        last = max(_packet_times(path), default=None)
    if last is None:
        return end
    pts, length = last
    return max(end, pts + (length or 1 / (fps or 25)))


def probe(path):
    obj = json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_format",
                "-show_streams",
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
        raise ValueError(tr("找不到可播放的视频轨道。"))
    container = obj.get("format", {})
    origin = float(container.get("start_time", 0))
    start = round((float(vs.get("start_time", origin)) - origin) * 1000)
    avg = _rate(vs.get("avg_frame_rate"))
    rate = _rate(vs.get("r_frame_rate"))
    # Nominal rates on VFR captures can be the timebase (e.g. 1000 Hz).
    render_rate = rate if avg <= rate <= 120 else avg
    ms = round((_video_end(path, vs, container, avg or rate) - origin) * 1000)
    if ms <= max(0, start):
        raise ValueError(tr("无法识别视频时长。"))
    w, h = vs["width"], vs["height"]
    if _rotated(vs):
        w, h = h, w
    audio = next((s for s in obj["streams"] if s["codec_type"] == "audio"), {})
    audio_start = round((float(audio.get("start_time", origin)) - origin) * 1000)
    return dict(
        ms=ms,
        origin=origin,
        video_start=start,
        w=w,
        h=h,
        codec=vs["codec_name"],
        fps=round(float(avg or rate), 3),
        render_rate=str(render_rate if render_rate >= 10 else 25),
        audio=bool(audio),
        audio_start=audio_start,
        audio_end=audio_start + round(float(audio.get("duration", 0)) * 1000),
    )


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
        reason = (
            tr("导出进度停滞，已停止 FFmpeg。")
            if expired
            else tr("FFmpeg 退出码 {code}。", code=p.returncode)
        )
        detail = log.read_text(encoding="utf-8", errors="replace")[-650:]
        raise RuntimeError(reason + "\n" + detail)
    progress(1.0)


def video_export(src, dst, rows, mixpath, mode, info, start, ms, preview, progress, abort):
    """Assemble in an empty work directory: subtitle filenames never enter a filter expression."""
    if mode not in ("burn", "keep", "soft"):
        raise ValueError(tr("请选择字幕显示方式。"))
    tmp = mixpath.parent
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
        # A keyframe's DTS can precede a long hold even though its picture belongs after the cut.
        # Seek back until the decoder includes the picture visible at the preview start.
        target = start / 1000
        preroll = 1
        while target > preroll:
            seek = target - preroll
            first = next(_packet_times(src, seek + info["origin"], 1), None)
            if first and first[0] <= target + info["origin"]:
                cmd += ["-ss", f"{seek:.3f}", "-noaccurate_seek"]
                break
            preroll *= 2
        cmd += ["-itsoffset", f"{-min(target, preroll):.3f}"]
    cmd += ["-i", str(src.resolve()), "-i", str(mixpath.resolve())]
    if mode == "soft":
        # Use SRT for timestamps only. Break literal ASS escapes such as \N with invisible resets.
        plain = srt(rows).replace("\\", r"{\r}\{\r}")
        (tmp / "track.srt").write_text(plain, encoding="utf-8")
        cmd += ["-c:s", "text", "-keep_ass_markup", "1", "-i", "track.srt"]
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
    copy = mode in ("keep", "soft") and not preview and info["codec"] in ("h264", "hevc")
    if copy:
        cmd += ["-c:v", "copy"]
    else:
        filters = ["pad=ceil(iw/2)*2:ceil(ih/2)*2"]
        if start or mode == "burn" or info["video_start"] > start:
            # Fill holds before drawing text so cues inside a VFR gap have frames to render on.
            filters.append(f"fps={info['render_rate']}:start_time=0")
        if mode == "burn":
            (tmp / "track.ass").write_text(burn_ass(rows, info), encoding="utf-8")
            if BUNDLED and not WINDOWS:
                # Keep arbitrary user paths out of the FFmpeg filter expression.
                (tmp / "fonts").symlink_to(ROOT.parent / "fonts", target_is_directory=True)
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
    tolerance = max(90, round(1100 / max(1, result["fps"])))
    if (
        not result["audio"]
        or abs(result["video_start"] - (info["video_start"] if copy else 0)) > tolerance
        or abs(result["ms"] - ms) > tolerance
        or abs(result["audio_start"]) > 90
        or abs(result["audio_end"] - ms) > 90
    ):
        raise ValueError(tr("导出的音轨或画面时长异常，已保留原视频。"))
