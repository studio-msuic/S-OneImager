"""保存済みのイメージ（E01 / AFF4 / RAW / VHD / VHDX）を読み取り専用で開き、中身を表示するためのセッション。

BitLocker のパーティションは、回復パスワード・パスワード・外部キー（BEK）・.fvek・クリアキーのどれかで
鍵を取り出し、セクタを復号しながら読む。鍵はこのセッションのメモリの中だけで使い、どこにも書かない。
"""
from __future__ import annotations

import os
import re
import struct
import threading

from ..i18n import tr
from ..winapi.fileinfo import long_path as LP
from . import bitlocker_fve as F
from .rawfs import BLOCK, BlockReader, DiskSession, PartInfo, RawFs, RawFsError, describe_partitions

META_BYTES = 0x10000
MAX_KEY_FILE = 1 << 20
RP_RE = re.compile(r"(?<!\d)\d{6}(?:-\d{6}){7}(?!\d)")
NEED_KEY_MSG = tr("BitLocker で暗号化されています。「鍵を指定…」で回復パスワード・パスワード・.fvek・BEK・"
                  "回復キーのファイル（.bitlocker.txt）を指定すると表示できます")
SOURCE_JA = {"ClearKey": tr("クリアキー（保護オフ）"), "RecoveryPassword": tr("回復パスワード"), "Password": tr("パスワード"),
             "StartupKey": tr("外部キー（BEK）"), "FVEK": tr(".fvek ファイル")}


class InputReader(BlockReader):
    """イメージ変換の読み込み部（E01 は libewf、AFF4 は pyaff4 など）を BlockReader として使う。"""

    def __init__(self, path: str, block: int = BLOCK, extra=()):
        from ..convert import inputs
        try:
            self.input = inputs.open_input(path, extra=extra)
        except inputs.InputError as e:
            raise RawFsError(str(e), "unsupported") from e
        except OSError as e:
            raise RawFsError(tr("ファイルを開けません: {err}", err=e)) from e
        self.format_name = self.input.format_name
        super().__init__(self.input.size, self.input.sector_size, block)

    def _fetch(self, offset: int, length: int) -> bytes:
        return self.input.read(offset, length)

    def _release(self) -> None:
        self.input.close()


class BitLockerReader(BlockReader):
    """BitLocker パーティションを復号しながら読む。オフセット 0 は復号後のボリュームの先頭。

    先頭（ボリュームヘッダー）のセクタは移動先から読み、FVE メタデータ領域は 0 で埋め、
    暗号化済みの範囲（メタデータの暗号化サイズ）より後ろは暗号化されていないのでそのまま返す。"""

    def __init__(self, base: BlockReader, part_offset: int, length: int, md: F.Metadata, method: int, fvek: bytes,
                 block: int = BLOCK):
        self.base, self.part_offset = base, part_offset
        self.md, self.method, self.fvek = md, method, fvek
        super().__init__(length, md.sector_size or base.sector_size, block)
        ss = self.sector_size
        self.header_bytes = md.header_sectors * ss
        self.encrypted_end = md.volume_size if 0 < md.volume_size <= length else length
        self.meta = [(b, b + META_BYTES) for b in md.block_offsets if b]
        self._bounds = sorted({0, self.header_bytes, self.encrypted_end, length}
                              | {x for r in self.meta for x in r if 0 < x < length})

    def _raw(self, offset: int, length: int) -> bytes:
        data = self.base.read(self.part_offset + offset, length)
        if len(data) != length:
            raise OSError(tr("読み取りが途中で終わりました（オフセット {off:,}）", off=self.part_offset + offset))
        return data

    def _fetch(self, offset: int, length: int) -> bytes:
        out, pos, end = [], offset, offset + length
        while pos < end:
            nxt = min([b for b in self._bounds if b > pos] + [end])
            n = nxt - pos
            if pos < self.header_bytes:
                src = self.md.header_offset + pos
                out.append(F.decrypt(self.method, self.fvek, src, self._raw(src, n), self.sector_size))
            elif any(a <= pos < b for a, b in self.meta):
                out.append(bytes(n))
            elif pos >= self.encrypted_end:
                out.append(self._raw(pos, n))
            else:
                out.append(F.decrypt(self.method, self.fvek, pos, self._raw(pos, n), self.sector_size))
            pos = nxt
        return b"".join(out)


def parse_fvek_file(data: bytes) -> tuple[int, bytes] | None:
    """dislocker 形式（暗号化方式 2 バイト＋鍵 64 バイト）。"""
    if len(data) != 66:
        return None
    method = struct.unpack_from("<H", data)[0]
    if method not in F.KEY_BYTES:
        return None
    return method, data[2:2 + 64]


def recovery_passwords_in(text: str) -> list[str]:
    return list(dict.fromkeys(RP_RE.findall(text)))


class KeySet:
    """鍵の候補。ファイルの中身とテキストだけを持ち、パスは表示用。"""

    def __init__(self):
        self.recovery_passwords: list[str] = []
        self.passwords: list[str] = []
        self.bek_files: list[bytes] = []
        self.fveks: list[tuple[int, bytes]] = []
        self.sources: list[str] = []
        self.problems: list[str] = []

    def empty(self) -> bool:
        return not (self.recovery_passwords or self.passwords or self.bek_files or self.fveks)

    def add_text(self, text: str, password: bool = False) -> None:
        text = text.strip()
        if not text:
            return
        rps = recovery_passwords_in(text)
        if rps and not password:
            self.recovery_passwords += [p for p in rps if p not in self.recovery_passwords]
        elif text not in self.passwords:
            self.passwords.append(text)

    def add_file(self, path: str) -> bool:
        name = os.path.basename(path)
        try:
            if os.path.getsize(LP(path)) > MAX_KEY_FILE:
                self.problems.append(tr("{name}: 鍵のファイルとしては大きすぎるため読みません", name=name))
                return False
            with open(LP(path), "rb") as f:
                data = f.read()
        except OSError as e:
            self.problems.append(tr("{name}: 読めません（{err}）", name=name, err=e))
            return False
        low = name.lower()
        if low.endswith(".fvek"):
            k = parse_fvek_file(data)
            if k is None:
                self.problems.append(tr("{name}: .fvek の形式ではありません", name=name))
                return False
            self.fveks.append(k)
        elif low.endswith(".bek"):
            self.bek_files.append(data)
        else:
            for enc in ("utf-8-sig", "utf-16", "cp932"):
                try:
                    text = data.decode(enc)
                    break
                except UnicodeDecodeError:
                    text = ""
            rps = recovery_passwords_in(text)
            if not rps:
                self.problems.append(tr("{name}: 回復パスワード（6 桁×8）が見つかりません", name=name))
                return False
            self.recovery_passwords += [p for p in rps if p not in self.recovery_passwords]
        self.sources.append(name)
        return True


def key_files_near(image_path: str, limit: int = 64) -> list[str]:
    """イメージと同じフォルダにある .fvek・.BEK・*.bitlocker.txt（S-Imager が保全時に作るもの）。"""
    folder = os.path.dirname(os.path.abspath(image_path))
    try:
        names = sorted(os.listdir(LP(folder)))
    except OSError:
        return []
    out = []
    for n in names:
        low = n.lower()
        if low.endswith((".fvek", ".bek", ".bitlocker.txt")) and os.path.isfile(LP(os.path.join(folder, n))):
            out.append(os.path.join(folder, n))
    return out[:limit]


def open_with_keys(read, keys: KeySet) -> tuple[dict, dict | None]:
    """(result for display, {"md", "method", "fvek", "source"} or None) for the BitLocker volume ``read`` reads."""
    res = {"partition": "", "ok": False, "source": "", "method": "", "message": ""}
    try:
        md = F.read_metadata(read)
    except (F.FveError, RawFsError, OSError, struct.error) as e:
        res["message"] = tr("BitLocker の管理情報を読めません（{err}）", err=e)
        return res, None
    res["method"] = md.method_text
    if md.method not in F.SUPPORTED:
        res["message"] = tr("未対応の暗号化方式です（{method}）", method=md.method_text)
        return res, None
    found = None
    for method, key in keys.fveks:
        if method != md.method:
            continue
        try:
            if F.boot_sector_ok(F.boot_sector(read, md, method, key)):
                found = {"source": "FVEK", "method": method, "fvek": key}
                break
        except (F.FveError, RawFsError, OSError):
            continue
    tried = []
    if found is None:
        r = F.unlock(read, recovery_passwords=keys.recovery_passwords, passwords=keys.passwords,
                     bek_files=keys.bek_files)
        found, tried = r["found"], r["tried"]
    if found is None:
        prot = ", ".join(sorted({v.protection_text for v in md.vmks})) or "-"
        res["message"] = (tr("指定した鍵では開けませんでした（このボリュームの保護: {prot}）", prot=prot) if tried or not keys.empty()
                          else tr("鍵がありません（このボリュームの保護: {prot}）", prot=prot))
        return res, None
    return res, {"md": md, "method": found["method"], "fvek": found["fvek"], "source": found["source"]}


class ImageSession(DiskSession):
    def __init__(self, reader: InputReader, partitions: list[PartInfo], path: str):
        super().__init__(reader, partitions)
        self.path = path
        self.keys: dict[int, dict] = {}
        self.results: dict[int, dict] = {}
        self._unlock_lock = threading.Lock()

    def bitlocker_parts(self) -> list[PartInfo]:
        return [p for p in self.partitions if p.fs == "BitLocker"]

    def locked_parts(self) -> list[PartInfo]:
        return [p for p in self.bitlocker_parts() if p.offset not in self.keys]

    def fs_for(self, part: PartInfo) -> RawFs:
        if part.fs != "BitLocker":
            return super().fs_for(part)
        k = self.keys.get(part.offset)
        if k is None:
            raise RawFsError(NEED_KEY_MSG, "bitlocker")
        with self._lock:
            fs = self._fs.get(part.offset)
            if fs is None:
                r = BitLockerReader(self.reader, part.offset, part.length, k["md"], k["method"], k["fvek"])
                self._extra.append(r)
                fs = RawFs(r, 0)
                self._fs[part.offset] = fs
            return fs

    def unlock(self, keys: KeySet, cancelled=lambda: False) -> list[dict]:
        """まだ開いていない BitLocker パーティションそれぞれに鍵の候補を試す。結果は表示用（鍵そのものは含まない）。"""
        out = []
        with self._unlock_lock:
            for part in self.locked_parts():
                if cancelled():
                    break
                out.append(self._unlock_part(part, keys))
        return out

    def _unlock_part(self, part: PartInfo, keys: KeySet) -> dict:
        read = lambda o, n: self.reader.read(part.offset + o, n)  # noqa: E731
        res, key = open_with_keys(read, keys)
        res["partition"] = part.caption
        self.results[part.offset] = res
        if key is None:
            return res
        self.keys[part.offset] = key
        found = key
        part.locked = False
        part.note = tr("（BitLocker・{source}で復号）", source=SOURCE_JA.get(found["source"], found["source"]))
        res.update(ok=True, source=SOURCE_JA.get(found["source"], found["source"]),
                   message=tr("{source}で復号して表示します", source=SOURCE_JA.get(found["source"], found["source"])))
        self.results[part.offset] = res
        return res

    def status_lines(self) -> list[str]:
        lines = []
        for p in self.bitlocker_parts():
            r = self.results.get(p.offset)
            head = tr("BitLocker（{where}）", where=tr("パーティション {n}", n=p.number) if p.number is not None else tr("ボリューム全体"))
            if r is None:
                lines.append(f"{head}: {NEED_KEY_MSG}")
            else:
                extra = tr("（{method}）", method=r["method"]) if r.get("method") else ""
                lines.append(f"{head}{extra}: {r['message']}")
        return lines


def open_image_session(path: str, extra=()) -> ImageSession:
    reader = InputReader(path, extra=extra)
    try:
        parts = describe_partitions(reader)
    except Exception:
        reader.close()
        raise
    return ImageSession(reader, parts, path)


def open_with_nearby_keys(path: str, extra=()) -> ImageSession:
    """開いて、イメージの隣にある鍵のファイルで BitLocker を開けるか試す（クリアキーは鍵なしでも試す）。
    ``extra``: 別のフォルダにある AFF4 のボリューム。"""
    s = open_image_session(path, extra)
    if s.bitlocker_parts():
        ks = KeySet()
        for p in key_files_near(path):
            ks.add_file(p)
        s.unlock(ks)
    return s
