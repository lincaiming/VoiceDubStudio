"""Resolve one set of source files, retaining only edits for those exact subtitles."""

import os
from dataclasses import asdict, dataclass, field
from functools import cache
from pathlib import Path
from typing import NotRequired, TypedDict

from .i18n import tr
from .library import cache_file, checked_voice_id, existing
from .media import probe
from .paths import AUDIO, CAPTIONS, HOME, PREV, VIDEO, digest, output_folder, read_json, write_json
from .subtitles import Cue, checked_span, narration, parse_bytes, select_span, speech_error


class Job(TypedDict):
    action: str
    video: str
    rows: list[dict]
    options: dict[str, str]
    index: NotRequired[int]
    script_id: NotRequired[str]
    workspace: NotRequired[str]


class RenderResult(TypedDict):
    action: str
    path: str
    index: int
    start: int
    duration: int | None
    warnings: int
    count: int


def render_folder(job: Job) -> Path:
    opt = job["options"]
    folder = (
        output_folder(opt["folder"]) if job["action"] == "full" else PREV / checked_voice_id(opt["voice"])
    )
    folder.mkdir(parents=True, exist_ok=True)
    if not os.access(folder, os.W_OK):
        raise ValueError(tr("目录没有写权限，请更换输出目录。"))
    return folder


@dataclass
class Project:
    video: Path | None = None
    subtitle: Path | None = None
    info: dict | None = None
    rows: list[Cue] = field(default_factory=list)
    edits: Path | None = None
    changes: dict[str, str] = field(default_factory=dict)
    dirty: bool = False

    def edit(self, index, text, *, defer=False):
        row = self.rows[index]
        row.spoken = text.strip()
        if row.spoken == narration(row.text):
            self.changes.pop(str(index), None)
        else:
            self.changes[str(index)] = row.spoken
        self.dirty = True
        if not defer:
            self.flush_edits()

    def flush_edits(self):
        if self.dirty:
            write_json(self.edits, self.changes)
            self.dirty = False

    @property
    def script_id(self):
        return self.edits.stem if self.edits else str(self.video)

    def cue_state(self, index, options, voice, check=existing):
        cue = self.rows[index]
        if speech_error(cue, index + 1):
            return "invalid"
        if self.info and cue.end > self.info["ms"]:
            return "outside"
        if voice and check(cache_file(voice, options, cue, self.script_id, index)):
            return "cached"
        return "updated" if str(index) in self.changes else "new"

    def cue_states(self, options, voice):
        check = cache(existing)
        return [self.cue_state(i, options, voice, check) for i in range(len(self.rows))]

    def cached(self, action, options, index, voice):
        span = select_span(action, self.rows, self.info["ms"], index)
        # Only share checks within this scan. Resolve each line's retake before deduplicating.
        check = cache(existing)
        return action != "redo" and all(
            check(cache_file(voice, options, self.rows[i], self.script_id, i)) for i in span.indices
        )

    def job(self, action, options, index) -> Job:
        if not self.video or not self.rows:
            raise ValueError(tr("请先导入视频和字幕。"))
        checked_span(action, self.rows, self.info["ms"], index)
        return Job(
            action=action,
            video=str(self.video),
            script_id=self.script_id,
            index=index,
            rows=[asdict(c) for c in self.rows],
            options={k: options[k] for k in ("voice", "models", "size", "device", "folder", "mode")},
        )


def editsfile(path, raw):
    return HOME / "edits" / (digest(str(path.resolve()).encode() + b"\0" + raw) + ".json")


def select_files(paths, previous, restoring=False, choose_pair=None):
    """Resolve the pair and ask any episode question before starting background I/O."""
    if len(paths) == 1 and paths[0].is_dir():
        paths = [p for p in paths[0].iterdir() if p.is_file() and not p.name.startswith(".")]

    def one(extensions):
        items = [p for p in paths if p.suffix.lower() in extensions]
        if len(items) > 1:
            raise ValueError(tr("一次只能导入一个视频、一份字幕和一段参考录音。"))
        return items[0] if items else None

    video, sub, ref = one(VIDEO), one(CAPTIONS), one(AUDIO)
    if not video and not sub:
        if ref:
            return previous, ref
        raise ValueError(tr("一次请选择一个视频和一份 SRT 或 VTT 字幕。"))
    if not restoring and not video and previous.video and previous.subtitle and sub != previous.subtitle:
        # Never silently carry a complete episode into an unrelated subtitle import.
        if sub.with_suffix("") != previous.video.with_suffix(""):
            choice = choose_pair(previous.video, sub) if choose_pair else "new"
            if choice == "cancel":
                return previous, None
            if choice != "replace":
                previous = Project()
    if video and not sub and not previous.video and previous.subtitle:
        sub = previous.subtitle
    elif video and not sub and not restoring and (video != previous.video or not previous.subtitle):
        sub = next(
            (
                video.with_suffix(ext)
                for ext in (".srt", ".vtt", ".SRT", ".VTT")
                if video.with_suffix(ext).is_file()
            ),
            None,
        )
    else:
        sub = sub or previous.subtitle
    video = video or previous.video
    return Project(video, sub), ref


def load_project(project):
    """Populate a detached selection. Never modify the active project while loading."""
    sub = project.subtitle
    if project.video:
        project.info = probe(project.video)
    if sub:
        raw = sub.read_bytes()
        project.rows = parse_bytes(raw)
        project.edits = editsfile(sub, raw)
        edits = read_json(project.edits, {})
        if isinstance(edits, dict):
            for i, row in enumerate(project.rows):
                if isinstance(edits.get(str(i)), str):
                    row.spoken = edits[str(i)]
                    project.changes[str(i)] = row.spoken
    return project


def open_files(paths, previous, restoring=False, choose_pair=None):
    project, ref = select_files(paths, previous, restoring, choose_pair)
    if project is not previous:
        load_project(project)
    return project, ref
