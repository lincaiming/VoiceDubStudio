"""Optional release check. Only accepts a fresh test home and a generated speech fixture."""

import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from voicedub import library, media, subtitles  # noqa: E402
from voicedub import paths as core  # noqa: E402
from voicedub.settings import DEFAULTS  # noqa: E402

assert core.BUNDLED and "DUBBING_HOME" in os.environ
assert not core.REFDIR.exists(), "Use a fresh test directory."
fixture = Path(sys.argv[1]).resolve()
models = core.HOME / "models"
worker = [core.worker_exe(), "-X", "utf8", "-B", "-u", str(core.ROOT / "worker.py")]
for source in ("hf", "ms"):
    try:
        subprocess.run(worker + ["download", str(models), "0.6B", source, "cpu"], check=True, timeout=480)
        break
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        if source == "ms":
            raise

core.init()
ref = library.save_voice(fixture, "合成测试音", "欢迎使用本地语音工作室。这是一段用来测试声音的示例。")
video = core.HOME / "测试画面.mp4"
media.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=320x240:d=4", "-c:v", "libx264", video])
options = DEFAULTS | dict(
    size="0.6B", source="offline", device="cpu", voice=ref["id"], models=str(models), folder=str(core.HOME)
)
job = core.HOME / "jobs/smoke.json"
core.write_json(
    job,
    dict(
        action="full",
        video=str(video),
        options=options,
        rows=[asdict(subtitles.Cue(250, 3550, "你好，欢迎使用。", "你好，欢迎使用。"))],
    ),
)
subprocess.run(worker + ["run", str(job)], check=True, timeout=360)
out = next(core.HOME.glob("*_配音.mp4"))
info = media.probe(out)
assert info["audio"] and abs(info["ms"] - 4000) < 90
audio = np.frombuffer(
    media.run(
        ["ffmpeg", "-v", "error", "-i", out, "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"]
    ),
    dtype="<i2",
)
assert np.std(audio[5000:55500]) > 50 and np.std(audio[:2600]) < 20 and np.std(audio[-3000:]) < 20
print("CPU inference, subtitle alignment and export passed", info)
