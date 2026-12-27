"""Build the main screen once. Behavior and data live outside this layout."""

from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QButtonGroup, QGridLayout, QProgressBar, QScrollArea, QWidget

from .. import __version__
from ..i18n import LANGUAGES, tr
from ..models import SIZES
from .player import Player
from .theme import THEMES
from .timeline import Timeline
from .widgets import Choice, ShortLabel, box, button, card, connect_btn, label, line, mark, row

MODES = {
    "burn": "写入画面  ·  适合直接发布",
    "keep": "画面已有字幕  ·  只换音轨",
    "soft": "内嵌字幕轨  ·  播放器可关闭",
}


def build_layout(window):
    root = QWidget()
    root.setObjectName("root")
    window.setCentralWidget(root)
    window.setMinimumSize(760, 460)
    outer = box(root, True, spacing=0)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    content = QWidget()
    content.setObjectName("root")
    content.setMinimumSize(960, 555)
    scroll.setWidget(content)
    outer.addWidget(scroll, 1)
    layout = box(content, True, spacing=0)
    header = card("header")
    bar = box(header, margin=(23, 12, 23, 12), spacing=12)
    logo = card("brand")
    logo.setFixedSize(36, 36)
    brand = box(logo, margin=5)
    brand.addWidget(mark("wave", 26, "on_accent"))
    bar.addWidget(logo)
    bar.addWidget(label("VoiceDubStudio", "title"))
    bar.addWidget(label("v" + __version__, "small"))
    bar.addStretch()
    window.deviceText = ShortLabel("", "muted")
    window.deviceText.setMinimumWidth(74)
    window.deviceText.setMaximumWidth(182)
    bar.addWidget(mark("chip", 17, "muted"))
    bar.addWidget(window.deviceText, 1)
    window.theme = Choice()
    for key, title in THEMES.items():
        window.theme.addItem(tr(title), key)
    window.theme.setCurrentIndex(window.theme.findData(window.opt["theme"]))
    window.theme.setFixedWidth(170)
    window.theme.currentIndexChanged.connect(window.appearance_changed)
    bar.addWidget(window.theme)
    window.language = Choice()
    for code, title in LANGUAGES.items():
        window.language.addItem(title, code)
    window.language.setCurrentIndex(window.language.findData(window.opt["language"]))
    window.language.setFixedWidth(116)
    window.language.currentIndexChanged.connect(window.appearance_changed)
    bar.addWidget(window.language)
    window.lib = connect_btn(button("音色库", "voice"), window.voices_dialog)
    window.settings = connect_btn(button("设置", "gear"), window.preferences)
    bar.addWidget(window.lib)
    bar.addWidget(window.settings)
    layout.addWidget(header)
    middle = box(margin=(22, 17, 22, 17), spacing=17)
    layout.addLayout(middle, 1)
    sidebar = box(vertical=True, spacing=14)
    middle.addLayout(sidebar, 41)
    source = card()
    left = box(source, True, (16, 13, 16, 11), 9)
    window.original = connect_btn(button("原片", style="toggle"), lambda: window.display("original"))
    window.result = connect_btn(button("试听 / 成片", style="toggle"), window.switch_result)
    for b in [window.original, window.result]:
        b.setCheckable(True)
        b.setMinimumHeight(17)
    window.result.setEnabled(False)
    window.original.setChecked(True)
    left.addLayout(row(label("视频预览", "section"), 1, window.original, window.result, spacing=6))
    window.view = Player()
    left.addWidget(window.view, 1)
    window.view.openFiles.connect(window.choose_both)
    window.view.failed.connect(lambda s: window.status(s))
    left.addWidget(line())
    window.vname = ShortLabel("", "muted")
    window.sname = ShortLabel("", "muted")
    window.vbtn = connect_btn(button("导入视频", "movie"), window.choose_video)
    window.sbtn = connect_btn(button("导入字幕", "sub"), window.choose_sub)
    left.addLayout(row(window.vbtn, (window.vname, 1)))
    left.addLayout(row(window.sbtn, (window.sname, 1)))
    sidebar.addWidget(source, 1)
    opts = card()
    cfg = box(opts, True, (16, 12, 16, 15), 11)
    window.available = label("", "muted")
    cfg.addLayout(row(label("配音设置", "section"), 1, window.available))
    selector = QGridLayout()
    selector.setContentsMargins(0, 0, 0, 0)
    selector.setHorizontalSpacing(10)
    selector.setVerticalSpacing(11)
    selector.addWidget(label("模型", "muted"), 0, 0)
    window.models = QButtonGroup(window)
    window.sizes = {}
    for n, size in enumerate(SIZES):
        b = button(size + "  Base", style="toggle")
        b.setCheckable(True)
        window.models.addButton(b)
        window.sizes[size] = b
        b.setChecked(window.opt["size"] == size)
        b.clicked.connect(lambda checked, s=size: window.change_size(s))
        selector.addWidget(b, 0, n + 1)
    selector.addWidget(label("音色", "muted"), 1, 0)
    window.voicelist = Choice()
    window.voicelist.currentIndexChanged.connect(window.voice_changed)
    window.listenBtn = connect_btn(button("", "audio", "flat", "播放参考音色"), window.sample)
    window.add = connect_btn(button("", "plus", "flat", "添加音色"), lambda: window.voices_dialog(True))
    selector.addLayout(row((window.voicelist, 1), window.listenBtn, window.add, spacing=4), 1, 1, 1, 2)
    window.captions = Choice()
    for mode, text in MODES.items():
        window.captions.addItem(tr(text), mode)
    window.captions.setCurrentIndex(window.captions.findData(window.opt["mode"]))
    window.captions.currentIndexChanged.connect(window.mode_changed)
    selector.addWidget(label("字幕", "muted"), 2, 0)
    selector.addWidget(window.captions, 2, 1, 1, 2)
    selector.setColumnStretch(1, 1)
    selector.setColumnStretch(2, 1)
    cfg.addLayout(selector)
    sidebar.addWidget(opts)
    window.timeline = Timeline()
    middle.addWidget(window.timeline, 59)
    window.timeline.begin.clicked.connect(lambda: window.choose_sub() if window.project.video else window.choose_both())
    window.timeline.seek.connect(window.seek_to)
    window.timeline.edited.connect(window.edit)
    window.timeline.action.connect(window.start)
    window.view.tick.connect(window.timeline.follow)
    footer = card("footer")
    f = box(footer, margin=(22, 14, 22, 14), spacing=12)
    holder = box(vertical=True, spacing=6)
    window.state = ShortLabel("")
    window.pbar = QProgressBar()
    window.pbar.setTextVisible(False)
    window.pbar.setFixedHeight(5)
    window.pbar.setValue(0)
    holder.addWidget(window.state)
    holder.addWidget(window.pbar)
    f.addLayout(holder, 5)
    window.fname = ShortLabel("", "small")
    window.fname.setText(window.opt["folder"])
    fd = box(vertical=True, spacing=1)
    window.destination = connect_btn(button("输出目录", "folder", "flat", "更改保存位置"), window.pick_folder)
    window.openBtn = connect_btn(button("打开", style="flat"), window.open_folder)
    fd.addLayout(row(window.destination, window.openBtn, 1, spacing=2))
    fd.addWidget(window.fname)
    f.addSpacing(14)
    f.addLayout(fd, 3)
    window.abortBtn = connect_btn(button("取消任务", "x", "remove"), window.cancel)
    window.preview = connect_btn(button("试听片头", "audio"), lambda: window.start("preview"))
    window.full = connect_btn(button("一键合成", "export", "main", sz=19), lambda: window.start("full"))
    for b in (window.abortBtn, window.preview, window.full):
        b.setFixedHeight(45)
        f.addWidget(b)
    window.full.setMinimumWidth(140)
    window.full.setStyleSheet("font-size: 15px;")
    window.preview.setMinimumWidth(112)
    window.abortBtn.hide()
    outer.addWidget(footer)
    window.locked = [
        window.language,
        window.lib,
        window.settings,
        window.vbtn,
        window.sbtn,
        window.voicelist,
        window.captions,
        window.add,
        window.destination,
        window.preview,
        window.full,
        *window.sizes.values(),
    ]
    window.shortcut = QShortcut(QKeySequence("Ctrl+O"), window)
    window.shortcut.activated.connect(window.choose_both)
