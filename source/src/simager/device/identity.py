"""Media identity fingerprints (chapter 9): never trust the PhysicalDrive number alone."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from ..i18n import tr
from ..winapi import kernel as k
from ..winapi import storage
from .enumerate import DiskInfo, VolumeInfo, fill_disk_from_handle, query_disk, query_volume

STRONG_FIELDS = ("serial", "unique_id_digest", "interface_path")


@dataclass
class DiskFingerprint:
    number: int
    path: str
    interface_path: str
    instance_id: str
    model: str
    vendor: str
    serial: str
    unique_id_digest: str
    size: int | None
    logical_sector_size: int | None
    physical_sector_size: int | None
    partition_style: str
    disk_id: str
    partitions: list = field(default_factory=list)

    @classmethod
    def from_disk(cls, d: DiskInfo) -> "DiskFingerprint":
        parts = [(p.get("offset"), p.get("length"), p.get("gpt_id") or p.get("mbr_type")) for p in d.partitions]
        return cls(d.number, d.path, d.interface_path, d.instance_id, d.model, d.vendor, d.serial,
                   d.unique_id_digest, d.size, d.logical_sector_size, d.physical_sector_size,
                   d.partition_style, d.disk_id, parts)

    def to_dict(self) -> dict:
        return asdict(self)

    def identifiable(self) -> tuple[bool, str]:
        if not self.model or not self.size:
            return False, tr("モデル名または容量を取得できません")
        if not (self.serial or self.unique_id_digest):
            return False, tr("シリアル番号・デバイス固有識別情報のいずれも取得できません")
        return True, ""


COMPARE_FIELDS = ("model", "vendor", "serial", "unique_id_digest", "size", "logical_sector_size",
                  "physical_sector_size", "partition_style", "disk_id", "partitions", "interface_path")


def compare(expected: DiskFingerprint, actual: DiskFingerprint) -> list[str]:
    diffs = []
    for f in COMPARE_FIELDS:
        a, b = getattr(expected, f), getattr(actual, f)
        if f == "partitions":
            a, b = [list(x) for x in a], [list(x) for x in b]
        if a != b:
            diffs.append(tr("{name}: 選択時={a!r} / 現在={b!r}", name=f, a=a, b=b))
    if expected.number != actual.number:
        diffs.append(tr("ディスク番号: 選択時={a} / 現在={b}", a=expected.number, b=actual.number))
    return diffs


def recheck_disk(expected: DiskFingerprint) -> tuple[str, list[str], DiskFingerprint | None]:
    """Re-read the disk now.  Returns (status, messages, current fingerprint).

    status: SAME | CHANGED_NUMBER | MISMATCH | MISSING
    """
    try:
        cur = DiskFingerprint.from_disk(query_disk(expected.number))
    except OSError as e:
        cur = None
        msg = [tr("PhysicalDrive{n} を開けません: {err}", n=expected.number, err=e)]
    else:
        diffs = compare(expected, cur)
        if not diffs:
            return "SAME", [], cur
        msg = diffs
    # Look for the same medium under another number.
    from .enumerate import list_disk_numbers
    for n in list_disk_numbers():
        if n == expected.number:
            continue
        try:
            fp = DiskFingerprint.from_disk(query_disk(n))
        except OSError:
            continue
        if fp.serial == expected.serial and fp.unique_id_digest == expected.unique_id_digest and fp.size == expected.size:
            return "CHANGED_NUMBER", [tr("同一と思われる媒体が PhysicalDrive{n} に移動しています。再選択してください。", n=n)], fp
    return ("MISSING" if cur is None else "MISMATCH"), msg, cur


MEDIUM_FIELDS = tuple(f for f in COMPARE_FIELDS if f != "interface_path")
LAYOUT_FIELDS = ("partition_style", "disk_id", "partitions")


def layout_unread(style, disk_id) -> bool:
    """The partition table could not be read (a failing LBA 0 reads as no layout or RAW, with no disk ID)."""
    return (style or "") in ("", "RAW") and not disk_id


def layout_lost(expected, actual) -> bool:
    """One side's partition table could not be read while the device itself (serial or unique ID) is the same: the
    layout fields then say nothing about the medium.  expected / actual: DiskFingerprint or identity dict."""
    get = (lambda o, f: o.get(f) if isinstance(o, dict) else getattr(o, f, None))
    if not any(get(expected, f) and get(expected, f) == get(actual, f) for f in ("serial", "unique_id_digest")):
        return False
    a = layout_unread(get(expected, "partition_style"), get(expected, "disk_id"))
    b = layout_unread(get(actual, "partition_style"), get(actual, "disk_id"))
    return a != b


def medium_diffs(expected: DiskFingerprint, actual: DiskFingerprint) -> list[str]:
    """Same medium regardless of where it is attached (disk number / USB port)."""
    diffs = []
    lost = layout_lost(expected, actual)
    for f in MEDIUM_FIELDS:
        if lost and f in LAYOUT_FIELDS:
            continue
        a, b = getattr(expected, f), getattr(actual, f)
        if f == "partitions":
            a, b = [list(x) for x in a], [list(x) for x in b]
        if a != b:
            diffs.append(tr("{name}: 選択時={a!r} / 現在={b!r}", name=f, a=a, b=b))
    return diffs


def find_medium(expected: DiskFingerprint, numbers=None, query=None
                ) -> tuple[DiskInfo | None, DiskFingerprint | None, list[str]]:
    """Look for the medium among the attached disks after a reconnection.

    Returns (disk, fingerprint, notes).  notes describe disks of the same device (model and serial)
    whose contents or size differ, so a swapped card is reported rather than taken.
    """
    notes = []
    if query is None:
        from ..winapi import setupapi
        from .enumerate import list_disk_numbers
        try:
            interfaces = setupapi.disk_interfaces()
        except OSError:
            interfaces = None
        query = lambda n: query_disk(n, interfaces)
        numbers = list_disk_numbers() if numbers is None else numbers
    for n in numbers:
        try:
            d = query(n)
        except OSError:
            continue
        fp = DiskFingerprint.from_disk(d)
        if not fp.size:
            continue
        diffs = medium_diffs(expected, fp)
        if not diffs:
            return d, fp, []
        if fp.model == expected.model and fp.serial == expected.serial:
            notes.append(tr("PhysicalDrive{n} は同じ機器ですが、媒体が一致しません: {diffs}", n=n, diffs=" / ".join(diffs)))
    return None, None, notes


def verify_open_handle(h: int, expected: DiskFingerprint) -> list[str]:
    """Confirm through the already-opened read handle that it is the selected medium."""
    d = DiskInfo(number=expected.number, path=expected.path, interface_path=expected.interface_path)
    fill_disk_from_handle(d, h)
    try:
        _t, num, _p = storage.device_number(h)
        d.number = num
    except OSError as e:
        return [tr("ハンドルのデバイス番号取得失敗: {err}", err=e)]
    try:
        d.size = storage.length_info(h)
    except OSError:
        pass
    return compare(expected, DiskFingerprint.from_disk(d))


@dataclass
class VolumeFingerprint:
    guid_path: str
    fs_serial: str
    filesystem: str
    size: int | None
    extents: list = field(default_factory=list)

    @classmethod
    def from_volume(cls, v: VolumeInfo) -> "VolumeFingerprint":
        return cls(v.guid_path, v.fs_serial, v.filesystem, v.size,
                   [(e["disk_number"], e["offset"], e["length"]) for e in v.extents])

    def to_dict(self) -> dict:
        return asdict(self)


def recheck_volume(expected: VolumeFingerprint) -> list[str]:
    try:
        cur = VolumeFingerprint.from_volume(query_volume(expected.guid_path))
    except OSError as e:
        return [tr("ボリュームを開けません: {err}", err=e)]
    diffs = []
    for f in ("fs_serial", "filesystem", "size", "extents"):
        a, b = getattr(expected, f), getattr(cur, f)
        if f == "extents":
            a, b = [list(x) for x in a], [list(x) for x in b]
        if a != b:
            diffs.append(tr("{name}: 選択時={a!r} / 現在={b!r}", name=f, a=a, b=b))
    return diffs
