"""Subtitle selection, per-line states and the spoken text editor."""

import bisect

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFrame,
    QHeaderView,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from ..i18n import STATUS, tr
from ..paths import WINDOWS
from ..subtitles import narration, stamp
from .theme import color
from .widgets import box, button, connect_btn, label, line, mark, row


def clock(ms):
    s = stamp(ms).replace(",", ".")
    return s[3:] if ms < 3600000 else s


class Timeline(QFrame):
    action = pyqtSignal(str)
    seek = pyqtSignal(int)
    edited = pyqtSignal(int, str)

    def __init__(self):
        super().__init__()
        self.setObjectName("panel")
        self.rows = []
        self.current = -1
        self.busy = False
        self.blockedit = False
        self.states = []
        rh = box(self, True, 0, 0)
        cap = box(margin=(17, 13, 17, 12), spacing=10)
        rh.addLayout(cap)
        cap.addWidget(mark("list", 19))
        cap.addWidget(label("字幕时间轴", "section"))
        self.num = label("", "tag")
        cap.addWidget(self.num)
        cap.addStretch()
        self.filter = QCheckBox()
        self.filter.toggled.connect(self.filter_rows)
        cap.addWidget(self.filter)
        self.table = QTableWidget(0, 4)
        self.table.setAcceptDrops(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.setColumnWidth(0, 53)
        self.table.setColumnWidth(1, 108)
        self.table.setColumnWidth(3, 119)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionsClickable(False)
        self.table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.currentCellChanged.connect(self.selected)
        self.table.cellClicked.connect(lambda i, _: self.seek.emit(i))
        self.table.cellDoubleClicked.connect(lambda i, j: self.action.emit("line"))
        rh.addWidget(self.table, 1)
        self.empty = label("", "muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rh.addWidget(self.empty, 1)
        self.guide = QWidget()
        welcome = box(self.guide, True, 26, 16)
        welcome.addStretch()
        welcome.addLayout(row(1, mark("wave", 36), 1))
        welcome.addLayout(row(1, label("给视频配上你的声音", "title"), 1))
        steps = box(vertical=True, spacing=17)
        for number, title, detail in (
            ("01", "导入素材", "拖入视频和 SRT / VTT，同名字幕自动匹配"),
            ("02", "选择音色", "添加录音和对应原文，以后每集都能复用"),
            ("03", "试听并合成", "先试听片头，确认后导出完整视频"),
        ):
            description = box(vertical=True, spacing=2)
            description.addWidget(label(title, "section"))
            description.addWidget(label(detail, "muted"))
            badge = label(number, "tag")
            badge.setFixedSize(40, 36)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            step = row(badge, spacing=14)
            step.addLayout(description, 1)
            steps.addLayout(step)
        centered = row(1)
        centered.addLayout(steps)
        centered.addStretch(1)
        welcome.addLayout(centered)
        self.begin = button("选择视频和字幕", "movie", "main")
        welcome.addLayout(row(1, self.begin, 1))
        welcome.addStretch()
        rh.addWidget(self.guide, 1)
        self.editor = QWidget()
        rh.addWidget(self.editor)
        editor = box(self.editor, True, margin=(16, 0, 16, 14), spacing=7)
        editor.addWidget(line())
        self.curr = label("", "section")
        self.reset = connect_btn(button("还原", "undo", "flat"), self.revert)
        self.redo = connect_btn(button("重配本句", "wave"), lambda: self.action.emit("redo"))
        self.playline = connect_btn(button("试听本句", "go", "mint"), lambda: self.action.emit("line"))
        editor.addLayout(row(self.curr, 1, self.reset, self.redo, self.playline, spacing=7))
        self.words = QPlainTextEdit()
        self.words.setAcceptDrops(False)
        self.words.setFixedHeight(64)
        self.words.textChanged.connect(self.edit)
        self.wordinfo = label("", "small")
        self.wordinfo.setWordWrap(True)
        editor.addWidget(self.words)
        editor.addWidget(self.wordinfo)

    def refresh(self):
        self.filter.setText(tr("只看需复听"))
        self.table.setHorizontalHeaderLabels([tr(s) for s in ("序号", "时间", "字幕原文", "配音状态")])
        self.words.setPlaceholderText(tr("可在此修改读法，画面字幕保留原文。"))
        self.num.setText(tr("{n} 句", n=len(self.rows)))
        self.empty.setText(
            tr(
                "没有需要复听的句子。"
                if self.filter.isChecked()
                else "导入 SRT 或 VTT 后，可逐句试听和修改读音。"
            )
        )
        self.describe_selection()
        for i, (state, speed) in enumerate(self.states):
            for j in (0, 1):
                self.table.item(i, j).setForeground(QColor(color("muted")))
            self.cue_status(i, state, speed)

    def populate(self, rows):
        self.rows = rows
        self.states = [("new", None)] * len(rows)
        self.current = -1
        self.filter.blockSignals(True)
        self.filter.setChecked(False)
        self.filter.blockSignals(False)
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.rows))
        self.table.setColumnWidth(1, 118 if any(c.end >= 3600000 for c in self.rows) else 108)
        self.table.setVisible(bool(self.rows))
        self.empty.hide()
        self.guide.setVisible(not self.rows)
        self.editor.setVisible(bool(self.rows))
        self.filter.setVisible(bool(self.rows))
        for i, c in enumerate(self.rows):
            for j, t in enumerate(
                [f"{i + 1:02d}", clock(c.start) + "\n" + clock(c.end), c.text.replace("\n", " "), ""]
            ):
                it = QTableWidgetItem(t)
                it.setToolTip(c.text if j != 1 else t)
                if j == 0:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if j != 2:
                    it.setForeground(QColor(color("muted")))
                    font = it.font()
                    font.setPixelSize(12)
                    if j == 1:
                        font.setFamily("Consolas" if WINDOWS else "DejaVu Sans Mono")
                    it.setFont(font)
                self.table.setItem(i, j, it)
        self.table.blockSignals(False)
        if self.rows:
            self.table.setCurrentCell(0, 2)
            self.table.scrollToTop()
        else:
            self.selected(-1)
        self.refresh()

    def cue_status(self, i, state, speed=None):
        self.states[i] = (state, speed)
        it = self.table.item(i, 3)
        alert = state in ("fast", "pause", "invalid", "outside")
        it.setData(Qt.ItemDataRole.UserRole, alert)
        it.setForeground(QColor(color("warning" if alert else "muted" if state == "new" else "accent")))
        text = tr(STATUS[state])
        it.setText(text)
        it.setToolTip(text + (tr("  ·  语速 {speed:.2f} 倍", speed=speed) if speed else ""))
        if self.filter.isChecked() and i != self.current:
            self.table.setRowHidden(i, not alert)

    def filter_rows(self, on):
        first = -1
        for i in range(len(self.rows)):
            visible = not on or self.table.item(i, 3).data(Qt.ItemDataRole.UserRole)
            self.table.setRowHidden(i, not visible)
            if visible and first < 0:
                first = i
        if first >= 0:
            self.table.setCurrentCell(first, 2)
            self.selected(first)
        else:
            self.table.clearSelection()
            self.table.setCurrentCell(-1, -1)
            self.selected(-1)
        self.empty.setText(tr("没有需要复听的句子。" if on else "导入 SRT 或 VTT 后，可逐句试听和修改读音。"))
        self.table.setVisible(first >= 0)
        self.empty.setVisible(bool(self.rows) and first < 0)

    def selected(self, i, *args):
        self.current = i
        self.blockedit = True
        self.words.setPlainText(self.rows[i].spoken if i >= 0 else "")
        self.blockedit = False
        self.describe_selection()
        self.controls(self.busy)

    def describe_selection(self):
        i = self.current
        self.curr.setText(tr("第 {n} 句  ·  朗读稿", n=i + 1) if i >= 0 else tr("朗读稿"))
        duration = tr("时长 {s:.2f} 秒    ·    ", s=self.rows[i].duration / 1000) if i >= 0 else ""
        self.wordinfo.setText(duration + tr("修改只影响旁白，字幕保留原文"))

    def follow(self, ms):
        if not self.rows or self.words.hasFocus() or self.filter.isChecked():
            return
        i = bisect.bisect_right(self.rows, ms, key=lambda c: c.start) - 1
        if i >= 0 and self.current != i:
            self.table.setCurrentCell(i, 2)

    def edit(self):
        if self.blockedit or self.current < 0:
            return
        self.edited.emit(self.current, self.words.toPlainText())

    def revert(self):
        if self.current >= 0:
            self.words.setPlainText(narration(self.rows[self.current].text))

    def controls(self, busy):
        self.busy = busy
        self.filter.setEnabled(not busy and bool(self.rows))
        for w in (self.words, self.reset, self.redo, self.playline):
            w.setEnabled(not busy and self.current >= 0)
