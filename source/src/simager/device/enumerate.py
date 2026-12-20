"""Physical disk and volume enumeration.

Every field that could not be obtained is left as ``None``/empty and the reason
is appended to ``errors`` so callers can distinguish "unknown" from "false".
"""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field

from ..i18n import tr
from ..winapi import kernel as k
from ..winapi import setupapi, storage

LDM_GPT_TYPES = {"5808c8aa-7e8f-42e0-85d2-e1e90434cfb3", "af9b60a0-1431-4f62-bc68-3311714a69ad"}
SPACES_GPT_TYPE = "e75caf8f-f680-4cee-afa3-b001e56efc2d"


@dataclass
class DiskInfo:
    number: int
    path: str
    interface_path: str = ""
    instance_id: str = ""
    parent_instance_id: str = ""
    usb: dict = field(default_factory=dict)
    vendor: str = ""
    model: str = ""
    revision: str = ""
    serial: str = ""
    bus_type: str = ""
    removable: bool | None = None
    size: int | None = None
    logical_sector_size: int | None = None
    physical_sector_size: int | None = None
    max_transfer_length: int | None = None
    alignment_mask: int | None = None
    seek_penalty: bool | None = None
    unique_id_digest: str = ""
    partition_style: str = ""
    disk_id: str = ""
    partitions: list = field(default_factory=list)
    writable: bool | None = None
    os_read_only: bool | None = None
    offline: bool | None = None
    is_system: bool = False
    runs_app: bool = False
    volumes: list = field(default_factory=list)
    bitlocker_partitions: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    errors: list = field(default_factory=list)

    @property
    def media_kind(self) -> str:
        if self.seek_penalty is None:
            return tr("不明")
        return tr("HDD(回転式)") if self.seek_penalty else tr("SSD/非回転")

    @property
    def display_name(self) -> str:
        return f"PhysicalDrive{self.number}  {self.model or tr('(モデル不明)')}"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["media_kind"] = self.media_kind
        return d


@dataclass
class VolumeInfo:
    guid_path: str
    mount_points: list = field(default_factory=list)
    label: str = ""
    filesystem: str = ""
    fs_serial: str = ""
    drive_type: int = 0
    size: int | None = None
    extents: list = field(default_factory=list)
    disk_numbers: list = field(default_factory=list)
    is_system: bool = False
    runs_app: bool = False
    bitlocker: dict = field(default_factory=dict)
    vss: dict = field(default_factory=dict)
    trim: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    errors: list = field(default_factory=list)

    @property
    def device_path(self) -> str:
        return self.guid_path.rstrip("\\")

    @property
    def display_name(self) -> str:
        mp = ", ".join(self.mount_points) if self.mount_points else tr("(ドライブレターなし)")
        return f"{mp}  {self.label or ''} [{self.filesystem or tr('不明FS')}]"

    def to_dict(self) -> dict:
        return asdict(self)


def usb_rows(usb: dict | None) -> list[tuple[str, str]]:
    """Label/value rows for the USB device a disk is connected through (empty when not USB)."""
    if not usb or not usb.get("instance_id"):
        return []
    serial = usb.get("serial") or "-"
    if usb.get("serial") and not usb.get("serial_from_device"):
        serial += tr("（機器がシリアルを報告しないため、Windows が接続位置から付けた値）")
    rows = [(tr("USB 機器のインスタンスID"), usb["instance_id"]),
            ("USB VID / PID", f"{usb.get('vid') or '-'} / {usb.get('pid') or '-'}"),
            (tr("USB シリアル（Windows の記録）"), serial)]
    if usb.get("description"):
        rows.append((tr("USB 機器の名前（機器が報告）"), usb["description"]))
    if usb.get("location"):
        rows.append((tr("USB 接続位置"), usb["location"]))
    if usb.get("service"):
        rows.append((tr("USB ドライバ"), usb["service"]))
    return rows


def _safe(obj, errors: list, label: str, fn, *args):
    try:
        return fn(*args)
    except OSError as e:
        errors.append(f"{label}: {e}")
        return None


def query_disk(number: int, interfaces: dict | None = None) -> DiskInfo:
    path = rf"\\.\PhysicalDrive{number}"
    d = DiskInfo(number=number, path=path)
    if interfaces is None:
        try:
            interfaces = setupapi.disk_interfaces()
        except OSError as e:
            d.errors.append(f"SetupAPI: {e}")
            interfaces = {}
    info = interfaces.get(number)
    if info:
        d.interface_path = info["interface_path"]
        d.instance_id = info["instance_id"]
        d.parent_instance_id = info["parent_instance_id"]
        d.usb = info.get("usb") or {}
    h = k.open_query_handle(path)
    try:
        fill_disk_from_handle(d, h)
    finally:
        k.close(h)
    return d


def fill_disk_from_handle(d: DiskInfo, h: int) -> None:
    e = d.errors
    desc = _safe(d, e, tr("デバイス記述子"), storage.device_descriptor, h)
    if desc:
        d.vendor, d.model, d.revision = desc["vendor"], desc["product"], desc["revision"]
        d.serial, d.bus_type, d.removable = desc["serial"], desc["bus_type"], desc["removable"]
    geo = _safe(d, e, tr("ジオメトリ"), storage.geometry_ex, h)
    if geo:
        d.size = geo["disk_size"]
        d.logical_sector_size = geo["bytes_per_sector"]
    al = _safe(d, e, tr("セクタアライメント"), storage.access_alignment, h)
    if al:
        d.logical_sector_size = al["logical_sector_size"] or d.logical_sector_size
        d.physical_sector_size = al["physical_sector_size"] or None
    ad = _safe(d, e, tr("アダプタ記述子"), storage.adapter_descriptor, h)
    if ad:
        d.max_transfer_length, d.alignment_mask = ad["max_transfer_length"], ad["alignment_mask"]
    d.seek_penalty = storage.seek_penalty(h)
    d.unique_id_digest = storage.unique_id_digest(h)
    lay = _safe(d, e, tr("パーティションレイアウト"), storage.drive_layout, h)
    if lay:
        d.partition_style = lay["style"]
        d.disk_id = lay.get("gpt_disk_id") or lay.get("mbr_signature") or ""
        d.partitions = lay["partitions"]
    d.writable = storage.is_writable(h)
    attrs = storage.disk_attributes(h)
    if attrs:
        d.os_read_only, d.offline = attrs["read_only"], attrs["offline"]
    _classify_disk(d)


def _classify_disk(d: DiskInfo) -> None:
    if d.bus_type == "RAID":
        d.notes.append(tr("RAID論理ディスク（OSから見える論理ディスク）。構成物理ディスクの個別取得ではありません。"))
    if d.bus_type == "Spaces":
        d.notes.append(tr("Storage Spaces 仮想ディスク。構成する物理ディスク全体の取得ではありません。"))
    if d.bus_type in ("FileBackedVirtual", "Virtual"):
        d.notes.append(tr("仮想ディスク（VHD等）。実体ファイルの所在ディスクは別途確認が必要です。"))
    if d.bus_type in ("iSCSI", "NVMeoF", "FibreChannel"):
        d.notes.append(tr("ネットワーク/SAN 経由のディスク。実媒体はこのPCの外にあります。"))
    types = {p.get("gpt_type", "") for p in d.partitions} | {p.get("mbr_type", "") for p in d.partitions}
    if types & LDM_GPT_TYPES or "0x42" in types:
        d.notes.append(tr("ダイナミックディスク（LDM）。ボリュームが複数ディスクにまたがる可能性があります。"))
    if SPACES_GPT_TYPE in types:
        d.notes.append(tr("Storage Spaces プールの構成ディスク。"))


def list_disk_numbers(limit: int = 128) -> list[int]:
    nums = set()
    try:
        nums.update(setupapi.disk_interfaces().keys())
    except OSError:
        pass
    for n in range(limit):
        if n in nums:
            continue
        try:
            h = k.open_query_handle(rf"\\.\PhysicalDrive{n}")
        except OSError:
            continue
        k.close(h)
        nums.add(n)
    return sorted(nums)


def list_disks() -> list[DiskInfo]:
    try:
        interfaces = setupapi.disk_interfaces()
    except OSError:
        interfaces = {}
    disks = []
    for n in list_disk_numbers():
        try:
            disks.append(query_disk(n, interfaces))
        except OSError as e:
            d = DiskInfo(number=n, path=rf"\\.\PhysicalDrive{n}")
            d.errors.append(str(e))
            disks.append(d)
    return disks


def query_volume(guid_path: str) -> VolumeInfo:
    v = VolumeInfo(guid_path=guid_path)
    v.mount_points = k.volume_mount_points(guid_path)
    v.drive_type = k.drive_type(guid_path)
    try:
        v.__dict__.update(k.volume_information(guid_path))
        v.fs_serial = v.__dict__.pop("fs_serial", "")
        v.__dict__.pop("fs_flags", None)
    except OSError as e:
        v.errors.append(tr("ボリューム情報: {err}", err=e))
    try:
        h = k.open_query_handle(v.device_path)
    except OSError as e:
        v.errors.append(str(e))
        return v
    try:
        try:
            v.extents = storage.volume_disk_extents(h)
            v.disk_numbers = sorted({x["disk_number"] for x in v.extents})
            v.size = sum(x["length"] for x in v.extents)
        except OSError as e:
            v.errors.append(tr("ディスクエクステント: {err}", err=e))
    finally:
        k.close(h)
    if len(v.disk_numbers) > 1:
        v.notes.append(tr("複数物理ディスク構成（PhysicalDrive {nums}）", nums=', '.join(map(str, v.disk_numbers))))
    return v


def list_volumes() -> list[VolumeInfo]:
    out = []
    for g in k.list_volume_guids():
        try:
            out.append(query_volume(g))
        except OSError as e:
            v = VolumeInfo(guid_path=g)
            v.errors.append(str(e))
            out.append(v)
    return out


def system_disk_numbers() -> set[int]:
    """Disks that hold the running Windows installation."""
    from ..safety.paths import resolve_local_disks
    nums: set[int] = set()
    for p in (k.windows_directory(), k.system_directory()):
        r = resolve_local_disks(p)
        nums.update(r.disk_numbers or [])
    return nums


def inventory() -> tuple[list[DiskInfo], list[VolumeInfo]]:
    disks = list_disks()
    vols = list_volumes()
    sysd = system_disk_numbers()
    windir_root = os.path.splitdrive(k.windows_directory())[0].upper() + "\\"
    by_num = {d.number: d for d in disks}
    for v in vols:
        if windir_root in (m.upper() for m in v.mount_points):
            v.is_system = True
        for n in v.disk_numbers:
            if n in by_num:
                by_num[n].volumes.append(v.guid_path)
    for d in disks:
        d.is_system = d.number in sysd
    return disks, vols
