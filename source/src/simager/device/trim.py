"""When this PC's Windows last re-sent TRIM for a volume ("Optimize Drives": retrim).

Source: Application log, Microsoft-Windows-Defrag event 258 ("The storage optimizer successfully completed retrim on
<label> (<letter>:)").  The operation and volume are localized strings, so a volume is matched by drive letter and
label, and only when the optimizer keeps statistics for that volume GUID (Dfrg\\Statistics\\Volume{GUID}), so a
different volume that later got the same letter is not matched.  Measured 2026-10-27 on Windows 11 (Japanese).
TRIM sent when files are deleted is not logged; DisableDeleteNotification tells whether Windows sends it.
"""
from __future__ import annotations

import datetime
import re
import xml.etree.ElementTree as ET

from ..i18n import tr

PROVIDER = "Microsoft-Windows-Defrag"
QUERY = f"*[System[Provider[@Name='{PROVIDER}'] and EventID=258]]"
RETRIM_NAMES = {"retrim", "トリムの再実行"}  # i18n-keep
RETRIM_CODE = 0x2BC
STATS_KEY = r"SOFTWARE\Microsoft\Dfrg\Statistics"
FS_KEY = r"SYSTEM\CurrentControlSet\Control\FileSystem"
MAX_EVENTS = 2000
NO_RECORD = tr("記録なし")
NS = "{http://schemas.microsoft.com/win/2004/08/events/event}"
NAME_RE = re.compile(r"^(.*?)\s*\(([A-Za-z]):\)\s*$")


def _parse_time(s: str) -> datetime.datetime | None:
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?", s or "")
    if not m:
        return None
    t = datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")
    return t.replace(microsecond=int((m.group(2) or "0")[:6].ljust(6, "0")), tzinfo=datetime.timezone.utc)


def parse_event(xml: str) -> dict | None:
    root = ET.fromstring(xml)
    tc = root.find(f"{NS}System/{NS}TimeCreated")
    data = [d.text or "" for d in root.findall(f"{NS}EventData/{NS}Data")]
    binary = root.findtext(f"{NS}EventData/{NS}Binary") or ""
    if len(data) < 2 or tc is None:
        return None
    try:
        code = int.from_bytes(bytes.fromhex(binary[8:16]), "little") if len(binary) >= 16 else None
    except ValueError:
        code = None
    return {"time": _parse_time(tc.get("SystemTime", "")), "operation": data[0], "volume": data[1], "code": code}


def is_retrim(e: dict) -> bool:
    return e["operation"].strip().casefold() in RETRIM_NAMES or e.get("code") == RETRIM_CODE


def read_events(limit: int = MAX_EVENTS) -> list[dict]:
    """Newest first.  Raises OSError when the log cannot be read."""
    import ctypes
    from ctypes import wintypes as w
    api = ctypes.WinDLL("wevtapi", use_last_error=True)
    api.EvtQuery.restype = ctypes.c_void_p
    api.EvtQuery.argtypes = [ctypes.c_void_p, w.LPCWSTR, w.LPCWSTR, w.DWORD]
    api.EvtNext.argtypes = [ctypes.c_void_p, w.DWORD, ctypes.POINTER(ctypes.c_void_p), w.DWORD, w.DWORD,
                            ctypes.POINTER(w.DWORD)]
    api.EvtRender.argtypes = [ctypes.c_void_p, ctypes.c_void_p, w.DWORD, w.DWORD, ctypes.c_void_p,
                              ctypes.POINTER(w.DWORD), ctypes.POINTER(w.DWORD)]
    api.EvtClose.argtypes = [ctypes.c_void_p]
    q = api.EvtQuery(None, "Application", QUERY, 0x1 | 0x200)
    if not q:
        raise ctypes.WinError(ctypes.get_last_error())
    out: list[dict] = []
    try:
        handles = (ctypes.c_void_p * 64)()
        got = w.DWORD()
        while len(out) < limit:
            if not api.EvtNext(q, 64, handles, 0xFFFFFFFF, 0, ctypes.byref(got)):
                err = ctypes.get_last_error()
                if err == 259:
                    break
                raise ctypes.WinError(err)
            for i in range(got.value):
                h = handles[i]
                try:
                    used, count = w.DWORD(), w.DWORD()
                    api.EvtRender(None, h, 1, 0, None, ctypes.byref(used), ctypes.byref(count))
                    buf = ctypes.create_unicode_buffer(used.value // 2 + 1)
                    if api.EvtRender(None, h, 1, used, buf, ctypes.byref(used), ctypes.byref(count)):
                        e = parse_event(buf.value)
                        if e:
                            out.append(e)
                finally:
                    api.EvtClose(h)
    finally:
        api.EvtClose(q)
    return out


def known_volumes() -> set[str]:
    """Volume GUIDs (lower case, braces included) the optimizer keeps statistics for."""
    import winreg
    out = set()
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, STATS_KEY) as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                m = re.search(r"\{[0-9a-fA-F-]{36}\}", winreg.EnumKey(key, i))
                if m:
                    out.add(m.group(0).lower())
    except FileNotFoundError:
        pass
    return out


def delete_notify() -> bool | None:
    """True when Windows sends TRIM as files are deleted (NTFS; fsutil behavior query DisableDeleteNotify)."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, FS_KEY) as key:
            return int(winreg.QueryValueEx(key, "DisableDeleteNotification")[0]) == 0
    except FileNotFoundError:
        return None
    except OSError:
        return None


def volume_guid(guid_path: str) -> str:
    m = re.search(r"\{[0-9a-fA-F-]{36}\}", guid_path or "")
    return m.group(0).lower() if m else ""


UNNAMED = {"", "local disk", "ローカル ディスク", "ローカルディスク"}     # how Windows names a volume with no label; i18n-keep


def _matches(e: dict, letters: set[str], label: str) -> bool:
    m = NAME_RE.match(e["volume"])
    if not m or m.group(2).upper() not in letters:
        return False
    if label:
        return m.group(1) == label
    return m.group(1).strip().lower() in UNNAMED


def local_text(t: datetime.datetime | None) -> str:
    return t.astimezone().strftime("%Y-%m-%d %H:%M") if t else ""


def assign(vols, events: list[dict] | None, known: set[str], error: str = "") -> None:
    """Sets v.trim = {"time": ISO text or "", "text": shown text, "event": the logged volume name}."""
    retrims = [e for e in events or [] if e["time"] and is_retrim(e)]
    for v in vols:
        if error:
            v.trim = {"time": "", "text": tr("確認できません（{err}）", err=error), "event": ""}
            continue
        letters = {m[0].upper() for m in v.mount_points or [] if len(m) >= 2 and m[1] == ":"}
        hit = None
        if volume_guid(v.guid_path) in known:
            hit = next((e for e in retrims if _matches(e, letters, v.label or "")), None)
        if hit is None:
            v.trim = {"time": "", "text": NO_RECORD, "event": ""}
        else:
            v.trim = {"time": hit["time"].isoformat(), "text": local_text(hit["time"]), "event": hit["volume"]}


def collect(vols) -> None:
    try:
        events, known, err = read_events(), known_volumes(), ""
    except Exception as e:
        events, known, err = [], set(), str(e)
    assign(vols, events, known, err)


def disk_summary(vols) -> str:
    """One line for a physical disk: the volume on it retrimmed most recently."""
    from .vss import volume_name
    infos = [(v, getattr(v, "trim", None) or {}) for v in vols]
    timed = sorted(((i["time"], v, i) for v, i in infos if i.get("time")), key=lambda x: x[0], reverse=True)
    if timed:
        _t, v, i = timed[0]
        return f"{volume_name(v)} {i['text']}"
    if not vols:
        return "-"
    return next((i["text"] for _v, i in infos if i.get("text") and i["text"] != NO_RECORD), NO_RECORD)


def delete_notify_text(on: bool | None) -> str:
    if on is None:
        return tr("不明")
    return tr("有効（ファイルを削除するたびに TRIM を送る。この送信は記録されない）") if on else tr("無効")


SOURCE_NOTE = tr("この PC の Windows の記録（「ドライブの最適化」によるトリムの再実行。イベントログ Application の"
                 " Defrag イベント 258）。ほかの PC で使っていたディスクの記録は、そのディスク内の Windows にあります。")
