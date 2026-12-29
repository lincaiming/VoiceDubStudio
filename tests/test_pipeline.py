"""Rendering, retakes, cancellation and offline cache reuse."""

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.fixtures import RenderCase  # noqa: E402
from voicedub import library, media, paths, pipeline, subtitles  # noqa: E402


class PipelineTests(RenderCase):
    def test_publish_rolls_back_only_its_own_reservations(self):
        tmp = self.root / "work"
        tmp.mkdir()
        (tmp / "video.mp4").write_bytes(b"new")
        previous = self.root / "out.tsv"
        previous.write_bytes(b"keep")
        replace = os.replace

        def fail_video(src, dst):
            if src.name == "video.mp4":
                raise PermissionError("locked")
            replace(src, dst)

        with patch.object(os, "replace", fail_video), self.assertRaises(PermissionError):
            pipeline.publish(tmp, self.root, "out", [])
        self.assertEqual(list(self.root.glob("out*")), [previous])
        self.assertEqual(previous.read_bytes(), b"keep")

    def test_duplicate_lines_and_independent_retake(self):
        from voicedub.project import Project

        rows = [subtitles.Cue(t, t + 900, "重复", "重复") for t in (0, 1200)]
        project = Project(self.video, self.sub, dict(ms=2800), rows, self.root / "edits/duplicate.json")
        self.opt["mode"] = "keep"
        events = []

        def capture(event, **data):
            if event == "cue" and data["state"] == "generated":
                events.append(data["index"])

        result = pipeline.work(project.job("full", self.opt, 0), lambda: None, self.tone, capture)
        self.assertEqual(result["duration"], 2800)
        self.assertEqual(events, [0, 1])
        self.assertEqual(self.tone.requests, ["重复"])
        shared = library.cache_file(self.v, self.opt, rows[0])
        before = shared.read_bytes()
        pipeline.work(project.job("redo", self.opt, 0), lambda: None, self.tone)
        self.assertEqual(self.tone.requests, ["重复", "重复"])
        retake = library.cache_file(self.v, self.opt, rows[0], project.script_id, 0)
        self.assertNotEqual(shared, retake)
        self.assertTrue(library.existing(retake))
        self.assertEqual(shared.read_bytes(), before)
        self.assertEqual(shared, library.cache_file(self.v, self.opt, rows[1], project.script_id, 1))
        self.assertEqual(shared, library.cache_file(self.v, self.opt, rows[0], "another", 0))
        self.assertTrue(project.cached("full", self.opt, 0, self.v))
        self.assertFalse(project.cached("redo", self.opt, 0, self.v))
        with patch.object(pipeline, "BUNDLED", True), patch("voicedub.engine.activate") as activate:
            pipeline.work(project.job("full", self.opt, 0), lambda: None)
            activate.assert_not_called()

    def test_offline_worker_exports_entirely_from_cache(self):
        self.opt.update(mode="keep", source="offline", device="cuda")
        self.job["rows"][0]["spoken"] = "纯缓存导出"
        self.render()
        self.opt["folder"] = str(self.root / "cached-worker")
        job = self.root / "jobs/cached.json"
        paths.write_json(job, self.job)
        output = subprocess.check_output(
            [paths.worker_exe(), "-B", "-X", "utf8", str(paths.ROOT / "worker.py"), "run", str(job)],
            cwd=paths.ROOT,
            env=dict(os.environ, VDS_ENGINES=str(self.root / "missing-engine")),
            timeout=45,
        )
        self.assertIn(b'"event": "done"', output)
        self.assertEqual(output.count(b'"state": "cached"'), 2)
        out = next(Path(self.opt["folder"]).glob("*.mp4"))
        self.assertTrue(media.probe(out)["audio"])

    def test_preview_redo_resume(self):
        self.render("keep", "preview")
        self.tone.requests.clear()
        self.render("keep", "line")
        self.assertEqual(self.tone.requests, [])
        self.render("keep", "redo")
        self.assertEqual(len(self.tone.requests), 1)

    def test_cancel(self):
        def abort():
            raise pipeline.Stopped()

        with self.assertRaises(pipeline.Stopped):
            pipeline.work(self.job, abort, self.tone)

    def test_partial_validation(self):
        from voicedub.project import Project

        self.rows[1].end = 24000
        self.rows[1].start = 20000
        self.rows[1].spoken = ""
        project = Project(self.video, self.sub, dict(ms=6000), self.rows)
        for action in ("line", "redo", "preview"):
            job = project.job(action, self.opt, 0)
            reply = pipeline.work(job, lambda: None, self.tone)
            self.assertTrue(Path(reply["path"]).exists())
        for action in ("full", "line"):
            with self.assertRaises(ValueError):
                project.job(action, self.opt, 1)
        self.rows[1].spoken = "第二句"
        project.job("line", self.opt, 0)
        with self.assertRaises(ValueError):
            project.job("full", self.opt, 0)
