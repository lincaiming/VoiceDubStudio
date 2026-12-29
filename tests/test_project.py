"""Episode pairing, script persistence and job snapshots."""

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.fixtures import TEXT, RenderCase  # noqa: E402
from voicedub import library, paths, subtitles  # noqa: E402
from voicedub.project import Project, open_files  # noqa: E402


class ProjectTests(RenderCase):
    def test_cache_checks_are_local_to_one_scan_and_respect_retakes(self):
        rows = [subtitles.Cue(i * 1000, i * 1000 + 900, "相同", "相同") for i in range(10)]
        project = Project(self.video, self.sub, dict(ms=10000), rows)
        shared = library.cache_file(self.v, self.opt, rows[0])
        shared.parent.mkdir(parents=True)
        shared.write_bytes((self.root / "sample.wav").read_bytes())
        take = library.cache_file(self.v, self.opt, rows[4], project.script_id, 4, True)
        take.write_bytes(shared.read_bytes())
        with patch("wave.open", wraps=library.wave.open) as reads:
            self.assertTrue(project.cached("full", self.opt, 0, self.v))
            self.assertEqual(reads.call_count, 2)
            reads.reset_mock()
            self.assertEqual(project.cue_states(self.opt, self.v), ["cached"] * len(rows))
            self.assertEqual(reads.call_count, 2)
        take.write_bytes(b"broken")
        self.assertFalse(project.cached("full", self.opt, 0, self.v))
        self.assertTrue(project.cached("line", self.opt, 3, self.v))
        shared.unlink()
        self.assertFalse(project.cached("line", self.opt, 3, self.v))

    def test_episode_choices(self):
        first, _ = open_files([self.video, self.sub], Project())
        sub = self.root / "第二集_旁白.srt"
        sub.write_bytes(self.sub.read_bytes())
        video = self.root / "第二集.mp4"
        video.write_bytes(self.video.read_bytes())
        video.with_suffix(".srt").write_bytes(self.sub.read_bytes())
        pending, _ = open_files([sub], first)
        self.assertIsNone(pending.video)
        with self.assertRaises(ValueError):
            pending.job("full", self.opt, 0)
        self.assertEqual(open_files([video], pending)[0].subtitle, sub)
        self.assertEqual(open_files([video, sub], first)[0].subtitle, sub)
        self.assertIs(open_files([sub], first, choose_pair=lambda *_: "cancel")[0], first)
        replaced, _ = open_files([sub], first, choose_pair=lambda *_: "replace")
        self.assertEqual((replaced.video, replaced.subtitle), (self.video, sub))

    def test_project_snapshot(self):
        sub = self.root / "snapshot.srt"
        sub.write_text(self.sub.read_text(encoding="utf-8-sig"), encoding="utf-8")
        project, _ = open_files([self.video, sub], Project())
        snap = project.job("preview", self.opt, 0)
        project.edit(0, "另一个读法")
        self.assertNotEqual(project.rows[0].spoken, snap["rows"][0]["spoken"])
        self.assertTrue(
            {"theme", "language", "source", "engines", "video", "subs"}.isdisjoint(snap["options"])
        )
        self.assertEqual(open_files([sub], project)[0].rows[0].spoken, "另一个读法")
        sub.write_text("1\n00:00:00,000 --> 00:00:01,000\n修订后的字幕\n", encoding="utf-8")
        self.assertEqual(open_files([sub], project)[0].rows[0].spoken, "修订后的字幕")
        self.assertIs(open_files([self.root / "sample.wav"], project)[0], project)
        with self.assertRaises(ValueError):
            open_files([self.sub, sub], project)

    def test_incremental_script_edits_and_flush(self):
        sub = self.root / "incremental.srt"
        sub.write_text(TEXT, encoding="utf-8")
        project, _ = open_files([sub], Project())
        project.edit(1, "已有修改")
        restored, _ = open_files([sub], Project())
        with patch("voicedub.project.narration", wraps=subtitles.narration) as narration:
            restored.edit(0, "输入中", defer=True)
            narration.assert_called_once_with(restored.rows[0].text)
        self.assertEqual(paths.read_json(restored.edits), {"1": "已有修改"})
        restored.edit(0, "最终内容", defer=True)
        restored.flush_edits()
        self.assertEqual(paths.read_json(restored.edits), {"0": "最终内容", "1": "已有修改"})
        restored.edit(0, project.rows[0].spoken)
        self.assertEqual(paths.read_json(restored.edits), {"1": "已有修改"})
