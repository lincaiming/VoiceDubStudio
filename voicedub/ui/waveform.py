"""A single time axis for waveform, selection and preview progress."""

import numpy as np
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from ..i18n import tr
from .theme import color


class Waveform(QWidget):
    selected = pyqtSignal(int, int)
    margin = 12

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(116)
        self.setMaximumHeight(176)
        self.setMouseTracking(True)
        self.setAccessibleName(tr("参考录音波形"))
        self.load([], False)

    def load(self, levels, editable):
        self.levels = levels
        self.editable = editable
        self.start, self.end = 0, len(levels)
        self.anchor = self.cursor_time = None
        self.bars = []
        self.update()

    def select(self, a, b):
        self.start, self.end = a, b
        self.update()

    def progress(self, pos):
        self.cursor_time = pos
        self.update()

    def x(self, t):
        return self.margin + round((self.width() - 2 * self.margin) * t / len(self.levels))

    def time_at(self, event):
        pos = (event.position().x() - self.margin) / max(1, self.width() - 2 * self.margin)
        return round(max(0, min(1, pos)) * len(self.levels))

    def mousePressEvent(self, event):
        if not self.editable or event.button() != Qt.MouseButton.LeftButton:
            return
        x = event.position().x()
        a, b = self.start, self.end
        left, right = abs(self.x(a) - x), abs(self.x(b) - x)
        self.anchor = (b if left <= right else a) if min(left, right) <= 9 else self.time_at(event)

    def mouseMoveEvent(self, event):
        if not self.editable:
            self.unsetCursor()
            return
        if self.anchor is not None:
            self.drag(event)
        else:
            near = min(abs(event.position().x() - self.x(t)) for t in (self.start, self.end)) <= 9
            self.setCursor(Qt.CursorShape.SizeHorCursor if near else Qt.CursorShape.CrossCursor)

    def drag(self, event):
        a, b = sorted((self.anchor, self.time_at(event)))
        if a < b and (a, b) != (self.start, self.end):
            self.selected.emit(a, b)

    def mouseReleaseEvent(self, event):
        if self.anchor is not None and event.button() == Qt.MouseButton.LeftButton:
            self.drag(event)
            self.anchor = None

    def paintEvent(self, event):
        p = QPainter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color("field")))
        p.drawRoundedRect(self.rect(), 9, 9)
        p.setPen(QColor(color("muted")))
        if not len(self.levels):
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("拖入手机录音，或点击上方按钮选择文件"))
            return
        a, b = self.x(self.start), self.x(self.end)
        h, w = self.height() - 26, self.width() - 2 * self.margin
        p.fillRect(a, 6, max(1, b - a), h - 8, QColor(color("selected")))
        count = max(1, min(w // 3, len(self.levels)))
        if len(self.bars) != count:
            bins = np.linspace(0, len(self.levels), count, endpoint=False, dtype=int)
            peaks = np.maximum.reduceat(self.levels, bins)
            self.bars = np.sqrt(peaks / max(1, peaks.max())).tolist()
        for i, value in enumerate(self.bars):
            x = self.margin + round((i + 0.5) * w / count)
            height = max(1, round((h / 2 - 10) * value))
            p.setPen(QPen(QColor(color("accent" if a <= x <= b else "muted")), 2))
            p.drawLine(x, h // 2 - height, x, h // 2 + height)
        if self.editable:
            for x in (a, b):
                p.fillRect(x - 1, 6, 2, h - 8, QColor(color("accent")))
                p.fillRect(x - 4, h // 2 - 10, 8, 20, QColor(color("accent")))
                p.fillRect(x, h // 2 - 5, 1, 10, QColor(color("on_accent")))
        if self.cursor_time is not None:
            p.fillRect(self.x(self.cursor_time), 4, 2, h, QColor(color("warning")))
        p.setPen(QColor(color("muted")))
        for i in range(5):
            t = round(len(self.levels) * i / 4)
            label = f"{t / 100:.2f} s"
            width = p.fontMetrics().horizontalAdvance(label)
            x = min(self.width() - width - 6, max(6, self.x(t) - width // 2))
            p.drawText(x, self.height() - 7, label)
