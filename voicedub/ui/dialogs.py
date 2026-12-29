from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFormLayout,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QWidget,
)

from .. import resources
from ..i18n import tr
from ..library import clear_cache, delete_voice, recognize, save_pcm, voicefile, voices
from ..models import SIZES
from ..paths import AUDIO, BUNDLED, HOME, WINDOWS
from .clip import ClipEditor
from .widgets import Choice, box, button, label, line, mark, row


def msg(parent, text, title="操作提示", question=False, *, directories=False):
    m = QMessageBox(parent)
    m.setWindowTitle(tr(title))
    m.setTextFormat(Qt.TextFormat.PlainText)
    m.setText(str(text)[:1600])
    if directories:
        change = m.addButton(tr("更换目录"), QMessageBox.ButtonRole.ActionRole)
        cancel = m.addButton(tr("取消"), QMessageBox.ButtonRole.RejectRole)
        go = m.addButton(tr("开始下载"), QMessageBox.ButtonRole.AcceptRole) if question else None
        m.setDefaultButton(cancel)
        m.exec()
        if m.clickedButton() == change:
            parent.preferences()
        return go is not None and m.clickedButton() == go
    if question:
        b = m.addButton(tr("确认"), QMessageBox.ButtonRole.AcceptRole)
        cancel = m.addButton(tr("取消"), QMessageBox.ButtonRole.RejectRole)
        m.setDefaultButton(cancel)
        m.exec()
        return m.clickedButton() == b
    m.addButton(tr("知道了"), QMessageBox.ButtonRole.AcceptRole)
    m.exec()


def choose_episode(parent, video, subtitle):
    m = QMessageBox(parent)
    m.setWindowTitle(tr("确认字幕用途"))
    m.setTextFormat(Qt.TextFormat.PlainText)
    m.setText(tr("当前视频为 {video}。\n如何使用 {sub}？", video=video.name, sub=subtitle.name))
    new = m.addButton(tr("开始下一集"), QMessageBox.ButtonRole.AcceptRole)
    replace = m.addButton(tr("替换本集字幕"), QMessageBox.ButtonRole.ActionRole)
    cancel = m.addButton(tr("取消"), QMessageBox.ButtonRole.RejectRole)
    m.setDefaultButton(new)
    m.setEscapeButton(cancel)
    m.exec()
    return {new: "new", replace: "replace"}.get(m.clickedButton(), "cancel")


class VoiceDialog(QDialog):
    def __init__(self, parent, selected):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setWindowTitle(tr("音色库"))
        screen = self.screen().availableGeometry()
        self.setMinimumSize(660, 400)
        self.resize(min(882, screen.width() - 32), min(644, screen.height() - 64))
        self.current = selected
        self.file = None
        layout = box(self, True, 16, 10)
        layout.addLayout(
            row(mark("voice", 21), label("本地音色库", "title"), 1, label("仅保存在这台电脑", "tag"))
        )
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        contents = QWidget()
        columns = box(contents, spacing=18)
        scroll.setWidget(contents)
        contents.setAutoFillBackground(False)
        scroll.viewport().setAutoFillBackground(False)
        layout.addWidget(scroll, 1)
        left = box(vertical=True, spacing=9)
        self.list = QListWidget()
        self.list.setFixedWidth(155)
        self.list.currentRowChanged.connect(self.changed)
        self.add = button("添加音色", "plus", "mint")
        self.add.clicked.connect(self.new)
        left.addWidget(self.list)
        self.warning = label("", "small")
        self.warning.setWordWrap(True)
        self.warning.setFixedWidth(155)
        left.addWidget(self.warning)
        left.addWidget(self.add)
        columns.addLayout(left)
        right = box(vertical=True, spacing=9)
        columns.addLayout(right, 1)
        self.title = label("添加音色", "section")
        right.addWidget(self.title)
        self.name = QLineEdit()
        self.name.setPlaceholderText(tr("音色名称，例如我的讲解声"))
        self.name.setMaxLength(45)
        right.addWidget(self.name)
        self.pick = button("导入手机录音", "folder")
        self.pick.clicked.connect(self.choose)
        right.addLayout(row((self.pick, 1), label("M4A · WAV · MP3 · AAC", "small")))
        self.clip = ClipEditor()
        right.addWidget(self.clip, 2)
        right.addWidget(label("对应的录音原文", "muted"))
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText(tr("只填写参考录音中实际说过的话。音频旁有同名 TXT 文件时可自动读取。"))
        right.addWidget(self.text, 1)
        self.text.setMinimumHeight(58)
        self.text.setAcceptDrops(False)
        self.name.setAcceptDrops(False)
        layout.addWidget(line())
        self.remove = button("删除音色", "remove", "remove")
        self.remove.clicked.connect(self.delete)
        self.save = button("保存并使用", "tick", "main")
        self.save.clicked.connect(self.commit)
        self.clip.valid.connect(self.save.setEnabled)
        cancel = button("取消")
        cancel.clicked.connect(self.reject)
        layout.addLayout(row(self.remove, 1, cancel, self.save))
        self.refresh()

    def refresh(self):
        invalid = []
        self.items = voices(invalid)
        self.warning.setVisible(bool(invalid))
        self.warning.setText(tr("已跳过 {n} 个损坏的音色，原文件已保留。", n=len(invalid)))
        self.warning.setToolTip("\n".join(invalid))
        self.list.blockSignals(True)
        self.list.clear()
        for v in self.items:
            self.list.addItem(v["name"])
        self.list.blockSignals(False)
        if self.items:
            self.list.setCurrentRow(next((i for i, v in enumerate(self.items) if v["id"] == self.current), 0))
        else:
            self.new()

    def changed(self, i):
        self.clip.clear()
        self.remove.setVisible(i >= 0)
        self.name.setReadOnly(i >= 0)
        self.text.setReadOnly(i >= 0)
        if i < 0:
            self.title.setText(tr("添加新音色"))
            self.name.clear()
            self.text.clear()
            self.file = None
            self.pick.setText(tr("导入手机录音"))
            self.pick.setEnabled(True)
            self.save.setText(tr("保存并使用"))
        else:
            v = self.items[i]
            self.file = voicefile(v)
            self.name.setText(v["name"])
            self.title.setText(tr("已保存的音色"))
            self.pick.setText(tr("参考录音  ·  %.2f 秒") % v["duration"])
            self.pick.setEnabled(False)
            self.text.setPlainText(v["text"])
            self.save.setText(tr("使用此音色"))
            self.clip.load(self.file, editable=False)

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile() and Path(urls[0].toLocalFile()).suffix.lower() in AUDIO:
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.new()
        self.use_file(Path(event.mimeData().urls()[0].toLocalFile()))
        event.acceptProposedAction()

    def new(self):
        if self.list.currentRow() < 0:
            self.changed(-1)
        else:
            self.list.setCurrentRow(-1)

    def choose(self):
        f, _ = QFileDialog.getOpenFileName(
            self,
            tr("选择录音"),
            "",
            tr("录音 ({types});;所有文件 (*)", types=" ".join("*" + ext for ext in sorted(AUDIO))),
        )
        if f:
            self.use_file(Path(f))

    def use_file(self, path):
        previous = self.file
        self.file = path
        self.pick.setText(
            self.pick.fontMetrics()
            .elidedText(path.name, Qt.TextElideMode.ElideMiddle, 240)
            .replace("&", "&&")
        )
        if not self.name.text() or (previous and self.name.text() == previous.stem):
            self.name.setText(path.stem)
        self.clip.load(path)
        self.text.clear()
        try:
            self.text.setPlainText(recognize(path))
        except Exception as e:
            msg(self, e)

    def delete(self):
        i = self.list.currentRow()
        if i < 0:
            return
        v = self.items[i]
        if not msg(
            self,
            tr(
                "删除“{name}”的本地参考副本、分句缓存和试听文件？原始录音与已导出的成片将保留。",
                name=v["name"],
            ),
            "删除音色",
            True,
        ):
            return
        self.clip.stop()
        try:
            delete_voice(v)
            self.refresh()
        except Exception as e:
            msg(self, e)

    def commit(self):
        i = self.list.currentRow()
        if i >= 0:
            self.current = self.items[i]["id"]
        else:
            if not self.file:
                return msg(self, tr("请先选择参考录音。"))
            start, length = self.clip.start.value(), self.clip.length.value()
            if (start or self.clip.wave.end < len(self.clip.wave.levels)) and self.text.toPlainText().strip():
                if not msg(
                    self,
                    tr(
                        "从 {start:.2f} 秒起，最多截取 {length:.2f} 秒。\n已试听并确认原文只对应这个片段吗？",
                        start=start,
                        length=length,
                    ),
                    "确认片段原文",
                    True,
                ):
                    self.text.setFocus()
                    return
            try:
                self.current = save_pcm(self.clip.samples(), self.name.text(), self.text.toPlainText())["id"]
            except Exception as e:
                return msg(self, e)
        self.accept()

    def done(self, r):
        self.clip.clear()
        super().done(r)


class Settings(QDialog):
    def __init__(self, parent, opt):
        super().__init__(parent)
        self.setWindowTitle(tr("配音设置"))
        self.resize(635, 470)
        self.opt = opt.copy()
        self.download = False
        self.cleared = False
        layout = box(self, True, 22, 15)
        layout.addLayout(
            row(mark("gear", 23), label("配音设置", "title"), 1, label("Qwen3-TTS · Base", "tag"))
        )
        self.device = Choice()
        self.source = Choice()
        self.device.addItem(tr("NVIDIA 显卡  ·  CUDA"), "cuda")
        self.device.addItem(tr("CPU  ·  速度较慢"), "cpu")
        self.source.addItem(tr("魔搭 ModelScope"), "ms")
        self.source.addItem("Hugging Face", "hf")
        self.source.addItem(tr("仅使用本地资源"), "offline")
        self.source.setCurrentIndex(self.source.findData(opt["source"]))
        self.device.setCurrentIndex(self.device.findData(opt["device"]))
        f = QFormLayout()
        f.setSpacing(12)
        self.path = QLineEdit(opt["models"])
        self.engine_path = QLineEdit(opt["engines"])
        self.folder_timer = QTimer(self)
        self.folder_timer.setSingleShot(True)
        self.folder_timer.timeout.connect(self.modelstate)
        self.finished.connect(self.folder_timer.stop)
        self.device.currentIndexChanged.connect(self.modelstate)
        f.addRow(tr("推理设备"), self.device)
        f.addRow(tr("模型来源"), self.source)
        if BUNDLED:
            f.addRow(tr("引擎目录"), self.folder_row(self.engine_path))
        f.addRow(tr("模型目录"), self.folder_row(self.path))
        self.info = label("", "muted")
        f.addRow(tr("资源状态"), self.info)
        layout.addLayout(f)
        self.modelstate()
        note = label("", "muted")
        note.setText(
            (
                tr("首次使用先下载配音引擎，再获取所选模型。选「仅使用本地资源」时不会自动联网。")
                if BUNDLED
                else tr("可直接选择已有的 models 目录。首次合成会按所选来源下载缺失的模型。")
            )
            + (tr("合成使用本地录音和本地权重。") if WINDOWS else tr("配音进程会禁用互联网连接。"))
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addWidget(line())
        op = button("打开数据目录", "folder", "flat")
        op.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(HOME))))
        clear = button("清理分句缓存", "remove", "flat")
        clear.clicked.connect(self.clear)
        layout.addLayout(row(op, 1, clear))
        cancel = button("取消")
        cancel.clicked.connect(self.reject)
        save = button("保存", "tick", "main")
        save.clicked.connect(self.commit)
        dl = button("下载 {size}", "down")
        dl.setProperty("caption", None)
        dl.setText(tr("下载 {size}", size=opt["size"]))
        dl.clicked.connect(lambda: self.commit(True))
        layout.addStretch()
        layout.addLayout(row(dl, 1, cancel, save))

    def folder_row(self, field):
        field.textChanged.connect(self.schedule_check)

        def choose():
            path = QFileDialog.getExistingDirectory(self, tr("选择目录"), field.text())
            if path:
                field.setText(path)

        browse = button("浏览", "folder")
        browse.clicked.connect(choose)
        return row((field, 1), browse)

    def schedule_check(self):
        self.info.setText("…")
        self.folder_timer.start(300)

    def modelstate(self):
        self.folder_timer.stop()
        try:
            options = dict(
                models=self.path.text(), engines=self.engine_path.text(), device=self.device.currentData()
            )
            state = resources.availability(options, SIZES)
            entries = [(tr("引擎"), state.engine)] if BUNDLED else []
            entries.extend(state.models.items())
            self.info.setText(
                "   /   ".join(name + tr(" 已就绪" if ok else " 待下载") for name, ok in entries)
            )
        except (OSError, RuntimeError, ValueError):
            self.info.setText(tr("路径不可用"))

    def commit(self, download=False):
        if BUNDLED and not self.engine_path.text().strip():
            return msg(self, tr("请选择引擎目录。"))
        if not self.path.text().strip():
            return msg(self, tr("请选择模型目录。"))
        if download and self.source.currentData() == "offline":
            return msg(self, tr("请先选择模型下载来源。"))
        try:
            models = str(Path(self.path.text()).expanduser().resolve())
            engines = self.opt["engines"]
            if BUNDLED:
                engines = str(Path(self.engine_path.text()).expanduser().resolve())
        except (OSError, RuntimeError, ValueError):
            return msg(self, tr("路径不可用"))
        self.download = bool(download)
        self.opt.update(
            device=self.device.currentData(),
            source=self.source.currentData(),
            engines=engines,
            models=models,
        )
        self.accept()

    def clear(self):
        if not msg(
            self,
            tr("清理所有音色生成的分句缓存和试听文件？下次将重新生成，音色库和成片会保留。"),
            tr("清理"),
            True,
        ):
            return
        try:
            clear_cache()
            self.cleared = True
        except OSError as e:
            msg(self, e)
