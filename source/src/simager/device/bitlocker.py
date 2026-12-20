"""BitLocker state of a volume.

Sources, strongest first:
  1. raw volume header on the physical disk ("-FVE-FS-" signature)   [admin]
  2. reading the volume through Windows (decrypted view available?)    [admin]
  3. WMI Win32_EncryptableVolume                                        [admin]
  4. Shell property System.Volume.BitLockerProtection                   [any user]
No key material is ever requested or stored.
"""
from __future__ import annotations

import ctypes

from .. import crashlog
from ..i18n import tr
from ..winapi import kernel as k

FVE_SIGNATURE = b"-FVE-FS-"
FVE_TOGO_GUID = bytes.fromhex("3BD66749292ED84A8399F6A339E3D001")  # 4967D63B-2E29-4AD8-8399-F6A339E3D001 (LE)

SHELL_VALUES = {0: tr("対象外/不明"), 1: tr("有効（ロック解除）"), 2: tr("無効"), 3: tr("暗号化中"), 4: tr("復号中"),
                5: tr("保護一時停止"), 6: tr("有効（ロック中）"), 7: tr("暗号化一時停止"), 8: tr("復号一時停止")}
CONVERSION = {0: tr("完全に復号済み"), 1: tr("完全に暗号化済み"), 2: tr("暗号化中"), 3: tr("復号中"), 4: tr("暗号化一時停止"),
              5: tr("復号一時停止")}


def _read_first_sector(path: str, offset: int = 0, size: int = 4096) -> tuple[bytes | None, int]:
    try:
        h = k.open_source_readonly(path, overlapped=False, no_buffering=True)
    except OSError as e:
        return None, getattr(e, "winerror", -1) or -1
    try:
        buf = k.AlignedBuffer(size)
        ov = k.OVERLAPPED()
        ov.Offset, ov.OffsetHigh = offset & 0xFFFFFFFF, offset >> 32
        got = ctypes.wintypes.DWORD()
        if not k.ReadFile(h, buf.addr, size, ctypes.byref(got), ctypes.byref(ov)):
            return None, ctypes.get_last_error()
        data = bytes(buf.view(got.value))
        buf.free()
        return data, 0
    finally:
        k.close(h)


def header_is_bitlocker(sector: bytes) -> bool:
    from .bitlocker_fve import is_header
    return is_header(sector)


def unmounted_partitions(disk) -> list:
    """Partition numbers with a BitLocker header on a disk whose volumes Windows does not show (e.g. offline). [admin]"""
    out = []
    for p in disk.partitions:
        raw, _err = _read_first_sector(disk.path, p["offset"])
        if raw is not None and header_is_bitlocker(raw):
            out.append(p.get("number"))
    return out


def shell_status(mount_point: str) -> int | None:
    with crashlog.suspended():
        return _shell_status(mount_point)


def _shell_status(mount_point: str) -> int | None:
    try:
        import win32com.client
        item = win32com.client.Dispatch("Shell.Application").NameSpace(17).ParseName(mount_point.rstrip("\\"))
        if item is None:
            return None
        v = item.ExtendedProperty("System.Volume.BitLockerProtection")
        return int(v) if v is not None else None
    except Exception:
        return None


def wmi_status(volume_guid: str) -> dict | None:
    with crashlog.suspended():
        return _wmi_status(volume_guid)


def _wmi_status(volume_guid: str) -> dict | None:
    try:
        import win32com.client
        svc = win32com.client.GetObject(
            r"winmgmts:{impersonationLevel=impersonate,authenticationLevel=pktPrivacy}!"
            r"\\.\root\CIMV2\Security\MicrosoftVolumeEncryption")
        for v in svc.ExecQuery("SELECT * FROM Win32_EncryptableVolume"):
            if str(v.DeviceID).lower() == volume_guid.lower():
                out = {"protection_status": int(v.ProtectionStatus), "conversion_status": int(v.ConversionStatus),
                       "encryption_method": int(v.EncryptionMethod)}
                try:
                    lock = v.ExecMethod_("GetLockStatus")
                    out["lock_status"] = int(lock.LockStatus)
                except Exception:
                    pass
                return out
    except Exception:
        return None
    return None


def volume_status(volume) -> dict:
    """volume: enumerate.VolumeInfo.  Returns a dict suitable for display and logs."""
    st: dict = {"encrypted": None, "locked": None, "method": [], "text": tr("不明")}
    admin = k.is_admin()
    if admin and len(volume.extents) == 1:
        ext = volume.extents[0]
        raw, err = _read_first_sector(rf"\\.\PhysicalDrive{ext['disk_number']}", ext["offset"])
        if raw is not None:
            st["encrypted"] = header_is_bitlocker(raw)
            st["method"].append(tr("物理ディスク上のボリューム先頭シグネチャ"))
    if admin:
        view, err = _read_first_sector(volume.device_path)
        if view is not None:
            st["decrypted_view_readable"] = True
            st["locked"] = False if st["encrypted"] else None
            if st["encrypted"] and header_is_bitlocker(view):
                st["locked"] = True
        elif st["encrypted"]:
            st["decrypted_view_readable"] = False
            st["locked"] = True
            st["volume_read_error"] = err
        w = wmi_status(volume.guid_path)
        if w:
            st["wmi"] = w
            st["method"].append("WMI Win32_EncryptableVolume")
            if st["encrypted"] is None:
                st["encrypted"] = w["conversion_status"] != 0
            if "lock_status" in w:
                st["locked"] = bool(w["lock_status"])
    if volume.mount_points:
        s = shell_status(volume.mount_points[0])
        if s is not None:
            st["shell"] = s
            st["method"].append(tr("Shell プロパティ"))
            if st["encrypted"] is None and s in SHELL_VALUES:
                st["encrypted"] = s not in (0, 2)
                if st["locked"] is None and st["encrypted"]:
                    st["locked"] = s == 6
    if st["encrypted"] is None:
        st["text"] = tr("不明（管理者権限で再確認してください）") if not admin else tr("不明")
    elif not st["encrypted"]:
        st["text"] = tr("BitLocker なし")
    elif st["locked"]:
        st["text"] = tr("BitLocker 暗号化（ロック中）")
    elif st["locked"] is False:
        st["text"] = tr("BitLocker 暗号化（ロック解除済み：復号済み論理ボリューム取得が可能）")
    else:
        st["text"] = tr("BitLocker 暗号化（ロック状態不明）")
    return st
