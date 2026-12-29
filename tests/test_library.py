"""Voice profiles, clip identities and safe cleanup."""

import os
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.fixtures import RenderCase  # noqa: E402
from voicedub import library, paths, subtitles  # noqa: E402


class LibraryTests(RenderCase):
    def test_voice_storage(self):
        self.assertTrue(library.voicefile(self.v).exists())
        with self.assertRaises(ValueError):
            library.save_voice(self.root / "sample.wav", self.v["name"], "测试")
        with self.assertRaises(ValueError):
            library.save_voice(self.root / "sample.wav", "新名字", "")
        self.assertEqual(self.v["duration"], 4.0)

    def test_invalid_voice_is_isolated(self):
        voice = self.v
        bad = library.save_voice(self.root / "sample.wav", "异常", "测试")
        wav = library.voicefile(bad)
        for change in (
            dict(duration="4.00"),
            dict(duration=-1),
            dict(name=3),
            dict(text=None),
            dict(signature=[]),
            dict(duration=4.5),
        ):
            paths.write_json(wav.parent / "info.json", bad | change)
            invalid = []
            self.assertEqual(library.voices(invalid), [voice])
            self.assertEqual(invalid, [bad["id"]])
        paths.write_json(wav.parent / "info.json", bad)
        wav.write_bytes(wav.read_bytes()[:100])
        self.assertEqual(library.voices(), [voice])

    def test_cache_identity(self):
        key = library.cache_file(self.v, self.opt, self.rows[0])
        for change in [dict(spoken="新的读法"), dict(end=1100)]:
            cue = subtitles.Cue(**(asdict(self.rows[0]) | change))
            self.assertNotEqual(key, library.cache_file(self.v, self.opt, cue))
        self.assertNotEqual(key, library.cache_file(self.v, self.opt | dict(size="1.7B"), self.rows[0]))
        self.assertNotEqual(key, library.cache_file(self.v | dict(signature="new"), self.opt, self.rows[0]))
        truncated = self.root / "truncated.wav"
        truncated.write_bytes((self.root / "sample.wav").read_bytes()[:-1])
        self.assertFalse(library.existing(truncated))

    def test_cleaning_protects_exports_and_unrelated_files(self):
        voice = library.save_voice(self.root / "sample.wav", "清理测试", "测试")
        ident = voice["id"]
        cached = library.cache_file(voice, self.opt, self.rows[0])
        preview = paths.PREV / ident / "preview-0.6B.mp4"
        line = preview.parent / "line-0.6B-0.wav"
        for clip in (cached, preview, line):
            clip.parent.mkdir(parents=True, exist_ok=True)
            clip.touch()
        saved = []
        for folder in (cached.parent, preview.parent, library.voicefile(voice).parent):
            for name in ("成片.mp4", "成片.tsv", "recording.wav"):
                path = folder / name
                path.write_bytes(b"original")
                saved.append(path)
            with self.assertRaises(ValueError):
                paths.output_folder(folder)
            self.opt["folder"] = str(folder)
            with self.assertRaises(ValueError):
                self.render()
        if os.name != "nt":
            link = self.root / "linked-output"
            link.symlink_to(paths.CACHE, target_is_directory=True)
            with self.assertRaises(ValueError):
                paths.output_folder(link / "output")
        library.clear_cache()
        self.assertFalse(any(p.exists() for p in (cached, preview, line)))
        self.assertTrue(library.voicefile(voice).exists())
        library.delete_voice(voice)
        self.assertFalse(library.voicefile(voice).exists())
        self.assertTrue(all(p.read_bytes() == b"original" for p in saved))
