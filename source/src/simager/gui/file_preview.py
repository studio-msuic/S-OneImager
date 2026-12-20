"""ファイルの読み取りとプレビュー内容の組み立て（Qt 非依存）。最初は先頭だけを読み、続きは画面の側で必要な分を読む。"""
from __future__ import annotations

import codecs
import os
from dataclasses import dataclass

from ..i18n import tr
from ..winapi import fileinfo as fi

TEXT_CHUNK = 1 << 20
TEXT_EXTS = {".txt", ".csv", ".log", ".xml", ".json", ".ini", ".md", ".html", ".htm", ".bat", ".ps1", ".py", ".c", ".h"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".gif"}

SIGNATURES = [
    (b"PK\x03\x04", tr("ZIP / Office 2007 以降 (PK)")),
    (b"PK\x05\x06", tr("ZIP（空のアーカイブ, PK）")),
    (b"%PDF", "PDF"),
    (b"MZ", tr("実行ファイル (MZ)")),
    (b"\x89PNG\r\n\x1a\n", tr("PNG 画像")),
    (b"SQLite format 3\x00", tr("SQLite データベース")),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", tr("OLE2 複合ファイル（旧 Office / msg）")),
    (b"EVF\x09\x0d\x0a\xff\x00", tr("EWF イメージ (E01)")),
    (b"GIF87a", tr("GIF 画像")),
    (b"GIF89a", tr("GIF 画像")),
]


@dataclass
class Preview:
    kind: str                  # text / image / hex / message
    text: str = ""
    data: bytes = b""
    note: str = ""
    signature: str = ""
    encoding: str = ""
    codec: str = ""


def read_head(path: str, limit: int) -> bytes:
    return read_range(path, 0, limit)


def read_range(path: str, offset: int, length: int) -> bytes:
    with open(fi.long_path(path), "rb") as f:
        f.seek(offset)
        return f.read(length)


def detect_signature(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        if data[6:10] == b"JFIF":
            return tr("JPEG 画像 (JFIF)")
        if data[6:10] == b"Exif":
            return tr("JPEG 画像 (Exif)")
        return tr("JPEG 画像")
    for magic, name in SIGNATURES:
        if data.startswith(magic):
            return name
    return ""


def hex_dump(data: bytes) -> str:
    from .hex_view import hex_line
    return "\n".join(hex_line(off, data[off:off + 16]) for off in range(0, len(data), 16))


def decode_text(data: bytes, truncated: bool) -> tuple[str, str, str] | None:
    """(文字列, エンコーディング名, codec)。UTF-8(BOM付き) → UTF-16(BOM) → UTF-8 → Shift_JIS の順で厳密に試す。"""
    final = not truncated
    attempts = []
    if data.startswith(codecs.BOM_UTF8):
        attempts.append((tr("UTF-8 (BOM付き)"), "utf-8-sig"))
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        attempts.append((tr("UTF-16 (BOM付き)"), "utf-16"))
    elif b"\x00" in data:
        return None
    else:
        attempts += [("UTF-8", "utf-8"), ("Shift_JIS (CP932)", "cp932")]
    for label, codec in attempts:
        try:
            return codecs.getincrementaldecoder(codec)("strict").decode(data, final=final), label, codec
        except UnicodeDecodeError:
            continue
    return None


def make_preview(path: str, size: int | None, read=None) -> Preview:
    """画像は全体を、それ以外は先頭 TEXT_CHUNK を読んで組み立てる。read(path, limit) は差し替え可能。
    data には読んだバイト列をそのまま入れ、文字・16 進の続きは画面の側で読む。"""
    read = read or read_head
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGE_EXTS:
        data = read(path, size if size else TEXT_CHUNK)
        return Preview("image", data=data, signature=detect_signature(data))
    data = read(path, TEXT_CHUNK)
    truncated = size is not None and size > len(data) or (size is None and len(data) >= TEXT_CHUNK)
    sig = detect_signature(data)
    if ext in TEXT_EXTS:
        dec = decode_text(data, truncated)
        if dec is not None:
            return Preview("text", text=dec[0], signature=sig, encoding=dec[1], codec=dec[2], data=data)
        return Preview("hex", note=tr("文字コードを判定できないため 16 進で表示"), signature=sig, data=data)
    return Preview("hex", signature=sig, data=data)
