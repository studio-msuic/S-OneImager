"""UI / log language.

The Japanese text in the source is the message key.  ``tr`` returns it unchanged
in Japanese, so Japanese output is exactly what the code says; in English it is
looked up in the catalog modules (``EN`` dicts).  With keyword arguments the
text is a ``str.format`` template (so literal braces are written ``{{ }}``).

The language is fixed for the life of a process and passed to child processes
(engine, verification workers) through ``SIMAGER_LANG``; changing it in the GUI
takes effect at the next start.
"""
from __future__ import annotations

import os

LANGUAGES = (("auto", "自動 / Auto"), ("ja", "日本語"), ("en", "English"))
ENV = "SIMAGER_LANG"

_catalog: dict[str, str] | None = None


def os_language() -> str:
    try:
        import ctypes
        lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
    except (AttributeError, OSError):
        return "en"
    return "ja" if lid & 0x3FF == 0x11 else "en"


def resolve(choice: str | None) -> str:
    return choice if choice in ("ja", "en") else os_language()


def _initial() -> str:
    v = os.environ.get(ENV, "")
    return v if v in ("ja", "en") else os_language()


LANG = _initial()


def set_language(lang: str) -> str:
    """Fix this process's language (call before the UI and job modules are imported)."""
    global LANG, _catalog
    LANG = resolve(lang)
    _catalog = None
    os.environ[ENV] = LANG
    return LANG


def init_from_settings(settings: dict) -> str:
    return set_language(settings.get("language", "auto"))


def english() -> dict[str, str]:
    global _catalog
    if _catalog is None:
        from .catalog import merged
        _catalog = merged()
    return _catalog


def tr(key: str, /, **kw) -> str:
    if LANG == "en":
        key = english().get(key, key)
    return key.format(**kw) if kw else key


def is_en() -> bool:
    return LANG == "en"
