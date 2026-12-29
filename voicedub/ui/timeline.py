"""Subtitle selection, per-line states and the spoken text editor."""

import bisect

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFrame,
    QHeaderView,
    QPlainTextEdit,
    QTableView,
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


ALERTS = {"fast", "pause", "invalid", "outside"}
Role = Qt.ItemDataRole


class CueModel(QAbstractTableModel):
    """Only format requested cells. Visible row numbers map back to the original subtitle indices."""

    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []
        self.states = []
        self.visible = range(0)
        self.small = QFont(parent.font())
        self.small.setPixelSize(12)
        self.mono = QFont(self.small)
        self.mono.setFamily("Consolas" if WINDOWS else "DejaVu Sans Mono")

    def reset(self, rows=None, filtered=False, keep=-1):
        self.beginResetModel()
        if rows is not None:
            self.rows = rows
            self.states = [("new", None)] * len(rows)
        self.visible = (
            [i for i, (state, _) in enumerate(self.states) if state in ALERTS or i == keep]
            if filtered
            else range(len(self.rows))
        )
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.visible)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 4

    def headerData(self, section, orientation, role):
        if role == Role.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return tr(("序号", "时间", "字幕原文", "配音状态")[section])

    def source_row(self, index):
        return self.visible[index.row()] if index.isValid() else -1

    def data(self, index, role=Role.DisplayRole):
        if not index.isValid():
            return None
        i, col = self.source_row(index), index.column()
        if role == Role.FontRole and col != 2:
            return self.mono if col == 1 else self.small
        if role == Role.TextAlignmentRole and col == 0:
            return Qt.AlignmentFlag.AlignCenter
        state, speed = self.states[i]
        if role == Role.ForegroundRole and col != 2:
            if col < 2 or state == "new":
                return QColor(color("muted"))
            return QColor(color("warning" if state in ALERTS else "accent"))
        if role in (Role.DisplayRole, Role.ToolTipRole):
            cue = self.rows[i]
            if col == 1:
                return clock(cue.start) + "\n" + clock(cue.end)
            if col == 3:
                text = tr(STATUS[state])
                if role == Role.ToolTipRole and speed:
                    text += tr("  ·  语速 {speed:.2f} 倍", speed=speed)
                return text
            if role == Role.ToolTipRole:
                return cue.text
            return f"{i + 1:02d}" if col == 0 else cue.text.replace("\n", " ")


class Timeline(QFrame):
    action = pyqtSignal(str)
    seek = pyqtSignal(int)
    edited = pyqtSignal(int, str)

    def __init__(self):
        super().__init__()
        self.setObjectName("panel")
        self.model = CueModel(self)
        self.current = -1
        self.busy = False
        self.blockedit = False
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
        self.table = QTableView()
        self.table.setModel(self.model)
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
        self.table.selectionModel().currentChanged.connect(
            lambda index, _: self.selected(self.model.source_row(index))
        )
        self.table.clicked.connect(lambda index: self.seek.emit(self.model.source_row(index)))
        self.table.doubleClicked.connect(lambda _: self.action.emit("line"))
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

    @property
    def rows(self):
        return self.model.rows

    @property
    def states(self):
        return self.model.states

    def refresh(self):
        self.filter.setText(tr("只看需复听"))
        self.model.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, 3)
        self.table.viewport().update()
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

    def populate(self, rows):
        self.filter.blockSignals(True)
        self.filter.setChecked(False)
        self.filter.blockSignals(False)
        self.model.reset(rows)
        self.table.setColumnWidth(1, 118 if rows and rows[-1].end >= 3600000 else 108)
        self.table.setVisible(bool(rows))
        self.empty.hide()
        self.guide.setVisible(not rows)
        self.editor.setVisible(bool(rows))
        self.filter.setVisible(bool(rows))
        if rows:
            self.table.setCurrentIndex(self.model.index(0, 2))
            self.table.scrollToTop()
        else:
            self.selected(-1)
        self.refresh()

    def set_states(self, states):
        self.model.states = [(state, None) for state in states]
        if self.filter.isChecked():
            self.filter_rows(True)
        elif self.rows:
            self.model.dataChanged.emit(self.model.index(0, 3), self.model.index(len(self.rows) - 1, 3))

    def cue_status(self, i, state, speed=None):
        old, _ = self.states[i]
        self.states[i] = (state, speed)
        if self.filter.isChecked():
            if i != self.current and (old in ALERTS) != (state in ALERTS):
                self.filter_rows(True, self.current)
                return
            if i not in self.model.visible:
                return
            i = self.model.visible.index(i)
        index = self.model.index(i, 3)
        self.model.dataChanged.emit(index, index)

    def filter_rows(self, on, keep=-1):
        self.model.reset(filtered=on, keep=keep)
        if self.model.visible:
            row = self.model.visible.index(keep) if keep >= 0 else 0
            self.table.setCurrentIndex(self.model.index(row, 2))
        else:
            self.selected(-1)
        self.empty.setText(tr("没有需要复听的句子。" if on else "导入 SRT 或 VTT 后，可逐句试听和修改读音。"))
        self.table.setVisible(bool(self.model.visible))
        self.empty.setVisible(bool(self.rows) and not self.model.visible)

    def selected(self, i):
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
            self.table.setCurrentIndex(self.model.index(i, 2))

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
