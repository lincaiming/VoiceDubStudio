"""Resolve one set of source files, retaining only edits for those exact subtitles."""

from dataclasses import asdict, dataclass, field
from pathlib import Path

from .i18n import tr
from .library import cache_file, existing
from .media import probe
from .paths import AUDIO, CAPTIONS, HOME, VIDEO, digest, read_json, write_json
from .pipeline import checked_span, select_span
from .subtitles import Cue, narration, parse_bytes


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

    def cached(self, action, options, index, voice):
        span = select_span(action, self.rows, self.info["ms"], index)
        return action != "redo" and all(
            existing(cache_file(voice, options, self.rows[i], self.script_id, i)) for i in span.indices
        )

    def job(self, action, options, index):
        if not self.video or not self.rows:
            raise ValueError(tr("请先导入视频和字幕。"))
        checked_span(action, self.rows, self.info["ms"], index)
        return dict(
            action=action,
            video=str(self.video),
            script_id=self.script_id,
            index=index,
            rows=[asdict(c) for c in self.rows],
            options={k: options[k] for k in ("voice", "models", "size", "device", "folder", "mode")},
        )


def editsfile(path, raw):
    return HOME / "edits" / (digest(str(path.resolve()).encode() + b"\0" + raw) + ".json")


def open_files(paths, previous, restoring=False, choose_pair=None):
    """Resolve everything before replacing the current project. A lone WAV only opens the library."""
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
    project = Project(video, sub, probe(video) if video else None)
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
    return project, ref
