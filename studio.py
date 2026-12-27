"""VoiceDubStudio desktop application for Windows and Ubuntu / Python 3.12."""

import bisect
import json
import sys
import uuid
from dataclasses import asdict
from pathlib import Path

from PyQt6.QtCore import QLockFile, QProcess, Qt, QTimer, QUrl
from PyQt6.QtGui import QColor, QDesktopServices, QFont, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHeaderView,
    QMainWindow,
    QPlainTextEdit,
    QProgressBar,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from core import (
    AUDIO,
    BUNDLED,
    CAPTIONS,
    DEFAULTS,
    FONT,
    HOME,
    ROOT,
    SETTINGS,
    VIDEO,
    WINDOWS,
    editsfile,
    init,
    narration,
    parse,
    probe,
    read_json,
    run,
    stamp,
    validate,
    voicefile,
    voices,
    worker_exe,
    write_json,
)
from dialogs import Settings, VoiceDialog, msg
from ui_parts import (
    DIM,
    GREEN,
    Choice,
    Listen,
    Player,
    ShortLabel,
    box,
    button,
    card,
    icon,
    label,
    line,
    mark,
    row,
)
from voicesynth import SIZES, model_path, ready
from worker import cache_file, existing


def device_label():
    try:
        gpu = (
            run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], timeout=4)
            .decode()
            .splitlines()[0]
        )
        return gpu.replace("NVIDIA GeForce ", "")
    except Exception:
        return None


def connect_btn(btn, fn):
    btn.clicked.connect(lambda checked=False: fn())
    return btn


class Window(QMainWindow, Listen):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("VoiceDubStudio   ·   本地视频配音")
        self.setWindowIcon(icon("wave", GREEN, 52))
        self.setAcceptDrops(True)
        self.setMinimumSize(1020, 680)
        self.resize(1300, 838)
        self.init_audio()
        self.opt = DEFAULTS | read_json(SETTINGS, {})
        if (
            not SETTINGS.exists()
            and (ROOT / ".venv" / ".ready").is_file()
            and (ROOT / ".venv" / ".ready").read_text().strip() == "cpu"
        ):
            self.opt["device"] = "cpu"
        self.gpu = device_label()
        if (BUNDLED or WINDOWS) and not self.gpu:
            self.opt["device"] = "cpu"
        self.vid = None
        self.sub = None
        self.rows = []
        self.info = None
        self.editfile = None
        self.ports = {}
        self.current = -1
        self.busy = False
        self.error = ""
        self.proc = None
        self.pending = None
        self.jobfile = None
        self.out = None
        self.last = "原片"
        self.stop_requested = False
        self.blockedit = False
        self.build()
        self.fill_voices(self.opt.get("voice"))
        self.refresh_model()
        self.restore()
        self.resize(
            min(1340, self.screen().availableGeometry().width() - 48),
            min(858, self.screen().availableGeometry().height() - (44 if WINDOWS else 48)),
        )

    def build(self):
        root = QWidget()
        root.setObjectName("root")
        rect = self.screen().availableGeometry()
        if rect.width() < 1060 or rect.height() < 728:
            scroll = QScrollArea(self)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            self.setMinimumSize(min(rect.width() - 24, 760), min(rect.height() - 54, 460))
            root.setMinimumSize(1020, 680)
            scroll.setWidget(root)
            self.setCentralWidget(scroll)
        else:
            self.setCentralWidget(root)
        layout = box(root, True, spacing=0)
        header = card("header")
        bar = box(header, margin=(23, 12, 23, 12), spacing=12)
        logo = card("brand")
        logo.setFixedSize(36, 36)
        brand = box(logo, margin=5)
        brand.addWidget(mark("wave", 26, "#10302d"))
        bar.addWidget(logo)
        bar.addWidget(label("VoiceDubStudio", "title"))
        bar.addSpacing(3)
        bar.addWidget(label("本地视频配音", "muted"))
        bar.addStretch()
        self.deviceText = label("", "muted")
        bar.addWidget(mark("chip", 17, DIM))
        bar.addWidget(self.deviceText)
        bar.addSpacing(8)
        self.lib = connect_btn(button("音色库", "voice"), self.voices_dialog)
        self.settings = connect_btn(button("设置", "gear"), self.preferences)
        bar.addWidget(self.lib)
        bar.addWidget(self.settings)
        layout.addWidget(header)
        middle = box(margin=(22, 17, 22, 17), spacing=17)
        layout.addLayout(middle, 1)
        sidebar = box(vertical=True, spacing=14)
        middle.addLayout(sidebar, 41)
        source = card()
        left = box(source, True, (16, 13, 16, 11), 9)
        self.original = connect_btn(button("原片", style="toggle"), lambda: self.display("原片"))
        self.result = connect_btn(button("试听 / 成片", style="toggle"), self.switch_result)
        for b in [self.original, self.result]:
            b.setCheckable(True)
            b.setMinimumHeight(17)
        self.result.setEnabled(False)
        self.original.setChecked(True)
        left.addLayout(row(label("视频预览", "section"), 1, self.original, self.result, spacing=6))
        self.view = Player()
        left.addWidget(self.view, 1)
        self.view.tick.connect(self.follow)
        self.view.openFiles.connect(self.choose_both)
        self.view.failed.connect(lambda s: self.status(s))
        left.addWidget(line())
        self.vname = ShortLabel("选择无声视频", "muted")
        self.sname = ShortLabel("选择带时间轴的字幕", "muted")
        self.vbtn = connect_btn(button("导入视频", "movie"), self.choose_video)
        self.sbtn = connect_btn(button("导入字幕", "sub"), self.choose_sub)
        left.addLayout(row(self.vbtn, (self.vname, 1)))
        left.addLayout(row(self.sbtn, (self.sname, 1)))
        sidebar.addWidget(source, 1)
        opts = card()
        cfg = box(opts, True, (16, 12, 16, 15), 11)
        self.available = label("", "muted")
        cfg.addLayout(row(label("配音设置", "section"), 1, self.available))
        selector = QGridLayout()
        selector.setContentsMargins(0, 0, 0, 0)
        selector.setHorizontalSpacing(10)
        selector.setVerticalSpacing(11)
        selector.addWidget(label("模型", "muted"), 0, 0)
        self.models = QButtonGroup(self)
        self.sizes = {}
        for n, size in enumerate(SIZES):
            b = button(size + "  Base", style="toggle")
            b.setCheckable(True)
            self.models.addButton(b)
            self.sizes[size] = b
            b.setChecked(self.opt["size"] == size)
            b.clicked.connect(lambda checked, s=size: self.change_size(s))
            selector.addWidget(b, 0, n + 1)
        selector.addWidget(label("音色", "muted"), 1, 0)
        self.voicelist = Choice()
        self.voicelist.currentIndexChanged.connect(self.voice_changed)
        self.listenBtn = connect_btn(button("", "audio", "flat", "播放参考音色"), self.sample)
        self.add = connect_btn(button("", "plus", "flat", "添加音色"), lambda: self.voices_dialog(True))
        selector.addLayout(row((self.voicelist, 1), self.listenBtn, self.add, spacing=4), 1, 1, 1, 2)
        self.captions = Choice()
        self.captions.addItem("写入画面  ·  适合直接发布", "burn")
        self.captions.addItem("画面已有字幕  ·  只换音轨", "keep")
        self.captions.addItem("内嵌字幕轨  ·  播放器可关闭", "soft")
        self.captions.setCurrentIndex(self.captions.findData(self.opt["mode"]))
        self.captions.currentIndexChanged.connect(self.mode_changed)
        selector.addWidget(label("字幕", "muted"), 2, 0)
        selector.addWidget(self.captions, 2, 1, 1, 2)
        selector.setColumnStretch(1, 1)
        selector.setColumnStretch(2, 1)
        cfg.addLayout(selector)
        sidebar.addWidget(opts)
        right = card()
        middle.addWidget(right, 59)
        rh = box(right, True, 0, 0)
        cap = box(margin=(17, 13, 17, 12), spacing=10)
        rh.addLayout(cap)
        cap.addWidget(mark("list", 19))
        cap.addWidget(label("字幕时间轴", "section"))
        self.num = label("0 句", "tag")
        cap.addWidget(self.num)
        cap.addStretch()
        self.filter = QCheckBox("只看需复听")
        self.filter.toggled.connect(self.filter_rows)
        cap.addWidget(self.filter)
        self.table = QTableWidget(0, 4)
        self.table.setAcceptDrops(False)
        self.table.setHorizontalHeaderLabels(["序号", "时间", "字幕原文", "配音状态"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.setColumnWidth(0, 53)
        self.table.setColumnWidth(1, 108)
        self.table.setColumnWidth(3, 100)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionsClickable(False)
        self.table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.currentCellChanged.connect(self.selected)
        self.table.cellClicked.connect(self.seek_to)
        self.table.cellDoubleClicked.connect(lambda i, j: self.start("line"))
        rh.addWidget(self.table, 1)
        self.empty = label("导入 SRT 或 VTT 后，可逐句试听和修改读音。", "muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rh.addWidget(self.empty, 1)
        rh.addWidget(line())
        editor = box(vertical=True, margin=(16, 10, 16, 14), spacing=7)
        self.curr = label("朗读稿", "section")
        self.reset = connect_btn(button("还原", "undo", "flat"), self.revert)
        self.redo = connect_btn(button("重配本句", "wave"), lambda: self.start("redo"))
        self.playline = connect_btn(button("试听本句", "go", "mint"), lambda: self.start("line"))
        editor.addLayout(row(self.curr, 1, self.reset, self.redo, self.playline, spacing=7))
        self.words = QPlainTextEdit()
        self.words.setAcceptDrops(False)
        self.words.setPlaceholderText("可在此修改读法，画面字幕保留原文。")
        self.words.setFixedHeight(64)
        self.words.textChanged.connect(self.edit)
        self.wordinfo = label("仅修改旁白，字幕原文保持不变", "small")
        editor.addWidget(self.words)
        editor.addWidget(self.wordinfo)
        rh.addLayout(editor)
        footer = card("footer")
        f = box(footer, margin=(22, 14, 22, 14), spacing=12)
        holder = box(vertical=True, spacing=6)
        self.state = ShortLabel("准备就绪")
        self.pbar = QProgressBar()
        self.pbar.setTextVisible(False)
        self.pbar.setFixedHeight(5)
        self.pbar.setValue(0)
        holder.addWidget(self.state)
        holder.addWidget(self.pbar)
        f.addLayout(holder, 5)
        self.fname = ShortLabel("", "small")
        self.fname.setText(self.opt["folder"])
        fd = box(vertical=True, spacing=1)
        self.destination = connect_btn(button("输出目录", "folder", "flat", "更改保存位置"), self.pick_folder)
        self.openBtn = connect_btn(button("打开", style="flat"), self.open_folder)
        fd.addLayout(row(self.destination, self.openBtn, 1, spacing=2))
        fd.addWidget(self.fname)
        f.addSpacing(14)
        f.addLayout(fd, 3)
        self.abortBtn = connect_btn(button("取消任务", "x", "remove"), self.cancel)
        self.preview = connect_btn(button("试听片头", "audio"), lambda: self.start("preview"))
        self.full = connect_btn(button("一键合成", "export", "main", sz=19), lambda: self.start("full"))
        for b in (self.abortBtn, self.preview, self.full):
            b.setFixedHeight(45)
            f.addWidget(b)
        self.full.setMinimumWidth(140)
        self.full.setStyleSheet("font-size: 15px;")
        self.preview.setMinimumWidth(112)
        self.abortBtn.hide()
        layout.addWidget(footer)
        self.locked = [
            self.lib,
            self.settings,
            self.vbtn,
            self.sbtn,
            self.voicelist,
            self.captions,
            self.add,
            self.destination,
            self.preview,
            self.full,
            *self.sizes.values(),
        ]
        self.shortcut = QShortcut(QKeySequence("Ctrl+O"), self)
        self.shortcut.activated.connect(self.choose_both)

    def restore(self):
        paths = [Path(self.opt[k]) for k in ["video", "subs"] if self.opt[k] and Path(self.opt[k]).is_file()]
        if paths:
            self.import_paths(paths, True)
        else:
            self.populate()
        self.update_controls()
        self.idle_text()

    def save(self):
        self.opt.update(video=str(self.vid or ""), subs=str(self.sub or ""))
        write_json(SETTINGS, self.opt)

    def refresh_model(self):
        d = self.opt["device"]
        self.deviceText.setText("CPU" if d == "cpu" else self.gpu or "未检测到 NVIDIA 显卡")
        yes = ready(model_path(self.opt["models"], self.opt["size"]))
        self.available.setText(
            "模型已就绪" if yes else ("缺少模型" if self.opt["source"] == "offline" else "首次使用自动下载")
        )
        self.available.setStyleSheet("color:" + (GREEN if yes else DIM))

    def invalidate(self):
        self.ports = {}
        if self.vid and self.last != "原片":
            self.display("原片")
        self.result.setChecked(False)
        self.result.setEnabled(False)
        self.result.setText("试听 / 成片")

    def change_size(self, size):
        if self.opt["size"] == size:
            return
        self.opt["size"] = size
        self.refresh_model()
        self.reset_states()
        self.save()

    def mode_changed(self):
        self.opt["mode"] = self.captions.currentData()
        self.invalidate()
        self.save()
        self.idle_text()

    def fill_voices(self, ident):
        self.voicelist.blockSignals(True)
        self.voicelist.clear()
        self.profile = voices()
        for v in self.profile:
            self.voicelist.addItem(v["name"], v["id"])
        if not self.profile:
            self.voicelist.addItem("请添加音色", "")
        self.voicelist.setCurrentIndex(max(0, self.voicelist.findData(ident)))
        self.opt["voice"] = self.voicelist.currentData()
        self.voicelist.blockSignals(False)

    def voice_changed(self):
        self.opt["voice"] = self.voicelist.currentData()
        self.save()
        self.reset_states()

    def voices_dialog(self, add=False, reference=None):
        if self.busy:
            return
        self.view.media.pause()
        self.player.stop()
        self.player.setSource(QUrl())
        d = VoiceDialog(self, self.opt["voice"])
        if add:
            d.new()
        if reference:
            d.use_file(reference)
        ok = d.exec() == QDialog.DialogCode.Accepted
        self.fill_voices(d.current if ok else self.opt["voice"])
        self.save()
        self.reset_states()
        return ok

    def sample(self):
        v = self.voicelist.currentIndex()
        if not self.profile:
            return
        self.view.media.pause()
        if self.player.isPlaying():
            self.player.stop()
        else:
            self.listen(voicefile(self.profile[v]))

    def preferences(self):
        self.player.stop()
        self.player.setSource(QUrl())
        if self.last == "试听":
            self.display("原片")
        d = Settings(self, self.opt)
        if d.exec() == QDialog.DialogCode.Accepted:
            self.opt = d.opt
            self.save()
            self.refresh_model()
            self.reset_states()
            if d.download:
                self.pending = None
                self.prepare("download")
        else:
            self.reset_states()

    def pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "选择成片目录", self.opt["folder"])
        if d:
            self.opt["folder"] = d
            self.fname.setText(d)
            self.save()

    def open_folder(self):
        try:
            folder = Path(self.opt["folder"])
            folder.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        except OSError as e:
            msg(self, e)

    def choose_both(self):
        if self.busy:
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "选择视频和字幕",
            "",
            "视频和字幕 (*.mp4 *.mov *.mkv *.m4v *.webm *.avi *.srt *.vtt);;所有文件 (*)",
        )
        if paths:
            self.import_paths(list(map(Path, paths)))

    def choose_video(self):
        p, _ = QFileDialog.getOpenFileName(
            self, "选择视频", "", "视频 (*.mp4 *.mov *.mkv *.webm *.m4v *.avi);;所有文件 (*)"
        )
        if p:
            self.import_paths([Path(p)])

    def choose_sub(self):
        p, _ = QFileDialog.getOpenFileName(self, "选择字幕", "", "字幕 (*.srt *.vtt);;所有文件 (*)")
        if p:
            self.import_paths([Path(p)])

    def dragEnterEvent(self, e):
        if not self.busy and e.mimeData().hasUrls() and all(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        if not self.busy:
            self.import_paths([Path(u.toLocalFile()) for u in e.mimeData().urls()])
            e.acceptProposedAction()

    def import_paths(self, paths, restoring=False):
        if self.busy:
            return
        try:
            if len(paths) == 1 and paths[0].is_dir():
                paths = [p for p in paths[0].iterdir() if p.is_file() and not p.name.startswith(".")]
            refs = [p for p in paths if p.suffix.lower() in AUDIO]
            videos = [p for p in paths if p.suffix.lower() in VIDEO]
            subs = [p for p in paths if p.suffix.lower() in CAPTIONS]
            if len(refs) > 1:
                raise ValueError("一次只能导入一个参考录音，请单独拖入。")
            if refs and not (videos or subs):
                self.voices_dialog(True, refs[0])
                return
            if not (videos or subs) or max(len(videos), len(subs)) > 1:
                raise ValueError("一次请选择一个视频和一份 SRT 或 VTT 字幕。")
            vid = videos[0] if videos else self.vid
            sub = subs[0] if subs else self.sub
            if videos and not subs and vid != self.vid and not restoring:
                maybe = next(
                    (
                        vid.with_suffix(ext)
                        for ext in [".srt", ".vtt", ".SRT", ".VTT"]
                        if vid.with_suffix(ext).is_file()
                    ),
                    None,
                )
                sub = maybe or (self.sub if self.vid is None else None)
            info = probe(vid) if vid else None
            rows = parse(sub) if sub else []
            ef = editsfile(sub) if sub else None
            if ef:
                edits = read_json(ef, {})
                for i, c in enumerate(rows):
                    c.spoken = edits.get(str(i), c.spoken)
            self.vid, self.sub, self.info, self.rows, self.editfile = vid, sub, info, rows, ef
            self.player.stop()
            self.ports = {}
            self.result.setEnabled(False)
            self.result.setText("试听 / 成片")
            self.display("原片")
            self.vname.setText(vid.name if vid else "选择无声视频")
            self.sname.setText(sub.name if sub else "选择带时间轴的字幕")
            self.populate()
            self.save()
            if refs:
                self.voices_dialog(True, refs[0])
        except Exception as e:
            msg(self, e, "无法导入")

    def display(self, kind, play=False):
        if kind not in self.ports:
            kind = "原片"
        self.last = kind
        if kind == "原片":
            self.view.set_source(self.vid, self.info["ms"] if self.info else 0)
        else:
            p, ms, offset = self.ports[kind]
            self.view.set_source(p, ms, offset)
            self.result.setText(kind)
            self.result.setEnabled(True)
        self.original.setChecked(kind == "原片")
        self.result.setChecked(kind != "原片")
        if play:
            self.view.media.play()

    def switch_result(self):
        if self.ports:
            self.display(next(reversed(self.ports)))

    def populate(self):
        self.current = -1
        self.filter.blockSignals(True)
        self.filter.setChecked(False)
        self.filter.blockSignals(False)
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.rows))
        self.table.setVisible(bool(self.rows))
        self.empty.setVisible(not self.rows)
        self.num.setText(f"{len(self.rows)} 句")
        for i, c in enumerate(self.rows):

            def clock(ms):
                s = stamp(ms).replace(",", ".")
                return s[3:] if ms < 3600000 else s

            for j, t in enumerate(
                [f"{i + 1:02d}", clock(c.start) + "\n" + clock(c.end), c.text.replace("\n", " "), "待配音"]
            ):
                it = QTableWidgetItem(t)
                it.setToolTip(c.text if j != 1 else t)
                if j == 0:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if j != 2:
                    it.setForeground(QColor(DIM))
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
        self.reset_states()

    def reset_states(self):
        self.invalidate()
        self.filter.setChecked(False)
        for i in range(len(self.rows)):
            self.refresh_cue(i)
        self.update_controls()
        self.idle_text()

    def refresh_cue(self, i):
        c = self.rows[i]
        v = next((v for v in self.profile if v["id"] == self.opt["voice"]), None)
        if c.duration < 100 or not c.spoken.strip():
            status = "需修改"
        elif self.info and c.end > self.info["ms"]:
            status = "超出片长"
        elif v and existing(cache_file(v, self.opt, c)):
            status = "已缓存"
        elif c.spoken != narration(c.text):
            status = "已修改"
        else:
            status = "待配音"
        self.cue_status(i, status)

    def cue_status(self, i, status, speed=None):
        it = self.table.item(i, 3)
        alert = status in ("语速偏快", "停顿较长", "需修改", "超出片长")
        it.setData(Qt.ItemDataRole.UserRole, alert)
        it.setForeground(QColor("#ffbf79" if alert else DIM if status == "待配音" else GREEN))
        it.setText(status)
        it.setToolTip(status + (f"  ·  语速 {speed:.2f} 倍" if speed else ""))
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
        self.empty.setText("没有需要复听的句子。" if on else "导入 SRT 或 VTT 后，可逐句试听和修改读音。")
        self.table.setVisible(first >= 0)
        self.empty.setVisible(first < 0)

    def selected(self, i, *args):
        self.current = i
        self.blockedit = True
        self.words.setPlainText(self.rows[i].spoken if i >= 0 else "")
        self.curr.setText(f"第 {i + 1} 句  ·  朗读稿" if i >= 0 else "朗读稿")
        self.wordinfo.setText(
            ("时长 %.2f 秒    ·    " % (self.rows[i].duration / 1000) if i >= 0 else "")
            + "修改只影响旁白，字幕保留原文"
        )
        self.blockedit = False
        self.update_controls()

    def seek_to(self, i, *args):
        if not self.vid:
            return
        if (
            self.last == "试听"
            and not self.view.offset <= self.rows[i].start < self.view.offset + self.view.length
        ):
            self.display("原片")
        self.view.media.pause()
        self.view.seek(self.rows[i].start)

    def follow(self, ms):
        if not self.rows or self.words.hasFocus() or self.filter.isChecked():
            return
        i = bisect.bisect_right(self.rows, ms, key=lambda c: c.start) - 1
        if i >= 0 and self.current != i:
            self.table.setCurrentCell(i, 2)

    def edit(self):
        if self.blockedit or self.current < 0:
            return
        self.rows[self.current].spoken = self.words.toPlainText().strip()
        write_json(
            self.editfile,
            {str(i): c.spoken for i, c in enumerate(self.rows) if c.spoken != narration(c.text)},
        )
        self.invalidate()
        self.refresh_cue(self.current)
        self.idle_text()

    def revert(self):
        if self.current >= 0:
            self.words.setPlainText(narration(self.rows[self.current].text))

    def update_controls(self):
        for w in self.locked:
            w.setEnabled(not self.busy)
        self.preview.setEnabled(not self.busy and bool(self.rows and self.vid))
        self.full.setEnabled(self.preview.isEnabled())
        for w in (self.words, self.reset, self.redo, self.playline):
            w.setEnabled(not self.busy and self.current >= 0)
        self.listenBtn.setEnabled(bool(self.profile) and not self.busy)
        self.abortBtn.setVisible(self.busy)
        self.full.setVisible(not self.busy)
        self.filter.setEnabled(not self.busy and bool(self.rows))

    def status(self, text, pct=None):
        self.state.setText(text)
        if pct is not None:
            self.pbar.setRange(0, 0 if pct < 0 else 100)
            self.pbar.setValue(max(0, pct))

    def idle_text(self):
        if self.busy:
            return
        if not self.vid or not self.rows:
            self.status("导入视频和字幕开始配音", 0)
        elif not self.profile:
            self.status("请先在音色库保存一段参考录音", 0)
        else:
            info = self.info
            extra = "  ·  导出会替换原音轨" if info["audio"] else ""
            self.status(
                f"{info['w']} × {info['h']}   ·   {info['fps']:g} fps   ·   {len(self.rows)} 句" + extra, 0
            )

    def start(self, action):
        if self.busy:
            return
        if not self.vid or not self.rows:
            return msg(self, "请先导入视频和字幕。")
        if action in ("line", "redo") and self.current < 0:
            return
        if not self.opt["voice"] and not self.voices_dialog():
            return
        if self.opt["device"] == "cuda" and not self.gpu:
            return msg(self, "没有检测到 NVIDIA 驱动。请检查 nvidia-smi，或在设置中切换到 CPU。")
        try:
            validate(self.rows, self.info["ms"])
            for i, c in enumerate(self.rows):
                if c.duration < 100:
                    raise ValueError(f"第 {i + 1} 句的时间不足 0.1 秒。")
            if any(len(c.spoken) > 400 for c in self.rows):
                raise ValueError("单段超过 400 字，请将长段落拆成多条字幕。")
        except ValueError as e:
            return msg(self, e, "请核对字幕时间")
        self.view.media.pause()
        self.player.stop()
        self.player.setSource(QUrl())
        if action == "preview" and self.last == "试听":
            self.display("原片")
        if self.filter.isChecked() and action not in ("line", "redo"):
            self.filter.setChecked(False)
        self.task = dict(
            video=str(self.vid),
            rows=[asdict(c) for c in self.rows],
            options=self.opt.copy(),
            action=action,
            index=self.current,
        )
        self.pending = None
        if not ready(model_path(self.opt["models"], self.opt["size"])):
            if self.opt["source"] == "offline":
                return msg(self, "未找到所选模型，请在设置中指定本地模型目录。")
            self.pending = action
            self.prepare("download")
        else:
            self.prepare(action)

    def prepare(self, action):
        if BUNDLED:
            from portable_engine import download_mb, installed

            dev = self.opt["device"]
            if not installed(dev):
                if self.opt["source"] == "offline":
                    self.pending = None
                    return msg(
                        self,
                        "尚未安装本地配音引擎。在设置中选择联网来源，点击下载准备引擎后，再切回仅使用本地权重。",
                    )
                title = "NVIDIA 显卡" if dev == "cuda" else "CPU"
                note = f"首次使用{title}，需要下载约 {download_mb(dev)} MB 配音引擎。"
                if action == "download":
                    gb = "2.52" if self.opt["size"] == "0.6B" else "4.54"
                    note += f"随后将下载约 {gb} GB 模型。"
                note += "\n\n引擎保存在当前用户目录。下载进程不读取录音或视频。继续下载？"
                if not msg(self, note, "准备本地配音", True):
                    self.pending = None
                    return
                self.after_setup = action
                return self.launch("setup")
        self.launch(action)

    def launch(self, act):
        self.busy = True
        self.action = act
        self.stop_requested = False
        self.reply = None
        self.buffer = b""
        self.errbuf = b""
        self.error = ""
        self.abortBtn.setEnabled(True)
        self.update_controls()
        self.status("正在准备模型…" if act == "download" else "正在准备本地合成…", -1)
        args = ["-X", "utf8", "-B", "-u", str(ROOT / "worker.py")]
        if act == "setup":
            self.status("正在准备配音引擎…", -1)
            self.jobfile = None
            args += ["setup", self.opt["device"]]
        elif act == "download":
            self.jobfile = None
            args += ["download", self.opt["models"], self.opt["size"], self.opt["source"], self.opt["device"]]
        else:
            self.jobfile = HOME / "jobs" / (uuid.uuid4().hex + ".json")
            write_json(self.jobfile, self.task)
            args += ["run", str(self.jobfile)]
        p = QProcess(self)
        self.proc = p
        p.setWorkingDirectory(str(ROOT))
        p.readyReadStandardOutput.connect(self.read_events)
        p.readyReadStandardError.connect(self.read_errors)
        p.finished.connect(self.finished)
        p.errorOccurred.connect(self.process_error)
        p.start(worker_exe(), args)

    def process_error(self, code):
        if code == QProcess.ProcessError.FailedToStart:
            self.error = (
                "无法启动工作进程，请完整解压软件包。" if BUNDLED else "无法启动 Python 进程，请检查安装。"
            )
            self.finished(1, None)

    def read_errors(self):
        self.errbuf = (self.errbuf + bytes(self.proc.readAllStandardError()))[-3000:]

    def read_events(self):
        self.buffer += bytes(self.proc.readAllStandardOutput())
        while b"\n" in self.buffer:
            ln, self.buffer = self.buffer.split(b"\n", 1)
            if b"@@VDS " not in ln:
                continue
            try:
                event = json.loads(ln.split(b"@@VDS ", 1)[1])
            except (ValueError, UnicodeError):
                continue
            op = event["event"]
            if op == "status" and not self.stop_requested:
                self.status(event["text"], event["pct"])
            elif op == "cue":
                self.cue_status(event["index"], event["state"], event.get("speed"))
                if event["state"] == "合成中" and not self.table.hasFocus():
                    self.table.scrollToItem(self.table.item(event["index"], 1))
            elif op == "error":
                self.error = event["text"]
            elif op == "done":
                self.reply = event

    def cancel(self):
        if not self.busy:
            return
        self.stop_requested = True
        self.pending = None
        self.abortBtn.setEnabled(False)
        self.status("正在取消，已完成的分句会保留…")
        if self.jobfile:
            self.jobfile.with_suffix(".cancel").touch()
            p = self.proc
            QTimer.singleShot(8000, lambda: self.force_stop(p))
        else:
            self.proc.kill() if WINDOWS else self.proc.terminate()

    def force_stop(self, p):
        if self.proc is p and self.stop_requested and self.busy:
            p.kill() if WINDOWS else p.terminate()

    def finished(self, rc, _):
        self.read_events()
        self.read_errors()
        self.proc.deleteLater()
        self.proc = None
        if self.jobfile:
            self.jobfile.unlink(missing_ok=True)
            self.jobfile.with_suffix(".cancel").unlink(missing_ok=True)
        self.busy = False
        self.update_controls()
        reply = self.reply
        if self.stop_requested:
            self.reset_states()
            self.status("任务已取消，已完成的分句可继续使用", 0)
            return
        if rc != 0 or not reply:
            self.pending = None
            self.reset_states()
            self.status("任务未完成，请检查提示", 0)
            cause = self.error or self.errbuf.decode("utf-8", "replace")[-650:] or "工作进程提前退出。"
            hint = "可在设置中更换下载来源或选择已有模型目录。\n" if self.action == "download" else ""
            return msg(self, hint + cause, "任务未完成")
        act = reply["action"]
        path = Path(reply["path"])
        if act == "setup":
            self.launch(self.after_setup)
            return
        if act == "download":
            self.refresh_model()
            if self.pending:
                next_job = self.pending
                self.pending = None
                self.launch(next_job)
                return
            self.status("模型已准备就绪", 100)
            return
        count = reply["warnings"]
        if act in ("line", "redo"):
            if act == "redo":
                self.invalidate()
            self.view.media.pause()
            self.listen(path)
            self.status(
                f"第 {self.task['index'] + 1} 句  ·  正在试听" + ("  ·  建议复听" if count else ""), 100
            )
            return
        tag = "成片" if act == "full" else "试听"
        self.ports.clear()
        self.ports[tag] = (path, probe(path)["ms"], reply["start"])
        self.display(tag, act == "preview")
        self.out = path
        alert = f"  ·  {count} 句需复听" if count else ""
        self.status(f"{tag}已生成  ·  {reply['count']} 句" + alert, 100)
        self.state.setToolTip(str(path))

    def closeEvent(self, e):
        if self.busy:
            if not self.stop_requested and msg(
                self, "已有任务正在进行，是否先取消？完成取消后可关闭窗口。", "关闭", True
            ):
                self.cancel()
            e.ignore()
            return
        self.save()
        self.player.stop()
        self.player.setSource(QUrl())
        self.view.media.stop()
        self.view.media.setSource(QUrl())
        e.accept()


def app_create():
    init()
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("VoiceDubStudio")
    app.setStyle("Fusion")
    if BUNDLED and not WINDOWS:
        from PyQt6.QtGui import QFontDatabase

        QFontDatabase.addApplicationFont(str(ROOT.parent / "fonts/NotoSansCJK-Regular.ttc"))
    app.setFont(QFont(FONT, 10))
    app.setStyleSheet((ROOT / "style.qss").read_text(encoding="utf-8"))
    return app


def main():
    app = app_create()
    lock = QLockFile(str(HOME / "window.lock"))
    if not lock.tryLock(50):
        msg(None, "配音工作台已打开，请切换到原窗口。")
        return
    w = Window()
    w.show()
    files = [Path(a).resolve() for a in sys.argv[1:] if Path(a).is_file()]
    if files:
        w.import_paths(files)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
