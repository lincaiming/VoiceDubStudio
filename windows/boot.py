"""Start the portable Windows GUI with app-local dependencies only."""

import ctypes
import os
import sys
import tempfile
import traceback
from pathlib import Path


def open_gui():
    root = Path(__file__).resolve().parent.parent
    runtime = root / "runtime"
    qt = runtime / "Lib/site-packages/PyQt6/Qt6"
    for name in (
        "media/ffmpeg.exe",
        "media/ffprobe.exe",
        "app/style.qss",
        "app/windows/engine.lock",
        "runtime/python.exe",
        "runtime/Lib/site-packages/PyQt6/Qt6/plugins/platforms/qwindows.dll",
    ):
        if not (root / name).is_file():
            raise FileNotFoundError("软件包缺少 " + name + "。请将整个 ZIP 重新解压。")
    os.environ.pop("QT_QPA_PLATFORM_PLUGIN_PATH", None)
    os.environ["QT_PLUGIN_PATH"] = str(qt / "plugins")
    os.environ["QT_MEDIA_BACKEND"] = "ffmpeg"
    os.environ["PATH"] = os.pathsep.join([str(runtime), str(root / "media"), os.environ.get("PATH", "")])
    if sys.getwindowsversion().build < 17763:
        raise RuntimeError("需要 Windows 10 1809 或更新的 64 位系统。")
    if sys.argv[1:] == ["--smoke-test"]:
        with tempfile.TemporaryDirectory(prefix="vds-") as temp:
            os.environ["DUBBING_HOME"] = temp
            import studio
            from core import BUNDLED, run
            from win_engine import download_mb

            app = studio.app_create()
            win = studio.Window()
            win.show()
            app.processEvents()
            assert BUNDLED and win.isVisible() and not win.busy and win.table.rowCount() == 0
            assert 0 < download_mb("cpu") < download_mb("cuda")
            win.sizes["1.7B"].click()
            assert win.opt["size"] == "1.7B"
            for exe in ("ffmpeg", "ffprobe"):
                assert b"version" in run([exe, "-version"], timeout=15)
            win.close()
            app.processEvents()
        return
    import studio

    studio.main()


if __name__ == "__main__":
    try:
        open_gui()
    except Exception as exc:
        details = traceback.format_exc()
        message = "启动失败。请完整解压软件包。\n\n" + str(exc)[:320]
        try:
            path = Path(os.getenv("LOCALAPPDATA", Path.home())) / "VoiceDubStudio/startup.log"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(details, encoding="utf-8")
            message += "\n\n详细信息见 " + str(path)
        except OSError:
            pass
        if sys.argv[1:] != ["--smoke-test"]:
            ctypes.windll.user32.MessageBoxW(None, message, "VoiceDubStudio", 0x10)
        sys.exit(2)
