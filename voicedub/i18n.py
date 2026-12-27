"""Only application messages are translated. User content is never used as a key."""

import os

from .english import EN

LANGUAGES = {"zh": "简体中文", "en": "English"}
_language = os.getenv("VDS_LANGUAGE", "zh")


def set_language(code):
    global _language
    _language = code if code in LANGUAGES else "zh"


def language():
    return _language


def tr(message, **values):
    text = EN.get(message, message) if _language == "en" else message
    return text.format(**values) if values else text


STATUS = {
    "new": "待配音",
    "updated": "已修改",
    "cached": "已缓存",
    "running": "合成中",
    "generated": "已生成",
    "aligned": "已对齐",
    "fast": "语速偏快",
    "pause": "停顿较长",
    "invalid": "需修改",
    "outside": "超出片长",
}
