"""The volume each destination folder is on, remembered when the job starts (or handed over by the caller) and
confirmed before every new file, so a drive swapped under the same letter never receives a folder or a file."""
from __future__ import annotations

import os

from ..i18n import tr
from ..safety.paths import nearest_existing


def volume_id(path: str) -> dict | None:
    """Volume GUID and file-system serial of the volume that holds (or would hold) ``path``.  The GUID comes from
    the opened folder itself, so a drive letter made with SUBST (or a folder mounted elsewhere) gives the real volume."""
    from ..safety.paths import _VOL_RE
    from ..winapi import kernel as k
    from ..winapi.fileinfo import long_path
    anc = nearest_existing(path)
    if not anc:
        return None
    out = {}
    try:
        m = _VOL_RE.match(k.final_path(long_path(anc), k.VOLUME_NAME_GUID))
        if m:
            out["guid"] = "\\\\?\\" + m.group(1) + "\\"
    except OSError:
        pass
    try:
        out["root"] = k.volume_path_name(anc)
    except OSError:
        pass
    if "guid" not in out and out.get("root"):
        try:
            out["guid"] = k.volume_guid_for_mount_point(out["root"])
        except OSError:
            pass
    for where in dict.fromkeys(x for x in (out.get("guid"), out.get("root")) if x):
        try:
            out["serial"] = k.volume_information(where)["fs_serial"]
            break
        except OSError:
            continue
    return out if out.get("guid") or out.get("serial") else None


def same_volume(want: dict, now: dict | None) -> bool:
    keys = [k for k in ("guid", "serial") if want.get(k)]
    return bool(now) and bool(keys) and all(now.get(k) == want[k] for k in keys)


def _key(path: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(path)))


def _under(folders: dict, path: str):
    best = max((f for f in folders if path == f or path.startswith(f.rstrip("\\/") + os.sep)), key=len, default=None)
    return folders[best] if best is not None else None


class DestGuard:
    def __init__(self, expected: dict[str, dict | None]):
        self.expected = expected

    @classmethod
    def for_spec(cls, spec: dict) -> "DestGuard":
        o = spec.get("output") or {}
        given = {_key(k): v for k, v in (spec.get("dest_volumes") or {}).items()}
        folders = list(o.get("destinations") or ([o["dest_dir"]] if o.get("dest_dir") else []))
        if spec.get("log_dir"):
            folders.append(spec["log_dir"])
        exp: dict[str, dict | None] = {}
        for d in folders:
            k = _key(d)
            if k not in exp:
                exp[k] = _under(given, k) or volume_id(d)
        return cls(exp)

    def check(self, path: str) -> None:
        want = _under(self.expected, _key(path))
        if want and not same_volume(want, volume_id(path)):
            raise OSError(tr("保存先 {folder} が、始めたときと同じドライブであることを確かめられないため、新しいファイルやフォルダを作りません",
                             folder=want.get("root") or path))
