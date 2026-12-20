"""Application folders and persisted settings.

Default work/log folders live next to the program.  Because the program's own
disk may never be the acquisition source (safety rule), these defaults are on a
disk other than the source by construction; they are still re-checked.
"""
from __future__ import annotations

import json
import os
import sys

from .i18n import tr


def app_root() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def asset_path(name: str) -> str:
    base = getattr(sys, "_MEIPASS", None) or app_root()
    return os.path.join(base, "assets", name)


def default_work_dir() -> str:
    return os.path.join(app_root(), "work")


def default_log_dir() -> str:
    return os.path.join(app_root(), "logs")


def redirect_temp(work_dir: str) -> str:
    """Point TEMP/TMP of this process (and every child) at <work>/tmp."""
    tmp = os.path.join(work_dir, "tmp")
    os.makedirs(tmp, exist_ok=True)
    os.environ["TEMP"] = tmp
    os.environ["TMP"] = tmp
    import tempfile
    tempfile.tempdir = tmp
    return tmp


DEFAULTS = {
    "work_dir": "",
    "log_dir": "",
    "log_to_dest": True,
    "dest_dir": "",
    "format": "E01",
    "compression": "deflate",
    "level": 1,
    "segment_mb": 51200,
    "block_mb": 4,
    "queue_depth": 8,
    "workers": max(1, min(8, (os.cpu_count() or 4) - 2)),
    "buffer_mb": 512,
    "hashes": ["md5", "sha1", "sha256"],
    "memory_hashes": ["md5", "sha1", "sha256"],
    "logical_hashes": ["md5", "sha1", "sha256"],
    "verify": True,
    "verify_independent": True,
    "verify_container_hashes": True,
    "examiner": "",
    "prevent_sleep": True,
    "auto_tune_physical": True,
    "logical_dest_dir": "",
    "logical_compression": "deflate",
    "logical_auto_tune": True,
    "logical_buffer_mb": 1024,
    "logical_memory_auto": True,
    "memory_dest_dir": "",
    "language": "auto",
    "announce": True,
    "announce_language": "en",
    "announce_name": True,
    "announce_ext": True,
    "announce_voice_en": "Microsoft Zira",
    "announce_voice_ja": "Microsoft Haruka",
    "bitlocker_unconfirmed": "auto",
    "bitlocker_size_gb": 1000,
    "settings_version": 2,
}


REQUIRED_HASHES = {"memory_hashes": {"md5", "sha256"}, "logical_hashes": {"md5", "sha256"}}


def settings_path(work_dir: str) -> str:
    return os.path.join(work_dir, "settings", "settings.json")


ORG_FILE = "org_settings.json"
_ORG_RANGES = {"segment_mb": (0, 1 << 20), "level": (1, 9), "bitlocker_size_gb": (1, 1 << 20)}
_ORG_CHOICES = {"format": {"E01", "RAW", "AFF4"}, "compression": {"deflate", "none", "snappy", "lz4"},
                "logical_compression": {"deflate", "none", "snappy", "lz4"}, "language": {"auto", "ja", "en"},
                "announce_language": {"en", "ja"}, "bitlocker_unconfirmed": {"auto", "both", "size"}}


def org_settings_path() -> str:
    return os.path.join(app_root(), ORG_FILE)


def org_value_ok(k: str, v) -> bool:
    d = DEFAULTS.get(k)
    lo, hi = _ORG_RANGES.get(k, (None, None))
    return not (k not in DEFAULTS or k == "settings_version" or type(v) is not type(d)
                or (lo is not None and not lo <= v <= hi) or (k in _ORG_CHOICES and v not in _ORG_CHOICES[k])
                or (k in ("hashes", *REQUIRED_HASHES) and (not v or not set(v) <= {"md5", "sha1", "sha256"}
                                                          or not REQUIRED_HASHES.get(k, set()) <= set(v))))


def read_org_file() -> tuple[dict | None, str]:
    """The whole org_settings.json, memo items included: (items or None when there is no file, problem text)."""
    p = org_settings_path()
    try:
        with open(p, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return None, ""
    except OSError as e:
        return None, tr("{p} を読めません（{e}）", p=p, e=e)
    return parse_org_bytes(data, p)


def parse_org_bytes(data: bytes, p: str) -> tuple[dict | None, str]:
    """org_settings.json already read into memory (so a hash of the same bytes describes what was used)."""
    try:
        try:
            raw = json.loads(data.decode("utf-8-sig"))
        except UnicodeDecodeError:
            raw = json.loads(data.decode("cp932"))
    except (UnicodeDecodeError, ValueError) as e:
        return None, tr("{p} の書式が正しくありません（{e}）", p=p, e=e)
    if not isinstance(raw, dict):
        return None, tr("{p} の書式が正しくありません（{{ }} で囲んだ項目の一覧にしてください）", p=p)
    return raw, ""


def load_org_defaults() -> tuple[dict, str]:
    """Organization defaults from org_settings.json next to the program: (values, problem text)."""
    raw, problem = read_org_file()
    if raw is None:
        return {}, problem
    p = org_settings_path()
    org, bad = {}, []
    for k, v in raw.items():
        if k.startswith("_"):
            continue
        if not org_value_ok(k, v):
            bad.append(k)
            continue
        org[k] = v
    return org, (tr("{p} の次の項目は使えないため無視しました: {items}", p=p, items=', '.join(bad)) if bad else "")


def save_org_file(items: dict) -> str:
    """Write org_settings.json next to the program (all at once, so a reader never sees half a file)."""
    p = org_settings_path()
    tmp = p + ".new"
    with open(tmp, "w", encoding="utf-8", newline="\r\n") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, p)
    return p


def delete_org_file() -> bool:
    try:
        os.remove(org_settings_path())
        return True
    except FileNotFoundError:
        return False


def load_settings(work_dir: str) -> dict:
    org, _ = load_org_defaults()
    s = {**DEFAULTS, **org, "org_applied": org}
    try:
        with open(settings_path(work_dir), encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return s
    # version 1 stored the old default split size (2 GiB); move it to the current default
    if saved.get("settings_version", 1) < 2 and saved.get("segment_mb") == 2048:
        saved["segment_mb"] = s["segment_mb"]
    saved["settings_version"] = DEFAULTS["settings_version"]
    # an organization value that is new or changed since the last save wins over the user's saved value
    seen = saved.get("org_applied") or {}
    for k, v in org.items():
        if k not in seen or seen[k] != v:
            saved[k] = v
    saved["org_applied"] = org
    s.update(saved)
    return s


def save_settings(work_dir: str, s: dict) -> None:
    p = settings_path(work_dir)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)
