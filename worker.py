"""One model download or one offline rendering task per process."""

import csv
import json
import os
import sys
import tempfile
import traceback
import wave
from pathlib import Path

from core import (
    BUNDLED,
    CACHE,
    PREV,
    Cue,
    digest,
    init,
    probe,
    read_json,
    stamp,
    validate,
    voicefile,
    voices,
)
from voicesynth import Narrator, ensure_model, model_path, ready

os.umask(0o077)
os.environ.update(HF_HUB_DISABLE_TELEMETRY="1", GRADIO_ANALYTICS_ENABLED="False", DO_NOT_TRACK="1")


class Stopped(Exception):
    pass


def emit(event, **data):
    print("@@VDS " + json.dumps(dict(event=event, **data), ensure_ascii=False), flush=True)


def status(msg, pct=-1):
    emit("status", text=msg, pct=pct)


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


def target_path(folder, stem):
    stem = stem[:65]
    for n in range(1, 10000):
        name = stem + ("" if n == 1 else f"_{n:02}")
        out = folder / (name + ".mp4")
        if not out.exists() and not out.with_suffix(".tsv").exists():
            return out
    raise RuntimeError("输出目录中的同名文件太多，请更换目录。")


def work(job, abort, synth=None):
    import render as r

    opt = job["options"]
    action = job["action"]
    source = Path(job["video"]).resolve()
    if action not in ("line", "redo", "preview", "full"):
        raise ValueError("未知任务。")
    rows = [Cue(**d) for d in job["rows"]]
    info = probe(source)
    validate(rows, info["ms"])
    voice = next((x for x in voices() if x["id"] == opt["voice"]), None)
    if not voice:
        raise ValueError("没有找到音色，请重新添加。")
    single = action in ("line", "redo")
    preview = action == "preview"
    begin = 0
    end = info["ms"]
    ids = list(range(len(rows)))
    if preview:
        begin = max(0, rows[0].start - 500)
        ids = [i for i, c in enumerate(rows) if c.start < begin + 15000]
        end = min(info["ms"], max(begin + 15000, rows[ids[-1]].end))
    elif single:
        ids = [int(job["index"])]
        if not 0 <= ids[0] < len(rows):
            raise ValueError("请选择一条字幕。")
    folder = Path(opt["folder"]).expanduser().resolve() if action == "full" else PREV / voice["id"]
    folder.mkdir(parents=True, exist_ok=True)
    if not os.access(folder, os.W_OK):
        raise ValueError("目录没有写权限，请更换输出目录。")
    paths = {i: cache_file(voice, opt, rows[i]) for i in ids}
    paths[ids[0]].parent.mkdir(parents=True, exist_ok=True)
    todo = [i for i, p in paths.items() if action == "redo" or not existing(p)]
    total = len(ids)
    done = total - len(todo)
    for i in ids:
        if i not in todo:
            emit("cue", index=i, state="已缓存")
    if todo and synth is None:
        folder_m = model_path(opt["models"], opt["size"])
        if not ready(folder_m):
            raise ValueError("模型文件未就绪，请先下载所选模型。")
        synth = Narrator(folder_m, voicefile(voice), voice["text"], opt["device"], status)
    abort()
    # Batch nearby short narration cues. Long cues get their own generation budget.
    batch = int(opt.get("batch", 3))
    while todo:
        abort()
        count = 1
        while count < min(4, batch, len(todo)) and max(rows[x].duration for x in todo[: count + 1]) <= 7500:
            count += 1
        block = todo[:count]
        for i in block:
            emit("cue", index=i, state="合成中")
        status("正在配音  ·  %s / %s 句" % (done, total), int(78 * done / total))
        try:
            audio = synth.generate([rows[i] for i in block])
        except Exception as exc:
            if count > 1:
                batch = 1
                continue
            raise RuntimeError(f"第 {block[0] + 1} 句合成失败。{exc}") from exc
        for i, (x, rate) in zip(block, audio, strict=True):
            r.write_clip(paths[i], x, rate)
            emit("cue", index=i, state="已生成")
            done += 1
        todo = todo[count:]
        abort()
    with tempfile.TemporaryDirectory(prefix=".vds-", dir=folder) as wd:
        tmp = Path(wd)
        aligned = []
        report = []
        for k, i in enumerate(ids):
            abort()
            c = rows[i]
            status(f"正在对齐  ·  {k + 1} / {total} 句", 78 + int(10 * k / total))
            try:
                a, sec, speed, note = r.fit(r.load_clip(paths[i]), c.duration)
            except Exception as exc:
                raise ValueError(f"第 {i + 1} 句对时失败。{exc}") from exc
            fitted = tmp / f"{i}.wav"
            r.write_clip(fitted, a, r.RATE)
            emit("cue", index=i, state=note or "已对齐", speed=round(speed, 2))
            report.append([i + 1, stamp(c.start), stamp(c.end), round(sec, 3), round(speed, 3), note])
            if single:
                dst = folder / f"line-{opt['size']}-{i}.wav"
                os.replace(fitted, dst)
                return dict(path=str(dst), warnings=int(bool(note)), action=action, start=c.start, count=1)
            aligned.append((Cue(c.start - begin, c.end - begin, c.text, c.spoken), fitted))
        abort()
        status("正在合并旁白", 88)
        mix = tmp / "narration.wav"
        r.mix(mix, aligned, end - begin)
        status("正在封装视频", 89)
        r.video_export(
            source,
            tmp / "video.mp4",
            [c for c, _ in aligned],
            mix,
            opt["mode"],
            info,
            begin,
            end - begin,
            preview,
            lambda p: status("正在导出视频", 89 + int(10 * p)),
            abort,
        )
        abort()
        if preview:
            dest = folder / f"preview-{opt['size']}.mp4"
        else:
            dest = target_path(folder, source.stem + "_" + opt["size"] + "_配音")
            with (tmp / "qc.tsv").open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f, delimiter="\t")
                w.writerow(["序号", "开始", "结束", "原声秒数", "语速倍率", "复听建议"])
                w.writerows(report)
            # Reserve both filenames exclusively. Do not overwrite previous exports.
            reserved = []
            try:
                for out in (dest, dest.with_suffix(".tsv")):
                    out.touch(exist_ok=False)
                    reserved.append(out)
                os.replace(tmp / "qc.tsv", dest.with_suffix(".tsv"))
                os.replace(tmp / "video.mp4", dest)
            except Exception:
                for item in reserved:
                    item.unlink(missing_ok=True)
                raise
        if preview:
            os.replace(tmp / "video.mp4", dest)
        return dict(
            path=str(dest), action=action, start=begin, warnings=sum(bool(x[-1]) for x in report), count=total
        )


def main():
    if BUNDLED:
        from portable_engine import activate, prepare

        if sys.argv[1] == "setup":
            path = prepare(sys.argv[2], status)
            emit("done", action="setup", path=str(path))
            return
        if sys.argv[1] == "download":
            activate(sys.argv[5])
    if sys.argv[1] == "download":
        path = ensure_model(*sys.argv[2:5], status)
        emit("done", action="download", path=str(path))
        return
    from offline import isolate

    isolate()
    init()
    p = Path(sys.argv[2])

    def abort():
        if p.with_suffix(".cancel").exists():
            raise Stopped()

    job = read_json(p)
    if not job:
        raise ValueError("缺少任务文件，请重新启动配音。")
    abort()
    if BUNDLED:
        activate(job["options"]["device"])
    result = work(job, abort)
    emit("done", **result)


if __name__ == "__main__":
    try:
        main()
    except Stopped:
        emit("stopped")
    except Exception as e:
        traceback.print_exc()
        emit("error", text=str(e) or type(e).__name__)
        sys.exit(1)
