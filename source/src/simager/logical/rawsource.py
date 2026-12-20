"""Direct (sector-level, read-only) access to the volume that holds a logical source.

Listing and content come from The Sleuth Kit over a read-only volume handle, so the Windows file
functions never open the data and the source's access times stay as they were.  Every thread gets its
own handle and TSK instance.  For NTFS the volume's $MFT is copied first; the times of every object are
looked up in that copy (the state at the start of the acquisition).
"""
from __future__ import annotations

import ctypes
import os
import struct
import threading
from dataclasses import dataclass, field

import pytsk3

from ..device import rawfs
from ..i18n import tr
from ..winapi import kernel as k
from ..winapi.fileinfo import display_path, long_path

RAW_KINDS = {"NTFS": "NTFS", "FAT": "FAT", "FAT32": "FAT", "FAT12": "FAT", "FAT16": "FAT", "exFAT": "exFAT"}
NTFS_RESERVED = 24
UNIX_TO_FILETIME = 11644473600
CHUNK = 4 << 20
LIST_BLOCK = 1 << 20


class RawError(Exception):
    pass


def filetime(sec, nano=0) -> int | None:
    if not sec:
        return None
    return (int(sec) + UNIX_TO_FILETIME) * 10_000_000 + int(nano or 0) // 100


@dataclass
class RawItem:
    name: str
    inode: int
    seq: int | None
    is_dir: bool
    is_link: bool
    size: int | None
    times: dict = field(default_factory=dict)
    reparse_tag: int | None = None      # NTFS $REPARSE_POINT tag on disk (WOF hides it from Windows)


def parse_file_id(file_id: str | None) -> tuple[int, int, int] | None:
    """Windows FILE_ID_INFO text ('VOLSERIAL:FILEID') -> (volume serial low 32 bits, MFT record, sequence)."""
    if not file_id or ":" not in file_id:
        return None
    vol, fid = file_id.split(":", 1)
    try:
        ref = int(fid[-16:], 16)
        return int(vol, 16) & 0xFFFFFFFF, ref & 0xFFFFFFFFFFFF, ref >> 48
    except ValueError:
        return None


class _Ctx:
    def __init__(self, reader: rawfs.BlockReader):
        self.reader = reader
        try:
            self.fs = pytsk3.FS_Info(rawfs._TskImg(reader))
        except (IOError, OSError, RuntimeError) as e:
            reader.close()
            raise RawError(tr("ファイルシステムを解析できません: {e}", e=e)) from e


class RawVolume:
    def __init__(self, root: str, device: str, kind: str, serial: int | None = None, opener=None,
                 list_opener=None):
        self.root, self.device, self.kind, self.serial = root, device, kind, serial
        self.ntfs = kind == "NTFS"
        self._opener = opener or (lambda: rawfs.DeviceReader(device, "volume"))
        self._local = threading.local()
        self._ctxs: list[_Ctx] = []
        self._lock = threading.Lock()
        self.snapshot: MftSnapshot | None = None
        # One TSK instance for every listing: on its first directory, TSK NTFS reads the whole $MFT (parent map).
        # Large blocks make that scan sequential reads instead of 64 KiB ones.
        try:
            reader = (list_opener or opener or (lambda: rawfs.DeviceReader(device, "volume", block=LIST_BLOCK)))()
        except rawfs.RawFsError as e:
            raise RawError(str(e)) from e
        self._lctx = _Ctx(reader)
        self._ctxs.append(self._lctx)
        self._llock = threading.RLock()
        c = self._lctx
        self.root_inum = c.fs.info.root_inum
        boot = c.reader.read(0, 512)
        self.record_size, self.ntfs_serial = 1024, None
        if self.ntfs and len(boot) >= 0x50:
            bps, spc = struct.unpack_from("<HB", boot, 11)
            v = struct.unpack_from("<b", boot, 0x40)[0]
            self.record_size = (1 << -v) if v < 0 else v * bps * spc
            self.ntfs_serial = struct.unpack_from("<Q", boot, 0x48)[0]

    def _ctx(self) -> _Ctx:
        c = getattr(self._local, "ctx", None)
        if c is None:
            try:
                reader = self._opener()
            except rawfs.RawFsError as e:
                raise RawError(str(e)) from e
            c = _Ctx(reader)
            self._local.ctx = c
            with self._lock:
                self._ctxs.append(c)
        return c

    def close(self) -> None:
        with self._lock:
            ctxs, self._ctxs = self._ctxs, []
        for c in ctxs:
            c.reader.close()
        if self.snapshot:
            self.snapshot.close()

    def _call(self, c: _Ctx, fn, message: str):
        err0 = c.reader.error_count
        try:
            out = fn()
        except rawfs.RawFsError as e:
            raise RawError(str(e)) from e
        except (IOError, OSError, RuntimeError) as e:
            if c.reader.error_count != err0 and c.reader.last_error is not None:
                raise RawError(str(c.reader.last_error)) from e
            raise RawError(f"{message}: {e}") from e
        if c.reader.error_count != err0 and c.reader.last_error is not None:
            raise RawError(str(c.reader.last_error))
        return out

    # ------------------------------------------------------------ listing
    def _item(self, c: _Ctx, name: str, f, meta) -> RawItem:
        mtype = meta.type
        is_dir = mtype in (pytsk3.TSK_FS_META_TYPE_DIR, pytsk3.TSK_FS_META_TYPE_VIRT_DIR)
        is_link = mtype == pytsk3.TSK_FS_META_TYPE_LNK
        tag = _reparse_tag(f) if self.ntfs else None
        if is_dir and tag is not None:
            is_link = True
        times = {"created": filetime(meta.crtime, getattr(meta, "crtime_nano", 0)),
                 "modified": filetime(meta.mtime, getattr(meta, "mtime_nano", 0)),
                 "accessed": filetime(meta.atime, getattr(meta, "atime_nano", 0)),
                 "changed": filetime(meta.ctime, getattr(meta, "ctime_nano", 0))}
        return RawItem(name, int(meta.addr), int(meta.seq) if self.ntfs else None, is_dir, is_link,
                       None if is_dir else int(meta.size), times, tag)

    def list_dir(self, inode: int, system: bool = False) -> list[RawItem]:
        c = self._lctx

        def run():
            out = []
            for f in c.fs.open_dir(inode=inode):
                nm = f.info.name
                if nm is None or nm.name is None:
                    continue
                raw = nm.name
                name = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
                if name in (".", "..") or nm.flags & pytsk3.TSK_FS_NAME_FLAG_UNALLOC:
                    continue
                if nm.type == pytsk3.TSK_FS_NAME_TYPE_VIRT_DIR or nm.type == getattr(pytsk3, "TSK_FS_NAME_TYPE_VIRT", -1):
                    continue
                if self.ntfs and not system and (nm.meta_addr < 16 or nm.meta_addr < NTFS_RESERVED and name[:1] == "$"):
                    continue
                meta = f.info.meta
                if meta is None:
                    f = c.fs.open_meta(inode=nm.meta_addr)
                    meta = f.info.meta
                if meta is None or meta.type == getattr(pytsk3, "TSK_FS_META_TYPE_VIRT", -1):
                    continue
                if self.ntfs and nm.meta_seq and meta.seq != nm.meta_seq:
                    continue
                out.append(self._item(c, name, f, meta))
            return out
        with self._llock:
            return self._call(c, run, tr("一覧を読み取れません"))

    def root_item(self) -> RawItem:
        c = self._lctx
        with self._llock:
            f = self._call(c, lambda: c.fs.open_meta(inode=self.root_inum), tr("ルートを読み取れません"))
            return self._item(c, "", f, f.info.meta)

    def relative(self, path: str) -> str | None:
        r = self.root.rstrip("\\") + "\\"
        p = os.path.normpath(path)
        if os.path.normcase(p + "\\").startswith(os.path.normcase(r)):
            return p[len(r):] if len(p) >= len(r) else ""
        return None

    def lookup(self, path: str) -> RawItem:
        rel = self.relative(path)
        if rel is None:
            raise RawError(tr("ボリュームの外のパスです: {p}", p=path))
        item = self.root_item()
        for part in [x for x in rel.split("\\") if x]:
            if not item.is_dir or item.is_link:
                raise RawError(tr("途中にリンク・リパースポイントがあるため、ディスク上でたどれません: {p}", p=path))
            kids = self.list_dir(item.inode, system=True)
            hit = [x for x in kids if x.name == part] or [x for x in kids if x.name.casefold() == part.casefold()]
            if len(hit) != 1:
                raise RawError(tr("ディスク上で見つかりません: {p}", p=path))
            item = hit[0]
        return item

    def open_file(self, inode: int, seq: int | None, stream: str | None = None, start: int = 0) -> "RawFile":
        return RawFile(self, inode, seq, stream, start)

    def stream_layout(self, inode: int, stream: str) -> tuple[int, int]:
        """(size, offset of the first allocated byte) of a named $DATA stream (leading sparse runs skipped)."""
        c = self._lctx

        def run():
            f = c.fs.open_meta(inode=inode)
            for a in f:
                if a.info.type == pytsk3.TSK_FS_ATTR_TYPE_NTFS_DATA and _name(a) == stream:
                    bs, skip = c.fs.info.block_size, 0
                    for r in a:
                        if not r.flags & pytsk3.TSK_FS_ATTR_RUN_FLAG_SPARSE:
                            break
                        skip += r.len * bs
                    return int(a.info.size), min(skip, int(a.info.size))
            raise RawError(tr("ストリーム {s} がありません", s=stream))
        with self._llock:
            return self._call(c, run, tr("ストリームを読み取れません"))


def _reparse_tag(f) -> int | None:
    for a in f:
        if a.info.type == pytsk3.TSK_FS_ATTR_TYPE_NTFS_REPARSE:
            try:
                data = f.read_random(0, 4, pytsk3.TSK_FS_ATTR_TYPE_NTFS_REPARSE, a.info.id)
            except (IOError, OSError, RuntimeError):
                return 0
            return struct.unpack("<I", data[:4])[0] if len(data) >= 4 else 0
    return None


def _name(a) -> str | None:
    n = a.info.name
    if n is None:
        return None
    return n.decode("utf-8", "replace") if isinstance(n, bytes) else str(n)


class RawFile:
    """Sequential reader of one file (or named stream); opened lazily on the thread that reads it."""

    def __init__(self, vol: RawVolume, inode: int, seq: int | None, stream: str | None, start: int = 0):
        self.vol, self.inode, self.seq, self.stream, self.start = vol, inode, seq, stream, start
        self.pos = start
        self.size: int | None = None
        self._f = None
        self._c = None
        self._type, self._id = pytsk3.TSK_FS_ATTR_TYPE_DEFAULT, -1

    def _open(self) -> None:
        c = self.vol._ctx()

        def run():
            f = c.fs.open_meta(inode=self.inode)
            meta = f.info.meta
            if self.seq is not None and self.vol.ntfs and int(meta.seq) != self.seq:
                raise RawError(tr("取得開始後にファイルが削除・作り直されました（MFT レコード {n}）", n=self.inode))
            size = int(meta.size)
            if self.stream:
                for a in f:
                    if a.info.type == pytsk3.TSK_FS_ATTR_TYPE_NTFS_DATA and _name(a) == self.stream:
                        self._type, self._id, size = pytsk3.TSK_FS_ATTR_TYPE_NTFS_DATA, a.info.id, int(a.info.size)
                        break
                else:
                    raise RawError(tr("ストリーム {s} がありません", s=self.stream))
            return f, size
        self._f, self.size = self.vol._call(c, run, tr("ファイルを開けません"))
        self._c = c

    def read_into(self, buf, n: int) -> int:
        if self._f is None:
            self._open()
        want = min(n, self.size - self.pos)
        if want <= 0:
            return 0
        data = self.vol._call(self._c, lambda: self._f.read_random(self.pos, want, self._type, self._id),
                              tr("ファイルを読み取れません"))
        got = len(data)
        if got == 0:
            raise RawError(tr("ディスク上のデータを読み取れません（オフセット {off:,}）", off=self.pos))
        ctypes.memmove(buf, data, got)
        self.pos += got
        return got

    def close(self) -> None:
        self._f = None


class FileReader:
    """Sequential reader over a local file (the saved $MFT copy)."""

    def __init__(self, path: str):
        self._f = open(path, "rb")

    def read_into(self, buf, n: int) -> int:
        data = self._f.read(n)
        ctypes.memmove(buf, data, len(data))
        return len(data)

    def close(self) -> None:
        self._f.close()


# ---------------------------------------------------------------- $MFT copy
def copy_mft(vol: RawVolume, dest: str, cancel=None, progress=None) -> int:
    """Copy $MFT ($DATA of record 0) to dest; returns its size."""
    f = vol.open_file(0, None)
    buf = bytearray(CHUNK)
    total = 0
    with open(dest, "xb") as out:
        while True:
            if cancel is not None and cancel.is_set():
                raise RawError(tr("中止しました"))
            c = (ctypes.c_char * CHUNK).from_buffer(buf)
            n = f.read_into(c, CHUNK)
            del c
            if n == 0:
                break
            out.write(memoryview(buf)[:n])
            total += n
            if progress:
                progress(total, f.size)
    f.close()
    return total


NS_RANK = {1: 0, 3: 0, 0: 1, 2: 2}


class MftSnapshot:
    """Records of the saved $MFT copy: $STANDARD_INFORMATION and $FILE_NAME times at the start."""

    def __init__(self, path: str, record_size: int):
        self.path, self.record_size = path, record_size
        self._f = open(path, "rb")
        self.size = os.fstat(self._f.fileno()).st_size
        self._lock = threading.Lock()

    def close(self) -> None:
        with self._lock:
            if not self._f.closed:
                self._f.close()

    def record(self, num: int) -> dict | None:
        rs = self.record_size
        if num < 0 or (num + 1) * rs > self.size:
            return None
        with self._lock:
            self._f.seek(num * rs)
            rec = bytearray(self._f.read(rs))
        return parse_record(rec)


def parse_record(rec: bytearray) -> dict | None:
    if rec[:4] != b"FILE":
        return None
    usa_off, usa_cnt = struct.unpack_from("<HH", rec, 4)
    out = {"seq": struct.unpack_from("<H", rec, 0x10)[0], "in_use": bool(struct.unpack_from("<H", rec, 0x16)[0] & 1),
           "torn": False, "si": None, "fn": None}
    if usa_off + usa_cnt * 2 > len(rec) or usa_cnt < 1:
        out["torn"] = True
        return out
    usn = bytes(rec[usa_off:usa_off + 2])
    for i in range(1, usa_cnt):
        end = i * 512 - 2
        if end + 2 > len(rec):
            break
        if bytes(rec[end:end + 2]) != usn:
            out["torn"] = True
            return out
        rec[end:end + 2] = rec[usa_off + i * 2:usa_off + i * 2 + 2]
    off = struct.unpack_from("<H", rec, 0x14)[0]
    best = None
    while off + 16 <= len(rec):
        atype, alen = struct.unpack_from("<II", rec, off)
        if atype == 0xFFFFFFFF or alen < 16 or off + alen > len(rec):
            break
        if rec[off + 8] == 0:
            if alen < 22:                       # a resident header holds its value length and offset up to 0x16
                break
            clen, coff = struct.unpack_from("<IH", rec, off + 0x10)
            if coff + clen > alen:
                off += alen
                continue
            body = bytes(rec[off + coff:off + coff + clen])
            if atype == 0x10 and len(body) >= 32:
                out["si"] = struct.unpack_from("<4Q", body, 0)
            elif atype == 0x30 and len(body) >= 0x42:
                nlen, ns = body[0x40], body[0x41]
                name = body[0x42:0x42 + nlen * 2].decode("utf-16-le", "replace")
                cand = (NS_RANK.get(ns, 3), struct.unpack_from("<4Q", body, 8), name)
                if best is None or cand[0] < best[0]:
                    best = cand
        off += alen
    if best is not None:
        out["fn"] = best[1]
        out["fn_name"] = best[2]
    return out


# ---------------------------------------------------------------- volume of a source
def volume_for(path: str) -> tuple[str, str, str, int | None]:
    root = display_path(k.volume_path_name(long_path(path)))
    guid = k.volume_guid_for_mount_point(root)
    device = "\\\\.\\" + guid[4:].rstrip("\\") if guid.startswith("\\\\?\\") else guid.rstrip("\\")
    info = k.volume_information(root)
    try:
        serial = int(info["fs_serial"], 16)
    except (KeyError, ValueError):
        serial = None
    return root, device, info["filesystem"], serial


def prepare(sources: list[str], log, resolve=volume_for, make=RawVolume) -> list[RawVolume | None]:
    vols: dict[str, RawVolume | None] = {}
    out: list[RawVolume | None] = []
    for p in sources:
        try:
            root, device, fs_name, serial = resolve(p)
        except OSError as e:
            log(tr("ボリュームを特定できないため、Windows 経由で読み取ります: {p}（{e}）", p=p, e=e))
            out.append(None)
            continue
        kind = RAW_KINDS.get(fs_name)
        if kind is None:
            log(tr("{fs} は直接読みに対応していないため、Windows 経由で読み取ります: {p}", fs=fs_name or tr("不明"), p=p))
            out.append(None)
            continue
        if device not in vols:
            try:
                vols[device] = make(root, device, kind, serial)
                log(tr("ボリューム {root}（{fs}）をセクタ単位で直接読み取ります", root=root, fs=fs_name))
            except RawError as e:
                log(tr("ボリューム {root} を直接読み取れないため、Windows 経由で読み取ります（{e}）", root=root, e=e))
                vols[device] = None
        out.append(vols[device])
    return out
