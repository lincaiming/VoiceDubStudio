"""Application-wide semantic colors for native Qt controls, QSS and custom painting."""

from string import Template

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

from ..paths import ROOT

THEMES = {
    "dark": "石墨青绿",
    "light": "雾白青绿",
    "atelier_obsidian": "黑曜紫",
    "atelier_porcelain": "瓷白蓝",
    "atelier_bronze": "炭金色",
    "system": "跟随系统",
}
_ROLES = "bg surface raised field border text muted accent on_accent selected hover warning active".split()
_SWATCHES = {
    "dark": "10161e 171f29 1c2733 111923 2d3b49 e4edf4 98a9b9 65d5bf 102b25 24443d 263542 e6bc74 78e2cd",
    "light": "edf2f6 ffffff f4f7fa f7f9fc cdd9e3 263b49 536d80 117a69 ffffff deefe9 e5edf3 936515 0f705f",
    "atelier_obsidian": "0c1018 171c27 202737 121824 323b4c f0f3fa adb8cc a69bff 15142c 302f52 293244 f4bf77 b8afff",
    "atelier_porcelain": "eff2f7 ffffff f6f8fc f6f8fc cdd6e3 212c42 56647b 514dcd ffffff e9e8ff e9edf7 91551d 4541b9",
    "atelier_bronze": "121313 1c1e20 26292b 161819 3b4245 f0efeb b8bbb8 f3c17b 292018 42372a 303337 ffad70 ffd399",
}


def palette_for(name, scheme):
    if name == "system":
        name = "light" if scheme == Qt.ColorScheme.Light else "dark"
    values = _SWATCHES.get(name, _SWATCHES["dark"])
    colors = {k: "#" + v for k, v in zip(_ROLES, values.split(), strict=True)}
    if QColor(colors["bg"]).lightness() > 127:
        colors.update(danger="#a3323a", error_bg="#fff0f0", disabled="#798693")
    else:
        colors.update(danger="#ffb4ab", error_bg="#44282a", disabled="#778698")
    return colors


_colors = palette_for("dark", Qt.ColorScheme.Unknown)


def color(role):
    return _colors[role]


def apply_theme(name):
    app = QApplication.instance()
    _colors.update(palette_for(name, app.styleHints().colorScheme()))
    palette = QPalette()
    for key, role in {
        "Window": "bg",
        "Button": "raised",
        "AlternateBase": "raised",
        "Base": "field",
        "WindowText": "text",
        "Text": "text",
        "ButtonText": "text",
        "Highlight": "accent",
        "HighlightedText": "on_accent",
        "PlaceholderText": "muted",
        "ToolTipBase": "raised",
        "ToolTipText": "text",
        "Link": "accent",
        "BrightText": "danger",
    }.items():
        palette.setColor(QPalette.ColorRole[key], QColor(color(role)))
    for key in ("Text", "ButtonText", "WindowText"):
        palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole[key], QColor(color("disabled")))
    app.setPalette(palette)
    sheet = Template((ROOT / "style.qss").read_text(encoding="utf-8"))
    app.setStyleSheet(sheet.substitute(_colors))
