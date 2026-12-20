"""Minimal EWF-E01 reader (structure parser + chunk decoder).

Used to inspect our own output (stored hashes, error2) and as a fallback when
libewf is unavailable.  It is *not* independent of the writer; verification
prefers libewf.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

from ..i18n import tr
from ..winapi.fileinfo import long_path


@dataclass
class ChunkRef:
    file: str
    offset: int
    size: int
    compressed: bool


@dataclass
class EwfImage:
    files: list[str]
    media_size: int = 0
    bytes_per_sector: int = 0
    sectors_per_chunk: int = 0
    chunk_count: int = 0
    chunks: list[ChunkRef] = field(default_factory=list)
    md5: str = ""
    sha1: str = ""
    errors: list[tuple[int, int]] = field(default_factory=list)
    sections: list[tuple[str, str, int, int]] = field(default_factory=list)
    done: bool = False

    @property
    def chunk_size(self) -> int:
        return self.sectors_per_chunk * self.bytes_per_sector


def _sections(f, path, img):
    f.seek(0)
    head = f.read(13)
    if head[:8] != b"EVF\x09\x0d\x0a\xff\x00":
        raise ValueError(tr("EWF シグネチャがありません: {path}", path=path))
    off = 13
    size_total = f.seek(0, 2)
    while off + 76 <= size_total:
        f.seek(off)
        d = f.read(76)
        kind = d[:16].split(b"\0")[0].decode("ascii", "replace")
        nxt, size = struct.unpack_from("<QQ", d, 16)
        if zlib.adler32(d[:72]) & 0xFFFFFFFF != struct.unpack_from("<I", d, 72)[0]:
            raise ValueError(tr("セクション記述子のチェックサム不一致: {path} @ {off}", path=path, off=off))
        img.sections.append((path, kind, off, size))
        yield kind, off, size
        if kind in ("next", "done") or nxt == off:
            return
        off = nxt


def open_ewf(files: list[str]) -> EwfImage:
    img = EwfImage(files=list(files))
    for path in files:
        with open(long_path(path), "rb") as f:
            sectors_end = None
            have_table = False
            for kind, off, size in _sections(f, path, img):
                f.seek(off + 76)
                if kind in ("volume", "data") and not img.bytes_per_sector:
                    v = f.read(1052)
                    img.chunk_count, img.sectors_per_chunk, img.bytes_per_sector, sectors = \
                        struct.unpack_from("<IIIQ", v, 4)
                    img.media_size = sectors * img.bytes_per_sector
                elif kind == "sectors":
                    sectors_end = off + size
                    have_table = False
                elif kind in ("table", "table2"):
                    if kind == "table2" and have_table:
                        continue
                    hdr = f.read(24)
                    n, base = struct.unpack_from("<I4xQ", hdr)
                    ents = struct.unpack(f"<{n}I", f.read(4 * n))
                    offs = [base + (e & 0x7FFFFFFF) for e in ents]
                    ends = offs[1:] + [sectors_end if sectors_end is not None else off]
                    for e, o, end in zip(ents, offs, ends):
                        img.chunks.append(ChunkRef(path, o, end - o, bool(e & 0x80000000)))
                    have_table = True
                elif kind == "hash":
                    img.md5 = f.read(16).hex()
                elif kind == "digest":
                    d = f.read(36)
                    img.md5 = img.md5 or d[:16].hex()
                    if any(d[16:36]):
                        img.sha1 = d[16:36].hex()
                elif kind == "error2":
                    n = struct.unpack("<I", f.read(520)[:4])[0]
                    for i in range(n):
                        img.errors.append(struct.unpack("<II", f.read(8)))
                elif kind == "done":
                    img.done = True
    return img


def read_chunk(f, ref: ChunkRef, expect: int) -> bytes:
    f.seek(ref.offset)
    raw = f.read(ref.size)
    if ref.compressed:
        data = zlib.decompress(raw)
    else:
        data, ck = raw[:-4], struct.unpack("<I", raw[-4:])[0]
        if zlib.adler32(data) & 0xFFFFFFFF != ck:
            raise ValueError(tr("チャンクのチェックサム不一致 @ {file}:{off}", file=ref.file, off=ref.offset))
    if len(data) != expect:
        raise ValueError(tr("チャンク長不一致 @ {file}:{off} ({got} != {expect})", file=ref.file, off=ref.offset, got=len(data),
                            expect=expect))
    return data


def iter_media(img: EwfImage):
    handles = {p: open(long_path(p), "rb") for p in img.files}
    try:
        cs = img.chunk_size
        remaining = img.media_size
        for ref in img.chunks:
            if remaining <= 0:
                break
            n = min(cs, remaining)
            yield read_chunk(handles[ref.file], ref, n)
            remaining -= n
        if remaining:
            raise ValueError(tr("チャンクが不足しています（残り {n} バイト）", n=remaining))
    finally:
        for h in handles.values():
            h.close()
