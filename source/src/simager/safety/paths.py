"""Resolve a filesystem path to the physical disks that store it.

Resolution is done on the *final* path of the nearest existing ancestor
(GetFinalPathNameByHandleW), so symbolic links, junctions, volume mount points,
SUBST drives and mapped network drives are followed.  Components that do not
exist yet are created later inside that same directory and therefore land on the
same volume.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from ..i18n import tr
from ..winapi import kernel as k
from ..winapi import storage
from ..winapi import virtdisk
from ..winapi.fileinfo import long_path as L

_VOL_RE = re.compile(r"^\\\\\?\\(Volume\{[0-9a-fA-F-]+\})\\", re.I)


@dataclass
class Location:
    path: str
    kind: str = "unknown"          # local | network | unknown
    existing_ancestor: str = ""
    final_path: str = ""
    volume_guid: str = ""
    disk_numbers: list[int] = field(default_factory=list)
    extents: list[dict] = field(default_factory=list)
    vhd_hosts: list[dict] = field(default_factory=list)
    vhd_error: str = ""
    unc_server: str = ""
    unc_share: str = ""
    unc_path: str = ""
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def nearest_existing(path: str) -> str | None:
    p = os.path.abspath(path)
    while True:
        if os.path.exists(L(p)):
            return p
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent


def _parse_unc(unc: str) -> tuple[str, str]:
    body = unc
    if body.upper().startswith("\\\\?\\UNC\\"):
        body = "\\\\" + body[8:]
    parts = body.lstrip("\\").split("\\")
    server = parts[0] if parts else ""
    share = parts[1] if len(parts) > 1 else ""
    return server, share


def disks_of_volume(volume_device: str) -> tuple[list[int], list[dict]]:
    h = k.open_query_handle(volume_device.rstrip("\\"))
    try:
        ext = storage.volume_disk_extents(h)
    finally:
        k.close(h)
    return sorted({e["disk_number"] for e in ext}), ext


def vhd_host_disks(volume_device: str) -> list[dict]:
    """Volumes (and their disks) holding the VHD/VHDX file this volume lives on, nested files included."""
    h = k.open_query_handle(volume_device.rstrip("\\"))
    try:
        hosts = virtdisk.host_volumes(h)
    finally:
        k.close(h)
    for e in hosts:
        e["disk_numbers"] = disks_of_volume(e["host_volume"])[0] if e["host_volume"] else []
    return hosts


def disk_bus(number: int) -> str:
    h = k.open_query_handle(f"\\\\.\\PhysicalDrive{number}")
    try:
        return storage.device_descriptor(h).get("bus_type", "")
    finally:
        k.close(h)


def virtual_disk_hosts(number: int) -> list[dict]:
    """Where the VHD/VHDX file behind PhysicalDrive<number> lives ([] if it is not a virtual disk)."""
    for guid in k.list_volume_guids():
        try:
            nums, _ = disks_of_volume(guid)
        except OSError:
            continue
        if nums == [number]:
            return vhd_host_disks(guid)
    h = k.open_query_handle(f"\\\\.\\PhysicalDrive{number}")
    try:
        hosts = virtdisk.host_volumes(h, disk=True)
    finally:
        k.close(h)
    for e in hosts:
        e["disk_numbers"] = disks_of_volume(e["host_volume"])[0] if e["host_volume"] else []
    return hosts


def resolve_location(path: str) -> Location:
    loc = Location(path=path)
    raw = os.fspath(path)
    up = raw.upper()
    if up.startswith("\\\\.\\PHYSICALDRIVE"):
        loc.kind = "local"
        loc.disk_numbers = [int(raw[17:])]
        return loc
    if up.startswith("\\\\?\\GLOBALROOT") or up.startswith("\\\\.\\GLOBALROOT"):
        loc.errors.append(tr("GLOBALROOT パスは判定対象外"))
        return loc
    anc = nearest_existing(raw)
    if anc is None:
        loc.errors.append(tr("パスの存在する親フォルダ（ドライブ）が見つかりません"))
        return loc
    loc.existing_ancestor = anc
    try:
        loc.final_path = k.final_path(L(anc), k.VOLUME_NAME_DOS)
    except OSError as e:
        loc.errors.append(tr("最終パス解決失敗: {e}", e=e))
    fp = loc.final_path.upper()
    if fp.startswith("\\\\?\\UNC\\") or (not fp and raw.startswith("\\\\") and not raw.startswith("\\\\?\\")):
        loc.kind = "network"
        loc.unc_path = "\\\\" + loc.final_path[8:] if fp else raw
        loc.unc_server, loc.unc_share = _parse_unc(loc.unc_path)
        return loc
    if not fp:
        mapped = k.unc_for_mapped_path(anc)
        if mapped:
            loc.kind = "network"
            loc.unc_path = mapped
            loc.unc_server, loc.unc_share = _parse_unc(mapped)
        return loc
    # Local: find the hosting volume from the GUID form of the final path.
    guid = ""
    try:
        gp = k.final_path(L(anc), k.VOLUME_NAME_GUID)
        m = _VOL_RE.match(gp)
        if m:
            guid = "\\\\?\\" + m.group(1) + "\\"
    except OSError as e:
        loc.errors.append(tr("ボリュームGUID解決失敗: {e}", e=e))
    if not guid:
        try:
            guid = k.volume_guid_for_mount_point(k.volume_path_name(loc.final_path[4:] if fp.startswith("\\\\?\\") else loc.final_path))
        except OSError as e:
            loc.errors.append(tr("マウントポイント解決失敗: {e}", e=e))
    if not guid:
        return loc
    loc.volume_guid = guid
    try:
        loc.disk_numbers, loc.extents = disks_of_volume(guid)
        loc.kind = "local"
    except OSError as e:
        loc.errors.append(tr("ボリュームの物理ディスクを特定できません: {e}", e=e))
    if loc.kind == "local":
        try:
            loc.vhd_hosts = vhd_host_disks(guid)
        except OSError as e:
            loc.vhd_error = tr("仮想ディスク（VHD）の実体ファイルの場所を確認できません: {e}", e=e)
        for e in loc.vhd_hosts:
            if not e["disk_numbers"]:
                loc.vhd_error = tr("仮想ディスク（VHD）の実体ファイルがある物理ディスクを特定できません: {path}", path=e["path"])
    if loc.kind == "local" and not loc.disk_numbers:
        loc.kind = "unknown"
        loc.errors.append(tr("ボリュームに物理ディスクエクステントがありません（RAMディスク/仮想FS等）"))
    return loc


def write_disks(loc: Location) -> list[int]:
    """Disks a write to this location reaches: its own disks plus those holding the VHD files it lives on."""
    return sorted(set(loc.disk_numbers) | {n for e in loc.vhd_hosts for n in e["disk_numbers"]})


def resolve_local_disks(path: str) -> Location:
    return resolve_location(path)
