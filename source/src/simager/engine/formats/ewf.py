"""EWF-E01 writer (EnCase 6 compatible section layout).

Reference: libyal "Expert Witness Compression Format (EWF)" specification.

Segment 1   : file header, header2, header2, header, volume,
              {sectors, table, table2}..., next | [error2] digest hash done
Segment 2..n: file header, data, {sectors, table, table2}..., next | [error2] digest hash done

Chunks are compressed in the pipeline's thread pool (``prepare``) and laid out
strictly in source order by the writer thread (``write``).
"""
from __future__ import annotations

import os
import struct
import time
import uuid
import zlib

from ...i18n import tr
from .base import ImageWriter, OutputSet, write_all

EVF_SIGNATURE = b"EVF\x09\x0d\x0a\xff\x00"
DESCRIPTOR_SIZE = 76
MAX_TABLE_ENTRIES = 16375          # accepted by every EWF reader (FTK 1 included)
TRAILER_RESERVE = 4096
COMPRESSED_FLAG = 0x80000000


SAMPLE = 4096


def looks_incompressible(chunk) -> bool:
    """Two samples that deflate cannot shrink (encrypted or already compressed data).  Asked only after the chunk
    before was stored uncompressed, so a run of such data is not compressed in full chunk by chunk for nothing; the
    chunk is then stored as it is, as when compressing does not make it smaller."""
    n = len(chunk)
    if n < 4 * SAMPLE:
        return False
    for at in (0, n // 2):
        s = chunk[at:at + SAMPLE]
        if len(zlib.compress(s, 1)) < SAMPLE:
            return False
    return True


def adler(data) -> int:
    return zlib.adler32(data) & 0xFFFFFFFF


def segment_extension(n: int) -> str:
    """1 -> E01 ... 99 -> E99, 100 -> EAA ... (libewf naming)."""
    if n < 1:
        raise ValueError(n)
    if n <= 99:
        return f"E{n:02d}"
    n -= 100
    first = ord("E") + n // (26 * 26)
    if first > ord("Z"):
        raise ValueError("too many segments")
    return chr(first) + chr(ord("A") + (n // 26) % 26) + chr(ord("A") + n % 26)


def segment_number(ext: str) -> int | None:
    """Inverse of segment_extension ("E01" -> 1, "EAA" -> 100); None for anything else."""
    e = ext.lstrip(".").upper()
    if len(e) != 3 or e == "EXE":
        return None
    if e[0] == "E" and e[1:].isdigit():
        return int(e[1:]) or None
    if "E" <= e[0] <= "Z" and e[1:].isalpha() and e[1:].isascii():
        return 100 + (ord(e[0]) - ord("E")) * 676 + (ord(e[1]) - 65) * 26 + (ord(e[2]) - 65)
    return None


def section_descriptor(kind: str, offset: int, size: int, next_offset: int | None = None) -> bytes:
    nxt = offset + size if next_offset is None else next_offset
    head = struct.pack("<16sQQ40x", kind.encode("ascii"), nxt, size)
    return head + struct.pack("<I", adler(head))


def _clean(v) -> str:
    return str(v if v is not None else "").replace("\t", " ").replace("\r", " ").replace("\n", " ")


def build_header(meta: dict, when: float) -> bytes:
    lt = time.localtime(when)
    date = f"{lt.tm_year} {lt.tm_mon} {lt.tm_mday} {lt.tm_hour} {lt.tm_min} {lt.tm_sec}"
    vals = [meta.get("case_number"), meta.get("evidence_number"), meta.get("description"),
            meta.get("examiner"), meta.get("notes"), meta.get("version"), meta.get("platform"), date, date, "0"]
    text = "1\r\nmain\r\nc\tn\ta\te\tt\tav\tov\tm\tu\tp\r\n" + "\t".join(_clean(v) for v in vals) + "\r\n\r\n"
    return text.encode("ascii", "replace")


def build_header2(meta: dict, when: float) -> bytes:
    ts = str(int(when))
    vals = [meta.get("description"), meta.get("case_number"), meta.get("evidence_number"), meta.get("examiner"),
            meta.get("notes"), meta.get("model"), meta.get("serial"), meta.get("version"), meta.get("platform"),
            ts, ts, "0", ""]
    text = ("3\nmain\na\tc\tn\te\tt\tmd\tsn\tav\tov\tm\tu\tp\tdc\n" + "\t".join(_clean(v) for v in vals) + "\n\n"
            "srce\n0\t1\np\tn\tid\tev\ttb\tlo\tpo\tah\tgu\taq\n0\t0\n\t\t\t\t\t-1\t-1\t\t\t\n\n"
            "sub\n0\t1\np\tn\tid\tnu\tco\tgu\n0\t0\n\t\t\t\t1\t\n\n")
    return b"\xff\xfe" + text.encode("utf-16-le")


def volume_data(media_type: int, chunk_count: int, sectors_per_chunk: int, bytes_per_sector: int,
                sector_count: int, media_flags: int, compression_level: int, set_id: bytes) -> bytes:
    body = struct.pack("<B3xIIIQ12xB3x4x4x4xB3xI4x16s", media_type, chunk_count, sectors_per_chunk,
                       bytes_per_sector, sector_count, media_flags, compression_level, sectors_per_chunk, set_id)
    body = body.ljust(1048, b"\0")
    return body + struct.pack("<I", adler(body))


class EwfWriter(ImageWriter):
    format_name = "E01"

    def __init__(self, base_path: str, media_size: int, bytes_per_sector: int = 512, chunk_size: int = 32768,
                 compression: str = "deflate", level: int = 1, segment_size: int = 2 << 30,
                 meta: dict | None = None, physical: bool = True, removable: bool = False):
        if media_size % bytes_per_sector:
            raise ValueError(tr("E01: 取得サイズがセクタサイズの倍数ではありません"))
        if chunk_size % bytes_per_sector:
            raise ValueError("chunk size must be a multiple of the sector size")
        if segment_size < 1 << 20:
            raise ValueError("segment size too small")
        self.base = base_path
        self.media_size = media_size
        self.bps = bytes_per_sector
        self.chunk_size = chunk_size
        self.spc = chunk_size // bytes_per_sector
        self.compress = compression == "deflate"
        self.skip_dense = True
        self.level = level
        self.segment_size = segment_size
        self.meta = meta or {}
        self.media_type = 0x00 if removable else 0x01
        self.media_flags = 0x01 | (0x02 if physical else 0)
        self.set_id = uuid.uuid4().bytes
        self.chunk_count = -(-media_size // chunk_size)
        self.outputs = OutputSet()
        self.block_alignment = chunk_size
        self._f = None
        self._seg = 0
        self._pos = 0
        self._sectors_start = None
        self._entries: list[int] = []
        self.when = time.time()

    # -- compression (thread pool) ---------------------------------------
    def prepare(self, block):
        data = block.data
        cs = self.chunk_size
        parts, sizes = [], []
        stored = False
        for off in range(0, len(data), cs):
            c = data[off:off + cs]
            if self.compress and not (stored and self.skip_dense and looks_incompressible(c)):
                z = zlib.compress(c, self.level)
                stored = len(z) >= len(c)
                if not stored:
                    parts.append(z)
                    sizes.append((len(z), True))
                    continue
            parts.append(bytes(c))
            parts.append(struct.pack("<I", adler(c)))
            sizes.append((len(c) + 4, False))
        return b"".join(parts), sizes

    # -- layout (writer thread) --------------------------------------------
    def _w(self, data) -> int:
        n = write_all(self._f, data)
        self._pos += n
        return n

    def _section(self, kind: str, payload: bytes, next_self: bool = False) -> int:
        off = self._pos
        size = DESCRIPTOR_SIZE + len(payload) if not next_self else 0
        desc = section_descriptor(kind, off, size, off if next_self else None)
        return self._w(desc + payload)

    def _open_segment(self) -> None:
        self._seg += 1
        path = f"{self.base}.{segment_extension(self._seg)}"
        self._f = self.outputs.create(path)
        self._pos = 0
        self._w(EVF_SIGNATURE + struct.pack("<BHH", 1, self._seg, 0))
        vol = volume_data(self.media_type, self.chunk_count, self.spc, self.bps, self.media_size // self.bps,
                          self.media_flags, self._level_code(), self.set_id)
        if self._seg == 1:
            h2 = zlib.compress(build_header2(self.meta, self.when), 9)
            self._section("header2", h2)
            self._section("header2", h2)
            self._section("header", zlib.compress(build_header(self.meta, self.when), 9))
            self._section("volume", vol)
        else:
            self._section("data", vol)

    def _level_code(self) -> int:
        if not self.compress:
            return 0
        return 2 if self.level >= 9 else 1

    def _start_sectors(self) -> None:
        self._sectors_start = self._pos
        self._entries = []
        self._w(bytes(DESCRIPTOR_SIZE))  # patched in _end_sectors

    def _table_payload(self) -> bytes:
        base = self._sectors_start
        hdr = struct.pack("<I4xQ4x", len(self._entries), base)
        hdr += struct.pack("<I", adler(hdr))
        arr = struct.pack(f"<{len(self._entries)}I", *self._entries)
        return hdr + arr + struct.pack("<I", adler(arr))

    def _end_sectors(self) -> None:
        if self._sectors_start is None:
            return
        end = self._pos
        start = self._sectors_start
        desc = section_descriptor("sectors", start, end - start)
        self._f.seek(start)
        write_all(self._f, desc)
        self._f.seek(end)
        payload = self._table_payload()
        self._section("table", payload)
        self._section("table2", payload)
        self._sectors_start = None
        self._entries = []

    def _table_overhead(self, extra_entries: int) -> int:
        n = len(self._entries) + extra_entries
        return 2 * (DESCRIPTOR_SIZE + 24 + 4 * n + 4)

    def open(self) -> None:
        self._open_segment()

    def write(self, block, payload) -> int:
        blob, sizes = payload
        written = 0
        pos = 0
        i = 0
        while i < len(sizes):
            # take as many chunks as fit in the current sectors section / segment
            if self._sectors_start is None:
                if self._pos + DESCRIPTOR_SIZE + sizes[i][0] + self._table_overhead(1) + TRAILER_RESERVE \
                        > self.segment_size and self._pos > 2048:
                    self._close_segment(last=False)
                    self._open_segment()
                self._start_sectors()
            j, run = i, 0
            while j < len(sizes) and len(self._entries) + (j - i) < MAX_TABLE_ENTRIES:
                nxt = self._pos + run + sizes[j][0] + self._table_overhead(j - i + 1) + TRAILER_RESERVE
                if nxt > self.segment_size and (j > i or len(self._entries) > 0):
                    break
                run += sizes[j][0]
                j += 1
            rel = self._pos - self._sectors_start
            for size, comp in sizes[i:j]:
                if rel > 0x7FFFFFFF:
                    raise RuntimeError("EWF table offset overflow")
                self._entries.append(rel | (COMPRESSED_FLAG if comp else 0))
                rel += size
            written += self._w(memoryview(blob)[pos:pos + run])
            pos += run
            i = j
            if i < len(sizes):
                self._end_sectors()
        if len(self._entries) >= MAX_TABLE_ENTRIES:
            self._end_sectors()
        return written

    def _close_segment(self, last: bool, hashes: dict | None = None, errors: list | None = None) -> None:
        self._end_sectors()
        if not last:
            self._section("next", b"", next_self=True)
        else:
            if errors:
                self._error2(errors)
            md5 = bytes.fromhex(hashes.get("md5", "")) if hashes and hashes.get("md5") else bytes(16)
            sha1 = bytes.fromhex(hashes["sha1"]) if hashes and hashes.get("sha1") else bytes(20)
            dg = md5 + sha1 + bytes(40)
            self._section("digest", dg + struct.pack("<I", adler(dg)))
            hs = md5 + bytes(16)
            self._section("hash", hs + struct.pack("<I", adler(hs)))
            self._section("done", b"", next_self=True)
        os.fsync(self._f.fileno())
        self._f.close()

    def _error2(self, errors: list) -> None:
        entries = []
        for e in errors:
            start = e.offset // self.bps
            if start <= 0xFFFFFFFF and e.sectors <= 0xFFFFFFFF:
                entries.append(struct.pack("<II", start, e.sectors))
        if not entries:
            return
        hdr = struct.pack("<I512x", len(entries))
        hdr += struct.pack("<I", adler(hdr))
        arr = b"".join(entries)
        self._section("error2", hdr + arr + struct.pack("<I", adler(arr)))

    def finalize(self, hashes: dict, errors: list) -> None:
        self._close_segment(last=True, hashes=hashes, errors=errors)

    def describe(self) -> dict:
        return {"format": tr("E01 (EWF-E01, EnCase 6 互換セクション構成)"), "compression": "deflate" if self.compress else tr("なし"),
                "level": self.level if self.compress else 0, "chunk_size": self.chunk_size,
                "bytes_per_sector": self.bps, "segment_size": self.segment_size,
                "segments": len(self.outputs.files), "set_identifier": str(uuid.UUID(bytes=self.set_id))}
