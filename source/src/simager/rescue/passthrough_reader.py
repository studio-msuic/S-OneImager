"""Rescue reads through SCSI pass-through (READ(16)) with a per-command time limit and the device's sense data.

attach() checks the path first (capacity and a few sectors must match the normal read-only handle) and falls back
to the normal reads whenever anything does not match.  The optional SCT ERC read timer is set after the check and
restored by detach().
"""
from __future__ import annotations

import collections
import hashlib
import time

from ..device import sct_erc
from ..engine.reader import _Slot
from ..i18n import tr
from ..winapi import kernel as k
from ..winapi import passthrough as pt

ERROR_HANDLE_EOF = 38
ERROR_IO_DEVICE = 1117
ERROR_NO_MEDIA = 1112
DEFAULT_MAX = 64 * 1024
CAP = 1 << 20


class PassthroughReader:
    def __init__(self, src, ch: pt.Channel, timeout: int, max_bytes: int):
        self.src = src
        self.ch = ch
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.sense = collections.Counter()
        self.timeouts = 0
        self.reads = 0

    def read_sync(self, offset: int, addr: int, length: int, slot=None) -> int:
        self.ch.cancel = self.src.cancel
        pos = 0
        while pos < length:
            n = min(self.max_bytes, length - pos)
            err = self._read(offset + pos, addr + pos, n)
            if err:
                return err
            pos += n
        return 0

    def _read(self, off: int, addr: int, n: int) -> int:
        ss = self.src.sector_size
        cdb = pt.read16(off // ss, n // ss)
        for attempt in range(2):
            self.reads += 1
            r = self.ch.scsi(cdb, pt.DATA_IN, n, addr, self.timeout)
            if r.err:
                if r.err == 121:
                    self.timeouts += 1
                return r.err
            if r.status == 0:
                return 0 if r.transferred == n else ERROR_HANDLE_EOF
            if r.status != pt.CHECK_CONDITION:
                return ERROR_IO_DEVICE
            s = pt.parse_sense(r.sense)
            if s is None:
                return ERROR_IO_DEVICE
            key, asc, ascq = s
            if key == 0x6 and attempt == 0:
                continue
            if key in (0x0, 0x1):
                return 0 if r.transferred == n else ERROR_HANDLE_EOF
            if key == 0x2 and asc == 0x3A:
                return ERROR_NO_MEDIA
            code = pt.sense_code(key, asc, ascq)
            self.sense[code] += 1
            return code
        return ERROR_IO_DEVICE

    def summary(self) -> dict:
        return {"reads": self.reads, "timeouts": self.timeouts,
                "sense": {pt.describe(c): n for c, n in self.sense.most_common()}}


def _capacity(ch: pt.Channel) -> tuple[int, int] | None:
    r = ch.scsi(pt.read_capacity16(), pt.DATA_IN, 32, None, 30)
    if not r.err and r.status == 0 and len(r.data) >= 12:
        last, bs = int.from_bytes(r.data[0:8], "big"), int.from_bytes(r.data[8:12], "big")
        return (last + 1) * bs, bs
    r = ch.scsi(pt.read_capacity10(), pt.DATA_IN, 8, None, 30)
    if not r.err and r.status == 0 and len(r.data) >= 8:
        last, bs = int.from_bytes(r.data[0:4], "big"), int.from_bytes(r.data[4:8], "big")
        if last != 0xFFFFFFFF:
            return (last + 1) * bs, bs
    return None


def max_transfer(lim: dict | None, ss: int) -> int:
    if not lim:
        return DEFAULT_MAX
    n = lim.get("max_transfer") or DEFAULT_MAX
    pages = lim.get("max_pages") or 0
    if pages > 1:
        n = min(n, (pages - 1) * 4096)
    n = min(n, CAP)
    return max(ss, n - n % ss)


def probe_offsets(size: int, ss: int) -> list[int]:
    last = size // ss - 1
    return sorted({0, (last // 2) * ss, last * ss})


def compare(src, reader: PassthroughReader, offsets) -> tuple[bool, list[str]]:
    """Read the same sectors both ways.  Unreadable sectors are skipped; at least one must be compared."""
    ss = src.sector_size
    a, b = k.AlignedBuffer(ss), k.AlignedBuffer(ss)
    slot = _Slot()
    notes, compared = [], 0
    try:
        for off in offsets:
            e1 = reader.orig_read(off, a.addr, ss, slot)
            e2 = reader.read_sync(off, b.addr, ss, slot)
            if e1 or e2:
                notes.append(tr("位置 {off:,}: 比べられません（通常 {a} / パススルー {b}）", off=off, a=e1, b=e2))
                continue
            if bytes(a.view(ss)) != bytes(b.view(ss)):
                notes.append(tr("位置 {off:,}: 内容が一致しません", off=off))
                return False, notes
            compared += 1
            notes.append(tr("位置 {off:,}: 一致（SHA-256 {h}…）", off=off, h=hashlib.sha256(bytes(b.view(ss))).hexdigest()[:16]))
    finally:
        a.free()
        b.free()
        k.close(slot.event)
    return compared > 0, notes


def attach(src, path: str, timeout: int, erc: int | None, log, opener=None) -> dict:
    """Switch ``src.read_sync`` to pass-through.  Returns the record for the log; ``record["reader"]`` is set when used."""
    rec = {"used": False, "path": path, "timeout": timeout, "reason": "", "checks": [], "erc": None,
           "attached": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        h = (opener or pt.open_rw)(path)
    except OSError as e:
        rec["reason"] = tr("書き込み可のハンドルで開けません: {err}", err=e)
        return rec
    ch = pt.Channel(h) if opener is None else h
    try:
        return _prepare(src, ch, opener, rec, timeout, erc, log)
    except Exception:
        st = rec.get("erc")
        try:
            if sct_erc.changed(st):
                sct_erc.restore(ch, st)
        finally:
            ch.close()
        raise


def _prepare(src, ch, opener, rec, timeout, erc, log) -> dict:
    try:
        lim = pt.adapter_limits(ch.h) if opener is None else getattr(ch, "limits", None)
    except OSError:
        lim = None
    rec["limits"] = lim
    cap = _capacity(ch)
    if cap is None:
        rec["reason"] = tr("READ CAPACITY が通りません（この接続ではパススルーを使えません）")
        ch.close()
        return rec
    if cap != (src.size, src.sector_size):
        rec["reason"] = tr("パススルーで見た容量が違います: {a} B / {b} B セクタ（通常 {c} B / {d} B）",
                           a=cap[0], b=cap[1], c=src.size, d=src.sector_size)
        ch.close()
        return rec
    reader = PassthroughReader(src, ch, timeout, max_transfer(lim, src.sector_size))
    reader.orig_read = src.read_sync
    ok, notes = compare(src, reader, probe_offsets(src.size, src.sector_size))
    rec["checks"] = notes
    if not ok:
        rec["reason"] = tr("通常の読み取りとパススルーの内容を確かめられませんでした")
        ch.close()
        return rec
    rec["max_transfer"] = reader.max_bytes
    if erc is not None:
        rec["erc"] = {}
        sct_erc.apply(ch, erc, rec["erc"])
        for m in rec["erc"]["messages"]:
            log(tr("SCT ERC: {msg}", msg=m))
        if rec["erc"].get("set") is not None:
            log(tr("SCT ERC（読み取り）: {a} → {b}（電源を切ると元に戻る設定）", a=sct_erc.fmt(rec["erc"]["before"]),
                   b=sct_erc.fmt(rec["erc"]["set"])))
    src.read_sync = reader.read_sync
    rec["used"] = True
    rec["reader"] = reader
    rec["mode"] = ch.ata_mode
    return rec


def detach(src, rec: dict, log) -> None:
    reader = rec.pop("reader", None)
    if reader is None:
        return
    src.read_sync = reader.orig_read
    rec.update(reader.summary())
    st = rec.get("erc")
    if sct_erc.changed(st):
        sct_erc.restore(reader.ch, st)
        if st.get("restored"):
            log(tr("SCT ERC（読み取り）を元の値 {v} に戻しました", v=sct_erc.fmt(st["before"])))
        else:
            log(tr("SCT ERC を元に戻せませんでした（電源を切ると元に戻ります）"))
    reader.ch.close()
    rec["detached"] = time.strftime("%Y-%m-%d %H:%M:%S")
