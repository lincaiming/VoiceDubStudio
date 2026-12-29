"""Translation catalog and language switching."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from voicedub import paths, subtitles  # noqa: E402


class LanguageTests(unittest.TestCase):
    def test_language_catalog(self):
        import ast
        import re

        from voicedub.i18n import EN, language, set_language

        for file in [
            paths.ROOT / "studio.py",
            paths.ROOT / "worker.py",
            *(paths.ROOT / "voicedub").rglob("*.py"),
        ]:
            if file.name in ("english.py", "paths.py", "settings.py"):
                continue
            tree = ast.parse(file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if file.name == "subtitles.py" and not (
                    isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr"
                ):
                    continue
                if file.name == "subtitles.py":
                    node = node.args[0]
                if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                    continue
                key = node.value
                if key not in ("简体中文", "_配音") and re.search("[一-龥]", key):
                    self.assertIn(key, EN, (file.name, node.lineno, key))
        for source, en in EN.items():
            self.assertNotRegex(en, "[一-龥]")
            self.assertCountEqual(re.findall(r"{.*?}|%.2f", source), re.findall(r"{.*?}|%.2f", en))
        self.addCleanup(set_language, language())
        set_language("en")
        with self.assertRaisesRegex(ValueError, "Line 1"):
            subtitles.validate([subtitles.Cue(0, 0, "设置", "设置")])
        self.assertEqual(subtitles.narration("长度是 2 米。"), "长度是两米。")
