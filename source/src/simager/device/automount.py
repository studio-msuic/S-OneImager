"""Automatic mounting of new volumes: the mount manager switch that mountvol /N and /E (diskpart automount) change,
and forgetting the drive letters of absent volumes (mountvol /R, diskpart automount scrub).

Read from the mount manager; when it cannot be opened (not administrator), from its registry value NoAutoMount.
"""
from __future__ import annotations

import struct

from ..i18n import tr

KEY = r"SYSTEM\CurrentControlSet\Services\mountmgr"
VALUE = "NoAutoMount"
STATE_KEY = r"SYSTEM\CurrentControlSet\Control\StorageDevicePolicies"
WAS_ON = "SImagerAutoMountWasOn"
DEVICE = r"\\.\MountPointManager"
MOUNTED_DEVICES = r"SYSTEM\MountedDevices"
DOS_DEVICES = "\\DosDevices\\"
IOCTL_SCRUB_REGISTRY = 0x6DC038
IOCTL_QUERY_AUTO_MOUNT = 0x6D003C
IOCTL_SET_AUTO_MOUNT = 0x6DC040
GENERIC_WRITE = 0x40000000


class MountMgrBackend:
    def query(self) -> tuple[bool, str]:
        from ..winapi import kernel as k
        try:
            h = k.open_query_handle(DEVICE)
        except OSError:
            return self.registry(), "registry"
        try:
            out = k.ioctl(h, IOCTL_QUERY_AUTO_MOUNT, out_size=4, grow=False)
        finally:
            k.close(h)
        return struct.unpack("<I", out[:4])[0] == 1, "mountmgr"

    def registry(self) -> bool:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, KEY) as key:
                return not int(winreg.QueryValueEx(key, VALUE)[0])
        except FileNotFoundError:
            return True

    def _control(self, code: int, in_buf: bytes | None) -> None:
        from ..winapi import kernel as k
        h = k.CreateFileW(DEVICE, k.GENERIC_READ | GENERIC_WRITE, k.FILE_SHARE_READ | k.FILE_SHARE_WRITE, None,
                          k.OPEN_EXISTING, 0, None)
        if h == k.INVALID_HANDLE_VALUE or h is None:
            raise k.last_error(f"CreateFileW {DEVICE}")
        try:
            k.ioctl(h, code, in_buf, out_size=0, grow=False)
        finally:
            k.close(h)

    def set(self, enabled: bool) -> None:
        self._control(IOCTL_SET_AUTO_MOUNT, struct.pack("<I", 1 if enabled else 0))

    def remembered(self) -> list[str]:
        import winreg
        names = []
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, MOUNTED_DEVICES) as key:
            for i in range(winreg.QueryInfoKey(key)[1]):
                names.append(winreg.EnumValue(key, i)[0])
        return names

    def scrub(self) -> None:
        self._control(IOCTL_SCRUB_REGISTRY, None)

    def noted(self) -> int | None:
        """1 / 0 when S-Imager turned automount off and found it on / off; None when it has no record."""
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, STATE_KEY) as key:
                return int(winreg.QueryValueEx(key, WAS_ON)[0])
        except FileNotFoundError:
            return None

    def note(self, was_on: bool) -> None:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, STATE_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, WAS_ON, 0, winreg.REG_DWORD, 1 if was_on else 0)

    def forget(self) -> None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, STATE_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, WAS_ON)
        except FileNotFoundError:
            pass


def _backend(b):
    return b if b is not None else MountMgrBackend()


def _noted(b):
    try:
        return b.noted() if hasattr(b, "noted") else None
    except OSError:
        return None


def status(backend=None) -> dict:
    b = _backend(backend)
    try:
        on, source = b.query()
    except OSError as e:
        return {"enabled": None, "source": "", "error": str(e), "managed": False}
    return {"enabled": on, "source": source, "error": "", "managed": _noted(b) == 1}


def disable(backend=None) -> dict:
    """Off; the state found first is recorded (so that a crash does not leave it off with nobody knowing)."""
    b = _backend(backend)
    if hasattr(b, "note") and _noted(b) is None:
        b.note(bool(b.query()[0]))
    b.set(False)
    return status(b)


def enable(backend=None) -> dict:
    b = _backend(backend)
    b.set(True)
    if hasattr(b, "forget"):
        b.forget()
    return status(b)


def drive_letters(names) -> list[str]:
    return sorted(n[len(DOS_DEVICES):] for n in names if n.upper().startswith(DOS_DEVICES.upper()))


def forget_absent(backend=None) -> dict:
    """Forget the mount points of volumes not connected now; returns the drive letters and the number of entries removed."""
    b = _backend(backend)
    before = set(b.remembered())
    b.scrub()
    gone = before - set(b.remembered())
    return {"letters": drive_letters(gone), "entries": len(gone)}


def describe(st: dict) -> str:
    if st.get("enabled") is None:
        return tr("判定不能（{reason}）", reason=st.get('error') or tr('状態を読めません'))
    return tr("有効（新しいボリュームを Windows が自動でマウントする）") if st["enabled"] else \
        tr("無効（新しいボリュームを自動でマウントしない）")


def source_describe(st: dict, removable: bool | None) -> str:
    """Removable media are mounted whatever the setting (Microsoft, Windows Server 2003 storage docs; seen with a USB stick)."""
    if st.get("enabled") is False and removable:
        return tr("無効。ただし取得元はリムーバブル媒体（USB メモリ等）のため、Windows はこの設定にかかわらずマウントする")
    return describe(st)
