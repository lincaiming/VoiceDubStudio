"""Small reusable widgets for VoiceDubStudio."""

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from .theme import color

ICONS = {
    "movie": '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M3 9h18M8 4l3 5m3-5 3 5m-7 3v5l4-2.5z"/>',
    "sub": '<rect x="2" y="5" width="20" height="14" rx="3"/><path d="M6 11h3m3 0h6M6 15h8m3 0h1"/>',
    "plus": '<path d="M5 12h14M12 5v14"/>',
    "down": '<path d="M5 15v4a1 1 0 001 1h12a1 1 0 001-1v-4M12 3v12m-5-5 5 5 5-5"/>',
    "export": '<path d="M4 15v4a1 1 0 001 1h14a1 1 0 001-1v-4M12 4v12M6 10l6-6 6 6"/>',
    "go": '<path d="M7 5v14l12-7z" fill="currentColor"/>',
    "pause": '<path d="M8 5v14M16 5v14" stroke-width="4"/>',
    "undo": '<path d="M3 10a9 9 0 1 1 2 8M3 4v6h6"/>',
    "gear": '<path d="M4 6h8m4 0h4M4 12h2m4 0h10M4 18h10m4 0h2"/><circle cx="14" cy="6" r="2"/><circle cx="8" cy="12" r="2"/><circle cx="16" cy="18" r="2"/>',
    "voice": '<rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v1a7 7 0 0014 0v-1M12 18v4M9 22h6"/>',
    "folder": '<path d="M3 18V6a2 2 0 012-2h5l2.5 3H20a1 1 0 011 1v10a2 2 0 01-2 2H5a2 2 0 01-2-2ZM3 10h18"/>',
    "wave": '<path d="M3 11v3M7 7v10M12 3v18M17 8v8M21 10v4" stroke-width="2.5"/>',
    "screen": '<rect x="2" y="4" width="20" height="14" rx="3"/><path d="M8 21h8M12 18v3M10 8v6l5-3z"/>',
    "book": '<path d="M3 5h6a3 3 0 013 3v12a4 4 0 00-4-2H3zM21 5h-6a3 3 0 00-3 3v12a4 4 0 014-2h5z"/>',
    "audio": '<path d="M4 15v-4a8 8 0 0116 0v4"/><rect x="3" y="13" width="5" height="8" rx="2"/><rect x="16" y="13" width="5" height="8" rx="2"/>',
    "list": '<path d="M9 6h12M9 12h12M9 18h12M3 6h1M3 12h1M3 18h1" stroke-width="2"/>',
    "x": '<path d="m6 6 12 12M6 18 18 6"/>',
    "tick": '<path d="m5 12 4 4 10-10"/>',
    "remove": '<path d="M3 6h18m-16 0 1 15h12l1-15M9 6V3h6v3M10 10v7m4-7v7"/>',
    "import": '<path d="M12 3v13m-5-5 5 5 5-5M4 15v5h16v-5"/>',
    "arrow": '<path d="m6 9 6 6 6-6"/>',
    "chip": '<rect x="5" y="5" width="14" height="14" rx="3"/><path d="M9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3"/><rect x="9" y="9" width="6" height="6" rx="1"/>',
}


def glyph(key, sz=18, role="muted"):
    tint = color(role)
    data = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="'
        + tint
        + '" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
        + ICONS[key].replace("currentColor", tint)
        + "</svg>"
    )
    pm = QPixmap(sz * 2, sz * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    QSvgRenderer(data.encode()).render(p)
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


def icon(name, role="muted", sz=18):
    return QIcon(glyph(name, sz, role))


def mark(name, size=18, role="accent"):
    w = QLabel()
    w.setProperty("art", (name, role, size))
    w.setPixmap(glyph(name, size, role))
    w.setFixedSize(size, size)
    return w


def label(text="", kind=""):
    w = QLabel(tr(text))
    if text:
        w.setProperty("caption", text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setObjectName(kind)
    return w


def set_button_icon(b, name, role="text", size=17):
    b.setProperty("art", (name, role, size))
    b.setIcon(icon(name, role, size))


def refresh_widgets(parent):
    """Only refresh controls with explicit static translation keys."""
    for w in parent.findChildren(QWidget):
        if key := w.property("caption"):
            w.setText(tr(key))
        if tip := w.property("helpText"):
            w.setToolTip(tr(tip))
            w.setAccessibleName(tr(tip))
        if art := w.property("art"):
            name, role, size = art
            if isinstance(w, QLabel):
                w.setPixmap(glyph(name, size, role))
            elif isinstance(w, QPushButton):
                w.setIcon(icon(name, role, size))
    parent.update()


def connect_btn(btn, fn):
    btn.clicked.connect(lambda checked=False: fn())
    return btn


def button(text, ico=None, style="", tip="", sz=17):
    b = QPushButton(tr(text))
    if text:
        b.setProperty("caption", text)
    b.setObjectName(style)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setAutoDefault(False)
    b.setDefault(False)
    if ico:
        role = {"main": "on_accent", "mint": "accent", "remove": "danger"}.get(style, "text")
        set_button_icon(b, ico, role, sz)
        b.setIconSize(QSize(sz, sz))
    if tip:
        b.setProperty("helpText", tip)
        b.setToolTip(tr(tip))
        b.setAccessibleName(tr(tip))
    if not text:
        b.setFixedWidth(34)
    return b


def card(name="panel"):
    w = QFrame()
    w.setObjectName(name)
    return w


def box(parent=None, vertical=False, margin=0, spacing=8):
    layout = (QVBoxLayout if vertical else QHBoxLayout)(parent)
    layout.setContentsMargins(*((margin,) * 4 if isinstance(margin, int) else margin))
    layout.setSpacing(spacing)
    return layout


def row(*items, spacing=8):
    out = box(spacing=spacing)
    for w in items:
        if isinstance(w, int):
            out.addStretch(w)
        elif isinstance(w, tuple):
            out.addWidget(*w)
        else:
            out.addWidget(w)
    return out


def line():
    w = card("line")
    w.setFixedHeight(1)
    return w


class Choice(QComboBox):
    def __init__(self):
        super().__init__()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(3)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.drawPixmap(self.width() - 26, (self.height() - 16) // 2, glyph("arrow", 16))
        p.end()

    def wheelEvent(self, event):
        event.ignore()


class ShortLabel(QLabel):
    def __init__(self, text="", kind=""):
        super().__init__()
        self.setObjectName(kind)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.full = text
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setText(text)

    def setText(self, s):
        self.full = s
        self.setToolTip(s)
        super().setText(
            self.fontMetrics().elidedText(s, Qt.TextElideMode.ElideMiddle, max(1, self.width() - 6))
        )

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.setText(self.full)
