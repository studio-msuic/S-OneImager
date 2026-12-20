"""The ``source`` dict of a whole-disk acquisition, shared by the physical tab, the rescue tab and S-One Imager."""
from __future__ import annotations

from ..i18n import tr
from . import automount, removable_read, trim, vss
from . import usb_writeblock as usb_wb
from .identity import DiskFingerprint


def volumes_of_disk(vols: list, disk) -> list:
    n = disk.number
    return [v for v in vols or [] if n in (v.disk_numbers or []) or any(e.get("disk_number") == n for e in v.extents or [])]


def media_history(vols) -> dict:
    """VSS and last retrim of a source, for the detail pane and the acquisition log."""
    times = [(getattr(v, "trim", None) or {}).get("time") for v in vols]
    return {"vss_text": vss.disk_summary(vols), "trim_text": trim.disk_summary(vols),
            "trim_time": max((t for t in times if t), default=""),
            "delete_notify_text": trim.delete_notify_text(trim.delete_notify())}


def disk_bitlocker_text(d, vols) -> str:
    """BitLocker line for a whole-disk source (also when Windows shows no volume of it, e.g. an offline disk)."""
    mine = [v for v in vols if d.number in v.disk_numbers]
    if any((v.bitlocker or {}).get("encrypted") for v in mine):
        return tr("暗号化ボリュームあり（暗号化セクタをそのまま取得。復号・解除は行いません）")
    parts = getattr(d, "bitlocker_partitions", None)
    if parts:
        return tr("暗号化パーティションあり: {parts}（ボリュームが見えないため、各パーティション先頭の BitLocker の印で判定。"
                  "暗号化セクタをそのまま取得し、復号・解除は行いません）", parts=", ".join(f"#{n}" for n in parts))
    if any((v.bitlocker or {}).get("encrypted") is None for v in mine):
        return tr("一部ボリュームは判定不能（管理者権限で再確認）")
    return tr("検出なし")


def disk_mode(d, vols) -> str:
    encrypted = [v for v in vols if d.number in v.disk_numbers and (v.bitlocker or {}).get("encrypted")]
    return "disk_bitlocker" if encrypted or getattr(d, "bitlocker_partitions", None) else "disk"


def disk_source(d, vols) -> dict:
    fp = DiskFingerprint.from_disk(d)
    src = {
        "kind": "disk", "mode": disk_mode(d, vols), "device_path": d.path, "fingerprint": fp.to_dict(), "size": d.size,
        "model": d.model, "serial": d.serial, "bus_type": d.bus_type, "buses": [d.bus_type],
        "removable": d.removable, "label": d.display_name, "usb": getattr(d, "usb", {}),
        "bitlocker_text": disk_bitlocker_text(d, vols),
        "write_state": {"os_read_only": d.os_read_only, "media_writable": d.writable,
                        "automount": automount.source_describe(automount.status(), d.removable),
                        "removable_deny_read": removable_read.describe(removable_read.status())},
        **media_history(volumes_of_disk(vols, d)),
    }
    src["write_state"]["usb_write_blocker"] = usb_wb.source_state(src, writable_of=lambda _p: d.writable)["text"]
    return src


def scan():
    """Disks and volumes with BitLocker, VSS and TRIM filled in (what the physical tab shows)."""
    try:
        import pythoncom
        pythoncom.CoInitialize()
    except Exception:
        pass
    from . import bitlocker
    from . import enumerate as en
    from ..winapi import kernel as k
    disks, vols = en.inventory()
    try:
        from ..safety.checks import app_disk_numbers
        app = app_disk_numbers()
    except Exception:
        app = set()
    for d in disks:
        d.runs_app = d.number in app
    for v in vols:
        v.runs_app = bool(app & set(v.disk_numbers))
    for v in vols:
        try:
            v.bitlocker = bitlocker.volume_status(v)
        except Exception as e:
            v.bitlocker = {"text": tr("判定失敗: {e}", e=e)}
    vss.volume_counts(vols, k.is_admin())
    trim.collect(vols)
    if k.is_admin():
        shown = {n for v in vols for n in v.disk_numbers}
        for d in disks:
            if d.partitions and d.number not in shown:
                try:
                    d.bitlocker_partitions = bitlocker.unmounted_partitions(d)
                except Exception:
                    pass
    return disks, vols
