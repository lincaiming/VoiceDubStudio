"""Small reusable widgets for VoiceDubStudio."""

from PyQt6.QtCore import QRect, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PyQt6.QtWidgets import (
    QSizePolicy,
    QSlider,
    QWidget,
)

from ..i18n import tr
from ..subtitles import stamp
from .theme import color
from .widgets import box, button, glyph, label, row, set_button_icon


class Canvas(QWidget):
    clicked = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.image = QImage()
        self.message = ""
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
        p.setBrush(QColor(color("field") if self.image.isNull() else "#090b10"))
        p.drawRoundedRect(self.rect(), 8, 8)
        if self.image.isNull():
            center = self.width() // 2
            top = self.height() // 2
            p.drawPixmap(center - 21, top - 50, glyph("movie", 42, "accent"))
            f = self.font()
            f.setPixelSize(15)
            p.setFont(f)
            p.setPen(QColor(color("text")))
            p.drawText(
                QRect(0, top - 3, self.width(), 26),
                Qt.AlignmentFlag.AlignCenter,
                tr(self.message or "拖入视频和字幕，或点击选择"),
            )
            f.setPixelSize(12)
            p.setFont(f)
            p.setPen(QColor(color("muted")))
            p.drawText(
                QRect(0, top + 27, self.width(), 22),
                Qt.AlignmentFlag.AlignCenter,
                "" if self.message else "MP4  /  MOV  /  MKV    +    SRT  /  VTT",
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
        self.pending_seek = None
        self.media = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.media.setAudioOutput(self.output)
        self.sink = None
        self.media.setLoops(1)
        self.media.positionChanged.connect(self.pos)
        self.media.mediaStatusChanged.connect(self.apply_seek)
        self.media.seekableChanged.connect(self.apply_seek)
        self.media.playbackStateChanged.connect(self.changed)
        self.media.errorOccurred.connect(self.decode_failed)
        self.play = button("", "go", "flat", "播放或暂停", 17)
        self.play.clicked.connect(self.toggle)
        self.video.clicked.connect(self.toggle)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.slider.sliderMoved.connect(self.media.setPosition)
        self.slider.sliderReleased.connect(lambda: self.media.setPosition(self.slider.value()))
        self.clock = label("", "clock")
        self.clock.setMinimumWidth(108)
        self.clock.setText("00:00  /  00:00")
        layout = box(self, True, spacing=4)
        layout.addWidget(self.video, 1)
        layout.addLayout(row(self.play, (self.slider, 1), self.clock))

    def set_source(self, path, ms=0, offset=0):
        self.pending_seek = None
        self.source = None
        self.media.stop()
        # The same URL may now point to a replacement file.
        self.media.setSource(QUrl())
        if self.sink:
            self.media.setVideoSink(None)
            self.sink.deleteLater()
            self.sink = None
        self.video.image = QImage()
        self.video.message = "正在加载视频…" if path else ""
        self.video.update()
        self.source = path
        self.offset = offset
        self.length = ms
        self.slider.setRange(0, ms)
        self.pos(0)
        if path:
            # A new sink keeps late frames from the previous source out of the preview.
            self.sink = QVideoSink(self)
            self.sink.videoFrameChanged.connect(self.frame)
            self.media.setVideoSink(self.sink)
            self.media.setSource(QUrl.fromLocalFile(str(path)))
            self.media.pause()

    def decode_failed(self):
        if self.source and self.media.error() != QMediaPlayer.Error.NoError:
            self.video.message = "视频预览不可用"
            self.video.image = QImage()
            self.video.update()
            self.failed.emit(tr("预览播放器无法解码此文件，可尝试转为 H.264 MP4。"))

    def frame(self, frame):
        if self.sender() is self.sink and frame.isValid() and self.source:
            image = frame.toImage()
            if not image.isNull():
                self.video.message = ""
                self.video.image = image
                self.video.update()

    def pos(self, ms):
        if not self.slider.isSliderDown():
            self.slider.setValue(ms)
        self.clock.setText(stamp(ms, True) + "  /  " + stamp(self.length + 500, True))
        if self.source and self.media.isPlaying():
            self.tick.emit(ms + self.offset)

    def changed(self, state):
        set_button_icon(self.play, "pause" if state == QMediaPlayer.PlaybackState.PlayingState else "go")

    def toggle(self):
        if not self.source:
            self.openFiles.emit()
            return
        if self.media.isPlaying():
            self.media.pause()
        else:
            self.media.play()

    def seek(self, ms):
        self.pending_seek = max(0, ms - self.offset)
        self.apply_seek()

    def apply_seek(self):
        if self.pending_seek is None or not self.media.isSeekable():
            return
        if self.media.mediaStatus() == QMediaPlayer.MediaStatus.LoadingMedia:
            return
        target, self.pending_seek = self.pending_seek, None
        self.media.setPosition(target)


class Listen:
    def init_audio(self):
        self.player = QMediaPlayer(self)
        self.device = QAudioOutput(self)
        self.player.setAudioOutput(self.device)

    def listen(self, path):
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self.player.play()
