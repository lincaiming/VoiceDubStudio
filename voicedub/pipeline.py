"""Run one immutable job snapshot. This layer knows neither Qt nor the worker transport."""

import csv
import os
import tempfile
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path

from . import audio, media
from .i18n import STATUS, tr
from .library import cache_file, checked_voice_id, existing, voicefile, voices
from .models import model_name, model_path, ready
from .paths import BUNDLED, PREV, output_folder
from .subtitles import Cue, stamp, validate_for_speech


class Stopped(Exception):
    """A cooperative stop leaves finished cache entries reusable."""


@dataclass(frozen=True)
class Span:
    indices: range
    start: int
    end: int


def select_span(action, rows, duration, index=-1):
    if action in ("line", "redo"):
        if not 0 <= index < len(rows):
            raise ValueError(tr("请选择一条字幕。"))
        return Span(range(index, index + 1), rows[index].start, rows[index].end)
    if action == "full":
        return Span(range(len(rows)), 0, duration)
    if action != "preview":
        raise ValueError(tr("未知任务。"))
    start = max(0, rows[0].start - 500)
    count = sum(c.start < start + 15000 for c in rows)
    end = min(duration, max(start + 15000, rows[count - 1].end))
    return Span(range(count), start, end)


def checked_span(action, rows, duration, index=-1):
    if not rows:
        raise ValueError(tr("未读到有效字幕。"))
    span = select_span(action, rows, duration, index)
    validate_for_speech(rows, duration, span.indices)
    return span


def make_narrator(options, voice, notify):
    # The narrow interface is generate(list[Cue]) -> list[(samples, rate)].
    if BUNDLED:
        from .engine import activate

        activate(options["device"])
    from .qwen import Narrator

    folder = model_path(options["models"], options["size"])
    if not ready(folder):
        raise ValueError(tr("模型文件未就绪，请先下载所选模型。"))
    return Narrator(folder, voicefile(voice), voice["text"], options["device"], notify)


def synthesize(rows, paths, voice, opt, redo, synth, emit, abort, status):
    groups = {}
    for i, path in paths.items():
        groups.setdefault(path, []).append(i)
    todo = []
    done = 0
    for path, indices in groups.items():
        if redo or not existing(path):
            todo.append(indices[0])
        else:
            for i in indices:
                emit("cue", index=i, state="cached")
                done += 1
    if not todo:
        return
    abort()
    if synth is None:
        synth = make_narrator(opt, voice, status)
    batch = max(1, min(4, int(opt.get("batch", 3))))
    total = len(paths)
    pos = 0
    while pos < len(todo):
        abort()
        block = todo[pos : pos + batch]
        if any(rows[i].duration > 7500 for i in block):
            block = block[:1]
        for i in block:
            for j in groups[paths[i]]:
                emit("cue", index=j, state="running")
        status(tr("正在配音  ·  {n} / {total} 句", n=done, total=total), int(78 * done / total))
        try:
            waves = synth.generate([rows[i] for i in block])
            if len(waves) != len(block):
                raise ValueError(tr("语音模型返回的句数与请求不符。"))
        except Exception as exc:
            if len(block) > 1:
                batch = 1
                continue
            raise RuntimeError(tr("第 {n} 句合成失败。{reason}", n=block[0] + 1, reason=exc)) from exc
        for i, (x, rate) in zip(block, waves, strict=True):
            audio.write_clip(paths[i], x, rate)
            for j in groups[paths[i]]:
                emit("cue", index=j, state="generated")
                done += 1
        pos += len(block)
        abort()


def align(rows, paths, span, tmp, abort, emit, status):
    aligned, report = [], []
    for k, i in enumerate(span.indices):
        abort()
        c = rows[i]
        status(tr("正在对齐  ·  {n} / {total} 句", n=k + 1, total=len(paths)), 78 + int(10 * k / len(paths)))
        try:
            samples, sec, speed, note = audio.fit(audio.load_clip(paths[i]), c.duration)
        except Exception as exc:
            raise ValueError(tr("第 {n} 句对时失败。{reason}", n=i + 1, reason=exc)) from exc
        fitted = tmp / f"{i}.wav"
        audio.write_clip(fitted, samples, audio.RATE)
        emit("cue", index=i, state=note or "aligned", speed=round(speed, 2))
        report.append(
            [
                i + 1,
                stamp(c.start),
                stamp(c.end),
                round(sec, 3),
                round(speed, 3),
                tr(STATUS[note]) if note else "",
            ]
        )
        aligned.append((Cue(c.start - span.start, c.end - span.start, c.text, c.spoken), fitted))
    return aligned, report


def publish(tmp, folder, stem, report):
    """Reserve both destinations before committing either output. Never replace an earlier export."""
    with (tmp / "qc.tsv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow([tr(k) for k in ("序号", "开始", "结束", "原声秒数", "语速倍率", "复听建议")])
        writer.writerows(report)
    for n in range(1, 10000):
        name = stem[:65] + ("" if n == 1 else f"_{n:02}")
        dest = folder / (name + ".mp4")
        record = dest.with_suffix(".tsv")
        reserved = []
        try:
            for out in (dest, record):
                out.touch(exist_ok=False)
                reserved.append(out)
        except FileExistsError:
            for out in reserved:
                out.unlink(missing_ok=True)
            continue
        except OSError:
            for out in reserved:
                out.unlink(missing_ok=True)
            raise
        try:
            os.replace(tmp / "qc.tsv", record)
            os.replace(tmp / "video.mp4", dest)
        except OSError:
            for out in reserved:
                out.unlink(missing_ok=True)
            raise
        return dest
    raise RuntimeError(tr("输出目录中的同名文件太多，请更换目录。"))


def render_folder(job):
    opt = job["options"]
    folder = (
        output_folder(opt["folder"]) if job["action"] == "full" else PREV / checked_voice_id(opt["voice"])
    )
    folder.mkdir(parents=True, exist_ok=True)
    if not os.access(folder, os.W_OK):
        raise ValueError(tr("目录没有写权限，请更换输出目录。"))
    return folder


def _workspace(job, folder):
    if "workspace" not in job:
        return tempfile.TemporaryDirectory(prefix=".vds-", dir=folder)
    # GUI jobs use an empty, same-volume directory owned and cleaned up by TaskRunner.
    path = Path(job["workspace"]).resolve()
    if path.parent != folder.resolve() or not path.name.startswith(".vds-") or any(path.iterdir()):
        raise ValueError(tr("任务状态异常。"))
    return nullcontext(path)


def work(job, abort, synth=None, emit=lambda *args, **kw: None):
    def status(text, pct=-1):
        emit("status", text=text, pct=pct)

    opt = job["options"]
    action = job["action"]
    source = Path(job["video"]).resolve()
    info = media.probe(source)
    rows = [Cue(**d) for d in job["rows"]]
    span = checked_span(action, rows, info["ms"], job.get("index", -1))
    voice = next((v for v in voices() if v["id"] == opt["voice"]), None)
    if not voice:
        raise ValueError(tr("没有找到音色，请重新添加。"))
    model_name(opt["size"])  # Validate size before building any cache paths.
    folder = render_folder(job)
    script = job.get("script_id", str(source))
    paths = {i: cache_file(voice, opt, rows[i], script, i, action == "redo") for i in span.indices}
    next(iter(paths.values())).parent.mkdir(parents=True, exist_ok=True)
    synthesize(rows, paths, voice, opt, action == "redo", synth, emit, abort, status)
    with _workspace(job, folder) as wd:
        tmp = Path(wd)
        aligned, report = align(rows, paths, span, tmp, abort, emit, status)
        abort()
        if action in ("line", "redo"):
            dest = folder / f"line-{opt['size']}-{span.indices.start}.wav"
            os.replace(aligned[0][1], dest)
        else:
            status(tr("正在合并旁白"), 88)
            mix = tmp / "narration.wav"
            audio.mix(mix, aligned, span.end - span.start)
            status(tr("正在封装视频"), 89)
            media.video_export(
                source,
                tmp / "video.mp4",
                [c for c, _ in aligned],
                mix,
                opt["mode"],
                info,
                span.start,
                span.end - span.start,
                action == "preview",
                lambda p: status(tr("正在导出视频"), 89 + int(10 * p)),
                abort,
            )
            abort()
            if action == "preview":
                dest = folder / f"preview-{opt['size']}.mp4"
                os.replace(tmp / "video.mp4", dest)
            else:
                dest = publish(tmp, folder, source.stem + "_" + opt["size"] + "_配音", report)
        return dict(
            path=str(dest),
            action=action,
            index=span.indices.start,
            start=span.start,
            warnings=sum(bool(row[-1]) for row in report),
            count=len(report),
        )
