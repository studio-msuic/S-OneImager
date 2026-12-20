"""Read denial for removable disks (USB sticks, SD cards): the Windows policy "Removable Disks: Deny read access".

Removable media are mounted whatever automount says; with this policy Windows gives them no drive letter.
Measured 2026-10-27 (Windows 11 Pro, USB stick): no change until re-plugged; after re-plugging no drive letter,
and the physical disk could still be read with a read-only handle (GENERIC_READ).
Previous values are kept next to the USB write blocker's (StorageDevicePolicies), so disable restores exactly
what was there before.
"""
from __future__ import annotations

from ..i18n import tr

PARENT = r"SOFTWARE\Policies\Microsoft\Windows\RemovableStorageDevices"
KEY = PARENT + r"\{53f5630d-b6bf-11d0-94f2-00a0c91efb8b}"
VALUE = "Deny_Read"
STATE_KEY = r"SYSTEM\CurrentControlSet\Control\StorageDevicePolicies"
PREV_VALUE = "SImagerPreviousDenyRead"
CREATED = "SImagerCreatedDenyReadKeys"
ABSENT = 0xFFFFFFFF


class WinregBackend:
    def __init__(self):
        import winreg
        self.w = winreg

    def get(self, key: str, name: str):
        try:
            with self.w.OpenKey(self.w.HKEY_LOCAL_MACHINE, key) as k:
                v, t = self.w.QueryValueEx(k, name)
                return int(v) if t == self.w.REG_DWORD else v
        except FileNotFoundError:
            return None

    def set(self, key: str, name: str, value) -> None:
        with self.w.CreateKeyEx(self.w.HKEY_LOCAL_MACHINE, key, 0, self.w.KEY_SET_VALUE) as k:
            if isinstance(value, str):
                self.w.SetValueEx(k, name, 0, self.w.REG_SZ, value)
            else:
                self.w.SetValueEx(k, name, 0, self.w.REG_DWORD, value)

    def delete(self, key: str, name: str) -> None:
        try:
            with self.w.OpenKey(self.w.HKEY_LOCAL_MACHINE, key, 0, self.w.KEY_SET_VALUE) as k:
                self.w.DeleteValue(k, name)
        except FileNotFoundError:
            pass

    def exists(self, key: str) -> bool:
        try:
            self.w.OpenKey(self.w.HKEY_LOCAL_MACHINE, key).Close()
            return True
        except FileNotFoundError:
            return False

    def delete_key_if_empty(self, key: str) -> None:
        try:
            with self.w.OpenKey(self.w.HKEY_LOCAL_MACHINE, key) as k:
                subkeys, values, _ = self.w.QueryInfoKey(k)
            if not subkeys and not values:
                self.w.DeleteKey(self.w.HKEY_LOCAL_MACHINE, key)
        except FileNotFoundError:
            pass


def _backend(b):
    return b if b is not None else WinregBackend()


def status(backend=None) -> dict:
    b = _backend(backend)
    try:
        v = b.get(KEY, VALUE)
        managed = b.get(STATE_KEY, PREV_VALUE) is not None
    except OSError as e:
        return {"enabled": None, "value": None, "managed": False, "error": str(e)}
    return {"enabled": v is not None and v != 0, "value": v, "managed": managed, "error": ""}


def enable(backend=None) -> dict:
    b = _backend(backend)
    if b.get(STATE_KEY, PREV_VALUE) is None:
        created = [k for k in (PARENT, KEY) if not b.exists(k)]
        cur = b.get(KEY, VALUE)
        b.set(STATE_KEY, CREATED, ";".join(created))
        b.set(STATE_KEY, PREV_VALUE, ABSENT if cur is None else cur)
    b.set(KEY, VALUE, 1)
    return status(b)


def disable(backend=None) -> dict:
    """Back to the value before enable; without a record of it, the value is removed (not configured)."""
    b = _backend(backend)
    prev = b.get(STATE_KEY, PREV_VALUE)
    if prev is None or prev == ABSENT:
        b.delete(KEY, VALUE)
    else:
        b.set(KEY, VALUE, prev)
    for k in reversed([k for k in (b.get(STATE_KEY, CREATED) or "").split(";") if k]):
        b.delete_key_if_empty(k)
    b.delete(STATE_KEY, PREV_VALUE)
    b.delete(STATE_KEY, CREATED)
    return status(b)


def describe(st: dict) -> str:
    if st.get("enabled") is None:
        return tr("判定不能（{reason}）", reason=st.get("error") or tr("状態を読めません"))
    if st["enabled"]:
        return tr("有効（USB メモリなどのリムーバブル媒体を Windows が開かず、ドライブ文字も付けない。接続し直した機器から効く）")
    return tr("無効（Windows の標準どおり）")
