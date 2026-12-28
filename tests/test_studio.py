"""Offline integration tests use generated tones and color bars only."""

import importlib
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

import numpy as np

# Bind to a private temporary data root before importing the application.
scratch = tempfile.TemporaryDirectory(prefix="vds-test-")
os.environ["DUBBING_HOME"] = scratch.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for _mod in ("voicedub.paths", "voicedub.library", "voicedub.engine", "voicedub.project", "voicedub.pipeline"):
    if _mod in sys.modules:
        importlib.reload(sys.modules[_mod])
from voicedub import audio as r  # noqa: E402
from voicedub import library, media, subtitles  # noqa: E402
from voicedub import paths as c  # noqa: E402
from voicedub import pipeline as w  # noqa: E402
from voicedub.models import model_path, ready  # noqa: E402

TEXT = """1
00:00:00,200 --> 00:00:01,080
<i>今天 23°C。</i>

2
00:00:01,380 --> 00:00:02,400
雨后的天空，
出现了彩虹。
"""


class Tone:
    def __init__(self):
        self.requests = []

    def generate(self, rows):
        self.requests.extend(x.spoken for x in rows)
        return [(np.sin(np.arange(18000) * 0.09) * 0.1, 24000) for x in rows]


def setUpModule():
    if c.HOME != Path(scratch.name).resolve():
        raise RuntimeError("Tests require isolated data storage.")
    c.init()
    p = c.HOME / "本地测试 [左] 甲.mp4"
    media.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x184040:s=360x640:r=25:d=2.8",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=2.8",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            p,
        ]
    )
    p.with_suffix(".srt").write_text(TEXT, encoding="utf-8-sig")
    r.write_clip(c.HOME / "sample.wav", np.sin(np.arange(4 * 24000) * 0.07) * 0.15, 24000)
    library.save_voice(c.HOME / "sample.wav", "本地测试", "这是测试。")


def tearDownModule():
    scratch.cleanup()


class StudioTests(unittest.TestCase):
    def setUp(self):
        from PyQt6.QtWidgets import QMessageBox

        guard = patch.object(
            QMessageBox,
            "exec",
            autospec=True,
            side_effect=lambda box: self.fail(f"Unexpected modal message box: {box.text()}"),
        )
        guard.start()
        self.addCleanup(guard.stop)
        self.video = c.HOME / "本地测试 [左] 甲.mp4"
        self.sub = self.video.with_suffix(".srt")
        self.rows = subtitles.parse(self.sub)
        self.v = library.voices()[0]
        self.opt = c.DEFAULTS | dict(voice=self.v["id"], folder=str(c.HOME / "输出"), device="cpu")
        self.job = dict(
            action="full",
            options=self.opt,
            index=0,
            video=str(self.video),
            rows=[asdict(x) for x in self.rows],
        )
        self.tone = Tone()

    def render(self, mode="keep", action="full"):
        self.opt["mode"] = mode
        self.job["action"] = action
        return Path(w.work(self.job, lambda: None, self.tone)["path"])

    def test_normalize(self):
        self.assertEqual(subtitles.narration("距离为 1.25 m，约 30%。"), "距离为一点二五米，约百分之三十。")
        self.assertEqual(
            subtitles.narration("温度 23°C，周期 51.2 μs。"), "温度二十三摄氏度，周期五十一点二微秒。"
        )
        self.assertEqual(subtitles.narration("长度是 2 米。"), "长度是两米。")
        self.assertEqual(subtitles.narration("第 2 次，1.08 秒。"), "第二次，一点零八秒。")
        self.assertEqual(subtitles.narration("海拔 10000 米，销量 25000 台。"), "海拔一万米，销量二万五千台。")
        self.assertEqual(subtitles.narration("共 20015 个，编号 10086。"), "共二万零一十五个，编号一零零八六。")
        self.assertEqual(
            subtitles.narration("买了 iPhone 15s 手机，面积 10m²。"), "买了 iPhone 15s 手机，面积 10m²。"
        )

    def test_formats(self):
        self.assertEqual(self.rows[0].text, "今天 23°C。")
        self.assertEqual(self.rows[1].spoken, "雨后的天空，出现了彩虹。")
        x = c.HOME / "caption.vtt"
        x.write_text(
            "WEBVTT\n\nNOTE test\n\nA\n01:02.150 --> 01:03.000 align:center\nHello!", encoding="utf-8"
        )
        self.assertEqual(subtitles.parse(x)[0].start, 62150)
        for codec in ["utf-16", "utf-8-sig", "gb18030"]:
            x.write_bytes(TEXT.encode(codec))
            self.assertEqual(subtitles.parse(x), self.rows)
        x.write_text(
            "1\n00:00:00,100 --> 00:00:00,500\n{\\an8}\n\n2\n00:00:00,600 --> 00:00:01,500\n有效字幕\n",
            encoding="utf-8",
        )
        parsed = subtitles.parse(x)
        self.assertEqual([cue.text for cue in parsed], ["有效字幕"])
        x.write_text("1\n00:00:00,100 --> 00:00:00,500\n<i> </i>\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            subtitles.parse(x)

    def test_narration_dates_decimals_and_grouped_numbers(self):
        cases = {
            "寿命12.5年": "寿命十二点五年",
            "平均0.25年": "平均零点二五年",
            "日期 2026-12-29": "日期二零二六年十二月二十九日",
            "电话 010-12345678": "电话零一零，一二三四五六七八",
            "价格12,345.60元": "价格一万二千三百四十五点六零元",
            "共 ２０２６ 年": "共二零二六年",
            "至少 １１００ 人": "至少一千一百人",
            "范围3-5米": "范围三到五米",
            "温度5°C-10°C": "温度五摄氏度到十摄氏度",
            "高度2m-5m": "高度两米到五米",
            "成绩提高了 5%-10%": "成绩提高了百分之五到百分之十",
            "共10-20%": "共百分之十到百分之二十",
            "约2.5％～5％": "约百分之二点五到百分之五",
            "电话400-888-8888": "电话四零零，八八八，八八八八",
            "客服 800-123-4567": "客服八零零，一二三，四五六七",
            "订单编号123-456-789": "订单编号一二三杠四五六杠七八九",
            "日期是2026-12-29 12:30:00": "日期是二零二六年十二月二十九日十二点三十分",
            "时间08:05:02": "时间八点零五分零二秒",
            "时间08:00": "时间八点整",
            "共降了-10%": "共降了负百分之十",
        }
        sub = c.HOME / "numbers.srt"
        for text, spoken in cases.items():
            with self.subTest(text=text):
                sub.write_text(f"1\n00:00:00,100 --> 00:00:01,500\n{text}\n", encoding="utf-8")
                cue = subtitles.parse(sub)[0]
                self.assertEqual((cue.text, cue.spoken), (text, spoken))

    def test_literal_subtitle_text_and_supported_markup(self):
        for raw, expected in (
            ("判断 a<b 且 c>d。声明 vector<int>，输入 <name>。", None),
            ("访问 https://x.test?a=2&copy=1 和 x &notin y", None),
            ("&notAName; &amp; &#x4e2d; &#25991;", "&notAName; & 中 文"),
            ("<i>文字</i> &lt;b&gt; <font color='red'>测试</font>", "文字 <b> 测试"),
            ("<v 小王><c.green>说</c><00:00:00.200>话</v>", "说话"),
        ):
            with self.subTest(raw=raw):
                data = f"1\n00:00:00,000 --> 00:00:01,000\n{raw}\n".encode()
                self.assertEqual(subtitles.parse_bytes(data)[0].text, expected or raw)

    def test_invalid_timing(self):
        with self.assertRaises(ValueError):
            subtitles.validate(self.rows, 2200)
        for start, end in [(1020, 1900), (1090, 1080)]:
            self.rows[1].start = start
            self.rows[1].end = end
            with self.assertRaises(ValueError):
                subtitles.validate(self.rows)
        with self.assertRaises(ValueError):
            subtitles.validate([])
        with self.assertRaises(ValueError):
            subtitles.validate([subtitles.Cue(0, 20, "abc", "")])

    def test_voice_storage(self):
        self.assertTrue(library.voicefile(self.v).exists())
        with self.assertRaises(ValueError):
            library.save_voice(c.HOME / "sample.wav", self.v["name"], "测试")
        with self.assertRaises(ValueError):
            library.save_voice(c.HOME / "sample.wav", "新名字", "")
        self.assertEqual(self.v["duration"], 4.0)

    def test_invalid_voice_is_isolated(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(library, "REFDIR", Path(directory)):
            voice = library.save_voice(c.HOME / "sample.wav", "可用", "正常")
            bad = library.save_voice(c.HOME / "sample.wav", "异常", "测试")
            wav = library.voicefile(bad)
            for change in (
                dict(duration="4.00"),
                dict(duration=-1),
                dict(name=3),
                dict(text=None),
                dict(signature=[]),
                dict(duration=4.5),
            ):
                c.write_json(wav.parent / "info.json", bad | change)
                invalid = []
                self.assertEqual(library.voices(invalid), [voice])
                self.assertEqual(invalid, [bad["id"]])
            c.write_json(wav.parent / "info.json", bad)
            wav.write_bytes(wav.read_bytes()[:100])
            self.assertEqual(library.voices(), [voice])

    def test_output_excludes_engine_installations(self):
        from voicedub.engine import engine_dir

        base = c.HOME / "custom"
        target = engine_dir("cpu", base)
        for path in (
            target,
            target / "output",
            base / (".vds-install-" + target.name),
            base / ".vds-downloads",
            base / "cuda-123456789abc",
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                c.output_folder(path)
        self.assertEqual(c.output_folder(base / "output"), base / "output")

    def test_cache_identity(self):
        key = library.cache_file(self.v, self.opt, self.rows[0])
        for change in [dict(spoken="新的读法"), dict(end=1100)]:
            cue = subtitles.Cue(**(asdict(self.rows[0]) | change))
            self.assertNotEqual(key, library.cache_file(self.v, self.opt, cue))
        self.assertNotEqual(key, library.cache_file(self.v, self.opt | dict(size="1.7B"), self.rows[0]))
        self.assertNotEqual(key, library.cache_file(self.v | dict(signature="new"), self.opt, self.rows[0]))
        truncated = c.HOME / "truncated.wav"
        truncated.write_bytes((c.HOME / "sample.wav").read_bytes()[:-1])
        self.assertFalse(library.existing(truncated))

    def test_cleaning_protects_exports_and_unrelated_files(self):
        voice = library.save_voice(c.HOME / "sample.wav", "清理测试", "测试")
        ident = voice["id"]
        cached = library.cache_file(voice, self.opt, self.rows[0])
        preview = c.PREV / ident / "preview-0.6B.mp4"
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
                c.output_folder(folder)
            self.opt["folder"] = str(folder)
            with self.assertRaises(ValueError):
                self.render()
        if os.name != "nt":
            link = c.HOME / "linked-output"
            link.symlink_to(c.CACHE, target_is_directory=True)
            with self.assertRaises(ValueError):
                c.output_folder(link / "output")
        library.clear_cache()
        self.assertFalse(any(p.exists() for p in (cached, preview, line)))
        self.assertTrue(library.voicefile(voice).exists())
        library.delete_voice(voice)
        self.assertFalse(library.voicefile(voice).exists())
        self.assertTrue(all(p.read_bytes() == b"original" for p in saved))

    def test_duplicate_lines_and_independent_retake(self):
        from voicedub.project import Project

        rows = [subtitles.Cue(t, t + 900, "重复", "重复") for t in (0, 1200)]
        project = Project(self.video, self.sub, dict(ms=2800), rows, c.HOME / "edits/duplicate.json")
        self.opt["mode"] = "keep"
        events = []

        def capture(event, **data):
            if event == "cue" and data["state"] == "generated":
                events.append(data["index"])

        w.work(project.job("full", self.opt, 0), lambda: None, self.tone, capture)
        self.assertEqual(events, [0, 1])
        self.assertEqual(self.tone.requests, ["重复"])
        shared = library.cache_file(self.v, self.opt, rows[0])
        before = shared.read_bytes()
        w.work(project.job("redo", self.opt, 0), lambda: None, self.tone)
        self.assertEqual(self.tone.requests, ["重复", "重复"])
        retake = library.cache_file(self.v, self.opt, rows[0], project.script_id, 0)
        self.assertNotEqual(shared, retake)
        self.assertTrue(library.existing(retake))
        self.assertEqual(shared.read_bytes(), before)
        self.assertEqual(shared, library.cache_file(self.v, self.opt, rows[1], project.script_id, 1))
        self.assertEqual(shared, library.cache_file(self.v, self.opt, rows[0], "another", 0))
        self.assertTrue(project.cached("full", self.opt, 0, self.v))
        self.assertFalse(project.cached("redo", self.opt, 0, self.v))
        with patch.object(w, "BUNDLED", True), patch("voicedub.engine.activate") as activate:
            w.work(project.job("full", self.opt, 0), lambda: None)
            activate.assert_not_called()

    def test_offline_cached_gui_skips_device_and_model(self):
        from studio import Window, app_create

        app = app_create()
        self.opt.update(source="offline", mode="keep")
        c.write_json(c.SETTINGS, self.opt)
        win = Window(restore=False)
        self.addCleanup(lambda app=app: win.close())
        sub = c.HOME / "offline.srt"
        sub.write_bytes(self.sub.read_bytes())
        win.import_paths([self.video, sub])
        win.opt["device"] = "cuda"
        win.project.edit(0, "离线缓存测试")
        win.project.edit(1, "尚未生成的句子")
        w.work(win.project.job("line", win.opt, 0), lambda: None, self.tone)
        with (
            patch.object(win.runner, "start") as launch,
            patch.object(win, "ensure_device", return_value=False) as device,
            patch("voicedub.resources.ready") as ready_check,
        ):
            win.start("line")
            self.assertEqual(launch.call_args.args[0], ("line",))
            device.assert_not_called()
            ready_check.assert_not_called()
            for action in ("redo", "preview", "full"):
                win.start(action)
            self.assertEqual(device.call_count, 3)
            launch.assert_called_once()

    def test_offline_worker_exports_entirely_from_cache(self):
        self.opt.update(mode="keep", source="offline", device="cuda")
        self.job["rows"][0]["spoken"] = "纯缓存导出"
        self.render()
        self.opt["folder"] = str(c.HOME / "cached-worker")
        job = c.HOME / "jobs/cached.json"
        c.write_json(job, self.job)
        output = subprocess.check_output(
            [c.worker_exe(), "-B", "-X", "utf8", str(c.ROOT / "worker.py"), "run", str(job)],
            cwd=c.ROOT,
            env=dict(os.environ, VDS_ENGINES=str(c.HOME / "missing-engine")),
            timeout=45,
        )
        self.assertIn(b'"event": "done"', output)
        self.assertEqual(output.count(b'"state": "cached"'), 2)
        out = next(Path(self.opt["folder"]).glob("*.mp4"))
        self.assertTrue(media.probe(out)["audio"])

    def test_size_selection(self):
        root = c.HOME / "models"
        x = model_path(root, "0.6B")
        y = model_path(x, "1.7B")
        self.assertNotEqual(x, y)
        self.assertEqual(y.parent, root)
        self.assertFalse(ready(y))
        with self.assertRaises(ValueError):
            model_path(root, "other")

    def test_offline_guard(self):
        code = 'from voicedub.offline import isolate;isolate();print("ready")'
        out = subprocess.check_output([sys.executable, "-c", code], cwd=c.ROOT)
        self.assertIn(b"ready", out)

    def test_pause_and_timing(self):
        a = np.sin(np.arange(48000) * 0.03).astype("float32")
        clip = np.r_[a, np.zeros(60000, "f"), a]
        aligned, seconds, speed, _ = r.fit(clip, 2250)
        self.assertLessEqual(len(aligned), 2250 * 48)
        self.assertLess(speed, 1.05)
        self.assertGreater(seconds, 3.1)
        with self.assertRaises(ValueError):
            r.fit(np.zeros(12000), 500)

    def test_audio_gaps(self):
        self.render("keep", "line")
        p = c.HOME / "test.wav"
        r.mix(p, [(self.rows[0], next(c.PREV.glob("*/line-*.wav")))], 2800)
        with wave.open(str(p)) as f:
            a = np.frombuffer(f.readframes(f.getnframes()), "<i2")
        self.assertFalse(a[: 200 * 48].any())
        self.assertTrue(a[200 * 48 : 1080 * 48].any())
        self.assertFalse(a[1080 * 48 :].any())
        self.assertEqual(len(a), 2800 * 48)

    def test_export_modes_and_no_overwrite(self):
        a = self.render("keep")
        b = self.render("keep")
        self.assertNotEqual(a, b)
        self.assertTrue(a.exists())
        self.assertTrue(a.with_suffix(".tsv").exists())

        def bits(p):
            return media.run(
                ["ffmpeg", "-v", "error", "-i", p, "-map", "0:v", "-c", "copy", "-f", "hash", "-"]
            )

        self.assertEqual(bits(a), bits(self.video))
        self.assertEqual(media.probe(a)["ms"], 2800)
        soft = self.render("soft")
        self.assertEqual(bits(soft), bits(a))
        self.assertIn(
            b"mov_text", media.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", soft])
        )
        burn = self.render("burn")
        raster = media.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-ss",
                "0.65",
                "-i",
                burn,
                "-frames:v",
                "1",
                "-pix_fmt",
                "gray",
                "-f",
                "rawvideo",
                "-",
            ]
        )
        self.assertGreater(max(raster), 180)
        self.assertEqual((media.probe(burn)["w"], media.probe(burn)["h"]), (360, 640))
        self.assertTrue(media._rotated({"side_data_list": [{"rotation": -90}]}))
        self.assertTrue(media._rotated({"tags": {"rotate": "270"}}))
        self.assertFalse(media._rotated({"tags": {"rotate": "180"}}))
        rotated = c.HOME / "rotated.mp4"
        try:
            media.run(["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", self.video, "-c", "copy", rotated])
        except RuntimeError:
            media.run(["ffmpeg", "-v", "error", "-i", self.video, "-c", "copy", "-metadata:s:v:0", "rotate=90", rotated])
        self.assertEqual((media.probe(rotated)["w"], media.probe(rotated)["h"]), (640, 360))

    def test_preview_redo_resume(self):
        self.render("keep", "preview")
        self.tone.requests.clear()
        self.render("keep", "line")
        self.assertEqual(self.tone.requests, [])
        self.render("keep", "redo")
        self.assertEqual(len(self.tone.requests), 1)

    def test_cancel(self):
        def abort():
            raise w.Stopped()

        with self.assertRaises(w.Stopped):
            w.work(self.job, abort, self.tone)

    def test_longer_export(self):
        # Cover a second silence after the last cue and a full loudness analysis window.
        video = c.HOME / "四秒 片段.mp4"
        media.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=480x270:r=30:d=4",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                video,
            ],
            timeout=30,
        )
        self.job["video"] = str(video)
        self.assertEqual(media.probe(self.render("keep"))["ms"], 4000)

    def test_encoder_can_cancel_before_first_progress(self):
        import time

        start = time.monotonic()

        def cancel():
            raise w.Stopped()

        with tempfile.TemporaryDirectory(dir=c.HOME) as tmp, self.assertRaises(w.Stopped):
            media._encode(
                [sys.executable, "-c", "import time;time.sleep(30)"], Path(tmp), 4000, lambda n: None, cancel
            )
        self.assertLess(time.monotonic() - start, 10)

    def test_windows_mono_aac_with_pauses(self):
        with patch.object(media, "WINDOWS", True):
            out = self.render("keep")
        buf = media.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                out,
                "-map",
                "0:a:0",
                "-ar",
                "16000",
                "-ac",
                "1",
                "-f",
                "s16le",
                "-",
            ],
            timeout=20,
        )
        samples = np.frombuffer(buf, dtype="<i2")
        self.assertLess(abs(len(samples) / 16000 - 2.8), 0.05)
        for cue in self.rows:
            self.assertGreater(np.std(samples[cue.start * 16 : cue.end * 16]), 100)
        self.assertLess(np.std(samples[:1800]), 20)

    def test_episode_choices(self):
        from voicedub.project import Project, open_files

        first, _ = open_files([self.video, self.sub], Project())
        sub = c.HOME / "第二集_旁白.srt"
        sub.write_bytes(self.sub.read_bytes())
        video = c.HOME / "第二集.mp4"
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

    def test_partial_validation(self):
        from voicedub.project import Project

        self.rows[1].end = 24000
        self.rows[1].start = 20000
        self.rows[1].spoken = ""
        project = Project(self.video, self.sub, dict(ms=6000), self.rows)
        for action in ("line", "redo", "preview"):
            job = project.job(action, self.opt, 0)
            reply = w.work(job, lambda: None, self.tone)
            self.assertTrue(Path(reply["path"]).exists())
        for action in ("full", "line"):
            with self.assertRaises(ValueError):
                project.job(action, self.opt, 1)
        self.rows[1].spoken = "第二句"
        project.job("line", self.opt, 0)
        with self.assertRaises(ValueError):
            project.job("full", self.opt, 0)

    def test_preflight_combines_same_disk(self):
        from voicedub.resources import download_prompt

        opt = self.opt | dict(engines=str(c.HOME / "engine"), models=str(c.HOME / "model"), size="0.6B")
        with patch("shutil.disk_usage") as usage:
            usage.return_value.free = 4_000_000_000
            for stage in ("setup", "download"):
                self.assertTrue(download_prompt(opt, (stage,))[1])
            self.assertFalse(download_prompt(opt, ("setup", "download"))[1])
            usage.return_value.free = 20_000_000_000
            message, ok = download_prompt(opt, ("setup", "download"))
            self.assertTrue(ok)
            self.assertIn(opt["models"], message)
            self.assertIn(opt["engines"], message)

    def test_guide_footer_and_cancel(self):
        from studio import Window, app_create
        from voicedub.ui.dialogs import Settings, VoiceDialog

        app = app_create()
        c.write_json(c.SETTINGS, self.opt)
        win = Window()
        self.addCleanup(lambda app=app: win.close())
        win.show()
        app.processEvents()
        self.assertTrue(win.timeline.guide.isVisible())
        win.import_paths([self.video, self.sub])
        self.assertFalse(win.timeline.guide.isVisible())
        for size in ((1093, 614), (912, 512)):
            win.resize(*size)
            app.processEvents()
            for b in (win.full, win.preview):
                self.assertTrue(b.visibleRegion().contains(b.rect().center()))
        win.timeline.cue_status(0, "fast", 1.34)
        win.completed(dict(action="full", path=str(self.video), start=0, warnings=1, count=2))
        for cls, fn in ((Settings, win.preferences), (VoiceDialog, win.voices_dialog)):
            with patch.object(cls, "exec", return_value=0):
                fn()
            self.assertEqual(win.last, "full")
            self.assertTrue(win.result.isEnabled())
            self.assertEqual(win.timeline.states[0], ("fast", 1.34))

    def test_recording_edges(self):
        from voicedub.recording import Recording, suggest

        for levels in (np.ones(299) * 900, np.zeros(700)):
            with self.assertRaises(ValueError):
                suggest(levels)
        levels = np.full(5000, 900.0)
        levels[2750:2800] = 0
        self.assertEqual(suggest(levels), (0, 2790))
        raw = np.full(98013, 900, dtype="<i2").tobytes()
        recording = Recording()
        self.addCleanup(recording.close)
        for chunk in (raw[:17], raw[17:6203], raw[6203:]):
            recording.append(chunk)
        _, (a, b) = recording.finish()
        self.assertEqual(recording.read(a, b), raw)

    def test_phone_editor(self):
        import io

        from PyQt6.QtCore import QEvent, QEventLoop, QPointF, Qt, QTimer
        from PyQt6.QtGui import QMouseEvent

        from studio import app_create
        from voicedub.ui import dialogs

        app = app_create()
        path = c.HOME / "录音.m4a"
        samples = np.zeros(8 * 24000)
        samples[24000:72000] = np.sin(np.arange(48000) * 0.09) * 0.22
        samples[96000:168000] = np.sin(np.arange(72000) * 0.13) * 0.17
        r.write_clip(path.with_suffix(".wav"), samples, 24000)
        media.run(["ffmpeg", "-v", "error", "-i", path.with_suffix(".wav"), "-ar", "44100", "-ac", "2", path])
        original = path.read_bytes()
        dialog = dialogs.VoiceDialog(None, "")
        dialog.new()
        dialog.show()
        app.processEvents()
        editor = dialog.clip
        loop = QEventLoop()
        dialog.use_file(path)
        editor.valid.connect(loop.quit)
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        w = editor.wave
        self.assertTrue(dialog.save.isEnabled(), editor.info.text())
        self.assertTrue(80 <= w.start <= 95 and 705 <= w.end <= 720)
        suggestion = w.start, w.end
        for kind, t in [(QEvent.Type.MouseButtonPress, 550), (QEvent.Type.MouseButtonRelease, 150)]:
            point = QPointF(w.x(t), 44)
            left = Qt.MouseButton.LeftButton
            app.sendEvent(w, QMouseEvent(kind, point, point, left, left, Qt.KeyboardModifier.NoModifier))
        self.assertAlmostEqual(editor.length.value(), 4, delta=0.05)
        editor.auto.click()
        self.assertEqual((w.start, w.end), suggestion)
        editor.length.setValue(2)
        self.assertFalse(dialog.save.isEnabled())
        editor.start.setValue(1.2)
        editor.length.setValue(5.3)
        editor.loop.setChecked(True)
        editor.play()
        self.assertEqual(editor.player.loops(), -1)
        with wave.open(io.BytesIO(bytes(editor.buffer.data())), "rb") as preview:
            pcm = preview.readframes(preview.getnframes())
        editor.stop()
        self.assertEqual(len(pcm), 530 * 480)
        self.assertEqual(pcm, editor.recording.read(120, 650))
        dialog.name.setText("录音测试")
        dialog.text.setPlainText("测试片段")
        with patch.object(dialogs, "msg", return_value=True):
            dialog.commit()
        voice = next(v for v in library.voices() if v["id"] == dialog.current)
        self.addCleanup(library.delete_voice, voice)
        with wave.open(str(library.voicefile(voice)), "rb") as saved:
            self.assertEqual(saved.readframes(saved.getnframes()), pcm)
        self.assertEqual(original, path.read_bytes())

    def test_trim_confirmation(self):
        from studio import app_create
        from voicedub.ui import dialogs

        app = app_create()
        dialog = dialogs.VoiceDialog(None, "")
        dialog.new()
        dialog.use_file(c.HOME / "sample.wav")
        dialog.text.setPlainText("完整原文")
        from PyQt6.QtCore import QEventLoop, QTimer

        loop = QEventLoop()
        dialog.clip.valid.connect(loop.quit)
        QTimer.singleShot(5000, loop.quit)
        if dialog.clip.process:
            loop.exec()
        self.assertTrue(dialog.save.isEnabled())
        dialog.clip.length.setValue(3)
        with patch.object(dialogs, "msg", return_value=False), patch.object(dialogs, "save_pcm") as save:
            dialog.commit()
            save.assert_not_called()
            self.assertEqual(dialog.text.toPlainText(), "完整原文")
        dialog.close()
        app.processEvents()

    def test_gui_roundtrip(self):
        from studio import Window, app_create
        from voicedub.ui.dialogs import Settings, VoiceDialog

        app = app_create()
        c.write_json(c.SETTINGS, self.opt)
        win = Window()
        win.show()
        app.processEvents()
        win.import_paths([self.video])
        app.processEvents()
        self.assertEqual(win.timeline.table.rowCount(), 2)
        if c.BUNDLED:
            # Verify Qt can really decode a frame, not only show the FFmpeg CLI poster.
            from PyQt6.QtCore import QEventLoop, QTimer
            from PyQt6.QtMultimedia import QMediaPlayer

            loop = QEventLoop()
            win.view.sink.videoFrameChanged.connect(lambda frame: loop.quit() if frame.isValid() else None)
            win.view.media.play()
            if not win.view.sink.videoFrame().isValid():
                QTimer.singleShot(9000, loop.quit)
                loop.exec()
            win.view.media.pause()
            self.assertEqual(win.view.media.error(), QMediaPlayer.Error.NoError)
            self.assertTrue(win.view.sink.videoFrame().isValid())
        win.sizes["1.7B"].click()
        self.assertEqual(win.opt["size"], "1.7B")
        win.timeline.words.setPlainText("第一句。")
        self.assertEqual(win.project.rows[0].text, "今天 23°C。")
        win.close()
        app.processEvents()
        win = Window()
        self.assertEqual(win.project.rows[0].spoken, "第一句。")
        self.assertEqual(win.opt["voice"], self.v["id"])
        self.assertEqual(win.opt["size"], "1.7B")
        fresh = Window(restore=False)
        self.assertIsNone(fresh.project.video)
        self.assertEqual(fresh.timeline.table.rowCount(), 0)
        fresh.close()
        d = VoiceDialog(win, self.v["id"])
        self.assertEqual(d.name.text(), self.v["name"])
        d.new()
        self.assertFalse(d.name.isReadOnly())
        d.close()
        settings = Settings(win, win.opt)
        self.assertEqual(settings.device.currentData(), "cpu")
        settings.close()
        win.close()
        app.processEvents()

    def test_theme_language_roundtrip(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QPalette

        from studio import Window, app_create
        from voicedub.i18n import LANGUAGES, set_language
        from voicedub.ui.dialogs import Settings, VoiceDialog
        from voicedub.ui.theme import THEMES, palette_for

        app = app_create()
        old_options = {k: v for k, v in self.opt.items() if k not in ("theme", "language", "engines")}
        c.write_json(c.SETTINGS, old_options)
        win = Window()
        self.addCleanup(set_language, "zh")
        win.show()
        win.resize(1020, 680)
        self.assertEqual((win.theme.currentData(), win.language.currentData()), ("dark", "zh"))
        self.assertEqual(win.opt["engines"], str(c.HOME / "engines"))
        sub = c.HOME / "Settings.srt"
        sub.write_text(
            "1\n00:00:00,010 --> 00:00:01,000\n设置\n\n2\n00:00:01,050 --> 00:00:02,300\n试听\n",
            encoding="utf-8",
        )
        win.import_paths([self.video, sub])
        timeline = win.timeline
        timeline.table.setCurrentCell(1, 2)
        timeline.words.setPlainText("设置")
        timeline.cue_status(1, "fast", 1.33)
        timeline.filter.setChecked(True)
        timeline.words.selectAll()
        win.voicelist.setItemText(win.voicelist.currentIndex(), "设置")
        source = win.view.media.source()
        saved = win.project.edits.read_bytes()
        for lang in LANGUAGES:
            win.language.setCurrentIndex(win.language.findData(lang))
            for name in THEMES:
                with self.subTest(theme=name, lang=lang):
                    win.theme.setCurrentIndex(win.theme.findData(name))
                    app.processEvents()
                    expected = palette_for(name, app.styleHints().colorScheme())
                    self.assertEqual(app.palette().color(QPalette.ColorRole.Window).name(), expected["bg"])
                    self.assertEqual(
                        timeline.table.item(1, 3).foreground().color().name(), expected["warning"]
                    )
                    self.assertEqual(
                        timeline.table.item(1, 3).text(), "Too fast" if lang == "en" else "语速偏快"
                    )
                    self.assertIn("1.33", timeline.table.item(1, 3).toolTip())
                    self.assertEqual(win.settings.text(), "Settings" if lang == "en" else "设置")
                    self.assertEqual(win.view.media.source(), source)
                    self.assertEqual(timeline.current, 1)
                    self.assertTrue(timeline.table.isRowHidden(0))
                    self.assertEqual(timeline.words.textCursor().selectedText(), "设置")
                    self.assertEqual(timeline.table.item(1, 2).text(), "试听")
                    self.assertEqual(win.voicelist.currentText(), "设置")
                    self.assertEqual(win.project.edits.read_bytes(), saved)
                    self.assertEqual(win.captions.currentData(), self.opt["mode"])
        self.assertEqual(
            palette_for("system", Qt.ColorScheme.Light), palette_for("light", Qt.ColorScheme.Light)
        )
        self.assertEqual(palette_for("system", Qt.ColorScheme.Dark), palette_for("dark", Qt.ColorScheme.Dark))
        for dialog, parameter, title in [
            (Settings, win.opt, "Dubbing settings"),
            (VoiceDialog, self.v["id"], "Voices"),
        ]:
            d = dialog(win, parameter)
            self.assertEqual(d.windowTitle(), title)
            d.close()
        win.theme.setCurrentIndex(win.theme.findData("atelier_porcelain"))
        win.close()
        restored = Window()
        self.assertEqual(
            (restored.theme.currentData(), restored.language.currentData()), ("atelier_porcelain", "en")
        )
        self.assertEqual(restored.project.rows[1].spoken, "设置")
        restored.close()
        app.processEvents()

    def test_resource_plan(self):
        from voicedub import resources

        options = self.opt | dict(source="ms")
        with (
            patch.object(resources, "BUNDLED", True),
            patch.object(resources.engine, "installed") as eng,
            patch.object(resources, "ready") as model,
        ):
            for installed in (False, True):
                for present in (False, True):
                    eng.return_value = installed
                    model.return_value = present
                    needed = (() if installed else ("setup",)) + (() if present else ("download",))
                    self.assertEqual(resources.plan(options, "download"), needed)
                    self.assertEqual(resources.plan(options, "full"), needed + ("full",))
                    if needed:
                        with self.assertRaises(ValueError):
                            resources.plan(options | dict(source="offline"), "line")
                    else:
                        self.assertEqual(resources.plan(options | dict(source="offline"), "line"), ("line",))
                    eng.assert_called_with(options["device"], options["engines"])

    def test_project_snapshot(self):
        from voicedub.project import Project, open_files

        sub = c.HOME / "snapshot.srt"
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
        self.assertIs(open_files([c.HOME / "sample.wav"], project)[0], project)
        with self.assertRaises(ValueError):
            open_files([self.sub, sub], project)

    def test_incremental_script_edits_and_flush(self):
        from voicedub.project import Project, open_files

        sub = c.HOME / "incremental.srt"
        sub.write_text(TEXT, encoding="utf-8")
        project, _ = open_files([sub], Project())
        project.edit(1, "已有修改")
        restored, _ = open_files([sub], Project())
        with patch("voicedub.project.narration", wraps=subtitles.narration) as narration:
            restored.edit(0, "输入中", defer=True)
            narration.assert_called_once_with(restored.rows[0].text)
        self.assertEqual(c.read_json(restored.edits), {"1": "已有修改"})
        restored.edit(0, "最终内容", defer=True)
        restored.flush_edits()
        self.assertEqual(c.read_json(restored.edits), {"0": "最终内容", "1": "已有修改"})
        restored.edit(0, project.rows[0].spoken)
        self.assertEqual(c.read_json(restored.edits), {"1": "已有修改"})

    def test_preview_bounds(self):
        cues = [subtitles.Cue(t, t + 1500, "语句", "语句") for t in (750, 15000, 16600)]
        span = w.select_span("preview", cues, 25000)
        self.assertEqual((list(span.indices), span.start, span.end), ([0, 1], 250, 16500))
        self.assertEqual(w.select_span("full", cues, 25000).end, 25000)
        with self.assertRaises(ValueError):
            w.select_span("line", cues, 25000, -1)
        with self.assertRaises(ValueError):
            w.select_span("other", cues, 25000)

    def test_language_catalog(self):
        import ast
        import re

        from voicedub.i18n import EN, set_language

        for file in [c.ROOT / "studio.py", c.ROOT / "worker.py", *(c.ROOT / "voicedub").rglob("*.py")]:
            if file.name in ("english.py", "paths.py"):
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
        self.addCleanup(set_language, "zh")
        set_language("en")
        with self.assertRaisesRegex(ValueError, "Line 1"):
            subtitles.validate([subtitles.Cue(0, 0, "设置", "设置")])
        self.assertEqual(subtitles.narration("长度是 2 米。"), "长度是两米。")

    def test_worker_kill_removes_only_this_jobs_workspace(self):
        from PyQt6.QtCore import QEventLoop, QTimer

        from studio import app_create
        from voicedub.ui.runner import TaskRunner

        app = app_create()
        worker = TaskRunner(app)
        # Hold the worker open long enough to kill it after it writes the first fitted clip.
        self.job["action"] = "preview"
        self.job["rows"] = [
            asdict(subtitles.Cue(i * 120, i * 120 + 120, "测试", "测试")) for i in range(20)
        ]
        cue = subtitles.Cue(**self.job["rows"][0])
        cached = library.cache_file(self.v, self.opt, cue)
        cached.parent.mkdir(exist_ok=True, parents=True)
        r.write_clip(cached, *self.tone.generate([cue])[0])
        folder = c.PREV / self.v["id"]
        other = folder / ".vds-not-this-job"
        other.mkdir(parents=True)
        (other / "0.wav").write_bytes(b"keep")
        loop = QEventLoop()
        interrupted = []

        def stop(index, state, speed):
            if index == 0 and speed and not interrupted:
                interrupted.extend(p for p in folder.glob(".vds-*") if p != other)
                worker.cancel()
                worker.process.kill()

        worker.cue.connect(stop)
        worker.cancelled.connect(loop.quit)
        worker.completed.connect(loop.quit)
        worker.failed.connect(loop.quit)
        QTimer.singleShot(25000, loop.quit)
        worker.start(["preview"], self.opt, self.job)
        loop.exec()
        self.assertFalse(worker.busy)
        self.assertEqual(len(interrupted), 1)
        self.assertFalse(interrupted[0].exists())
        self.assertEqual((other / "0.wav").read_bytes(), b"keep")
        self.assertTrue(library.existing(cached))

    def test_worker_error_language_and_cleanup(self):
        from PyQt6.QtCore import QEventLoop, QTimer

        from studio import app_create
        from voicedub.i18n import set_language
        from voicedub.ui.runner import TaskRunner

        app = app_create()
        self.addCleanup(set_language, "zh")
        set_language("en")
        worker = TaskRunner(app)
        errors = []
        loop = QEventLoop()
        worker.failed.connect(errors.append)
        worker.failed.connect(loop.quit)
        worker.completed.connect(loop.quit)
        timeout = QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        timeout.start(25000)
        worker.start(["run"], self.opt, {})
        jobfile = worker.jobfile
        self.assertTrue(jobfile.is_file())
        loop.exec()
        self.assertFalse(worker.busy)
        self.assertFalse(jobfile.exists())
        self.assertEqual(errors, ["Job file missing. Start dubbing again."])


if __name__ == "__main__":
    unittest.main()
