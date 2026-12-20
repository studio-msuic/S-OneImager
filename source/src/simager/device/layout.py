"""ディスク構成の組み立て（Qt 非依存）と、読み取りのみの問い合わせ。

問い合わせはアクセス権 0 のハンドル（kernel.open_query_handle）で IOCTL を発行するだけで、ディスクの中身は読まない。
"""
from __future__ import annotations

from ..i18n import tr
from ..winapi import kernel as k
from ..winapi import storage

GPT_TYPE_NAMES = {
    "00000000-0000-0000-0000-000000000000": tr("未使用エントリ"),
    "c12a7328-f81f-11d2-ba4b-00a0c93ec93b": tr("EFI システム"),
    "e3c9e316-0b5c-4db8-817d-f92df00215ae": tr("Microsoft 予約 (MSR)"),
    "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7": tr("基本データ"),
    "de94bba4-06d1-4d40-a16a-bfd50179d6ac": tr("回復 (Windows RE)"),
    "5808c8aa-7e8f-42e0-85d2-e1e90434cfb3": tr("LDM メタデータ（ダイナミックディスク）"),
    "af9b60a0-1431-4f62-bc68-3311714a69ad": tr("LDM データ（ダイナミックディスク）"),
    "e75caf8f-f680-4cee-afa3-b001e56efc2d": tr("記憶域スペース"),
    "0fc63daf-8483-4772-8e79-3d69d8477de4": tr("Linux ファイルシステム"),
    "0657fd6d-a4ab-43c4-84e5-0933c84b4f4f": tr("Linux スワップ"),
    "e6d6d379-f507-44c2-a23c-238f2a3df928": "Linux LVM",
    "a19d880f-05fc-4d3b-a006-743f0f84911e": "Linux RAID",
    "bc13c2ff-59e6-4262-a352-b275fd6f7172": tr("Linux 拡張ブート"),
    "933ac7e1-2eb4-4f13-b844-0e14e2aef915": "Linux /home",
    "4f68bce3-e8cd-4db1-96e7-fbcaf984b709": tr("Linux x86-64 ルート"),
    "21686148-6449-6e6f-744e-656564454649": tr("BIOS ブート"),
    "48465300-0000-11aa-aa11-00306543ecac": "Apple HFS+",
    "7c3457ef-0000-11aa-aa11-00306543ecac": "Apple APFS",
    "55465300-0000-11aa-aa11-00306543ecac": "Apple UFS",
    "52414944-0000-11aa-aa11-00306543ecac": "Apple RAID",
    "426f6f74-0000-11aa-aa11-00306543ecac": tr("Apple ブート（リカバリ）"),
    "53746f72-6167-11aa-aa11-00306543ecac": "Apple Core Storage",
    "516e7cb4-6ecf-11d6-8ff8-00022d09712b": tr("FreeBSD データ"),
    "516e7cb6-6ecf-11d6-8ff8-00022d09712b": "FreeBSD UFS",
    "516e7cba-6ecf-11d6-8ff8-00022d09712b": "FreeBSD ZFS",
}

MBR_TYPE_NAMES = {
    0x00: tr("未使用"), 0x01: "FAT12", 0x04: tr("FAT16 (32MB未満)"), 0x05: tr("拡張パーティション (CHS)"), 0x06: "FAT16",
    0x07: "NTFS / exFAT / HPFS", 0x0B: "FAT32 (CHS)", 0x0C: "FAT32 (LBA)", 0x0E: "FAT16 (LBA)",
    0x0F: tr("拡張パーティション (LBA)"), 0x17: tr("隠し NTFS / exFAT"), 0x1B: tr("隠し FAT32"), 0x27: tr("回復 (Windows RE)"),
    0x42: tr("ダイナミックディスク (LDM)"), 0x82: tr("Linux スワップ"), 0x83: "Linux", 0x84: tr("休止状態"),
    0x85: tr("Linux 拡張パーティション"), 0x8E: "Linux LVM", 0xA5: "FreeBSD", 0xA8: "Apple UFS", 0xAB: tr("Apple ブート"),
    0xAF: "Apple HFS/HFS+", 0xDE: tr("Dell ユーティリティ"), 0xEE: tr("GPT 保護パーティション"),
    0xEF: tr("EFI システム"), 0xFD: "Linux RAID",
}
MBR_CONTAINER_TYPES = {0x05, 0x0F, 0x85}
SMALL_GAP = 1 << 20


def gpt_type_name(guid: str) -> str:
    g = (guid or "").lower()
    return GPT_TYPE_NAMES.get(g, tr("不明 ({guid})", guid=g) if g else tr("不明"))


def _mbr_byte(t) -> int | None:
    try:
        return int(t, 16) if isinstance(t, str) else int(t)
    except (TypeError, ValueError):
        return None


def mbr_type_name(t) -> str:
    b = _mbr_byte(t)
    if b is None:
        return tr("不明")
    return MBR_TYPE_NAMES.get(b, tr("不明 (0x{b:02X})", b=b))


def partition_type_name(p: dict) -> str:
    if p.get("gpt_type"):
        return gpt_type_name(p["gpt_type"])
    if p.get("mbr_type") is not None:
        return mbr_type_name(p["mbr_type"])
    return tr("不明")


def is_container(p: dict) -> bool:
    return p.get("mbr_type") is not None and _mbr_byte(p["mbr_type"]) in MBR_CONTAINER_TYPES


def usable_range(layout: dict, disk_size: int | None, sector_size: int = 512) -> tuple[int, int | None]:
    """未割り当て判定の対象範囲 [start, end)。GPT は使用可能領域、MBR は先頭セクタ以降。"""
    if layout.get("style") == "GPT" and "gpt_usable_start" in layout:
        s = layout["gpt_usable_start"]
        return s, s + layout.get("gpt_usable_length", 0)
    return (sector_size if layout.get("style") == "MBR" else 0), disk_size


def compute_gaps(partitions: list[dict], start: int, end: int | None, min_gap: int = 1) -> list[dict]:
    """パーティションに覆われていない区間。拡張パーティションのコンテナ自身は覆い隠さない。"""
    spans = sorted((p["offset"], p["offset"] + p["length"]) for p in partitions
                   if p.get("length", 0) > 0 and not is_container(p))
    gaps, cur = [], start
    for s, e in spans:
        if end is not None and s >= end:
            break
        if s - cur >= min_gap:
            gaps.append({"offset": cur, "length": s - cur, "tail": False})
        cur = max(cur, e)
    if end is not None and end - cur >= min_gap:
        gaps.append({"offset": cur, "length": end - cur, "tail": True})
    return gaps


def map_volumes(partitions: list[dict], volumes: list, disk_number: int) -> tuple[dict[int, list], list]:
    """ボリュームのディスクエクステントとパーティション開始位置を突き合わせる。
    戻り値は ({パーティション添字: [ボリューム]}, どのパーティションにも対応しなかったボリューム)。"""
    found: dict[int, list] = {}
    unmapped = []
    for v in volumes or []:
        exts = [e for e in (getattr(v, "extents", None) or []) if e.get("disk_number") == disk_number]
        if not exts:
            continue
        hit = False
        for e in exts:
            idx = next((i for i, p in enumerate(partitions) if p["offset"] == e["offset"]), None)
            if idx is None:
                idx = next((i for i, p in enumerate(partitions) if not is_container(p) and p["length"] > 0
                            and p["offset"] <= e["offset"] and e["offset"] + e["length"] <= p["offset"] + p["length"]),
                           None)
            if idx is not None:
                if v not in found.setdefault(idx, []):
                    found[idx].append(v)
                hit = True
        if not hit:
            unmapped.append(v)
    return found, unmapped


def build_layout(layout: dict, disk_size: int | None, sector_size: int = 512, volumes: list | None = None,
                 disk_number: int | None = None) -> dict:
    """{'rows': [partition/gap 行を offset 順], 'unmapped_volumes': [...]}。"""
    parts = list(layout.get("partitions", []))
    start, end = usable_range(layout, disk_size, sector_size or 512)
    mapping, unmapped = map_volumes(parts, volumes or [], disk_number) if disk_number is not None else ({}, [])
    rows = [{"kind": "partition", "offset": p["offset"], "length": p["length"], "partition": p,
             "volumes": mapping.get(i, [])} for i, p in enumerate(parts)]
    rows += [{"kind": "gap", **g} for g in compute_gaps(parts, start, end)]
    rows.sort(key=lambda r: (r["offset"], 0 if r["kind"] == "partition" else 1))
    return {"rows": rows, "unmapped_volumes": unmapped}


def query_layout(number: int) -> dict:
    """PhysicalDriveN のパーティション情報（読み取りアクセスなし）。OSError を送出しうる。"""
    h = k.open_query_handle(rf"\\.\PhysicalDrive{number}")
    try:
        lay = storage.drive_layout(h)
        try:
            lay["disk_size"] = storage.length_info(h)
        except OSError:
            try:
                lay["disk_size"] = storage.geometry_ex(h)["disk_size"]
            except OSError:
                pass
        return lay
    finally:
        k.close(h)
