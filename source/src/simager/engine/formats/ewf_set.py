"""EWF (E01 / Ex01): the segment files of one image, decided from what is inside each file.

A file belongs to the image only if it has the EWF signature, its header's segment number matches its
name, its set identifier matches the others, and the chain runs from segment 1 through "next" sections
to the one "done" section.  Every reader (libewf, the internal reader, conversion, restore, the image
view) is given this list; nothing searches for segments again.
"""
from __future__ import annotations

import os
import struct
import zlib
from dataclasses import dataclass

from ...i18n import tr
from ...winapi.fileinfo import display_path, long_path
from ..reader import SegmentError

EWF1_SIG = b"EVF\x09\x0d\x0a\xff\x00"
EWF2_SIG = b"EVF2\x0d\x0a\x81\x00"
DESCRIPTOR = 76
VOLUME_SECTIONS = ("volume", "disk", "data")
MAX_SEGMENTS = 14971
EX_MAX_SEGMENTS = 2127
EX_DESCRIPTOR = 64
EX_ENDS = {0x0D: "next", 0x0F: "done"}


def extension(n: int) -> str:
    """1 -> E01 ... 99 -> E99, 100 -> EAA ... 701 -> EXD, 702 -> EXE ... 776 -> FAA (libewf naming)."""
    if not 1 <= n <= MAX_SEGMENTS:
        raise ValueError(n)
    if n <= 99:
        return f"E{n:02d}"
    n -= 100
    return chr(ord("E") + n // 676) + chr(ord("A") + (n // 26) % 26) + chr(ord("A") + n % 26)


def ext_number(ext: str) -> int | None:
    """Inverse of :func:`extension` (``EXE`` is segment 702: whether it is one is decided by its content)."""
    e = ext.lstrip(".").upper()
    if len(e) != 3 or not e.isascii():
        return None
    if e[0] == "E" and e[1:].isdigit():
        return int(e[1:]) or None
    if "E" <= e[0] <= "Z" and e[1:].isalpha():
        n = 100 + (ord(e[0]) - ord("E")) * 676 + (ord(e[1]) - 65) * 26 + (ord(e[2]) - 65)
        return n if n <= MAX_SEGMENTS else None
    return None


def ex_extension(n: int) -> str:
    """1 -> Ex01 ... 99 -> Ex99, 100 -> ExAA ... 775 -> ExZZ, 776 -> EyAA ... 2127 -> EzZZ (libewf naming)."""
    if not 1 <= n <= EX_MAX_SEGMENTS:
        raise ValueError(n)
    if n <= 99:
        return f"Ex{n:02d}"
    n -= 100
    return "E" + chr(ord("x") + n // 676) + chr(ord("A") + (n // 26) % 26) + chr(ord("A") + n % 26)


def ex_number(ext: str) -> int | None:
    e = ext.lstrip(".").upper()
    if len(e) != 4 or e[0] != "E" or e[1] not in "XYZ" or not e.isascii():
        return None
    if e[1] == "X" and e[2:].isdigit():
        return int(e[2:]) or None
    if e[2:].isalpha():
        return 100 + (ord(e[1]) - ord("X")) * 676 + (ord(e[2]) - 65) * 26 + (ord(e[3]) - 65)
    return None


@dataclass
class Segment:
    path: str
    number: int
    end: str | None          # "next" / "done" / None (not found)
    set_id: bytes | None
    error: str = ""


def read_segment(path: str) -> Segment | None:
    """The header and section chain of one E01 segment (None if it has no EWF signature)."""
    try:
        with open(long_path(path), "rb") as f:
            head = f.read(13)
            if len(head) < 13 or head[:8] != EWF1_SIG:
                return None
            number = struct.unpack_from("<H", head, 9)[0]
            total = f.seek(0, 2)
            off, seen, end, set_id, error = 13, set(), None, None, ""
            while off + DESCRIPTOR <= total:
                if off in seen:
                    error = tr("セクションのつながりが壊れています（offset={off}）", off=off)
                    break
                seen.add(off)
                f.seek(off)
                d = f.read(DESCRIPTOR)
                if zlib.adler32(d[:72]) & 0xFFFFFFFF != struct.unpack_from("<I", d, 72)[0]:
                    error = tr("セクション記述子のチェックサムが合いません（offset={off}）", off=off)
                    break
                kind = d[:16].split(b"\0")[0].decode("ascii", "replace")
                nxt, size = struct.unpack_from("<QQ", d, 16)
                if kind in VOLUME_SECTIONS and set_id is None and size >= DESCRIPTOR + 80:
                    f.seek(off + DESCRIPTOR + 64)
                    g = f.read(16)
                    set_id = g if len(g) == 16 and g.strip(b"\0") else None
                if kind in ("next", "done"):
                    end = kind
                    break
                if nxt <= off:
                    error = tr("セクションのつながりが壊れています（offset={off}）", off=off)
                    break
                off = nxt
    except OSError as e:
        raise SegmentError(tr("{name} を読めません: {e}", name=os.path.basename(path), e=e))
    return Segment(path, number, end, set_id, error)


def _candidates(path: str, number_of) -> dict[int, str]:
    folder, name = os.path.split(path)
    stem = os.path.splitext(name)[0]
    out: dict[int, str] = {}
    try:
        names = os.listdir(long_path(folder or "."))
    except OSError as e:
        raise SegmentError(tr("フォルダを読めません: {e}", e=e))
    for n in names:
        b, e = os.path.splitext(n)
        k = number_of(e)
        if k and os.path.normcase(b) == os.path.normcase(stem):
            p = os.path.join(folder, n)
            if os.path.isfile(long_path(p)):
                out.setdefault(k, p)
    return out


def resolve(path: str) -> tuple[list[str], list[str]]:
    """Every segment of the E01 image ``path`` belongs to, first to last, and notes to show."""
    path = display_path(os.path.normpath(os.path.abspath(path)))
    name = os.path.basename(path)
    sel = read_segment(path)
    if sel is None:
        raise SegmentError(tr("{name} には E01 の署名（EVF）がありません。壊れているか、E01 ではないファイルです", name=name))
    if sel.error:
        raise SegmentError(tr("{name}: {err}", name=name, err=sel.error))
    if ext_number(os.path.splitext(path)[1]) is None:
        if sel.number == 1 and sel.end == "done":
            return [path], []
        raise SegmentError(tr("{name} はファイル名が E01 の分割の名前（.E01、.E02 …）になっていないため、残りのセグメントを探せません", name=name))
    cands = _candidates(path, ext_number)
    base = os.path.splitext(path)[0]
    files: list[str] = []
    set_id = None
    n = 1
    while True:
        p = cands.get(n)
        if p is None:
            if n == 1:
                raise SegmentError(tr("分割イメージの先頭のファイル {name} が見つかりません。分割したファイルをすべて同じフォルダに置いてください",
                                      name=os.path.basename(f"{base}.E01")))
            raise SegmentError(tr("分割イメージのファイル {name} が見つかりません（{prev} は続きがある印で終わっています）。分割したファイルをすべてそろえてください",
                                  name=os.path.basename(f"{base}.{extension(n)}"), prev=os.path.basename(files[-1])))
        seg = sel if os.path.normcase(p) == os.path.normcase(path) else read_segment(p)
        pn = os.path.basename(p)
        if seg is None:
            raise SegmentError(tr("{name} は E01 のセグメントではありません（EWF の署名がありません）。分割イメージの {n} 番目が見つかりません",
                                  name=pn, n=n))
        if seg.error:
            raise SegmentError(tr("{name}: {err}", name=pn, err=seg.error))
        if seg.number != n:
            raise SegmentError(tr("{name} の中に記録されたセグメント番号（{got}）が、ファイル名の番号（{n}）と合いません",
                                  name=pn, got=seg.number, n=n))
        if seg.set_id is not None:
            if set_id is None:
                set_id = seg.set_id
            elif seg.set_id != set_id:
                raise SegmentError(tr("{name} は別のイメージのセグメントです（セット識別子が {first} と違います）",
                                      name=pn, first=os.path.basename(files[0])))
        files.append(p)
        if seg.end == "done":
            break
        if seg.end != "next":
            raise SegmentError(tr("{name} に終わりの印（next / done）がありません。ファイルが途中で切れている可能性があります", name=pn))
        n += 1
        if n > MAX_SEGMENTS:
            raise SegmentError(tr("セグメントの数が多すぎます"))
    keys = {os.path.normcase(f) for f in files}
    if os.path.normcase(path) not in keys:
        raise SegmentError(tr("選んだ {name} は、{first} から始まるイメージのセグメントではありません（{last} で終わっています）",
                              name=name, first=os.path.basename(files[0]), last=os.path.basename(files[-1])))
    for k in sorted(k for k in cands if k > n):
        later = read_segment(cands[k])
        if later is not None and set_id is not None and later.set_id == set_id:
            raise SegmentError(tr("{last} で終わっているのに、同じイメージのセグメント {name} がその後にあります",
                                  last=os.path.basename(files[-1]), name=os.path.basename(cands[k])))
    notes = [] if os.path.normcase(files[0]) == os.path.normcase(path) else [
        tr("指定ファイルは先頭セグメントではないため {name} から読み込みます", name=os.path.basename(files[0]))]
    return files, notes


def read_ex_segment(path: str) -> Segment | None:
    """Header of an Ex01 segment, and how it ends: the last section descriptor (64 bytes at the end of the file,
    Adler-32 over its first 60 bytes) is "next" in every segment but the last, which ends with "done"."""
    try:
        with open(long_path(path), "rb") as f:
            h = f.read(32)
            if len(h) < 32 or h[:8] != EWF2_SIG:
                return None
            number, set_id = struct.unpack_from("<I", h, 12)[0], h[16:32]
            size = f.seek(0, 2)
            if size < 32 + EX_DESCRIPTOR:
                return Segment(path, number, None, set_id)
            f.seek(size - EX_DESCRIPTOR)
            d = f.read(EX_DESCRIPTOR)
    except OSError as e:
        raise SegmentError(tr("{name} を読めません: {e}", name=os.path.basename(path), e=e))
    if zlib.adler32(d[:60]) != struct.unpack_from("<I", d, 60)[0]:
        return Segment(path, number, None, set_id,
                       tr("最後のセクションの記述子が壊れています（チェックサムが合いません）。ファイルが途中で切れている可能性があります"))
    return Segment(path, number, EX_ENDS.get(struct.unpack_from("<I", d, 0)[0]), set_id)


def resolve_ex(path: str) -> tuple[list[str], list[str]]:
    """Ex01 (EWF2): every segment from 1 through "next" sections to the one "done" section, all with the same set
    identifier and the segment number of their name."""
    path = display_path(os.path.normpath(os.path.abspath(path)))
    name = os.path.basename(path)
    sel = read_ex_segment(path)
    if sel is None:
        raise SegmentError(tr("{name} には Ex01 の署名がありません", name=name))
    if sel.error:
        raise SegmentError(tr("{name}: {err}", name=name, err=sel.error))
    if ex_number(os.path.splitext(path)[1]) is None:
        if sel.number == 1 and sel.end == "done":
            return [path], []
        raise SegmentError(tr("{name} はファイル名が Ex01 の分割の名前（.Ex01、.Ex02 …）になっていないため、残りのセグメントを探せません",
                              name=name))
    cands = _candidates(path, ex_number)
    base = os.path.splitext(path)[0]
    files: list[str] = []
    n = 1
    while True:
        p = cands.get(n)
        if p is None:
            if n == 1:
                raise SegmentError(tr("分割イメージの先頭のファイル {name} が見つかりません。分割したファイルをすべて同じフォルダに置いてください",
                                      name=os.path.basename(f"{base}.Ex01")))
            raise SegmentError(tr("分割イメージのファイル {name} が見つかりません（{prev} は続きがある印で終わっています）。分割したファイルをすべてそろえてください",
                                  name=os.path.basename(f"{base}.{ex_extension(n)}"), prev=os.path.basename(files[-1])))
        seg = sel if os.path.normcase(p) == os.path.normcase(path) else read_ex_segment(p)
        pn = os.path.basename(p)
        if seg is None or seg.number != n or seg.set_id != sel.set_id:
            raise SegmentError(tr("{name} は、このイメージの {n} 番目のセグメントではありません（署名・番号・セット識別子のいずれかが違います）",
                                  name=pn, n=n))
        if seg.error:
            raise SegmentError(tr("{name}: {err}", name=pn, err=seg.error))
        files.append(p)
        if seg.end == "done":
            break
        if seg.end != "next":
            raise SegmentError(tr("{name} に終わりの印（next / done）がありません。ファイルが途中で切れている可能性があります", name=pn))
        n += 1
        if n > EX_MAX_SEGMENTS:
            raise SegmentError(tr("セグメントの数が多すぎます"))
    if os.path.normcase(path) not in {os.path.normcase(f) for f in files}:
        raise SegmentError(tr("選んだ {name} は、{first} から始まるイメージのセグメントではありません（{last} で終わっています）",
                              name=name, first=os.path.basename(files[0]), last=os.path.basename(files[-1])))
    for k in sorted(k for k in cands if k > n):
        try:
            later = read_ex_segment(cands[k])
        except SegmentError:
            continue
        if later is not None and later.set_id == sel.set_id:
            raise SegmentError(tr("{last} で終わっているのに、同じイメージのセグメント {name} がその後にあります",
                                  last=os.path.basename(files[-1]), name=os.path.basename(cands[k])))
    notes = [] if os.path.normcase(files[0]) == os.path.normcase(path) else [
        tr("指定ファイルは先頭セグメントではないため {name} から読み込みます", name=os.path.basename(files[0]))]
    return files, notes
