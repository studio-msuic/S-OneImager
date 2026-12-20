"""Read-only sources with overlapped (asynchronous) I/O and bad-sector isolation.

A source is split into extents ``(handle, file_offset, length)`` so that
multi-segment RAW images (.001, .002, ...) look like one linear medium.
Up to ``queue_depth`` ReadFile requests are outstanding at once; completions
are consumed in offset order so the stream stays sequential.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import time
from ctypes import byref
from dataclasses import dataclass, field

from ..i18n import tr
from ..winapi import kernel as k
from ..winapi.fileinfo import long_path
from ..winapi import storage

# Errors meaning the medium is gone: never zero-fill, abort the acquisition.
DISCONNECT_ERRORS = {6, 21, 55, 433, 1006, 1110, 1112, 1167, 1617, 995}
ERROR_NAMES = {23: tr("CRC エラー"), 27: tr("セクタが見つかりません"), 30: tr("読み取り障害"), 1117: tr("I/O デバイスエラー"),
               483: tr("デバイスハードウェアエラー"), 21: tr("デバイス未準備"), 1167: tr("デバイス未接続"),
               433: tr("デバイスが存在しません"), 55: tr("デバイスが存在しません"), 6: tr("無効なハンドル"),
               995: tr("I/O 中断"), 1110: tr("メディア交換"), 1112: tr("メディアなし"),
               121: tr("命令の待ち時間切れ")}


def error_name(code) -> str:
    if code in ERROR_NAMES:
        return ERROR_NAMES[code]
    from ..winapi import passthrough
    if passthrough.is_sense_code(code):
        return passthrough.describe(code)
    return str(code)


class SourceDisconnected(OSError):
    pass


class Cancelled(Exception):
    """Raised when an acquisition is aborted while a read is in flight.

    Defined here (not only in the pipeline) so the reader can signal a clean
    cancellation from inside a blocking read without it being mistaken for a bad
    sector or a disconnection.
    """


@dataclass
class ReadError:
    time: str
    device: str
    offset: int
    sectors: int
    error_code: int
    retries: int
    result: str

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class Extent:
    handle: int
    file_offset: int
    length: int
    name: str


@dataclass
class SourceInfo:
    path: str
    size: int
    sector_size: int
    kind: str
    extents: list[Extent] = field(default_factory=list)


class _Slot:
    __slots__ = ("ov", "event", "pending", "handle", "buf_off", "length", "err", "done")

    def __init__(self):
        self.ov = k.OVERLAPPED()
        self.event = k.CreateEventW(None, True, False, None)
        self.pending = False


class Source:
    """Linear read-only view.  Open with :func:`open_device` or :func:`open_image_files`."""

    def __init__(self, info: SourceInfo, handles: list[int], retries: int = 2):
        self.info = info
        self.handles = handles
        self.retries = retries
        self.errors: list[ReadError] = []
        self.closed = False
        self.presence_check = None  # callable raising OSError when the medium is gone
        self.cancel = None          # threading.Event set when the user aborts; makes reads interruptible

    @property
    def size(self) -> int:
        return self.info.size

    @property
    def sector_size(self) -> int:
        return self.info.sector_size

    def close(self) -> None:
        if not self.closed:
            for h in self.handles:
                k.close(h)
            self.closed = True

    # -- low level ------------------------------------------------------
    def _pieces(self, offset: int, length: int):
        """Yield (extent, file_offset, buf_offset, n) covering [offset, offset+length)."""
        pos, buf_off, remaining = 0, 0, length
        for ext in self.info.extents:
            if remaining == 0:
                break
            end = pos + ext.length
            if offset < end:
                start_in = max(0, offset - pos)
                n = min(ext.length - start_in, remaining)
                yield ext, ext.file_offset + start_in, buf_off, n
                buf_off += n
                offset += n
                remaining -= n
            pos = end

    def _start(self, slot: _Slot, h: int, file_offset: int, addr: int, n: int) -> int:
        k.ResetEvent(slot.event)
        ov = slot.ov
        ov.Internal = ov.InternalHigh = 0
        ov.Offset = file_offset & 0xFFFFFFFF
        ov.OffsetHigh = file_offset >> 32
        ov.hEvent = slot.event
        ok = k.ReadFile(h, addr, n, None, byref(ov))
        if not ok:
            err = ctypes.get_last_error()
            if err != k.ERROR_IO_PENDING:
                return err
        slot.pending = True
        return 0

    def _finish(self, slot: _Slot, h: int) -> tuple[int, int]:
        """Blocking drain of one overlapped read (used when tearing down)."""
        got = wt.DWORD(0)
        ok = k.GetOverlappedResult(h, byref(slot.ov), byref(got), True)
        slot.pending = False
        if not ok:
            return ctypes.get_last_error(), got.value
        return 0, got.value

    def _await(self, slot: _Slot, h: int) -> tuple[int, int]:
        """Wait for one overlapped read, but stay responsive to :attr:`cancel`.

        A plain ``GetOverlappedResult(..., bWait=True)`` blocks until the device
        returns, so on failing media a stuck read would delay an abort until the
        driver finally gives up.  Here the slot's event is polled; when the user
        cancels, the in-flight I/O is cancelled with ``CancelIoEx`` and then
        drained (so the kernel is no longer writing into the buffer) before
        returning ``ERROR_OPERATION_ABORTED``.  Whether an abort is truly
        immediate still depends on the driver honouring ``CancelIoEx``.
        """
        got = wt.DWORD(0)
        while True:
            rc = k.WaitForSingleObject(slot.event, 200)
            if rc == k.WAIT_OBJECT_0:
                ok = k.GetOverlappedResult(h, byref(slot.ov), byref(got), True)
                slot.pending = False
                if not ok:
                    return ctypes.get_last_error(), got.value
                return 0, got.value
            if rc == k.WAIT_TIMEOUT:
                if self.cancel is not None and self.cancel.is_set():
                    k.CancelIoEx(h, byref(slot.ov))
                    # Drain the now-aborted request so the buffer is free to release.
                    k.GetOverlappedResult(h, byref(slot.ov), byref(got), True)
                    slot.pending = False
                    return k.ERROR_OPERATION_ABORTED, got.value
                continue
            slot.pending = False  # WAIT_FAILED / abandoned
            return ctypes.get_last_error() or 1, got.value

    def read_sync(self, offset: int, addr: int, length: int, slot: _Slot) -> int:
        """Blocking read of one range; returns Win32 error code (0 = ok).

        Interruptible: if :attr:`cancel` is set while a read is outstanding the
        request is cancelled and ``ERROR_OPERATION_ABORTED`` (995) is returned.
        """
        for ext, foff, boff, n in self._pieces(offset, length):
            err = self._start(slot, ext.handle, foff, addr + boff, n)
            if err:
                return err
            err, got = self._await(slot, ext.handle)
            if err:
                return err
            if got != n:
                return 38  # ERROR_HANDLE_EOF: short read inside the medium
        return 0

    def _ensure_present(self, err: int) -> None:
        if self.presence_check is None:
            return
        try:
            self.presence_check()
        except OSError as e:
            raise SourceDisconnected(err, tr("取得元の存在を確認できません（切断の可能性、ゼロ埋めしません）: {e}", e=e))

    def _abort_if_cancelled(self) -> None:
        """Turn a cancel-aborted read into a clean cancellation (never a bad sector)."""
        if self.cancel is not None and self.cancel.is_set():
            raise Cancelled()

    def isolate_errors(self, offset: int, addr: int, length: int, first_err: int, slot: _Slot) -> list[tuple[int, int]]:
        """Re-read a failed block sector by sector. Unreadable sectors are zero-filled.

        Returns the list of (offset, length) byte ranges that could not be read.
        """
        ss = self.sector_size
        bad: list[tuple[int, int]] = []
        err = first_err
        self._abort_if_cancelled()
        self._ensure_present(first_err)
        for attempt in range(self.retries):
            err = self.read_sync(offset, addr, length, slot)
            self._abort_if_cancelled()
            if err == 0:
                return []
            if err in DISCONNECT_ERRORS:
                raise SourceDisconnected(err, tr("取得元が切断されました: {name}", name=ERROR_NAMES.get(err, err)))
        pos = 0
        run_start, run_err = None, 0
        while pos < length:
            e = 0
            for attempt in range(self.retries + 1):
                e = self.read_sync(offset + pos, addr + pos, ss, slot)
                self._abort_if_cancelled()
                if e == 0 or e in DISCONNECT_ERRORS:
                    break
            if e in DISCONNECT_ERRORS:
                raise SourceDisconnected(e, tr("取得元が切断されました: {name}", name=ERROR_NAMES.get(e, e)))
            if e:
                self._ensure_present(e)
                ctypes.memset(addr + pos, 0, ss)
                if run_start is None:
                    run_start, run_err = pos, e
            elif run_start is not None:
                bad.append((offset + run_start, pos - run_start, run_err))
                run_start = None
            pos += ss
        if run_start is not None:
            bad.append((offset + run_start, length - run_start, run_err))
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        for off, ln, code in bad:
            self.errors.append(ReadError(now, self.info.path, off, ln // ss, code, self.retries,
                                         tr("ゼロ埋め（読み取り不能）")))
        return [(o, n) for o, n, _ in bad]


def _check_extents_cover(info: SourceInfo) -> None:
    if sum(e.length for e in info.extents) != info.size:
        raise ValueError("source extents do not cover the size")


def open_image_files(paths: list[str], sector_size: int = 512) -> Source:
    """Existing RAW image (single file or ordered segments)."""
    handles, extents, total = [], [], 0
    try:
        for p in paths:
            h = k.open_source_readonly(long_path(p), overlapped=True)
            handles.append(h)
            sz = k.LARGE_INTEGER()
            if not k.GetFileSizeEx(h, byref(sz)):
                raise k.last_error("GetFileSizeEx")
            extents.append(Extent(h, 0, sz.QuadPart, p))
            total += sz.QuadPart
    except Exception:
        for h in handles:
            k.close(h)
        raise
    info = SourceInfo(paths[0], total, sector_size, "image", extents)
    return Source(info, handles)


def open_device(path: str, kind: str, no_buffering: bool = False) -> Source:
    """Physical disk (\\\\.\\PhysicalDriveN) or volume (\\\\.\\Volume{..} / \\\\.\\X:) - read only."""
    h = k.open_source_readonly(path, overlapped=True, no_buffering=no_buffering)
    try:
        if kind == "volume":
            try:
                k.ioctl(h, storage.FSCTL_ALLOW_EXTENDED_DASD_IO, None, 0, grow=False)
            except OSError:
                pass
        size = storage.length_info(h)
        try:
            ss = storage.access_alignment(h)["logical_sector_size"] or 512
        except OSError:
            ss = storage.geometry_ex(h)["bytes_per_sector"] if kind == "disk" else 512
    except Exception:
        k.close(h)
        raise
    info = SourceInfo(path, size, ss, kind, [Extent(h, 0, size, path)])
    src = Source(info, [h])
    if kind == "disk":
        src.presence_check = lambda: storage.device_number(h)
    else:
        src.presence_check = lambda: storage.volume_disk_extents(h)
    return src


def window(src: Source, offset: int, length: int) -> Source:
    """``src`` limited to [offset, offset + length): a part of a disk taken as it is on the disk."""
    ss = src.sector_size
    if offset < 0 or length <= 0 or offset + length > src.size or offset % ss or length % ss:
        src.close()
        raise ValueError(tr("取得する範囲が取得元の中にないか、セクタの境目にありません: {offset} バイト目から {length} バイト",
                            offset=offset, length=length))
    exts, pos = [], 0
    for e in src.info.extents:
        lo, hi = max(offset, pos), min(offset + length, pos + e.length)
        if lo < hi:
            exts.append(Extent(e.handle, e.file_offset + lo - pos, hi - lo, e.name))
        pos += e.length
    src.info = SourceInfo(src.info.path, length, ss, src.info.kind, exts)
    return src


class SegmentError(ValueError):
    """A split image with a segment missing: it cannot be read as one image."""


def _numbered(base: str, width: int) -> dict[int, str]:
    folder, stem = os.path.split(base)
    try:
        names = os.listdir(long_path(folder or "."))
    except OSError:
        return {}
    out = {}
    for name in names:
        b, e = os.path.splitext(name)
        num = e[1:]
        if os.path.normcase(b) == os.path.normcase(stem) and num.isdigit() and num == f"{int(num):0{width}d}":
            path = f"{base}.{num}"
            if os.path.isfile(long_path(path)):
                out[int(num)] = path
    return out


def _width(base: str, num: str) -> int:
    """Digits of the first file's number: foo.1000 follows foo.999 of a set that starts at foo.001."""
    if num.startswith("0") or len(num) <= 1:
        return len(num)
    folder, stem = os.path.split(base)
    try:
        names = os.listdir(long_path(folder or "."))
    except OSError:
        return len(num)
    padded = [len(e) - 1 for b, e in map(os.path.splitext, names)
              if os.path.normcase(b) == os.path.normcase(stem) and e[1:].isdigit() and e[1:].startswith("0")]
    return min(padded) if padded and min(padded) < len(num) else len(num)


def image_segments(path: str) -> tuple[list[str], list[str]]:
    """Every file of a split RAW image (foo.001, foo.002, ...) from the first, whichever one was chosen, and notes to
    show.  A missing first or middle file raises SegmentError: reading on would give a shorter, shifted image."""
    base, ext = os.path.splitext(path)
    if not ext[1:].isdigit():
        return [path], []
    width = _width(base, ext[1:])
    nums = _numbered(base, width)
    chosen = int(ext[1:])
    if chosen not in nums and os.path.isfile(long_path(path)):
        nums[chosen] = path
    if not nums:
        return [path], []
    name = lambda n: os.path.basename(f"{base}.{n:0{width}d}")
    first = min(nums)
    notes = []
    if first > 1:
        if len(nums) > 1:
            raise SegmentError(tr("分割イメージの先頭のファイル {name} が見つかりません。分割したファイルをすべて同じフォルダに置いてください",
                                  name=name(1)))
        notes.append(tr("{name} は分割イメージの一部かもしれません（{first} が見つかりません）。このファイルだけを読みます",
                        name=name(chosen), first=name(1)))
    files, n = [], first
    while n in nums:
        files.append(nums[n])
        n += 1
    after = sorted(k for k in nums if k > n)
    if after:
        rest = tr("、").join(name(k) for k in after[:3]) + (" …" if len(after) > 3 else "")
        raise SegmentError(tr("分割イメージの途中のファイル {name} が見つかりません（その後に {rest} があります）。分割したファイルをすべてそろえてください",
                              name=name(n), rest=rest))
    if chosen != first:
        notes.append(tr("指定ファイルは先頭セグメントではないため {name} から読み込みます", name=name(first)))
    if len(files) > 1:
        sizes = [os.path.getsize(long_path(f)) for f in files]
        body = sizes[:-1]
        usual = max(set(body), key=body.count)
        odd = [(f, z) for f, z in zip(files[:-1], body) if z != usual]
        if sizes[-1] > usual:
            odd.append((files[-1], sizes[-1]))
        if odd:
            notes.append(tr("分割したファイルの大きさがそろっていません（{odd}。ほかは {usual} バイト）。別のイメージのファイルが混ざっていないか確かめてください",
                            odd=tr("、").join(tr("{name} は {size} バイト", name=os.path.basename(f), size=z) for f, z in odd[:3]),
                            usual=usual))
    return files, notes


def default_image_segments(first: str) -> list[str]:
    """The files of the image ``first`` belongs to (see image_segments; raises SegmentError when one is missing)."""
    return image_segments(first)[0]
