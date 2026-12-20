"""USB write blocker.

Three Windows mechanisms, all switched through Windows itself (S-Imager never opens a disk with write access here):
  1. StorageDevicePolicies\\WriteProtect: USB mass storage (USBSTOR) refuses writes.  Not honoured by UAS devices.
  2. New-disk (SAN) policy OfflineAll: disks this PC has not seen before come up offline and read-only (any bus).
  3. Per disk offline + read-only (Set-Disk), for disks this PC has seen before.  Windows keeps it in this PC's
     registry (Enum\\<disk>\\Device Parameters\\Partmgr\\Attributes); nothing is written to the disk.
Measured 2026-10-23 on a UAS USB SSD: 1 had no effect, 3 made it read-only and survived re-plugging, and the disk
could still be read with a read-only handle.
Previous values are kept next to WriteProtect (PREV_*), so disable restores exactly what was there before.
"""
from __future__ import annotations

import json
import time

from ..i18n import tr

KEY = r"SYSTEM\CurrentControlSet\Control\StorageDevicePolicies"
VALUE = "WriteProtect"
PREV_VALUE = "SImagerPreviousWriteProtect"
PREV_SAN = "SImagerPreviousSanPolicy"
DISKS_VALUE = "SImagerReadOnlyDisks"
ABSENT = 0xFFFFFFFF
SAN_KEY = r"SYSTEM\CurrentControlSet\Services\partmgr\Parameters"
SAN_NAMES = {1: "OnlineAll", 2: "OfflineShared", 3: "OfflineAll", 4: "OfflineInternal"}
OFFLINE_ALL = "OfflineAll"
SAN_CACHE_SEC = 60
_SAN_CACHE: dict = {}


class WinregBackend:
    def __init__(self):
        import winreg
        self.w = winreg

    def get(self, name: str):
        try:
            with self.w.OpenKey(self.w.HKEY_LOCAL_MACHINE, KEY) as k:
                v, t = self.w.QueryValueEx(k, name)
                return int(v) if t == self.w.REG_DWORD else v
        except FileNotFoundError:
            return None

    def set(self, name: str, value) -> None:
        with self.w.CreateKeyEx(self.w.HKEY_LOCAL_MACHINE, KEY, 0, self.w.KEY_SET_VALUE) as k:
            if isinstance(value, str):
                self.w.SetValueEx(k, name, 0, self.w.REG_SZ, value)
            else:
                self.w.SetValueEx(k, name, 0, self.w.REG_DWORD, value)

    def delete(self, name: str) -> None:
        try:
            with self.w.OpenKey(self.w.HKEY_LOCAL_MACHINE, KEY, 0, self.w.KEY_SET_VALUE) as k:
                self.w.DeleteValue(k, name)
        except FileNotFoundError:
            pass


class StorageBackend:
    """Windows storage management (the same cmdlets as Server Manager / diskpart).  Needs administrator rights."""

    def _ps(self, cmd: str) -> str:
        import subprocess
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", cmd],
                           capture_output=True, text=True, errors="replace", timeout=120, stdin=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0:
            raise OSError(f"{cmd}: {r.stderr.strip() or r.stdout.strip()}")
        return r.stdout.strip()

    def san_get(self) -> str | None:
        # The registry value did not change right after Set-StorageSetting (measured 2026-10-23), so Windows'
        # storage management is asked first; the registry is only the fallback when that is not allowed (no admin).
        from ..winapi import kernel as k
        if not k.is_admin():
            return self._san_registry()
        now = time.monotonic()
        if _SAN_CACHE.get("at") is not None and now - _SAN_CACHE["at"] < SAN_CACHE_SEC:
            return _SAN_CACHE["value"]
        try:
            value = self._ps("(Get-StorageSetting).NewDiskPolicy") or None
        except OSError:
            value = self._san_registry()
        _SAN_CACHE.update(at=now, value=value)
        return value

    @staticmethod
    def _san_registry() -> str | None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, SAN_KEY) as k:
                return SAN_NAMES.get(int(winreg.QueryValueEx(k, "SanPolicy")[0]))
        except OSError:
            return None

    def san_set(self, name: str) -> None:
        if name not in SAN_NAMES.values():
            raise ValueError(name)
        _SAN_CACHE.clear()
        self._ps(f"Set-StorageSetting -NewDiskPolicy {name}")

    def disk_set(self, number: int, offline: bool, readonly: bool) -> None:
        self._ps(disk_set_script(number, offline, readonly))


def disk_set_script(number: int, offline: bool, readonly: bool) -> str:
    """Set-Disk fails when asked for the state a disk is already in, so only what differs is changed: read-only before
    going offline, online before clearing read-only."""
    n = int(number)
    ro, off = f"${str(bool(readonly)).lower()}", f"${str(bool(offline)).lower()}"
    set_ro = f"if ($d.IsReadOnly -ne {ro}) {{ Set-Disk -Number {n} -IsReadOnly {ro} -ErrorAction Stop }}"
    set_off = f"if ($d.IsOffline -ne {off}) {{ Set-Disk -Number {n} -IsOffline {off} -ErrorAction Stop }}"
    steps = [set_ro, set_off] if offline else [set_off, set_ro]
    return f"$ErrorActionPreference = 'Stop'; $d = Get-Disk -Number {n}; " + "; ".join(steps)


def _backend(b):
    return b if b is not None else WinregBackend()


def _storage(backend, storage):
    """The real storage backend only goes with the real registry (tests pass a fake registry alone)."""
    return storage if storage is not None else (StorageBackend() if backend is None else None)


def managed_disks(backend=None) -> list[dict]:
    raw = _backend(backend).get(DISKS_VALUE)
    try:
        return json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []


def _save_disks(b, disks: list[dict]) -> None:
    if disks:
        b.set(DISKS_VALUE, json.dumps(disks, ensure_ascii=False))
    else:
        b.delete(DISKS_VALUE)


def status(backend=None, storage=None) -> dict:
    b = _backend(backend)
    s = _storage(backend, storage)
    try:
        v = b.get(VALUE)
    except OSError as e:
        return {"enabled": None, "value": None, "managed": False, "san": None, "san_managed": False, "disks": [],
                "error": str(e)}
    san = s.san_get() if s is not None else None
    return {"enabled": v is not None and v != 0, "value": v, "managed": b.get(PREV_VALUE) is not None,
            "san": san, "san_managed": b.get(PREV_SAN) is not None, "disks": managed_disks(b), "error": ""}


def enable(backend=None, storage=None) -> dict:
    b = _backend(backend)
    s = _storage(backend, storage)
    if b.get(PREV_VALUE) is None:
        cur = b.get(VALUE)
        b.set(PREV_VALUE, ABSENT if cur is None else cur)
    b.set(VALUE, 1)
    if s is not None:
        if b.get(PREV_SAN) is None:
            b.set(PREV_SAN, s.san_get() or "")
        s.san_set(OFFLINE_ALL)
    return status(b, s)


def _disk_record(d) -> dict:
    usb = getattr(d, "usb", None) or {}
    return {"instance_id": d.instance_id, "model": d.model, "serial": d.serial, "usb_instance_id": usb.get("instance_id", ""),
            "prev_offline": bool(d.offline), "prev_readonly": bool(d.os_read_only),
            "set_at": time.strftime("%Y-%m-%d %H:%M:%S%z")}


def protect_disk(d, backend=None, storage=None) -> None:
    """Make one connected disk offline and read-only (Windows remembers it for this disk on this PC)."""
    b = _backend(backend)
    s = _storage(backend, storage)
    disks = managed_disks(b)
    added = not any(x["instance_id"] == d.instance_id for x in disks)
    if added:
        disks.append(_disk_record(d))
        _save_disks(b, disks)
    try:
        s.disk_set(d.number, True, True)
    except Exception:
        if added:
            try:
                s.disk_set(d.number, bool(d.offline), bool(d.os_read_only))
            except Exception:
                pass            # the record stays, so turning the blocker off restores this disk later
            else:
                _save_disks(b, [x for x in managed_disks(b) if x["instance_id"] != d.instance_id])
        raise


def release_disk(d, backend=None, storage=None) -> None:
    """Undo protect_disk (back to the state before), or bring a disk the new-disk policy took offline online."""
    b = _backend(backend)
    s = _storage(backend, storage)
    disks = managed_disks(b)
    rec = next((x for x in disks if x["instance_id"] == d.instance_id), None)
    if rec:
        s.disk_set(d.number, rec["prev_offline"], rec["prev_readonly"])
        _save_disks(b, [x for x in disks if x is not rec])
    else:
        s.disk_set(d.number, False, False)


def disable(backend=None, storage=None, lister=None) -> dict:
    """Restore everything S-Imager changed.  Disks that are not connected stay listed in ``pending``."""
    b = _backend(backend)
    s = _storage(backend, storage)
    prev = b.get(PREV_VALUE)
    not_managed = prev is None and b.get(VALUE) not in (None, 0)
    if prev == ABSENT:
        b.delete(VALUE)
    elif prev is not None:
        b.set(VALUE, prev)          # what was there before (a policy may have set 1): not simply 0
    if prev is not None:
        b.delete(PREV_VALUE)
    pending, errors = [], []
    if s is not None:
        prev_san = b.get(PREV_SAN)
        if prev_san is not None:
            try:
                s.san_set(prev_san or "OnlineAll")
                b.delete(PREV_SAN)
            except Exception as e:
                errors.append(tr("新しいディスクの扱い（SAN ポリシー）を {v} に戻せませんでした: {err}", v=prev_san or "OnlineAll", err=e))
        disks = managed_disks(b)
        if disks:
            if lister is None:
                from . import enumerate as en
                lister = en.list_disks
            connected = {d.instance_id: d for d in lister()}
            for rec in disks:
                d = connected.get(rec["instance_id"])
                if d is None:
                    pending.append(rec)
                    continue
                try:
                    s.disk_set(d.number, rec["prev_offline"], rec["prev_readonly"])
                except Exception as e:
                    pending.append(dict(rec, error=str(e)))
                    errors.append(tr("PhysicalDrive{n} を元の状態に戻せませんでした: {err}", n=d.number, err=e))
            _save_disks(b, pending)
    st = status(b, s)
    st["pending"] = pending
    st["errors"] = errors
    st["not_managed"] = not_managed
    return st


def describe(st: dict) -> str:
    if st.get("enabled") is None:
        return tr("判定不能（{reason}）", reason=st.get('error') or tr('レジストリを読めません'))
    if not st["enabled"]:
        return tr("無効")
    if st.get("san") == OFFLINE_ALL:
        return tr("有効（新しく接続したディスクはオフライン・読み取り専用。機器ごとに「書き込み」欄で確認してください）")
    return tr("有効（効いているかは機器ごとに「書き込み」欄で確認してください）")


# Measured 2026-10-23: a USB SSD on a UAS bridge (Realtek RTL9210, UASPStor) stayed writable after re-plugging
# with WriteProtect=1, while USB memories (USBSTOR) were blocked.  So the effect is judged per source disk.
def source_disks(source: dict) -> list[tuple[str, str]]:
    if source.get("kind") == "disk" and source.get("device_path"):
        return [(source["device_path"], source.get("bus_type") or "")]
    if source.get("kind") == "volume":
        buses = source.get("buses") or []
        return [(rf"\\.\PhysicalDrive{fp['number']}", buses[i] if i < len(buses) else "")
                for i, fp in enumerate(source.get("member_fingerprints") or []) if fp.get("number") is not None]
    return []


def _writable(path: str) -> bool | None:
    from ..winapi import kernel as k
    from ..winapi import storage
    try:
        h = k.open_query_handle(path)
    except OSError:
        return None
    try:
        return storage.is_writable(h)
    finally:
        k.close(h)


def source_text(enabled: bool | None, usb_writable: list) -> str:
    """usb_writable: writability of the source's USB disks (empty when none is on USB)."""
    if not enabled:
        return describe({"enabled": enabled, "error": ""}) if enabled is None else tr("無効")
    if not usb_writable:
        return tr("有効（取得元は USB 接続ではないため対象外）")
    if any(w is True for w in usb_writable):
        return tr("有効ですが、取得元は書き込み可のままです（「USBライトブロッカー」タブの一覧でその機器を選び、"
                  "「選んだ機器を読み取り専用にする」を押してください）")
    if all(w is False for w in usb_writable):
        return tr("有効（取得元は書き込み禁止になっています）")
    return tr("有効（取得元の書き込み可否は不明）")


def source_state(source: dict, backend=None, writable_of=None) -> dict:
    st = status(backend)
    writable_of = writable_of or _writable
    usb = [(p, writable_of(p)) for p, bus in source_disks(source) if bus == "USB"] if st["enabled"] else []
    text = source_text(st["enabled"], [w for _, w in usb]) if st["enabled"] is not None else describe(st)
    return {"enabled": st["enabled"], "text": text, "not_effective": [p for p, w in usb if w is True]}


def notice_items(source: dict, backend=None, writable_of=None) -> list:
    from ..safety import checks
    s = source_state(source, backend, writable_of)
    if not s["not_effective"]:
        return []
    return [checks.CheckItem(tr("書き込み防止"), tr("USB ライトブロッカー"), checks.NOTICE, s["text"],
                             notes=s["not_effective"] + [tr("取得元は読み取り専用ハンドルで開くため、取得は続けられます。"
                                                            "Windows による書き込みは防げません。")])]
