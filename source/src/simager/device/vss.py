"""ボリュームシャドウコピー（VSS）の情報を、ボリュームのセクタを読み取り専用で直接読んで取り出す（Qt 非依存）。

Windows の VSS サービスや vssadmin は使わない。形式は libvshadow の資料
「Volume Shadow Snapshot (VSS) format」に従う（ボリューム先頭から 0x1E00 のヘッダー → カタログ → 各ストアの情報）。
"""
from __future__ import annotations

import datetime
import uuid
from dataclasses import dataclass, field

from ..i18n import tr
from . import rawfs

VSS_ID = bytes.fromhex("6b87083876c1484eb7ae04046e6cc752")
HEADER_OFFSET = 0x1E00
BLOCK = 0x4000
ENTRY = 128
MAX_CATALOG_BLOCKS = 1024

CONTEXTS = {
    0x00: "Backup",
    0x09: "ApplicationRollback",
    0x0D: "ClientAccessibleWriters",
    0x10: "FileShareBackup",
    0x19: "NASRollback",
    0x1D: "ClientAccessible",
}
CONTEXT_NOTES = {
    0x00: tr("標準のバックアップ用"),
    0x09: tr("永続的なシャドウコピー"),
    0x0D: tr("ライターが関与した読み取り専用のシャドウコピー（システムの復元ポイントで一般的）"),
    0x10: tr("非永続のシャドウコピー（ファイル共有のバックアップ用）"),
    0x19: tr("NAS ボリュームの永続的なシャドウコピー"),
    0x1D: tr("共有フォルダー（以前のバージョン）用の読み取り専用シャドウコピー"),
}
ATTRIBUTES = [
    (0x00000001, "Persistent", tr("再起動しても残る")),
    (0x00000002, "No auto-recovery", tr("自動回復が無効")),
    (0x00000004, "Client-accessible", tr("クライアントから参照できる")),
    (0x00000008, "No auto release", tr("作成したプログラムが終了しても自動削除されない")),
    (0x00000010, "No writers", tr("ライターが関与していない")),
    (0x00000020, "Transportable", tr("別の PC へ移送する前提")),
    (0x00000040, "Not surfaced", tr("公開されていない")),
    (0x00000080, "Not transacted", tr("トランザクションなし")),
    (0x00010000, "Hardware assisted", tr("ハードウェアプロバイダー")),
    (0x00020000, "Differential", tr("差分（コピーオンライト）方式")),
    (0x00040000, "Plex", tr("ミラー分割方式")),
    (0x00080000, "Imported", tr("この PC にインポートされた")),
    (0x00100000, "Exposed locally", tr("ローカルに公開されている")),
    (0x00200000, "Exposed remotely", tr("リモートに公開されている")),
    (0x00400000, "Auto recovered", tr("ライターによる自動回復が必要")),
    (0x00800000, "Rollback recovery", tr("ロールバック時に自動回復が必要")),
    (0x01000000, "Delayed post-snapshot", tr("システム予約")),
    (0x02000000, "TxF recovery", tr("TxF の回復が必要")),
]

NO_VSS_MSG = tr("VSS の情報はありません（シャドウコピーなし）")
NO_SHADOWS_MSG = tr("VSS の設定はありますが、シャドウコピーはありません")
NOT_NTFS_MSG = tr("対象外（VSS は NTFS のみ）")
BROKEN_MSG = tr("VSS の情報を解析できません（破損または未対応の形式）")


def guid(b: bytes) -> str:
    return "{" + str(uuid.UUID(bytes_le=bytes(b))) + "}"


def filetime(v: int) -> datetime.datetime | None:
    if v <= 0:
        return None
    try:
        return datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc) + datetime.timedelta(microseconds=v // 10)
    except OverflowError:
        return None


def u32(b: bytes, o: int) -> int:
    return int.from_bytes(b[o:o + 4], "little")


def u64(b: bytes, o: int) -> int:
    return int.from_bytes(b[o:o + 8], "little")


def context_text(ctx: int | None) -> str:
    if ctx is None:
        return ""
    return CONTEXTS.get(ctx, f"0x{ctx:08x}")


def attribute_names(attrs: int | None) -> list[str]:
    if attrs is None:
        return []
    names = [name for bit, name, _ in ATTRIBUTES if attrs & bit]
    rest = attrs & ~sum(bit for bit, _, _ in ATTRIBUTES)
    if rest:
        names.append(f"0x{rest:08x}")
    return names


def attribute_notes(attrs: int | None) -> list[str]:
    return [f"{name}: {note}" for bit, name, note in ATTRIBUTES if attrs and attrs & bit]


def local_time(t: datetime.datetime | None) -> str:
    if t is None:
        return ""
    lt = t.astimezone()
    off = lt.utcoffset() or datetime.timedelta(0)
    sign = "+" if off >= datetime.timedelta(0) else "-"
    mins = abs(int(off.total_seconds())) // 60
    return lt.strftime("%Y-%m-%d %H:%M:%S") + f" (UTC{sign}{mins // 60:02d}:{mins % 60:02d})"


def utc_time(t: datetime.datetime | None) -> str:
    return t.strftime("%Y-%m-%d %H:%M:%S UTC") if t else ""


@dataclass
class ShadowCopy:
    store_id: str
    creation_time: datetime.datetime | None = None
    sequence: int | None = None
    volume_size: int | None = None
    allocated_size: int | None = None
    shadow_id: str = ""
    set_id: str = ""
    context: int | None = None
    attributes: int | None = None
    originating_machine: str = ""
    service_machine: str = ""
    note: str = ""
    number: int = 0


@dataclass
class VolumeVss:
    caption: str
    status: str = "none"
    message: str = ""
    version: int | None = None
    max_size: int | None = None
    volume_id: str = ""
    storage_volume_id: str = ""
    shadows: list[ShadowCopy] = field(default_factory=list)
    name: str = ""

    @property
    def other_storage(self) -> bool:
        return bool(self.storage_volume_id) and self.storage_volume_id != self.volume_id


def _string(b: bytes, o: int) -> tuple[str, int]:
    n = int.from_bytes(b[o:o + 2], "little")
    s = b[o + 2:o + 2 + n]
    return s.decode("utf-16-le", "replace").rstrip("\0"), o + 2 + n


def _store_info(read, size: int, offset: int, sc: ShadowCopy) -> None:
    if offset <= 0 or offset + ENTRY > size:
        sc.note = tr("ストアの情報の位置が範囲外です")
        return
    blk = read(offset, BLOCK)
    if len(blk) < ENTRY + 66 or blk[:16] != VSS_ID:
        sc.note = tr("ストアの情報を読み取れません")
        return
    info = blk[ENTRY:]
    sc.shadow_id, sc.set_id = guid(info[16:32]), guid(info[32:48])
    sc.context, sc.attributes = u32(info, 48), u32(info, 56)
    sc.originating_machine, o = _string(info, 64)
    sc.service_machine, _ = _string(info, o)


def read_volume(read, size: int, caption: str = "") -> VolumeVss:
    """read(オフセット, 長さ) はボリューム先頭からの相対位置で読む関数。size はボリュームのバイト数。"""
    res = VolumeVss(caption)
    head = read(HEADER_OFFSET, 512)
    if len(head) < 96 or head[:16] != VSS_ID or u32(head, 20) != 1:
        res.status, res.message = "no_vss", NO_VSS_MSG
        return res
    res.version, res.max_size = u32(head, 16), u64(head, 56)
    res.volume_id, res.storage_volume_id = guid(head[64:80]), guid(head[80:96])
    cat = u64(head, 48)
    if cat == 0:
        res.status, res.message = "none", NO_SHADOWS_MSG
        return res
    stores: dict[str, ShadowCopy] = {}
    order: list[str] = []
    seen: set[int] = set()
    while cat and cat not in seen and len(seen) < MAX_CATALOG_BLOCKS:
        if cat + BLOCK > size:
            res.status, res.message = "error", BROKEN_MSG
            return res
        seen.add(cat)
        blk = read(cat, BLOCK)
        if len(blk) < BLOCK or blk[:16] != VSS_ID or u32(blk, 20) != 2:
            res.status, res.message = "error", BROKEN_MSG
            return res
        for o in range(ENTRY, BLOCK, ENTRY):
            kind = u64(blk, o)
            if kind not in (2, 3):
                continue
            sid = guid(blk[o + 16:o + 32])
            sc = stores.get(sid)
            if sc is None:
                sc = stores[sid] = ShadowCopy(sid)
                order.append(sid)
            if kind == 2:
                sc.volume_size, sc.sequence = u64(blk, o + 8), u64(blk, o + 32)
                sc.creation_time = filetime(u64(blk, o + 48))
            else:
                sc.allocated_size = u64(blk, o + 64)
                _store_info(read, size, u64(blk, o + 32), sc)
        cat = u64(blk, 40)
    shadows = [stores[s] for s in order]
    shadows.sort(key=lambda s: (s.creation_time is None, s.creation_time or datetime.datetime.min.replace(
        tzinfo=datetime.timezone.utc), s.sequence or 0))
    for i, s in enumerate(shadows, 1):
        s.number = i
    res.shadows = shadows
    res.status = "shadows" if shadows else "none"
    res.message = tr("シャドウコピー {n} 個", n=len(shadows)) if shadows else NO_SHADOWS_MSG
    return res


def _from_reader(reader: rawfs.BlockReader, offset: int, length: int, caption: str) -> VolumeVss:
    return read_volume(lambda o, n: reader.read(offset + o, min(n, length - o)), length, caption)


def short_name(part: rawfs.PartInfo) -> str:
    bits = [tr("ディスク全体") if part.number is None else tr("パーティション {n}", n=part.number)]
    return "  ".join(bits + part.letters)


def scan_partition(session: rawfs.DiskSession, part: rawfs.PartInfo) -> VolumeVss:
    res = _scan_partition(session, part, part.caption)
    res.name = short_name(part)
    return res


def _scan_partition(session: rawfs.DiskSession, part: rawfs.PartInfo, caption: str) -> VolumeVss:
    try:
        if part.fs == "BitLocker":
            if not part.volume_path:
                return VolumeVss(caption, "unsupported",
                                 rawfs.BITLOCKER_LOCKED_MSG if part.locked else rawfs.BITLOCKER_MSG)
            reader = rawfs.DeviceReader(part.volume_path, "volume")
            try:
                if rawfs.detect_fs(reader.read(0, rawfs.HEAD_BYTES)) != "NTFS":
                    return VolumeVss(caption, "unsupported", NOT_NTFS_MSG)
                return _from_reader(reader, 0, reader.size, caption)
            finally:
                reader.close()
        if part.fs != "NTFS":
            return VolumeVss(caption, "unsupported", NOT_NTFS_MSG)
        return _from_reader(session.reader, part.offset, part.length, caption)
    except rawfs.RawFsError as e:
        if e.kind == "closed":
            raise
        return VolumeVss(caption, "error", str(e))


def scan(target: dict, cancelled=lambda: False) -> list[VolumeVss]:
    """target は rawfs.open_session の引数。各パーティションの VSS 情報を返す。"""
    session = rawfs.open_session(**target)
    try:
        out = []
        for p in session.partitions:
            if cancelled():
                raise rawfs.RawFsError(rawfs.CLOSED_MSG, "closed")
            out.append(scan_partition(session, p))
        return out
    finally:
        session.close()


def count_text(n: int) -> str:
    return tr("{n} 個", n=n) if n else tr("なし")


def _count_one(v, open_disk) -> dict:
    bl = v.bitlocker or {}
    if bl.get("encrypted"):
        if bl.get("locked"):
            return {"count": None, "text": tr("ロック中（確認不可）")}
        reader = rawfs.DeviceReader(v.device_path, "volume")
        try:
            return _count_in(reader, 0, reader.size)
        finally:
            reader.close()
    if len(v.extents or []) != 1:
        return {"count": None, "text": tr("対象外（複数ディスク）")}
    e = v.extents[0]
    return _count_in(open_disk(e["disk_number"]), e["offset"], e["length"])


def _count_in(reader: rawfs.BlockReader, offset: int, length: int) -> dict:
    if rawfs.detect_fs(reader.read(offset, rawfs.HEAD_BYTES)) != "NTFS":
        return {"count": None, "text": NOT_NTFS_MSG}
    res = _from_reader(reader, offset, length, "")
    if res.status == "error":
        return {"count": None, "text": res.message}
    return {"count": len(res.shadows), "text": count_text(len(res.shadows))}


def volume_counts(vols, admin: bool) -> None:
    """Sets v.vss = {"count": int or None, "text": ...}: the shadow copies on each volume, read from its own sectors."""
    if not admin:
        for v in vols:
            v.vss = {"count": None, "text": tr("要管理者権限")}
        return
    disks: dict[int, rawfs.DeviceReader] = {}

    def open_disk(n: int) -> rawfs.DeviceReader:
        if n not in disks:
            disks[n] = rawfs.DeviceReader(rf"\\.\PhysicalDrive{n}", "disk")
        return disks[n]

    try:
        for v in vols:
            try:
                v.vss = _count_one(v, open_disk)
            except Exception as e:
                v.vss = {"count": None, "text": tr("確認できません（{err}）", err=e)}
    finally:
        for r in disks.values():
            r.close()


def disk_summary(vols) -> str:
    """One line for a physical disk: the volumes on it that have shadow copies."""
    infos = [(v, getattr(v, "vss", None) or {}) for v in vols]
    have = [f"{volume_name(v)} {count_text(i['count'])}" for v, i in infos if i.get("count")]
    if have:
        return ", ".join(have)
    unknown = [i.get("text") or "-" for _v, i in infos if i.get("count") is None and i.get("text") != NOT_NTFS_MSG]
    if unknown:
        return unknown[0]
    return tr("なし") if vols else "-"


def volume_name(v) -> str:
    return ", ".join(m.rstrip("\\") for m in v.mount_points) if v.mount_points else (v.label or v.guid_path[-39:-1])


CSV_HEADERS = [tr("ボリューム"), "No.", tr("作成時刻（この PC の時刻帯）"), tr("作成時刻（UTC）"), tr("シャドウ コピー ID"),
               tr("シャドウ コピー セット ID"), tr("種類"), tr("種類（値）"), tr("属性"), tr("属性（値）"), tr("元のコンピューター"),
               tr("サービス コンピューター"), tr("ストア ID"),
               tr("備考")]


def csv_rows(volumes: list[VolumeVss]) -> list[list[str]]:
    from ..acqlog import csvsafe
    rows = []
    for v in volumes:
        for s in v.shadows:
            rows.append(csvsafe.row([v.name or v.caption, str(s.number), local_time(s.creation_time), utc_time(s.creation_time), s.shadow_id,
                         s.set_id, context_text(s.context), "" if s.context is None else f"0x{s.context:08x}",
                         ", ".join(attribute_names(s.attributes)),
                         "" if s.attributes is None else f"0x{s.attributes:08x}", s.originating_machine,
                         s.service_machine, s.store_id, s.note]))
    return rows


def volume_lines(v: VolumeVss) -> list[str]:
    from ..acqlog.report import human
    lines = [v.caption, "  " + v.message]
    if v.version is not None:
        lines.append("  " + tr("VSS ヘッダー: バージョン {ver}　差分領域の最大サイズ {max}", ver=v.version,
                               max=tr("無制限") if not v.max_size else f"{human(v.max_size)} ({v.max_size:,} bytes)"))
        lines.append("  " + tr("ボリューム ID {vid}　差分領域のボリューム ID {sid}", vid=v.volume_id, sid=v.storage_volume_id))
        if v.other_storage:
            lines.append("  " + tr("差分領域は別のボリュームにあります"))
    return lines


def text_report(volumes: list[VolumeVss]) -> str:
    out = []
    for v in volumes:
        out += volume_lines(v)
        for s in v.shadows:
            out.append(f"  No.{s.number}")
            for label, val in ((tr("作成時刻"), f"{local_time(s.creation_time)} / {utc_time(s.creation_time)}"),
                               (tr("シャドウ コピー ID"), s.shadow_id), (tr("シャドウ コピー セット ID"), s.set_id),
                               (tr("種類"), context_text(s.context)),
                               (tr("属性"), ", ".join(attribute_names(s.attributes))),
                               (tr("元のコンピューター"), s.originating_machine),
                               (tr("サービス コンピューター"), s.service_machine),
                               (tr("ストア ID"), s.store_id), (tr("備考"), s.note)):
                if val:
                    out.append(f"    {label}: {val}")
        out.append("")
    return "\n".join(out)
