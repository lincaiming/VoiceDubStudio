"""Portable and source entry point. Runtime paths are resolved by the launcher."""

import sys
from pathlib import Path

from PyQt6.QtCore import QLockFile
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QApplication

from voicedub.i18n import set_language, tr
from voicedub.paths import BUNDLED, FONT, HOME, ROOT, WINDOWS, init
from voicedub.settings import load_settings
from voicedub.ui.dialogs import msg
from voicedub.ui.theme import apply_theme
from voicedub.ui.window import Window


def app_create():
    init()
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("VoiceDubStudio")
    app.setStyle("Fusion")
    if BUNDLED and not WINDOWS:
        from PyQt6.QtGui import QFontDatabase

        QFontDatabase.addApplicationFont(str(ROOT.parent / "fonts/NotoSansCJK-Regular.ttc"))
    app.setFont(QFont(FONT, 10))
    options = load_settings()
    set_language(options["language"])
    apply_theme(options["theme"])
    return app


def main():
    app = app_create()
    lock = QLockFile(str(HOME / "window.lock"))
    if not lock.tryLock(50):
        msg(None, tr("配音工作台已打开，请切换到原窗口。"))
        return
    files = [Path(a).resolve() for a in sys.argv[1:] if Path(a).is_file()]
    w = Window(restore=not files)
    w.show()
    if files:
        w.import_paths(files)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
