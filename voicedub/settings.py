"""Persistent preferences, defaults and validation for both launchers and the GUI."""

from pathlib import Path

from .models import SIZES
from .paths import HOME, ROOT, SETTINGS, read_json

DEFAULTS = dict(
    size="0.6B",
    engines=str(HOME / "engines"),
    theme="dark",
    language="zh",
    source="ms",
    device="cuda",
    voice="",
    models=str(HOME / "models"),
    folder=str(Path.home() / "Videos" / "配音成片"),
    mode="burn",
    video="",
    subs="",
)


def load_settings():
    data = read_json(SETTINGS, {})
    options = DEFAULTS.copy()
    if isinstance(data, dict):
        options.update({key: data[key] for key in DEFAULTS if isinstance(data.get(key), str)})
    marker = ROOT / ".venv" / ".ready"
    if not SETTINGS.exists() and marker.is_file() and marker.read_text().strip() == "cpu":
        options["device"] = "cpu"

    for key, valid in (
        ("size", SIZES),
        ("source", ("hf", "ms", "offline")),
        ("device", ("cpu", "cuda")),
        ("mode", ("soft", "keep", "burn")),
    ):
        if options[key] not in valid:
            options[key] = DEFAULTS[key]
    for key in ("models", "folder", "engines"):
        if not options[key].strip():
            options[key] = DEFAULTS[key]
    return options
