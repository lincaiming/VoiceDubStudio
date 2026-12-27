from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QWidget,
)

from core import (
    BUNDLED,
    CACHE,
    HOME,
    PREV,
    WINDOWS,
    Path,
    recognize,
    save_voice,
    shutil,
    voicefile,
    voices,
)
from ui_parts import Choice, Listen, box, button, label, line, mark, row
from voicesynth import model_path, ready


def msg(parent, text, title="操作提示", question=False):
    m = QMessageBox(parent)
    m.setWindowTitle(title)
    m.setTextFormat(Qt.TextFormat.PlainText)
    m.setText(str(text)[:1600])
    if question:
        b = m.addButton("确认", QMessageBox.ButtonRole.AcceptRole)
        m.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        m.exec()
        return m.clickedButton() == b
    m.addButton("知道了", QMessageBox.ButtonRole.AcceptRole)
    m.exec()


class VoiceDialog(QDialog, Listen):
    def __init__(self, parent, selected):
        super().__init__(parent)
        self.init_audio()
        self.setWindowTitle("音色库")
        self.resize(720, 485)
        self.current = selected
        self.file = None
        layout = box(self, True, 22, 14)
        layout.addLayout(
            row(mark("voice", 21), label("本地音色库", "title"), 1, label("仅保存在这台电脑", "tag"))
        )
        columns = box(spacing=18)
        layout.addLayout(columns, 1)
        left = box(vertical=True, spacing=9)
        self.list = QListWidget()
        self.list.setFixedWidth(185)
        self.list.currentRowChanged.connect(self.changed)
        self.add = button("添加音色", "plus", "mint")
        self.add.clicked.connect(self.new)
        left.addWidget(self.list)
        left.addWidget(self.add)
        columns.addLayout(left)
        right = box(vertical=True, spacing=9)
        columns.addLayout(right, 1)
        self.title = label("添加音色", "section")
        right.addWidget(self.title)
        self.name = QLineEdit()
        self.name.setPlaceholderText("音色名称，例如我的讲解声")
        self.name.setMaxLength(45)
        right.addWidget(self.name)
        self.pick = button("选择参考录音", "folder")
        self.pick.clicked.connect(self.choose)
        self.test = button("试听", "audio", "flat")
        self.test.clicked.connect(self.sample)
        right.addLayout(row((self.pick, 1), self.test))
        self.start = QDoubleSpinBox()
        self.start.setRange(0, 86400)
        self.start.setDecimals(2)
        self.start.setSuffix(" 秒")
        self.length = QDoubleSpinBox()
        self.length.setRange(3, 30)
        self.length.setValue(30)
        self.length.setSuffix(" 秒")
        self.period = QWidget()
        bx = box(self.period)
        bx.addLayout(
            row(label("起点", "muted"), (self.start, 1), label("最长截取", "muted"), (self.length, 1))
        )
        right.addWidget(self.period)
        right.addWidget(label("对应的录音原文", "muted"))
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("只填写参考录音中实际说过的话。音频旁有同名 TXT 文件时可自动读取。")
        right.addWidget(self.text, 1)
        self.hint = label("", "small")
        self.hint.setWordWrap(True)
        right.addWidget(self.hint)
        layout.addWidget(line())
        self.remove = button("删除音色", "remove", "remove")
        self.remove.clicked.connect(self.delete)
        self.save = button("保存并使用", "tick", "main")
        self.save.clicked.connect(self.commit)
        cancel = button("取消")
        cancel.clicked.connect(self.reject)
        layout.addLayout(row(self.remove, 1, cancel, self.save))
        self.refresh()

    def refresh(self):
        self.items = voices()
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
        self.player.stop()
        self.period.setVisible(i < 0)
        self.remove.setVisible(i >= 0)
        self.name.setReadOnly(i >= 0)
        self.text.setReadOnly(i >= 0)
        if i < 0:
            self.title.setText("添加新音色")
            self.name.clear()
            self.text.clear()
            self.file = None
            self.pick.setText("选择参考录音")
            self.pick.setEnabled(True)
            self.start.setValue(0)
            self.length.setValue(30)
            self.hint.setText("建议使用 6～15 秒清晰单人语音。仅使用本人或已获授权的录音。")
            self.save.setText("保存并使用")
        else:
            v = self.items[i]
            self.file = voicefile(v)
            self.name.setText(v["name"])
            self.title.setText("已保存的音色")
            self.pick.setText("参考录音  ·  %.2f 秒" % v["duration"])
            self.pick.setEnabled(False)
            self.text.setPlainText(v["text"])
            self.save.setText("使用此音色")
            self.hint.setText(
                "已在本机保存参考音频和原文，可供两个模型复用。删除会一并清除该音色的缓存和试听文件，已导出的成片保留。"
            )

    def new(self):
        self.list.setCurrentRow(-1)
        self.changed(-1)

    def choose(self):
        f, _ = QFileDialog.getOpenFileName(
            self, "选择录音", "", "录音 (*.wav *.mp3 *.m4a *.flac *.ogg *.opus *.aac);;所有文件 (*)"
        )
        if f:
            self.use_file(Path(f))

    def use_file(self, path):
        self.file = path
        self.pick.setText(self.pick.fontMetrics().elidedText(path.name, Qt.TextElideMode.ElideMiddle, 240))
        if not self.name.text():
            self.name.setText(path.stem)
        self.start.setValue(0)
        self.length.setValue(30)
        try:
            self.text.setPlainText(recognize(path))
        except Exception as e:
            msg(self, e)

    def sample(self):
        if self.player.isPlaying():
            self.player.stop()
            return
        if not self.file:
            return self.choose()
        if self.list.currentRow() < 0:
            self.listen(self.file, round(1000 * self.start.value()), round(1000 * self.length.value()))
        else:
            self.listen(self.file)

    def delete(self):
        i = self.list.currentRow()
        if i < 0:
            return
        v = self.items[i]
        if not msg(
            self,
            "删除“" + v["name"] + "”的本地参考副本、分句缓存和试听文件？原始录音与已导出的成片将保留。",
            "删除音色",
            True,
        ):
            return
        self.player.stop()
        self.player.setSource(QUrl())
        try:
            for p in (CACHE / v["id"], PREV / v["id"], voicefile(v).parent):
                if p.exists():
                    shutil.rmtree(p)
            self.refresh()
        except Exception as e:
            msg(self, e)

    def commit(self):
        i = self.list.currentRow()
        if i >= 0:
            self.current = self.items[i]["id"]
        else:
            if not self.file:
                return msg(self, "请先选择参考录音。")
            try:
                self.current = save_voice(
                    self.file,
                    self.name.text(),
                    self.text.toPlainText(),
                    self.start.value(),
                    self.length.value(),
                )["id"]
            except Exception as e:
                return msg(self, e)
        self.accept()

    def done(self, r):
        self.player.stop()
        super().done(r)


class Settings(QDialog):
    def __init__(self, parent, opt):
        super().__init__(parent)
        self.setWindowTitle("配音设置")
        self.resize(590, 415)
        self.opt = opt.copy()
        self.download = False
        layout = box(self, True, 22, 15)
        layout.addLayout(
            row(mark("gear", 23), label("配音设置", "title"), 1, label("Qwen3-TTS · Base", "tag"))
        )
        self.device = Choice()
        self.source = Choice()
        self.device.addItem("NVIDIA 显卡  ·  CUDA", "cuda")
        self.device.addItem("CPU  ·  速度较慢", "cpu")
        self.source.addItem("魔搭 ModelScope", "ms")
        self.source.addItem("Hugging Face", "hf")
        self.source.addItem("仅使用本地权重", "offline")
        self.source.setCurrentIndex(self.source.findData(opt["source"]))
        self.device.setCurrentIndex(self.device.findData(opt["device"]))
        f = QFormLayout()
        f.setSpacing(12)
        self.path = QLineEdit(opt["models"])
        b = button("浏览", "folder")
        b.clicked.connect(self.pick)
        f.addRow("推理设备", self.device)
        f.addRow("模型来源", self.source)
        f.addRow("模型目录", row((self.path, 1), b))
        self.info = label("", "muted")
        self.path.textChanged.connect(self.modelstate)
        f.addRow("已安装", self.info)
        layout.addLayout(f)
        self.modelstate()
        note = label(
            (
                "首次使用先下载配音引擎，再获取所选模型。选「仅使用本地权重」时不会自动联网。"
                if BUNDLED
                else "可直接选择已有的 models 目录。首次合成会按所选来源下载缺失的模型。"
            )
            + ("合成使用本地录音和本地权重。" if WINDOWS else "配音进程会禁用互联网连接。"),
            "muted",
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
        dl = button("下载 " + opt["size"], "down")
        dl.clicked.connect(lambda: self.commit(True))
        layout.addStretch()
        layout.addLayout(row(dl, 1, cancel, save))

    def pick(self):
        f = QFileDialog.getExistingDirectory(self, "选择模型目录", self.path.text())
        if f:
            self.path.setText(f)

    def modelstate(self):
        try:
            self.info.setText(
                " / ".join(
                    size + (" 已就绪" if ready(model_path(self.path.text(), size)) else " 待下载")
                    for size in ["0.6B", "1.7B"]
                )
            )
        except OSError:
            self.info.setText("路径不可用")

    def commit(self, download=False):
        if not self.path.text().strip():
            return msg(self, "请选择模型目录。")
        if download and self.source.currentData() == "offline":
            return msg(self, "请先选择模型下载来源。")
        self.download = bool(download)
        self.opt.update(
            device=self.device.currentData(),
            source=self.source.currentData(),
            models=str(Path(self.path.text()).expanduser().resolve()),
        )
        self.accept()

    def clear(self):
        if not msg(
            self, "清理所有音色生成的分句缓存和试听文件？下次将重新生成，音色库和成片会保留。", "清理", True
        ):
            return
        try:
            for d in (CACHE, PREV):
                shutil.rmtree(d)
                d.mkdir(mode=0o700)
        except OSError as e:
            msg(self, e)
