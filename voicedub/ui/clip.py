"""Local phone recording editor. Decode once and reuse the same samples for preview and save."""

import io
import wave

from PyQt6.QtCore import QBuffer, QIODevice, QProcess, QSignalBlocker, QUrl, pyqtSignal
from PyQt6.QtWidgets import QCheckBox, QDoubleSpinBox, QWidget

from ..i18n import tr
from ..paths import executable
from ..recording import MAX, MIN, RATE, Recording
from .player import Listen
from .waveform import Waveform
from .widgets import box, button, label, row


class ClipEditor(QWidget, Listen):
    valid = pyqtSignal(bool)

    def __init__(self):
        super().__init__()
        self.init_audio()
        self.buffer = QBuffer(self)
        self.recording = self.process = None
        self.wave = Waveform()
        self.wave.selected.connect(self.select)
        layout = box(self, True, spacing=7)
        layout.addWidget(self.wave, 1)
        self.test = button("试听选段", "go", "mint")
        self.test.clicked.connect(self.play)
        self.loop = QCheckBox(tr("循环试听"))
        self.loop.toggled.connect(self.loops)
        self.auto = button("自动选段", "undo")
        self.auto.clicked.connect(lambda: self.select(*self.suggestion))
        self.duration = label("", "tag")
        layout.addLayout(row(self.test, self.loop, 1, self.duration, self.auto))
        self.start, self.length = QDoubleSpinBox(), QDoubleSpinBox()
        for spin, title in ((self.start, "起点"), (self.length, "时长")):
            spin.setAccessibleName(tr(title))
            spin.setSuffix(tr(" 秒"))
            spin.setSingleStep(0.1)
            spin.setKeyboardTracking(False)
        self.start.valueChanged.connect(self.move_start)
        self.length.valueChanged.connect(self.resize_clip)
        self.period = QWidget()
        fields = box(self.period)
        self.end = label("", "muted")
        fields.addLayout(
            row(label("起点", "muted"), (self.start, 1), label("时长", "muted"), (self.length, 1), self.end)
        )
        layout.addWidget(self.period)
        self.info = label("", "small")
        layout.addWidget(self.info)
        self.player.playbackStateChanged.connect(self.playback)
        self.player.positionChanged.connect(self.progress)
        self.player.errorOccurred.connect(lambda *_: self.info.setText(tr("试听失败，请检查音频输出设备。")))
        self.clear()

    def stop(self):
        self.player.stop()
        self.player.setSource(QUrl())
        self.buffer.close()
        self.wave.progress(None)

    def clear(self):
        self.stop()
        proc, self.process = self.process, None
        if proc:
            proc.kill()
            proc.waitForFinished(1500)
            proc.deleteLater()
        if self.recording:
            self.recording.close()
            self.recording = None
        self.wave.load([], False)
        self.period.hide()
        self.auto.hide()
        self.test.setEnabled(False)
        self.loop.setEnabled(False)
        self.duration.setText(tr("未选择"))
        self.info.setText(tr("建议使用 6～15 秒清晰单人语音。仅使用本人或已获授权的录音。"))
        self.valid.emit(False)

    def load(self, path, editable=True):
        self.clear()
        self.editable = editable
        self.info.setText(tr("正在本地读取录音…"))
        self.recording = Recording()
        if not editable:
            # Existing profiles already contain bounded, canonical PCM.
            try:
                with wave.open(str(path), "rb") as wav:
                    if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (RATE, 1, 2):
                        raise ValueError
                    self.recording.append(wav.readframes(30 * RATE))
                self.analyze()
            except (wave.Error, OSError, ValueError, EOFError):
                self.clear()
                self.info.setText(tr("无法读取录音，请换用有效的本地音频文件。"))
            return
        proc = self.process = QProcess(self)
        proc.readyReadStandardOutput.connect(self.drain)
        proc.finished.connect(self.finished)
        proc.errorOccurred.connect(self.error)
        proc.start(
            executable("ffmpeg"),
            [
                "-v",
                "error",
                "-nostdin",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                str(path.resolve()),
                "-map",
                "0:a:0",
                "-vn",
                "-ac",
                "1",
                "-ar",
                str(RATE),
                "-f",
                "s16le",
                "pipe:1",
            ],
        )

    def drain(self):
        if self.process:
            try:
                self.recording.append(bytes(self.process.readAllStandardOutput()))
            except OSError:
                self.clear()
                self.info.setText(tr("无法暂存录音，请检查磁盘空间。"))

    def error(self, err):
        if self.process and err == QProcess.ProcessError.FailedToStart:
            self.clear()
            self.info.setText(tr("无法启动 FFmpeg，请检查程序目录。"))

    def finished(self, rc, status):
        if self.sender() is not self.process:
            return
        self.drain()
        if not self.process:
            return
        self.process.deleteLater()
        self.process = None
        if rc or status != QProcess.ExitStatus.NormalExit:
            self.clear()
            self.info.setText(tr("无法读取录音，请换用有效的本地音频文件。"))
            return
        self.analyze()

    def analyze(self):
        try:
            levels, self.suggestion = self.recording.finish()
        except (ValueError, OSError) as exc:
            self.clear()
            self.info.setText(str(exc))
            return
        self.wave.load(levels, self.editable)
        self.period.setVisible(self.editable)
        self.auto.setVisible(self.editable)
        self.select(*(self.suggestion if self.editable else (0, len(levels))))

    def move_start(self, val):
        a = round(val * 100)
        self.select(a, min(len(self.wave.levels), a + round(self.length.value() * 100)))

    def resize_clip(self, val):
        self.select(self.wave.start, self.wave.start + round(val * 100))

    def select(self, a, b):
        self.stop()
        n = len(self.wave.levels)
        self.wave.select(a, b)
        with QSignalBlocker(self.start), QSignalBlocker(self.length):
            self.start.setRange(0, (n - 1) / 100)
            self.start.setValue(a / 100)
            self.length.setRange(0.01, (n - a) / 100)
            self.length.setValue((b - a) / 100)
        self.end.setText(tr("结束 {t:.2f} 秒", t=b / 100))
        self.duration.setText(tr("已选 {t:.2f} 秒", t=(b - a) / 100))
        ok = MIN <= b - a <= MAX or not self.editable
        self.valid.emit(ok)
        self.test.setEnabled(ok)
        self.loop.setEnabled(ok)
        if not ok:
            hint = "请将选段调整至 3～30 秒。"
        elif not self.editable:
            hint = "已保存的音色可直接试听和使用。"
        elif a or b < n:
            hint = "拖动两端微调。请试听并只填写选段内说过的话。"
        else:
            hint = "在波形上拖动框选，或拖动两端微调。"
        self.info.setText(tr(hint))

    def samples(self):
        return self.recording.read(self.wave.start, self.wave.end)

    def loops(self):
        self.player.setLoops(-1 if self.loop.isChecked() else 1)

    def play(self):
        if self.player.isPlaying():
            self.stop()
            return
        self.stop()
        try:
            stream = io.BytesIO()
            with wave.open(stream, "wb") as wav:
                wav.setparams((1, 2, RATE, 0, "NONE", ""))
                wav.writeframes(self.samples())
            self.buffer.setData(stream.getvalue())
            self.buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            self.player.setSourceDevice(self.buffer, QUrl("clip.wav"))
            self.loops()
            self.player.play()
        except OSError as exc:
            self.info.setText(str(exc))

    def playback(self, *_):
        self.test.setText(tr("停止试听" if self.player.isPlaying() else "试听选段"))
        if not self.player.isPlaying():
            self.wave.progress(None)

    def progress(self, ms):
        if self.player.isPlaying() and len(self.wave.levels):
            self.wave.progress(min(self.wave.end, self.wave.start + ms / 10))
