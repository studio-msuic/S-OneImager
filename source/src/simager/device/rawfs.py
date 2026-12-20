"""ディスクのセクタを読み取り専用で直接読み、ファイルシステムを自前で解析する（Qt 非依存）。

Windows のファイル機能（os.scandir / open など）を使わないため、表示してもアクセス日時は更新されない。
解析は The Sleuth Kit (pytsk3) に任せ、このモジュールはセクタ読み取り・パーティション列挙・エラー分類を受け持つ。
"""
from __future__ import annotations

import datetime
import heapq
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass, field

import pytsk3

from ..acqlog.report import human
from ..i18n import tr

ADMIN_MSG = tr("管理者権限が必要です（ディスクを直接読み取るため）")
BITLOCKER_MSG = tr("BitLocker で暗号化されているため表示できません")
BITLOCKER_LOCKED_MSG = tr("BitLocker でロックされているため表示できません（ロック解除後に表示できます）")
DECRYPTED_NOTE = tr("（BitLocker・Windows が復号した内容）")
UNSUPPORTED_MSG = tr("ファイルシステムを認識できません（未対応・未フォーマット・または破損）")
CLOSED_MSG = tr("読み取りを終了しました")
BLOCK = 64 << 10
CACHE_BLOCKS = 64
LARGE_READ = 1 << 20     # reads this large skip the block cache
SPAN = 4 << 20
HEAD_BYTES = 2048
ERROR_ACCESS_DENIED = 5


class RawFsError(Exception):
    """kind: admin / bitlocker / unsupported / io / closed"""

    def __init__(self, message: str, kind: str = "io"):
        super().__init__(message)
        self.kind = kind


def _is_denied(e: OSError) -> bool:
    return getattr(e, "winerror", None) == ERROR_ACCESS_DENIED or e.errno in (ERROR_ACCESS_DENIED, 13)


class BlockReader:
    """読み取り専用のランダムアクセス。ブロック単位（既定 64 KiB）で読み、LRU でキャッシュする。"""

    def __init__(self, size: int, sector_size: int = 512, block: int = BLOCK):
        self.size = size
        self.sector_size = sector_size or 512
        ss = self.sector_size
        self.block = block if block % ss == 0 else ss * max(1, block // ss)
        self.raw_reads = 0
        self.error_count = 0
        self.last_error: RawFsError | None = None
        self.closed = False
        self._cache: OrderedDict[int, bytes] = OrderedDict()
        self._lock = threading.RLock()

    def _fetch(self, offset: int, length: int) -> bytes:
        raise NotImplementedError

    def _release(self) -> None:
        pass

    def _fail(self, err: "RawFsError"):
        self.error_count += 1
        self.last_error = err
        raise err

    def _block(self, idx: int) -> bytes:
        data = self._cache.get(idx)
        if data is not None:
            self._cache.move_to_end(idx)
            return data
        start = idx * self.block
        length = min(self.block, self.size - start)
        try:
            data = self._fetch(start, length)
        except OSError as e:
            self._fail(RawFsError(tr("ディスクを読み取れません（オフセット {off:,}）: {err}", off=start, err=e), "io"))
        self.raw_reads += 1
        self._cache[idx] = data
        while len(self._cache) > CACHE_BLOCKS:
            self._cache.popitem(last=False)
        return data

    def _fetch_span(self, offset: int, length: int) -> bytes:
        """Sector-aligned read larger than a block, past the cache (override for a faster path)."""
        return self._fetch(offset, length)

    def read(self, offset: int, length: int) -> bytes:
        end = min(offset + length, self.size)
        if offset < 0 or length <= 0 or offset >= end:
            return b""
        with self._lock:
            if self.closed:
                self._fail(RawFsError(CLOSED_MSG, "closed"))
            if end - offset >= LARGE_READ:
                return self._read_large(offset, end)
            out = []
            for idx in range(offset // self.block, (end - 1) // self.block + 1):
                base = idx * self.block
                out.append(self._block(idx)[max(offset, base) - base:min(end, base + self.block) - base])
            return b"".join(out)

    def _read_large(self, offset: int, end: int) -> bytes:
        ss = self.sector_size
        start = offset - offset % ss
        stop = min(-(-end // ss) * ss, self.size)
        out, pos = [], start
        while pos < stop:
            n = min(SPAN, stop - pos)
            try:
                data = self._fetch_span(pos, n)
            except OSError as e:
                self._fail(RawFsError(tr("ディスクを読み取れません（オフセット {off:,}）: {err}", off=pos, err=e), "io"))
            self.raw_reads += 1
            out.append(data)
            pos += n
        return b"".join(out)[offset - start:end - start]

    def close(self) -> None:
        with self._lock:
            if not self.closed:
                self.closed = True
                self._cache.clear()
                self._release()


class ImageReader(BlockReader):
    """通常のイメージファイル用（テスト・既存イメージの確認用）。"""

    def __init__(self, path: str, sector_size: int = 512, block: int = BLOCK):
        try:
            self._f = open(path, "rb")
        except OSError as e:
            raise RawFsError(tr("ファイルを開けません: {err}", err=e))
        super().__init__(os.fstat(self._f.fileno()).st_size, sector_size, block)

    def _fetch(self, offset: int, length: int) -> bytes:
        self._f.seek(offset)
        return self._f.read(length)

    def _release(self) -> None:
        self._f.close()


class DeviceReader(BlockReader):
    """\\\\.\\PhysicalDriveN などを GENERIC_READ だけで開き、セクタ境界に揃えて同期読み取りする。"""

    def __init__(self, path: str, kind: str = "disk", block: int = BLOCK):
        from ..engine import reader as rd
        from ..winapi import kernel as k
        try:
            src = rd.open_device(path, kind, no_buffering=True)
        except OSError as e:
            if _is_denied(e):
                raise RawFsError(ADMIN_MSG, "admin")
            raise RawFsError(tr("ディスクを開けません: {err}", err=e))
        super().__init__(src.size, src.sector_size, block)
        self._k, self._src = k, src
        self._slot = rd._Slot()
        self._buf = k.AlignedBuffer(self.block)
        self._span = None

    def _read_to(self, buf, offset: int, length: int) -> bytes:
        n = -(-length // self.sector_size) * self.sector_size
        err = self._src.read_sync(offset, buf.addr, n, self._slot)
        if err:
            raise self._k.WinError(err, "ReadFile")
        return bytes(buf.view(length))

    def _fetch(self, offset: int, length: int) -> bytes:
        return self._read_to(self._buf, offset, length)

    def _fetch_span(self, offset: int, length: int) -> bytes:
        if self._span is None:
            self._span = self._k.AlignedBuffer(SPAN)
        return self._read_to(self._span, offset, length)

    def _release(self) -> None:
        self._src.close()
        self._k.CloseHandle(self._slot.event)
        self._buf.free()
        if self._span is not None:
            self._span.free()


def detect_fs(head: bytes) -> str:
    """先頭 2 KiB から判別したファイルシステム名。判別できなければ空文字。"""
    if len(head) < 512:
        return ""
    from .bitlocker_fve import is_header
    if is_header(head):                       # before FAT: a BitLocker To Go header looks like FAT32
        return "BitLocker"
    if head[3:11] == b"NTFS    ":
        return "NTFS"
    if head[3:11] == b"EXFAT   ":
        return "exFAT"
    bps = int.from_bytes(head[11:13], "little")
    spc = head[13]
    if (head[510:512] == b"\x55\xaa" and bps in (512, 1024, 2048, 4096) and spc and spc & (spc - 1) == 0
            and head[14:16] != b"\0\0" and head[16] in (1, 2)):
        for off, name in ((82, "FAT32"), (54, "FAT16"), (54, "FAT12")):
            if head[off:off + 8].rstrip() == name.encode():
                return name
        return "FAT"
    if len(head) >= 1082 and head[1080:1082] == b"\x53\xef":
        return "ext2/3/4"
    if len(head) >= 1026 and head[1024:1026] in (b"H+", b"HX"):
        return "HFS+"
    if head[32:36] == b"NXSB":
        return "APFS"
    return ""


@dataclass
class PartInfo:
    number: int | None
    offset: int
    length: int
    type_name: str = ""
    fs: str = ""
    letters: list = field(default_factory=list)
    volume_label: str = ""
    decrypted: bool = False
    volume_path: str = ""
    locked: bool = False
    note: str = ""

    @property
    def caption(self) -> str:
        bits = [tr("ディスク全体") if self.number is None else tr("パーティション {n}", n=self.number),
                f"[{self.fs or tr('FS不明')}]", human(self.length)]
        if self.letters:
            bits.append(", ".join(self.letters))
        else:
            bits.append(tr("(ドライブレターなし)"))
        if self.volume_label:
            bits.append(self.volume_label)
        if self.type_name:
            bits.append(tr("（{type}）", type=self.type_name))
        if self.decrypted:
            bits.append(DECRYPTED_NOTE)
        if self.note:
            bits.append(self.note)
        return "  ".join(bits)


def partitions_from_layout(lay: dict) -> list[dict]:
    from . import layout as lo
    out = []
    for p in lay.get("partitions", []):
        if p.get("length", 0) > 0 and not lo.is_container(p):
            out.append({"offset": p["offset"], "length": p["length"], "number": p.get("number"),
                        "type_name": lo.partition_type_name(p)})
    return out


def partitions_from_tsk(reader: BlockReader) -> list[dict]:
    img = _TskImg(reader)
    try:
        vol = pytsk3.Volume_Info(img)
    except (IOError, OSError, RuntimeError):
        return []
    out = []
    ss = getattr(vol.info, "block_size", 512) or 512
    for p in (p for p in vol if p.flags & pytsk3.TSK_VS_PART_FLAG_ALLOC and p.len > 0):
        desc = p.desc.decode("utf-8", "replace") if isinstance(p.desc, bytes) else str(p.desc)
        out.append({"offset": p.start * ss, "length": p.len * ss, "number": len(out) + 1, "type_name": desc})
    return out


def describe_partitions(reader: BlockReader, layout_dict: dict | None = None, volumes: list | None = None,
                        disk_number: int | None = None) -> list[PartInfo]:
    """パーティション一覧（ドライブレターなしも含む）。Windows のレイアウトが無ければライブラリの解析、
    それも無ければディスク全体を 1 つのファイルシステムとして扱う。"""
    from . import layout as lo
    parts = partitions_from_layout(layout_dict) if layout_dict else []
    if not parts:
        parts = partitions_from_tsk(reader)
    if not parts:
        parts = [{"offset": 0, "length": reader.size, "number": None, "type_name": ""}]
    parts.sort(key=lambda p: p["offset"])
    mapping = {}
    if volumes and disk_number is not None:
        mapping = lo.map_volumes(parts, volumes, disk_number)[0]
    out = []
    for i, p in enumerate(parts):
        vols = mapping.get(i, [])
        letters = [m for v in vols for m in (v.mount_points or [])]
        label = next((v.label for v in vols if v.label), "")
        fs = detect_fs(_safe_read(reader, p["offset"], HEAD_BYTES))
        part = PartInfo(p.get("number"), p["offset"], p["length"], p.get("type_name", ""), fs, letters, label)
        if fs == "BitLocker":
            _link_bitlocker_volume(part, volumes, disk_number)
        out.append(part)
    return out


def _link_bitlocker_volume(part: PartInfo, volumes: list | None, disk_number: int | None) -> None:
    for v in volumes or []:
        bl = getattr(v, "bitlocker", None) or {}
        if not bl.get("encrypted") or not any(
                e.get("offset") == part.offset and (disk_number is None or e.get("disk_number") == disk_number)
                for e in getattr(v, "extents", None) or []):
            continue
        if bl.get("locked"):
            part.locked = True
        elif part.volume_path == "":
            part.volume_path, part.decrypted = v.device_path, True


def _volume_locked(volumes: list | None) -> bool:
    return any((getattr(v, "bitlocker", None) or {}).get("encrypted") and v.bitlocker.get("locked") for v in volumes or [])


def _safe_read(reader: BlockReader, offset: int, length: int) -> bytes:
    try:
        return reader.read(offset, length)
    except RawFsError as e:
        if e.kind == "closed":
            raise
        return b""


class _TskImg(pytsk3.Img_Info):
    def __init__(self, reader: BlockReader):
        self._reader = reader
        super().__init__()

    def close(self):
        pass

    def read(self, offset, size):
        return self._reader.read(offset, size)

    def get_size(self):
        return self._reader.size


def format_time(ts: float | None) -> str:
    """PC のローカル時刻で表示する（FAT の時刻は TSK が PC のタイムゾーンで UTC 化するため、記録値がそのまま見える）。"""
    if not ts:
        return ""
    try:
        return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, ValueError, OverflowError):
        return ""


def _dir_order(t):
    return t[0], t[1]


@dataclass
class RawEntry:
    name: str
    is_dir: bool
    size: int | None
    mtime: float | None
    ctime: float | None
    atime: float | None
    crtime: float | None
    deleted: bool
    is_link: bool
    inode: int
    path: str
    fs: "RawFs" = field(repr=False, compare=False, default=None)

    @property
    def kind(self) -> str:
        return "link" if self.is_link else "dir" if self.is_dir else "file"

    @property
    def expandable(self) -> bool:
        return self.is_dir and not self.is_link

    @property
    def mtime_str(self) -> str:
        return format_time(self.mtime)

    def read_head(self, limit: int) -> bytes:
        return self.fs.read_file(self, 0, limit)

    def read_at(self, offset: int, length: int) -> bytes:
        return self.fs.read_file(self, offset, length)


class RawFs:
    """1 つのファイルシステム。ディレクトリは 1 階層ずつ読み、リンク・リパースポイントの先へは入らない。"""

    def __init__(self, reader: BlockReader, offset: int):
        self.reader, self.offset = reader, offset
        self._lock = threading.RLock()
        try:
            self._img = _TskImg(reader)
            self._fs = pytsk3.FS_Info(self._img, offset=offset)
        except RawFsError:
            raise
        except (IOError, OSError, RuntimeError) as e:
            raise RawFsError(UNSUPPORTED_MSG, "unsupported") from e
        ft = self._fs.info.ftype
        self.fs_type = next((n for n, c in _TYPE_NAMES if ft == getattr(pytsk3, c, None)), tr("不明"))
        self.root_inode = self._fs.info.root_inum
        self._ntfs = self.fs_type == "NTFS"

    def list_dir(self, target=None, cap: int | None = None, cancelled=lambda: False
                 ) -> tuple[list[RawEntry], int]:
        """target: None=ルート / inode 番号 / RawEntry / パス文字列。(エントリ, 総件数)。フォルダ優先・名前順（cap を渡したときだけ先頭 cap 件）。"""
        parent = "/"
        with self._lock:
            err0 = self.reader.error_count
            try:
                if target is None:
                    d = self._fs.open_dir(inode=self.root_inode)
                elif isinstance(target, str):
                    d = self._fs.open_dir(path=target)
                    parent = target
                elif isinstance(target, int):
                    d = self._fs.open_dir(inode=target)
                else:
                    d = self._fs.open_dir(inode=target.inode)
                    parent = target.path
                total = 0
                items = []
                for f in d:
                    if cancelled():
                        break
                    e = self._entry(f, parent)
                    if e is None:
                        continue
                    total += 1
                    items.append(((not e.is_dir, e.name.lower(), e.name), len(items), e))
            except RawFsError:
                raise
            except (IOError, OSError, RuntimeError) as ex:
                raise self._read_error(err0, tr("一覧を読み取れません: {err}", err=ex)) from ex
            self._raise_if_read_failed(err0)
        picked = sorted(items, key=_dir_order) if cap is None else heapq.nsmallest(cap, items, key=_dir_order)
        return [t[2] for t in picked], total

    def read_file(self, entry: RawEntry, offset: int = 0, length: int = 0) -> bytes:
        """entry の先頭 offset から最大 length バイト（ファイルサイズを超えて読まない）。"""
        if entry.is_dir or length <= 0:
            return b""
        size = entry.size or 0
        n = min(length, size - offset)
        if n <= 0:
            return b""
        with self._lock:
            err0 = self.reader.error_count
            try:
                f = self._fs.open_meta(inode=entry.inode)
                data = bytes(f.read_random(offset, n))
            except RawFsError:
                raise
            except (IOError, OSError, RuntimeError) as ex:
                raise self._read_error(err0, tr("ファイルを読み取れません: {err}", err=ex)) from ex
            self._raise_if_read_failed(err0)
            return data

    def _read_error(self, err0: int, message: str) -> RawFsError:
        if self.reader.error_count != err0 and self.reader.last_error is not None:
            return self.reader.last_error
        return RawFsError(message)

    def _raise_if_read_failed(self, err0: int) -> None:
        """TSK は読み取り失敗を握りつぶして空の結果を返すことがあるため、セクタ読み取り側の失敗を見て中断する。"""
        if self.reader.error_count != err0 and self.reader.last_error is not None:
            raise self.reader.last_error

    def _entry(self, f, parent: str) -> RawEntry | None:
        info = f.info
        if info.name is None or info.name.name is None:
            return None
        raw = info.name.name
        name = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
        if name in (".", ".."):
            return None
        meta = info.meta
        if meta is None and info.name.meta_addr:
            try:
                f = self._fs.open_meta(inode=info.name.meta_addr)
                meta = f.info.meta
            except (IOError, OSError, RuntimeError):
                f = None
        deleted = bool(info.name.flags & pytsk3.TSK_FS_NAME_FLAG_UNALLOC)
        mtype = meta.type if meta is not None else None
        if mtype is not None:
            is_dir = mtype in (pytsk3.TSK_FS_META_TYPE_DIR, pytsk3.TSK_FS_META_TYPE_VIRT_DIR)
            is_link = mtype == pytsk3.TSK_FS_META_TYPE_LNK
        else:
            is_dir = info.name.type in (pytsk3.TSK_FS_NAME_TYPE_DIR, pytsk3.TSK_FS_NAME_TYPE_VIRT_DIR)
            is_link = info.name.type == pytsk3.TSK_FS_NAME_TYPE_LNK
        if self._ntfs and meta is not None and not is_link:
            is_link = self._has_reparse(f)
        inode = meta.addr if meta is not None else info.name.meta_addr

        def ts(attr):
            v = getattr(meta, attr, 0) if meta is not None else 0
            return float(v) if v else None

        size = None if is_dir or meta is None else int(meta.size)
        path = parent.rstrip("/") + "/" + name
        return RawEntry(name, is_dir, size, ts("mtime"), ts("ctime"), ts("atime"), ts("crtime"), deleted, is_link,
                        int(inode), path, self)

    @staticmethod
    def _has_reparse(f) -> bool:
        try:
            for a in f:
                if a.info.type == pytsk3.TSK_FS_ATTR_TYPE_NTFS_REPARSE:
                    return True
        except (IOError, OSError, RuntimeError):
            pass
        return False


_TYPE_NAMES = [("NTFS", "TSK_FS_TYPE_NTFS"), ("FAT12", "TSK_FS_TYPE_FAT12"), ("FAT16", "TSK_FS_TYPE_FAT16"),
               ("FAT32", "TSK_FS_TYPE_FAT32"), ("exFAT", "TSK_FS_TYPE_EXFAT"), ("ext2", "TSK_FS_TYPE_EXT2"),
               ("ext3", "TSK_FS_TYPE_EXT3"), ("ext4", "TSK_FS_TYPE_EXT4"), ("HFS+", "TSK_FS_TYPE_HFS"),
               ("ISO9660", "TSK_FS_TYPE_ISO9660"), ("FFS", "TSK_FS_TYPE_FFS1"), ("FFS", "TSK_FS_TYPE_FFS2")]


class DiskSession:
    """1 台のディスク（またはイメージ）に対する読み取りセッション。パーティションごとの RawFs を遅延して開く。"""

    def __init__(self, reader: BlockReader, partitions: list[PartInfo]):
        self.reader, self.partitions = reader, partitions
        self._fs: dict[int, RawFs] = {}
        self._extra: list[BlockReader] = []
        self._lock = threading.Lock()

    def fs_for(self, part: PartInfo) -> RawFs:
        if part.fs == "BitLocker" and not part.volume_path:
            raise RawFsError(BITLOCKER_LOCKED_MSG if part.locked else BITLOCKER_MSG, "bitlocker")
        with self._lock:
            fs = self._fs.get(part.offset)
            if fs is None:
                if part.fs == "BitLocker":
                    r = DeviceReader(part.volume_path, "volume")
                    self._extra.append(r)
                    fs = RawFs(r, 0)
                else:
                    fs = RawFs(self.reader, part.offset)
                self._fs[part.offset] = fs
            return fs

    def close(self) -> None:
        with self._lock:
            extra, self._extra = self._extra, []
        for r in extra:
            r.close()
        self.reader.close()


def open_session(disk_number: int | None = None, path: str | None = None, volumes: list | None = None,
                 region: tuple[int, int] | None = None, volume_path: str | None = None) -> DiskSession:
    """物理ディスクを読み取り専用で開く。region=(オフセット, 長さ) ならそのボリューム 1 つだけを対象にする。
    volume_path（復号済みの BitLocker ボリューム）ならそのボリュームデバイスを読む。
    管理者権限が無いときは RawFsError(kind='admin')。"""
    from . import layout as lo
    vols = volumes or []
    letters, label = [m for v in vols for m in v.mount_points or []], next((v.label for v in vols if v.label), "")
    if volume_path is not None:
        reader = DeviceReader(volume_path, "volume")
        try:
            fs = detect_fs(_safe_read(reader, 0, HEAD_BYTES))
            parts = [PartInfo(None, 0, reader.size, "", fs, letters, label, decrypted=True)]
        except Exception:
            reader.close()
            raise
        return DiskSession(reader, parts)
    path = path or rf"\\.\PhysicalDrive{disk_number}"
    reader = DeviceReader(path, "disk")
    try:
        if region is not None:
            off, ln = region
            fs = detect_fs(_safe_read(reader, off, HEAD_BYTES))
            parts = [PartInfo(None, off, ln, "", fs, letters, label, locked=fs == "BitLocker" and _volume_locked(vols))]
        else:
            lay = None
            if disk_number is not None:
                try:
                    lay = lo.query_layout(disk_number)
                except OSError:
                    lay = None
            parts = describe_partitions(reader, lay, volumes, disk_number)
    except Exception:
        reader.close()
        raise
    return DiskSession(reader, parts)
