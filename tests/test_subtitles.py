"""Caption parsing, Mandarin readings and time windows."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.fixtures import TEXT  # noqa: E402
from voicedub import subtitles  # noqa: E402


class SubtitleTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.rows = subtitles.parse_bytes(TEXT.encode())

    def test_normalize(self):
        self.assertEqual(subtitles.narration("距离为 1.25 m，约 30%。"), "距离为一点二五米，约百分之三十。")
        self.assertEqual(
            subtitles.narration("温度 23°C，周期 51.2 μs。"), "温度二十三摄氏度，周期五十一点二微秒。"
        )
        self.assertEqual(subtitles.narration("长度是 2 米。"), "长度是两米。")
        self.assertEqual(subtitles.narration("第 2 次，1.08 秒。"), "第二次，一点零八秒。")
        self.assertEqual(
            subtitles.narration("海拔 10000 米，销量 25000 台。"), "海拔一万米，销量二万五千台。"
        )
        self.assertEqual(
            subtitles.narration("共 20015 个，编号 10086。"), "共二万零一十五个，编号一零零八六。"
        )
        self.assertEqual(
            subtitles.narration("买了 iPhone 15s 手机，面积 10m²。"), "买了 iPhone 15s 手机，面积 10m²。"
        )

    def test_formats(self):
        self.assertEqual(self.rows[0].text, "今天 23°C。")
        self.assertEqual(self.rows[1].spoken, "雨后的天空，出现了彩虹。")
        x = self.root / "caption.vtt"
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
        sub = self.root / "numbers.srt"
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

    def test_preview_bounds(self):
        cues = [subtitles.Cue(t, t + 1500, "语句", "语句") for t in (750, 15000, 16600)]
        span = subtitles.select_span("preview", cues, 25000)
        self.assertEqual((list(span.indices), span.start, span.end), ([0, 1], 250, 16500))
        self.assertEqual(subtitles.select_span("full", cues, 25000).end, 25000)
        with self.assertRaises(ValueError):
            subtitles.select_span("line", cues, 25000, -1)
        with self.assertRaises(ValueError):
            subtitles.select_span("other", cues, 25000)
