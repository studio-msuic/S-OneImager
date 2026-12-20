"""変換元イメージの読み取り（すべて読み取り専用）。

各リーダーは .size / .sector_size / .format_name / .known_bad_ranges / .describe() / .read(offset, length) / .close() を持つ。
"""
from __future__ import annotations

import os
import re
import struct
import threading
import uuid
import zipfile
from dataclasses import dataclass, field

from ..engine.reader import SegmentError, image_segments
from ..i18n import tr
from ..winapi.fileinfo import long_path as L

EWF1_SIG = b"EVF\x09\x0d\x0a\xff\x00"
EWF2_SIG = b"EVF2\x0d\x0a\x81\x00"
LEF1_SIG = b"LVF\x09\x0d\x0a\xff\x00"
LEF2_SIG = b"LEF2\x0d\x0a\x81\x00"
VHD_COOKIE = b"conectix"
VHDX_SIG = b"vhdxfile"

RAW_EXTS = {".dd", ".raw", ".img", ".bin", ".iso", ".dmg", ".ima", ".image"}
CONTAINER_EXTS = {".e01", ".ex01", ".aff4", ".vhd", ".vhdx", ".l01", ".lx01"}


class InputError(Exception):
    """変換元として扱えない（利用者に見せる日本語メッセージ）。"""


@dataclass
class Detection:
    format: str
    files: list[str]
    warnings: list[str] = field(default_factory=list)
    basis: str = ""


def _norm(path: str) -> str:
    return os.path.normpath(os.path.abspath(path))


def _is_digit_ext(path: str) -> bool:
    return os.path.splitext(path)[1][1:].isdigit()


def detect(path: str, extra=()) -> Detection:
    """署名（マジックバイト）で形式を判定する。拡張子だけでは決めない。``extra`` は AFF4 の足りないボリュームを探す追加のファイル・フォルダ。"""
    path = _norm(path)
    if not os.path.isfile(L(path)):
        raise InputError(tr("入力ファイルがありません: {path}", path=path))
    size = os.path.getsize(L(path))
    with open(L(path), "rb") as f:
        head = f.read(8)
        tail = b""
        if size >= 512:
            f.seek(size - 512)
            tail = f.read(512)
    ext = os.path.splitext(path)[1].lower()
    if head == EWF1_SIG:
        from ..verification.standalone import detect_with_notes
        try:
            fmt, files, notes = detect_with_notes(path)
        except SegmentError as e:
            raise InputError(str(e)) from e
        return Detection("E01", files, notes, basis=tr("EWF (EVF) 署名"))
    if head == EWF2_SIG:
        from ..engine.formats.ewf_set import resolve_ex
        try:
            files, notes = resolve_ex(path)
        except SegmentError as e:
            raise InputError(str(e)) from e
        return Detection("Ex01", files, notes, basis=tr("EWF2 (EVF2) 署名"))
    if head in (LEF1_SIG, LEF2_SIG):
        return Detection("L01", [path], basis=tr("EWF 論理証拠ファイル署名"))
    if head == VHDX_SIG:
        return Detection("VHDX", [path], basis=tr("vhdxfile 署名"))
    if head == VHD_COOKIE or tail[:8] == VHD_COOKIE:
        return Detection("VHD", [path], basis=tr("conectix フッター署名"))
    if head[:2] == b"PK":
        try:
            with zipfile.ZipFile(L(path)) as z:
                names = set(z.namelist())
            if "information.turtle" in names:
                from ..verification.standalone import aff4_files
                try:
                    files, notes = aff4_files(path, extra)
                except SegmentError as e:
                    raise InputError(str(e)) from e
                return Detection("AFF4", files, notes, basis="ZIP + information.turtle (AFF4)")
        except zipfile.BadZipFile:
            pass
    warnings = []
    if ext in CONTAINER_EXTS:
        warnings.append(tr("拡張子は {ext} ですが、対応する署名が見つかりません。RAW として扱います", ext=ext))
    elif ext and not (ext in RAW_EXTS or _is_digit_ext(path)):
        warnings.append(tr("拡張子 {ext} は RAW として一般的ではありませんが、識別できる署名がないため RAW として扱います", ext=ext))
    elif not ext:
        warnings.append(tr("拡張子がなく識別できる署名もないため RAW として扱います"))
    try:
        files, notes = image_segments(path)
    except SegmentError as e:
        raise InputError(str(e)) from e
    return Detection("RAW", files, warnings + notes, tr("署名なし（RAW として扱う）"))


# ---------------------------------------------------------------------------- base
class ImageInput:
    format_name = ""

    def __init__(self):
        self.files: list[str] = []
        self.size = 0
        self.sector_size = 512
        self.known_bad_ranges: list[tuple[int, int]] = []
        self.warnings: list[str] = []
        self.stored_hashes: dict[str, str] = {}
        self.stored_hash_errors: list[str] = []
        self.metadata: dict[str, str] = {}
        self.detection: Detection | None = None

    def describe(self) -> dict:
        d = {"format": self.format_name, "size": self.size, "sector_size": self.sector_size,
             "files": list(self.files), "known_bad_ranges": [list(r) for r in self.known_bad_ranges],
             "stored_hashes": dict(self.stored_hashes)}
        if self.detection:
            d["detected"] = {"format": self.detection.format, "basis": self.detection.basis}
        if self.warnings:
            d["warnings"] = list(self.warnings)
        return d

    def read(self, offset: int, length: int) -> bytes:
        raise NotImplementedError

    def close(self) -> None: ...

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def _check_range(self, offset: int, length: int) -> None:
        if offset < 0 or length < 0 or offset + length > self.size:
            raise ValueError(tr("読み取り範囲が媒体サイズを超えています: offset={offset} length={length} size={size}", offset=offset,
                                length=length, size=self.size))


# ---------------------------------------------------------------------------- RAW
class RawInput(ImageInput):
    format_name = "RAW"

    def __init__(self, files: list[str], sector_size: int = 512):
        super().__init__()
        self.files = [_norm(p) for p in files]
        self.sector_size = sector_size
        self._lock = threading.Lock()
        self._fh = []
        self._ext: list[tuple[int, int]] = []
        pos = 0
        try:
            for p in self.files:
                f = open(L(p), "rb", buffering=0)
                self._fh.append(f)
                n = f.seek(0, 2)
                self._ext.append((pos, n))
                pos += n
        except Exception:
            self.close()
            raise
        self.size = pos
        if self.size == 0:
            self.close()
            raise InputError(tr("入力ファイルが空です"))
        if self.size % sector_size:
            self.warnings.append(tr("サイズ {size} bytes はセクタサイズ {sector} の倍数ではありません（E01 には変換できません）",
                                    size=self.size, sector=sector_size))

    def read(self, offset: int, length: int) -> bytes:
        self._check_range(offset, length)
        out = []
        end = offset + length
        with self._lock:
            for f, (start, n) in zip(self._fh, self._ext):
                if offset >= end:
                    break
                if offset < start + n:
                    inner = offset - start
                    take = min(n - inner, end - offset)
                    f.seek(inner)
                    got = 0
                    while got < take:
                        b = f.read(take - got)
                        if not b:
                            raise OSError(tr("入力ファイルの読み取りが途中で終了しました"))
                        out.append(b)
                        got += len(b)
                    offset += take
        return b"".join(out)

    def describe(self) -> dict:
        d = super().describe()
        d["segments"] = [{"path": p, "size": n} for p, (_s, n) in zip(self.files, self._ext)]
        return d

    def close(self) -> None:
        for f in self._fh:
            f.close()
        self._fh = []


# ---------------------------------------------------------------------------- E01 / Ex01
def _ewf_error2(files: list[str]) -> list[tuple[int, int]]:
    from ..verification.ewf_reader import EwfImage, _sections
    img = EwfImage(files=list(files))
    out: list[tuple[int, int]] = []
    for p in files:
        with open(L(p), "rb") as f:
            for kind, off, _size in _sections(f, p, img):
                if kind == "error2":
                    f.seek(off + 76)
                    n = struct.unpack("<I", f.read(520)[:4])[0]
                    for _ in range(n):
                        out.append(struct.unpack("<II", f.read(8)))
    return out


class EwfInput(ImageInput):
    def __init__(self, files, ex: bool = False):
        """``files``: every segment, as settled by engine/formats/ewf_set.py (libewf does not search again)."""
        super().__init__()
        self.format_name = "Ex01" if ex else "E01"
        try:
            import pyewf
        except ImportError:
            raise InputError(tr("libewf (pyewf) が利用できないため E01/Ex01 を開けません"))
        self.files = [_norm(n) for n in ([files] if isinstance(files, str) else files)]
        self._pyewf = pyewf
        self._lock = threading.Lock()
        self._h = pyewf.handle()
        try:
            self._h.open([L(f) for f in self.files], "r")
            self.size = self._h.get_media_size()
            self.sector_size = self._h.get_bytes_per_sector() or 512
            self._info = self._collect_info()
        except Exception as e:
            self.close()
            if ex:
                hint = tr("（暗号化された Ex01 の可能性があります）") if "crypt" in str(e).lower() else ""
                raise InputError(tr("Ex01 はこの環境の libewf で開けません: {e}{hint}", e=e, hint=hint))
            raise InputError(tr("E01 を開けません: {e}", e=e))
        if not ex:
            try:
                for start, count in _ewf_error2(self.files):
                    off, ln = start * self.sector_size, count * self.sector_size
                    off = min(off, self.size)
                    self.known_bad_ranges.append((off, min(ln, self.size - off)))
            except Exception as e:
                self.warnings.append(tr("E01 の error2（取得時エラー）セクションを解析できませんでした: {e}", e=e))
        else:
            self.warnings.append(tr("Ex01 の取得時エラー情報（error2）は取得できません"))

    def _collect_info(self) -> dict:
        h = self._h
        for name, key in (("MD5", "md5"), ("SHA1", "sha1"), ("SHA256", "sha256")):
            try:
                v = h.get_hash_value(name)
            except Exception as e:
                v = None
                self.stored_hash_errors.append(tr("変換元イメージ内に格納された {algo} を読み取れませんでした: {e}", algo=name, e=e))
            if v:
                self.stored_hashes[key] = v.lower()
        try:
            hv = h.get_header_values() or {}
        except Exception:
            hv = {}
        self.metadata = {k: str(v) for k, v in hv.items() if v not in (None, "")}
        info = {"libewf": self._pyewf.get_version(), "segments": len(self.files)}
        for attr, key in (("get_format", "ewf_format_code"), ("get_chunk_size", "chunk_size"),
                          ("get_sectors_per_chunk", "sectors_per_chunk"), ("get_compression_method", "compression_method"),
                          ("get_media_type", "media_type"), ("get_media_flags", "media_flags"),
                          ("get_error_granularity", "error_granularity")):
            try:
                info[key] = getattr(h, attr)()
            except Exception:
                pass
        info["header_values"] = dict(self.metadata)
        return info

    @property
    def case_meta(self) -> dict:
        m = self.metadata
        return {k: m[s] for k, s in (("case_number", "case_number"), ("evidence_number", "evidence_number"),
                                     ("description", "description"), ("examiner", "examiner_name"), ("notes", "notes"))
                if m.get(s)}

    def describe(self) -> dict:
        d = super().describe()
        d["structure"] = self._info
        return d

    def read(self, offset: int, length: int) -> bytes:
        self._check_range(offset, length)
        with self._lock:
            b = self._h.read_buffer_at_offset(length, offset)
        if len(b) != length:
            raise OSError(tr("libewf: 読み込み長不足 offset={off} ({got} != {n})", off=offset, got=len(b), n=length))
        return b

    def close(self) -> None:
        h, self._h = getattr(self, "_h", None), None
        if h is not None:
            try:
                h.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------- AFF4
class _SequentialReader:
    """前方向の連続読み取りだけに対応する内蔵リーダー用アダプタ。"""

    def __init__(self, factory):
        self.factory = factory
        self._reset()

    def _reset(self):
        self.it = self.factory()
        self.pos = 0
        self.buf = b""

    def read(self, offset: int, length: int) -> bytes:
        if offset < self.pos:
            self._reset()
        while self.pos < offset:
            skip = min(offset - self.pos, len(self.buf)) if self.buf else 0
            if skip:
                self.buf = self.buf[skip:]
                self.pos += skip
            else:
                self.buf = next(self.it, b"")
                if not self.buf:
                    raise OSError(tr("AFF4 内蔵リーダー: 予期しない終端"))
        parts, got = [], 0
        while got < length:
            if not self.buf:
                self.buf = next(self.it, b"")
                if not self.buf:
                    raise OSError(tr("AFF4 内蔵リーダー: 予期しない終端"))
            take = self.buf[:length - got]
            self.buf = self.buf[len(take):]
            parts.append(take)
            got += len(take)
            self.pos += len(take)
        return b"".join(parts)


class Aff4Input(ImageInput):
    format_name = "AFF4"

    def __init__(self, files: list[str], image_urn: str | None = None):
        super().__init__()
        self.files = [_norm(p) for p in files]
        self._st = None
        self._m = None
        self._seq = None
        self.reader_used = ""
        self.reader_error = ""
        turtle, version_txt = self._scan_zip()
        if "FileImage" in turtle or ("aff4:Map" not in turtle and "ImageStream" not in turtle):
            raise InputError(tr("AFF4-L（論理コンテナ）は物理イメージではないため変換できません"))
        if "keyBag" in turtle or "EncryptedStream" in turtle or "aff4:encrypted" in turtle.lower():
            raise InputError(tr("暗号化された AFF4 は未対応です"))
        from ..engine.formats.aff4_set import inspect
        try:
            self.aset = inspect(self.files, image_urn)
        except SegmentError as e:
            raise InputError(str(e)) from e
        a = self.aset
        self.size = a.size
        self.sector_size = a.sector_size
        self.known_bad_ranges = list(a.bad_ranges)
        self.warnings += a.notes
        self._turtle_info = {
            "chunk_size": int(x.group(1)) if (x := re.search(r'chunkSize\s+"(\d+)"', turtle)) else None,
            "chunks_in_segment": int(x.group(1)) if (x := re.search(r'chunksInSegment\s+"(\d+)"', turtle)) else None,
            "compression_methods": sorted(set(re.findall(r"compressionMethod\s+<([^>]+)>", turtle))),
            "acquisition_state": a.acquisition_state, "version_txt": version_txt, "volumes": len(self.files)}
        try:
            self._open_pyaff4()
        except ImportError as e:
            self.reader_error = f"{type(e).__name__}: {e}"
            self._close_pyaff4()
            try:
                self._open_internal()
            except Exception as e2:
                raise InputError(tr("AFF4 を開けません（pyaff4: {err} / 内蔵リーダー: {err2}）", err=self.reader_error, err2=e2))
            self.warnings.append(tr("pyaff4 を読み込めないため S-Imager 内蔵リーダーを使用しました（{err}）", err=self.reader_error))
        except Exception as e:
            self._close_pyaff4()
            raise InputError(tr("AFF4 を開けません: {e}", e=e)) from e
        if a.acquisition_state and a.acquisition_state != "Completed Normally":
            self.warnings.append(tr("AFF4 の取得状態: {state}（不良範囲の位置は取得できません）", state=a.acquisition_state))

    def _scan_zip(self) -> tuple[str, str]:
        turtle, version = "", ""
        for p in self.files:
            try:
                with zipfile.ZipFile(L(p)) as z:
                    turtle += z.read("information.turtle").decode("utf-8", "replace")
                    if "version.txt" in z.namelist() and not version:
                        version = z.read("version.txt").decode("utf-8", "replace").strip().replace("\n", " ")
            except (zipfile.BadZipFile, KeyError, OSError) as e:
                raise InputError(tr("AFF4 コンテナを読めません: {p}: {e}", p=p, e=e))
        return turtle, version

    def _open_pyaff4(self) -> None:
        from ..verification.aff4_verify import _import_pyaff4, _open_map, _same_stored
        _import_pyaff4()
        a = self.aset
        st, m, img, map_urn, stored = _open_map(a.files, a.image_urn, a.size, a.covered)
        self._st, self._m = st, m
        _same_stored(stored, a)
        self.stored_hashes = {k: v for k, v in stored.items() if k in ("md5", "sha1", "sha256")}
        self.reader_used = "pyaff4"
        self._image_urn, self._map_urn = str(img), str(map_urn)
        from importlib.metadata import version
        self.reader_version = version("pyaff4")

    def _close_pyaff4(self) -> None:
        st, self._st, self._m = self._st, None, None
        if st is not None:
            try:
                st.close()
            except Exception:
                pass

    def _open_internal(self) -> None:
        from ..engine.formats.aff4 import Aff4Reader
        r = Aff4Reader(self.aset.files, aset=self.aset)
        self._internal = r
        self.stored_hashes = dict(self.aset.stored)
        self._seq = _SequentialReader(r.iter_media)
        self._image_urn = self.aset.image_urn
        self.reader_used = tr("S-Imager 内蔵 Aff4Reader")
        self.reader_version = ""

    def read(self, offset: int, length: int) -> bytes:
        self._check_range(offset, length)
        if self._seq is not None:
            data = self._seq.read(offset, length)
        else:
            from ..verification.aff4_verify import read_exact
            data = read_exact(self._m, offset, length)
        if len(data) != length:
            raise OSError(tr("AFF4 から {n} バイトを読めませんでした（{got} バイト、offset={off}）", n=length, got=len(data), off=offset))
        return data

    def describe(self) -> dict:
        d = super().describe()
        d["structure"] = dict(self._turtle_info, reader_used=self.reader_used, reader_version=self.reader_version,
                              reader_fallback_reason=self.reader_error or None,
                              image_urn=getattr(self, "_image_urn", None), map_urn=getattr(self, "_map_urn", None))
        return d

    def close(self) -> None:
        self._close_pyaff4()
        r = getattr(self, "_internal", None)
        if r is not None:
            r.close()
            self._internal = None
        self._seq = None


# ---------------------------------------------------------------------------- VHD
def _vhd_checksum(b: bytes, skip: int) -> int:
    return (~(sum(b[:skip]) + sum(b[skip + 4:]))) & 0xFFFFFFFF


class _SparseInput(ImageInput):
    """ブロック単位のスパース形式の共通部分。"""

    def __init__(self, path: str):
        super().__init__()
        self.files = [_norm(path)]
        self._lock = threading.Lock()
        self._f = open(L(self.files[0]), "rb", buffering=0)
        self._fsize = self._f.seek(0, 2)

    def _pread(self, pos: int, n: int) -> bytes:
        with self._lock:
            self._f.seek(pos)
            out, got = [], 0
            while got < n:
                b = self._f.read(n - got)
                if not b:
                    raise InputError(tr("{fmt} の読み取りがファイル終端を超えました（ファイルが切り詰められている可能性）: pos={pos}",
                                       fmt=self.format_name, pos=pos + got))
                out.append(b)
                got += len(b)
        return b"".join(out)

    def close(self) -> None:
        f, self._f = getattr(self, "_f", None), None
        if f is not None:
            f.close()


class VhdInput(_SparseInput):
    format_name = "VHD"

    def __init__(self, path: str):
        super().__init__(path)
        try:
            self._parse()
        except Exception:
            self.close()
            raise

    def _footer_at(self, pos: int) -> bytes | None:
        if pos < 0 or pos + 512 > self._fsize:
            return None
        b = self._pread(pos, 512)
        return b if b[:8] == VHD_COOKIE else None

    def _parse(self) -> None:
        cands = [(0, self._footer_at(0)), (self._fsize - 512, self._footer_at(self._fsize - 512))]
        cands = [(p, b) for p, b in cands if b is not None]
        if not cands:
            raise InputError(tr("VHD フッター（conectix）が見つかりません"))
        footer = None
        for pos, b in cands:
            if _vhd_checksum(b, 64) == struct.unpack_from(">I", b, 64)[0]:
                footer = b
                break
        if footer is None:
            raise InputError(tr("VHD フッターのチェックサムが一致しません（ファイルが破損している可能性）"))
        if len(cands) > 1 and footer is not cands[0][1]:
            self.warnings.append(tr("ファイル先頭のフッターが破損していたため末尾のフッターを使用しました"))
        (self.features, self.fmt_version, data_offset, self.timestamp, creator_app, creator_ver, host_os,
         original, current) = struct.unpack_from(">IIQI4sIIQQ", footer, 8)
        cyl, heads, spt = struct.unpack_from(">HBB", footer, 56)
        disk_type = struct.unpack_from(">I", footer, 60)[0]
        self.vhd_uuid = str(uuid.UUID(bytes=footer[68:84]))
        self.disk_type = disk_type
        self.size = current
        self.sector_size = 512
        if self.fmt_version >> 16 != 1:
            self.warnings.append(tr("VHD のバージョンが想定外です: 0x{ver:08X}", ver=self.fmt_version))
        if current <= 0 or current % 512:
            raise InputError(tr("VHD の仮想サイズが不正です: {size}", size=current))
        self._struct = {"disk_type": {2: tr("固定"), 3: tr("動的"), 4: tr("差分")}.get(disk_type, str(disk_type)),
                        "current_size": current, "original_size": original, "uuid": self.vhd_uuid,
                        "creator_application": creator_app.decode("ascii", "replace"),
                        "creator_version": f"0x{creator_ver:08X}", "creator_host_os": f"0x{host_os:08X}",
                        "geometry": {"cylinders": cyl, "heads": heads, "sectors_per_track": spt},
                        "timestamp_vhd_epoch_2000": self.timestamp, "format_version": f"0x{self.fmt_version:08X}"}
        if disk_type == 4:
            raise InputError(tr("差分 VHD は未対応（親ディスクが必要）"))
        if disk_type == 2:
            if self._fsize < current + 512:
                raise InputError(tr("固定 VHD のファイルが仮想サイズより短い（切り詰められている可能性）"))
            if self._fsize != current + 512:
                self.warnings.append(tr("固定 VHD のファイル長が想定（仮想サイズ+512）と異なります: {size}", size=self._fsize))
            self._bat = None
            return
        if disk_type != 3:
            raise InputError(tr("未対応の VHD ディスク種別です: {t}", t=disk_type))
        hdr = self._pread(data_offset, 1024)
        if hdr[:8] != b"cxsparse":
            raise InputError(tr("動的 VHD ヘッダー（cxsparse）が見つかりません"))
        if _vhd_checksum(hdr, 36) != struct.unpack_from(">I", hdr, 36)[0]:
            raise InputError(tr("動的 VHD ヘッダーのチェックサムが一致しません（ファイルが破損している可能性）"))
        table_off, hver, max_entries, block_size = struct.unpack_from(">QIII", hdr, 16)
        if any(hdr[40:56]):
            self.warnings.append(tr("動的 VHD に親ディスク UUID が記録されています"))
        if block_size < 512 or block_size % 512 or block_size & (block_size - 1):
            raise InputError(tr("VHD のブロックサイズが不正です: {size}", size=block_size))
        if max_entries * block_size < current:
            raise InputError(tr("VHD の BAT エントリ数が仮想サイズに足りません"))
        raw = self._pread(table_off, max_entries * 4)
        self._bat = struct.unpack(f">{max_entries}I", raw)
        self.block_size = block_size
        bm = ((block_size // 512 + 7) // 8 + 511) // 512 * 512
        self._bitmap_len = bm
        self._bm_cache: tuple[int, bytes] | None = None
        allocated = sum(1 for e in self._bat if e != 0xFFFFFFFF)
        for e in self._bat:
            if e != 0xFFFFFFFF and e * 512 + bm + block_size > self._fsize:
                raise InputError(tr("VHD の BAT がファイル範囲外のブロックを指しています（ファイルが切り詰められている可能性）"))
        self._struct.update({"block_size": block_size, "max_table_entries": max_entries, "table_offset": table_off,
                             "allocated_blocks": allocated, "unallocated_blocks": max_entries - allocated,
                             "sector_bitmap_bytes_per_block": bm,
                             "handling": tr("未割当ブロックと、セクタビットマップが未設定のセクタはゼロとして復元")})

    def describe(self) -> dict:
        d = super().describe()
        d["structure"] = self._struct
        return d

    def _bitmap(self, bi: int) -> bytes:
        if self._bm_cache and self._bm_cache[0] == bi:
            return self._bm_cache[1]
        b = self._pread(self._bat[bi] * 512, self._bitmap_len)
        self._bm_cache = (bi, b)
        return b

    def read(self, offset: int, length: int) -> bytes:
        self._check_range(offset, length)
        if self._bat is None:
            return self._pread(offset, length)
        out = []
        end = offset + length
        bs = self.block_size
        while offset < end:
            bi, within = divmod(offset, bs)
            n = min(bs - within, end - offset)
            ent = self._bat[bi]
            if ent == 0xFFFFFFFF:
                out.append(bytes(n))
            else:
                data = bytearray(self._pread(ent * 512 + self._bitmap_len + within, n))
                bm = self._bitmap(bi)
                s0, s1 = within // 512, (within + n - 1) // 512
                for byte_i in range(s0 // 8, s1 // 8 + 1):
                    v = bm[byte_i]
                    if v == 0xFF:
                        continue
                    for bit in range(8):
                        s = byte_i * 8 + bit
                        if s0 <= s <= s1 and not (v >> (7 - bit)) & 1:
                            lo = max(s * 512, within) - within
                            hi = min((s + 1) * 512, within + n) - within
                            data[lo:hi] = bytes(hi - lo)
                out.append(bytes(data))
            offset += n
        return b"".join(out)


# ---------------------------------------------------------------------------- VHDX
def _crc32c_table() -> list[int]:
    t = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ 0x82F63B78 if c & 1 else c >> 1
        t.append(c)
    return t


_CRC32C = _crc32c_table()


def crc32c(data, crc: int = 0) -> int:
    c = crc ^ 0xFFFFFFFF
    t = _CRC32C
    for b in data:
        c = t[(c ^ b) & 0xFF] ^ (c >> 8)
    return c ^ 0xFFFFFFFF


def _guid(b: bytes) -> uuid.UUID:
    return uuid.UUID(bytes_le=bytes(b))


G_BAT = uuid.UUID("2DC27766-F623-4200-9D64-115E9BFD4A08")
G_METADATA = uuid.UUID("8B7CA206-4790-4B9A-B8FE-575F050F886E")
G_FILE_PARAMS = uuid.UUID("CAA16737-FA36-4D43-B3B6-33F0AA44E76B")
G_DISK_SIZE = uuid.UUID("2FA54224-CD1B-4876-B211-5DBED83BF4B8")
G_DISK_ID = uuid.UUID("BECA12AB-B2E6-4523-93EF-C309E000C746")
G_LOGICAL_SECTOR = uuid.UUID("8141BF1D-A96F-4709-BA47-F233A8FAAB5F")
G_PHYSICAL_SECTOR = uuid.UUID("CDA348C7-445D-4471-9CC9-E9885251C556")
G_PARENT_LOCATOR = uuid.UUID("A8D35F2D-B30B-454D-ABF7-D3D84834AB0C")

BAT_NOT_PRESENT, BAT_UNDEFINED, BAT_ZERO, BAT_UNMAPPED, BAT_FULLY, BAT_PARTIAL = 0, 1, 2, 3, 6, 7
MIB = 1 << 20


class VhdxInput(_SparseInput):
    format_name = "VHDX"

    def __init__(self, path: str):
        super().__init__(path)
        try:
            self._parse()
        except Exception:
            self.close()
            raise

    def _parse_header(self, pos: int) -> dict | None:
        b = self._pread(pos, 4096)
        if b[:4] != b"head":
            return None
        stored = struct.unpack_from("<I", b, 4)[0]
        if crc32c(b[:4] + bytes(4) + b[8:]) != stored:
            return None
        seq = struct.unpack_from("<Q", b, 8)[0]
        return {"seq": seq, "file_write_guid": str(_guid(b[16:32])), "data_write_guid": str(_guid(b[32:48])),
                "log_guid": _guid(b[48:64]), "log_version": struct.unpack_from("<H", b, 64)[0],
                "version": struct.unpack_from("<H", b, 66)[0], "log_length": struct.unpack_from("<I", b, 68)[0],
                "log_offset": struct.unpack_from("<Q", b, 72)[0]}

    def _parse(self) -> None:
        if self._fsize < 1 * MIB:
            raise InputError(tr("VHDX ファイルが小さすぎます"))
        if self._pread(0, 8) != VHDX_SIG:
            raise InputError(tr("VHDX ファイル識別子（vhdxfile）がありません"))
        creator = self._pread(8, 512).decode("utf-16-le", "replace").split("\0")[0]
        heads = [h for h in (self._parse_header(64 * 1024), self._parse_header(128 * 1024)) if h]
        if not heads:
            raise InputError(tr("VHDX のヘッダーが 2 つとも無効です（チェックサム不一致）"))
        hdr = max(heads, key=lambda h: h["seq"])
        if len(heads) == 1:
            self.warnings.append(tr("VHDX のヘッダーの片方が無効でした（有効な側を使用）"))
        if hdr["version"] != 1:
            raise InputError(tr("未対応の VHDX バージョンです: {ver}", ver=hdr['version']))
        if hdr["log_guid"].int != 0:
            raise InputError(tr("VHDX にログ未反映の変更があります。Hyper-V で一度マウントして整合させてください（元ファイルは変更しません）"))
        regions = None
        for pos in (192 * 1024, 256 * 1024):
            b = self._pread(pos, 64 * 1024)
            if b[:4] != b"regi":
                continue
            if crc32c(b[:4] + bytes(4) + b[8:]) != struct.unpack_from("<I", b, 4)[0]:
                continue
            count = struct.unpack_from("<I", b, 8)[0]
            if count > 2047:
                continue
            regions = [(_guid(b[16 + i * 32:32 + i * 32]),) + struct.unpack_from("<QII", b, 32 + i * 32) for i in range(count)]
            break
        if regions is None:
            raise InputError(tr("VHDX のリージョンテーブルが 2 つとも無効です"))
        reg = {}
        for g, off, ln, flags in regions:
            if g in (G_BAT, G_METADATA):
                reg[g] = (off, ln)
            elif flags & 1:
                raise InputError(tr("VHDX に未対応の必須リージョンがあります: {g}", g=g))
        if G_BAT not in reg or G_METADATA not in reg:
            raise InputError(tr("VHDX に BAT またはメタデータのリージョンがありません"))
        meta = self._read_metadata(*reg[G_METADATA])
        fp = meta.get(G_FILE_PARAMS)
        if G_PARENT_LOCATOR in meta:
            raise InputError(tr("差分 VHDX は未対応（親ディスクが必要）"))
        if not fp or G_DISK_SIZE not in meta or G_LOGICAL_SECTOR not in meta:
            raise InputError(tr("VHDX の必須メタデータが欠けています"))
        block_size, flags = struct.unpack("<II", fp[:8])
        if flags & 2:
            raise InputError(tr("差分 VHDX は未対応（親ディスクが必要）"))
        vsize = struct.unpack("<Q", meta[G_DISK_SIZE][:8])[0]
        lss = struct.unpack("<I", meta[G_LOGICAL_SECTOR][:4])[0]
        pss = struct.unpack("<I", meta[G_PHYSICAL_SECTOR][:4])[0] if G_PHYSICAL_SECTOR in meta else lss
        if lss not in (512, 4096):
            raise InputError(tr("VHDX の論理セクタサイズが不正です: {size}", size=lss))
        if block_size < MIB or block_size > 256 * MIB or block_size & (block_size - 1):
            raise InputError(tr("VHDX のブロックサイズが不正です: {size}", size=block_size))
        if vsize <= 0 or vsize % lss:
            raise InputError(tr("VHDX の仮想サイズが不正です: {size}", size=vsize))
        self.size, self.sector_size, self.block_size = vsize, lss, block_size
        payload = -(-vsize // block_size)
        ratio = (1 << 23) * lss // block_size
        total = payload + (payload - 1) // ratio
        boff, blen = reg[G_BAT]
        if blen < total * 8 or boff + total * 8 > self._fsize:
            raise InputError(tr("VHDX の BAT リージョンが不足しています（ファイルが切り詰められている可能性）"))
        ents = struct.unpack(f"<{total}Q", self._pread(boff, total * 8))
        self._blocks: list[int | None] = []
        states = {}
        for i in range(payload):
            v = ents[i + i // ratio]
            st = v & 7
            states[st] = states.get(st, 0) + 1
            if st == BAT_FULLY:
                pos = (v >> 20) * MIB
                if pos + block_size > self._fsize:
                    raise InputError(tr("VHDX の BAT がファイル範囲外のブロックを指しています（ファイルが切り詰められている可能性）"))
                self._blocks.append(pos)
            elif st == BAT_PARTIAL:
                raise InputError(tr("VHDX に PARTIALLY_PRESENT ブロックがあります（差分ディスクの構造で、未対応です）"))
            elif st in (BAT_NOT_PRESENT, BAT_UNDEFINED, BAT_ZERO, BAT_UNMAPPED):
                self._blocks.append(None)
            else:
                raise InputError(tr("VHDX の BAT に未知のブロック状態があります: {st}", st=st))
        names = {BAT_NOT_PRESENT: "NOT_PRESENT", BAT_UNDEFINED: "UNDEFINED", BAT_ZERO: "ZERO",
                 BAT_UNMAPPED: "UNMAPPED", BAT_FULLY: "FULLY_PRESENT"}
        self._struct = {"creator": creator, "header_sequence": hdr["seq"], "file_write_guid": hdr["file_write_guid"],
                        "data_write_guid": hdr["data_write_guid"], "log_length": hdr["log_length"],
                        "virtual_disk_size": vsize, "block_size": block_size, "logical_sector_size": lss,
                        "physical_sector_size": pss, "leave_block_allocated": bool(flags & 1),
                        "virtual_disk_id": str(_guid(meta[G_DISK_ID][:16])) if G_DISK_ID in meta else None,
                        "payload_blocks": payload, "chunk_ratio": ratio,
                        "block_states": {names[k]: v for k, v in sorted(states.items())},
                        "handling": tr("FULLY_PRESENT のみファイルから読み、それ以外はゼロとして復元")}

    def _read_metadata(self, off: int, length: int) -> dict:
        b = self._pread(off, min(length, 1 << 20))
        if b[:8] != b"metadata":
            raise InputError(tr("VHDX のメタデータテーブルが不正です"))
        count = struct.unpack_from("<H", b, 10)[0]
        items = {}
        for i in range(count):
            e = b[32 + i * 32:64 + i * 32]
            g = _guid(e[:16])
            ioff, ilen, flags = struct.unpack_from("<III", e, 16)
            if ioff + ilen <= len(b):
                items[g] = b[ioff:ioff + ilen]
            elif ioff + ilen <= length and ilen <= 1 << 20:
                items[g] = self._pread(off + ioff, ilen)
            else:
                raise InputError(tr("VHDX のメタデータ項目が範囲外です"))
            known = {G_FILE_PARAMS, G_DISK_SIZE, G_DISK_ID, G_LOGICAL_SECTOR, G_PHYSICAL_SECTOR, G_PARENT_LOCATOR}
            if flags & 4 and g not in known:
                raise InputError(tr("VHDX に未対応の必須メタデータ項目があります: {g}", g=g))
        return items

    def describe(self) -> dict:
        d = super().describe()
        d["structure"] = self._struct
        return d

    def read(self, offset: int, length: int) -> bytes:
        self._check_range(offset, length)
        out = []
        end = offset + length
        bs = self.block_size
        while offset < end:
            bi, within = divmod(offset, bs)
            n = min(bs - within, end - offset)
            pos = self._blocks[bi]
            out.append(bytes(n) if pos is None else self._pread(pos + within, n))
            offset += n
        return b"".join(out)


# ---------------------------------------------------------------------------- entry
def open_input(path: str, sector_size: int | None = None, extra=()) -> ImageInput:
    det = detect(path, extra)
    fmt = det.format
    if fmt == "L01":
        raise InputError(tr("EWF 論理証拠ファイル（L01/Lx01）は物理イメージではないため変換できません"))
    if fmt in ("E01", "Ex01"):
        inp: ImageInput = EwfInput(det.files, ex=fmt == "Ex01")
    elif fmt == "AFF4":
        inp = Aff4Input(det.files)
    elif fmt == "VHD":
        inp = VhdInput(det.files[0])
    elif fmt == "VHDX":
        inp = VhdxInput(det.files[0])
    else:
        inp = RawInput(det.files, sector_size or 512)
    inp.detection = det
    inp.warnings = list(dict.fromkeys(list(det.warnings) + inp.warnings))
    return inp
