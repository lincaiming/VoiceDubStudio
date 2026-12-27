"""Start the portable application with its own Python, Qt plugins and media tools."""

import ctypes
import os
import sys
import tempfile
import traceback
from pathlib import Path


def open_gui():
    root = Path(__file__).resolve().parent.parent
    runtime = root / "runtime"
    windows = os.name == "nt"
    smoke = sys.argv[1:] == ["--smoke-test"]
    if smoke:
        sandbox = tempfile.TemporaryDirectory(prefix="vds-")
        os.environ["DUBBING_HOME"] = sandbox.name
    sys.path.insert(0, str(root / "app"))
    from core import BUNDLED, executable, worker_exe

    if not BUNDLED:
        raise RuntimeError("找不到配音运行库，请检查压缩包是否完整。")
    qt = runtime / ("Lib" if windows else "lib/python3.12") / "site-packages/PyQt6/Qt6"
    paths = [
        Path(executable("ffmpeg")),
        Path(executable("ffprobe")),
        Path(worker_exe()),
        root / "app/style.qss",
        root / "app" / ("windows" if windows else "ubuntu") / "engine.lock",
        qt / "plugins/platforms" / ("qwindows.dll" if windows else "libqxcb.so"),
    ]
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError("软件包缺少 " + path.name + "。请完整解压到同一目录。")
    if windows:
        if sys.getwindowsversion().build < 17763:
            raise RuntimeError("需要 Windows 10 1809 或更新的 64 位系统。")
        os.environ["PATH"] = os.pathsep.join([str(runtime), str(root / "media"), os.environ.get("PATH", "")])
    elif os.getenv("DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    os.environ.pop("QT_QPA_PLATFORM_PLUGIN_PATH", None)
    os.environ["QT_PLUGIN_PATH"] = str(qt / "plugins")
    os.environ["QT_MEDIA_BACKEND"] = "ffmpeg"
    if smoke:
        with sandbox:
            import studio
            from core import run
            from portable_engine import download_mb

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
            if os.name == "nt":
                path = Path(os.getenv("LOCALAPPDATA", Path.home())) / "VoiceDubStudio/startup.log"
            else:
                path = (
                    Path(os.getenv("XDG_STATE_HOME", Path.home() / ".local/state"))
                    / "VoiceDubStudio/startup.log"
                )
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(details, encoding="utf-8")
            message += "\n\n详细信息见 " + str(path)
        except OSError:
            pass
        if os.name != "nt":
            print(details, file=sys.stderr)
            if sys.argv[1:] != ["--smoke-test"] and Path("/usr/bin/zenity").exists():
                import subprocess

                subprocess.run(["/usr/bin/zenity", "--error", "--no-markup", "--text", message])
        elif sys.argv[1:] != ["--smoke-test"]:
            ctypes.windll.user32.MessageBoxW(None, message, "VoiceDubStudio", 0x10)
        sys.exit(2)
