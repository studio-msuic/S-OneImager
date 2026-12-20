"""Texts: the Japanese text is the key; English comes from en.EN, then from S-Imager's catalog."""
from __future__ import annotations

from simager import i18n

from .en import EN


def tr(key: str, /, **kw) -> str:
    if i18n.is_en():
        key = EN.get(key) or i18n.english().get(key, key)
    return key.format(**kw) if kw else key
