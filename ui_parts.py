"""Small reusable widgets for VoiceDubStudio."""

from PyQt6.QtCore import QRect, QSize, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from core import run, stamp

TEXT = "#e5ebf5"
DIM = "#98a9be"
GREEN = "#54ddbf"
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


def glyph(key, sz=18, color=DIM):
    data = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="'
        + color
        + '" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
        + ICONS[key].replace("currentColor", color)
        + "</svg>"
    )
    pm = QPixmap(sz * 2, sz * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    QSvgRenderer(data.encode()).render(p)
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


def icon(name, color=DIM, sz=18):
    return QIcon(glyph(name, sz, color))


def mark(name, size=18, color=GREEN):
    w = QLabel()
    w.setPixmap(glyph(name, size, color))
    w.setFixedSize(size, size)
    return w


def label(text="", kind=""):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setObjectName(kind)
    return w


def button(text, ico=None, style="", tip="", sz=17):
    b = QPushButton(text)
    b.setObjectName(style)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setAutoDefault(False)
    b.setDefault(False)
    if ico:
        b.setIcon(icon(ico, "#082d29" if style == "main" else GREEN if style == "mint" else "#b8c8dc", sz))
        b.setIconSize(QSize(sz, sz))
    if tip:
        b.setToolTip(tip)
        b.setAccessibleName(tip)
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


class Canvas(QWidget):
    clicked = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.image = QImage()
        self.setMinimumHeight(106)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#0a101b"))
        p.drawRoundedRect(self.rect(), 8, 8)
        if self.image.isNull():
            center = self.width() // 2
            top = self.height() // 2
            p.drawPixmap(center - 21, top - 55, glyph("movie", 42, "#61859c"))
            f = self.font()
            f.setPixelSize(15)
            p.setFont(f)
            p.setPen(QColor(TEXT))
            p.drawText(
                QRect(0, top - 3, self.width(), 26),
                Qt.AlignmentFlag.AlignCenter,
                "拖入视频和字幕，或点击选择",
            )
            f.setPixelSize(12)
            p.setFont(f)
            p.setPen(QColor(DIM))
            p.drawText(
                QRect(0, top + 27, self.width(), 22),
                Qt.AlignmentFlag.AlignCenter,
                "MP4  /  MOV  /  MKV    +    SRT  /  VTT",
            )
        else:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            sz = self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
            target = QRect(0, 0, sz.width(), sz.height())
            target.moveCenter(self.rect().center())
            p.drawImage(target, self.image)
        p.end()


class Player(QWidget):
    tick = pyqtSignal(int)
    failed = pyqtSignal(str)
    openFiles = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.video = Canvas()
        self.source = None
        self.offset = 0
        self.length = 0
        self.media = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.media.setAudioOutput(self.output)
        self.sink = QVideoSink(self)
        self.sink.videoFrameChanged.connect(self.frame)
        self.media.setVideoSink(self.sink)
        self.media.setLoops(1)
        self.media.positionChanged.connect(self.pos)
        self.media.playbackStateChanged.connect(self.changed)
        self.media.errorOccurred.connect(
            lambda *_: self.failed.emit("预览播放器无法解码此文件，可尝试转为 H.264 MP4。")
        )
        self.play = button("", "go", "flat", "播放或暂停", 17)
        self.play.clicked.connect(self.toggle)
        self.video.clicked.connect(self.toggle)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.slider.sliderMoved.connect(self.media.setPosition)
        self.slider.sliderReleased.connect(lambda: self.media.setPosition(self.slider.value()))
        self.clock = label("00:00  /  00:00", "clock")
        self.clock.setMinimumWidth(108)
        layout = box(self, True, spacing=4)
        layout.addWidget(self.video, 1)
        layout.addLayout(row(self.play, (self.slider, 1), self.clock))

    def set_source(self, path, ms=0, offset=0):
        self.media.stop()
        self.video.image = QImage()
        self.video.update()
        self.source = path
        self.offset = offset
        self.length = ms
        self.media.setSource(QUrl.fromLocalFile(str(path)) if path else QUrl())
        self.slider.setRange(0, ms)
        self.pos(0)
        if path:
            try:
                img = run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-ss",
                        str(min(0.68, ms / 2500)),
                        "-i",
                        path,
                        "-frames:v",
                        1,
                        "-vf",
                        "scale=900:-2",
                        "-c:v",
                        "png",
                        "-f",
                        "image2pipe",
                        "pipe:1",
                    ],
                    timeout=8,
                )
                self.video.image = QImage.fromData(img)
                self.video.update()
            except Exception:
                pass
            self.media.pause()

    def frame(self, frame):
        if frame.isValid() and self.source:
            image = frame.toImage()
            if not image.isNull():
                self.video.image = image
                self.video.update()

    def pos(self, ms):
        if not self.slider.isSliderDown():
            self.slider.setValue(ms)
        self.clock.setText(stamp(ms, True) + "  /  " + stamp(self.length + 500, True))
        if self.media.isPlaying():
            self.tick.emit(ms + self.offset)

    def changed(self, state):
        self.play.setIcon(icon("pause" if state == QMediaPlayer.PlaybackState.PlayingState else "go", TEXT))

    def toggle(self):
        if not self.source:
            self.openFiles.emit()
            return
        if self.media.isPlaying():
            self.media.pause()
        else:
            self.media.play()

    def seek(self, ms):
        self.media.setPosition(max(0, ms - self.offset))


class Listen:
    def init_audio(self):
        self.player = QMediaPlayer(self)
        self.device = QAudioOutput(self)
        self.player.setAudioOutput(self.device)
        self.end_play = 0
        self.player.positionChanged.connect(self.clip_stop)

    def clip_stop(self, t):
        if self.end_play and t >= self.end_play:
            self.end_play = 0
            self.player.stop()

    def listen(self, path, start=0, dur=0):
        self.player.stop()
        self.end_play = start + dur if dur else 0
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self.player.setPosition(start)
        self.player.play()
