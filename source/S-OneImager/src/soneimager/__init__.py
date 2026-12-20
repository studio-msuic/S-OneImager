"""S-One Imager: one button that makes a full copy of every internal disk onto the USB drive it runs from.

The acquisition itself is S-Imager's engine (package ``simager`` in ../src), unchanged.
"""
import os
import sys

__version__ = "1.0.6"


def app_root() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def log_dir() -> str:
    return os.path.join(app_root(), "logs")


def work_dir(root: str | None = None) -> str:
    return os.path.join(root or app_root(), "work")


ORG_FILE = "org_settings.json"
LANGUAGES = ("auto", "ja", "en")


def org_settings_path(root: str | None = None) -> str:
    return os.path.join(root or app_root(), ORG_FILE)


def org_language(root: str | None = None) -> str:
    """"language" of org_settings.json next to the program (read only); anything unusable gives "auto"."""
    import json
    try:
        with open(org_settings_path(root), "rb") as f:
            data = f.read(1 << 20)
        try:
            raw = json.loads(data.decode("utf-8-sig"))
        except UnicodeDecodeError:
            raw = json.loads(data.decode("cp932"))
    except (OSError, ValueError):
        return "auto"
    v = raw.get("language") if isinstance(raw, dict) else None
    return v if isinstance(v, str) and v in LANGUAGES else "auto"
