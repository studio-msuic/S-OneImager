"""Obtain the FVEK of each unlocked BitLocker volume of this PC and check it against what Windows reads.

Check: the relocated boot sector decrypts to the volume's first sector as Windows shows it, and sample sectors
read from the physical disk decrypt to the same bytes Windows returns for them.  Only a key that passes is saved,
as ``<base>.<volume>.fvek`` (dislocker's FVEK file).  Key bytes never go to the logs.
"""
from __future__ import annotations

import hashlib
import os
import re

from ..i18n import tr
from . import bitlocker_fve as F

SAMPLES = 24
SOURCE_JA = {"ClearKey": tr("クリアキー（保護オフ）"), "RecoveryPassword": tr("回復パスワード"), "Password": tr("パスワード"),
             "StartupKey": tr("外部キー（BEK）"), "Memory": tr("メモリイメージ")}
STATUS_JA = {"VERIFIED": tr("確認済み"), "MISMATCH": tr("一致しない"), "NOT_FOUND": tr("鍵が見つからない"),
             "UNREADABLE": tr("読み取れない"), "UNSUPPORTED": tr("未対応の暗号化方式")}


class RawReader:
    """Sector-aligned reads of a device (read only)."""

    def __init__(self, path: str, base: int = 0, align: int = 4096):
        from ..winapi import kernel as k
        self.k, self.base, self.align = k, base, align
        self.h = k.open_source_readonly(path, overlapped=False, no_buffering=True)

    def read(self, offset: int, size: int) -> bytes:
        import ctypes
        k = self.k
        start = (self.base + offset) // self.align * self.align
        end = -(-(self.base + offset + size) // self.align) * self.align
        buf = k.AlignedBuffer(end - start)
        try:
            ov = k.OVERLAPPED()
            ov.Offset, ov.OffsetHigh = start & 0xFFFFFFFF, start >> 32
            got = ctypes.wintypes.DWORD()
            if not k.ReadFile(self.h, buf.addr, end - start, ctypes.byref(got), ctypes.byref(ov)):
                raise OSError(ctypes.get_last_error(), "ReadFile")
            data = bytes(buf.view(got.value))
        finally:
            buf.free()
        skip = self.base + offset - start
        return data[skip:skip + size]

    def close(self) -> None:
        if self.h is not None:
            self.k.close(self.h)
            self.h = None


def _excluded(md: F.Metadata) -> list[tuple[int, int]]:
    out = [(0, 64 << 10), (md.header_offset, max(md.header_sectors, 1) * md.sector_size)]
    out += [(b, 64 << 10) for b in md.block_offsets if b]
    return out


def sample_offsets(md: F.Metadata, size: int, n: int = SAMPLES) -> list[int]:
    if size <= 0:
        return []
    bad = _excluded(md)
    out = []
    for i in range(1, n + 1):
        off = (size * i // (n + 1)) // 4096 * 4096
        if all(not (s <= off < s + ln) for s, ln in bad) and off + md.sector_size <= size:
            out.append(off)
    return out


def verify(read_raw, read_plain, md: F.Metadata, method: int, fvek: bytes, size: int) -> dict:
    """Compare decrypted raw sectors with the decrypted view Windows returns."""
    ss = md.sector_size
    res = {"boot_sector": False, "compared": 0, "matched": 0, "skipped_unencrypted": 0}
    boot = F.boot_sector(read_raw, md, method, fvek)
    res["boot_sector"] = F.boot_sector_ok(boot) and (read_plain is None or read_plain(0, ss) == boot)
    if read_plain is None:
        return res
    if md.volume_size:
        size = min(size, md.volume_size)
    for off in sample_offsets(md, size):
        try:
            raw, plain = read_raw(off, ss), read_plain(off, ss)
        except OSError:
            res["skipped_unreadable"] = res.get("skipped_unreadable", 0) + 1
            continue
        if len(raw) < ss or len(plain) < ss:
            res["skipped_unreadable"] = res.get("skipped_unreadable", 0) + 1
            continue
        if raw == plain:
            res["skipped_unencrypted"] += 1
            continue
        res["compared"] += 1
        if F.decrypt(method, fvek, off, raw, ss) == plain:
            res["matched"] += 1
    return res


def verified(res: dict) -> bool:
    return res["boot_sector"] and res["matched"] == res["compared"]


def _safe(s: str) -> str:
    return re.sub(r"[^0-9A-Za-z_-]+", "_", s).strip("_") or "volume"


def save_fvek(dest_dir: str, base: str, label: str, method: int, fvek: bytes) -> tuple[str, str]:
    data = F.fvek_file_bytes(method, fvek)
    stem = os.path.join(dest_dir, f"{base}.{_safe(label)}")
    for n in range(1, 100):
        path = stem + (".fvek" if n == 1 else f"_{n}.fvek")
        try:
            from ..winapi.fileinfo import long_path
            with open(long_path(path), "xb") as f:
                f.write(data)
            return path, hashlib.sha256(data).hexdigest()
        except FileExistsError:
            continue
    raise FileExistsError(stem + ".fvek")


def check_volume(read_raw, read_plain, size: int, *, recovery_passwords=(), bek_files=(), keys=None) -> dict:
    """Key sources in order: clear key, recovery passwords, BEK files, then ``keys`` (memory candidates)."""
    out = {"status": "NOT_FOUND", "source": None, "method": None, "tried": [], "check": None, "fvek": None}
    try:
        md = F.read_metadata(read_raw)
    except (F.FveError, OSError) as e:
        out.update(status="UNREADABLE", error=str(e))
        return out
    out["method"] = md.method_text
    if md.method not in F.SUPPORTED:
        out["status"] = "UNSUPPORTED"
        return out
    r = F.unlock(read_raw, recovery_passwords=recovery_passwords, bek_files=bek_files)
    out["tried"] = r["tried"]
    found = r["found"]
    if found is None and keys:
        from . import bitlocker_memscan as M
        fvek = M.find_fvek(read_raw, md, keys)
        out["tried"].append({"source": "Memory", "ok": fvek is not None, "error": "" if fvek else "no candidate decrypted"})
        if fvek:
            found = {"source": "Memory", "method": md.method, "fvek": fvek}
    if found is None:
        return out
    chk = verify(read_raw, read_plain, md, found["method"], found["fvek"], size)
    out.update(source=found["source"], check=chk, fvek=found["fvek"], method_code=found["method"],
               status="VERIFIED" if verified(chk) else "MISMATCH")
    return out


def check_states(states, dest_dir: str, base: str, log, query=None, keys=None, only=None, opener=None) -> list[dict]:
    """Run ``check_volume`` for every unlocked BitLocker volume in ``states`` (bitlocker_keys.VolumeState) and save
    the verified keys.  ``only``: GUIDs to check (None = all)."""
    from . import bitlocker_keys as bk
    if query is None:
        from .enumerate import query_volume as query
    opener = opener or RawReader
    out = []
    for s in states:
        if not s.is_bitlocker or s.locked or (only is not None and bk._norm_guid(s.guid_path) not in only):
            continue
        rec = {"volume": s.display, "guid": s.guid_path, "status": "UNREADABLE", "source": None, "method": None,
               "check": None, "fvek_file": None, "fvek_file_sha256": None, "tried": [], "error": ""}
        raw = plain = None
        try:
            v = query(s.guid_path)
            if len(v.extents) != 1:
                raise OSError(tr("ボリュームが複数の領域にまたがっています（{n} 個）", n=len(v.extents)))
            ext = v.extents[0]
            raw = opener(rf"\\.\PhysicalDrive{ext['disk_number']}", ext["offset"])
            plain = opener(v.device_path)
            r = check_volume(raw.read, plain.read, ext["length"],
                             recovery_passwords=[p.numerical_password for p in s.protectors if p.numerical_password],
                             bek_files=[p.external_key for p in s.protectors if p.external_key], keys=keys)
            rec.update({k_: r.get(k_) for k_ in ("status", "source", "method", "check", "tried")})
            rec["error"] = r.get("error", "")
            if r["status"] == "VERIFIED":
                path, sha = save_fvek(dest_dir, base, s.mount_points[0] if s.mount_points else s.guid_path,
                                      r["method_code"], r["fvek"])
                rec["fvek_file"], rec["fvek_file_sha256"] = path, sha
        except Exception as e:
            rec["error"] = f"{type(e).__name__}: {e}"
        finally:
            for x in (raw, plain):
                if x is not None:
                    x.close()
        log(line(rec))
        out.append(rec)
    return out


def check_with_memory(states, dest_dir: str, base: str, log, image: str | None = None, emit=None,
                      cancelled=lambda: False, live=None, **kw) -> list[dict]:
    """``check_states``; the keys not found that way are then searched for in the memory image ``image``, or, without
    one, in the keys ``live()`` reads from the memory of this PC."""
    import time
    from . import bitlocker_keys as bk
    from . import bitlocker_memscan as ms
    from ..winapi.fileinfo import long_path
    res = check_states(states, dest_dir, base, log, **kw)
    pending = {bk._norm_guid(c["guid"]) for c in res if c["status"] == "NOT_FOUND"}
    if not pending or cancelled():
        return res
    if image and os.path.isfile(long_path(image)):
        emit = emit or (lambda ev: None)
        emit({"type": "stage", "stage": "bitlocker", "text": tr("メモリイメージから BitLocker の鍵を探しています")})
        log(tr("メモリイメージから BitLocker の鍵を探します（{n} ボリューム）: {path}", n=len(pending), path=image))
        t0 = last = time.perf_counter()

        def progress(done, total, _found):
            nonlocal last
            now = time.perf_counter()
            if now - last >= 0.5 or done >= total:
                last = now
                emit({"type": "memory_progress", "phase": "keyscan", "bytes": done, "total": total, "elapsed": now - t0})

        keys = ms.scan_file(long_path(image), progress=progress, cancelled=cancelled)
        log(tr("メモリイメージから AES の鍵の候補を {n} 個見つけました（{sec:.0f} 秒）", n=len(keys), sec=time.perf_counter() - t0))
    elif live is not None and not image:
        keys = live()
    else:
        return res
    if cancelled() or not keys:
        return res
    again = {bk._norm_guid(c["guid"]): c for c in check_states(states, dest_dir, base, log, keys=keys, only=pending, **kw)}
    return [again.get(bk._norm_guid(c["guid"]), c) for c in res]


def line(rec: dict) -> str:
    st = STATUS_JA.get(rec["status"], rec["status"])
    c = rec.get("check") or {}
    detail = ""
    if c:
        detail = tr("（ブートセクタ {boot} / 比較 {m}/{n} セクタ一致・暗号化されていない {s} セクタは除外）",
                    boot=tr("一致") if c.get("boot_sector") else tr("不一致"), m=c.get("matched"), n=c.get("compared"),
                    s=c.get("skipped_unencrypted"))
        if c.get("skipped_unreadable"):
            detail += tr("（読み取れない {n} か所は除外）", n=c["skipped_unreadable"])
    src = tr("、鍵の出どころ: {v}", v=SOURCE_JA.get(rec["source"], rec["source"])) if rec.get("source") else ""
    saved = tr("、保存: {file}", file=rec["fvek_file"]) if rec.get("fvek_file") else ""
    err = tr("（{err}）", err=rec["error"]) if rec.get("error") else ""
    return tr("BitLocker {volume}: ディスクを開く鍵（FVEK）{status}{src}{detail}{saved}{err}", volume=rec["volume"], status=st,
              src=src, detail=detail, saved=saved, err=err)


def report_lines(checks: list[dict] | None) -> list[str]:
    if not checks:
        return []
    L = [tr("[BitLocker ディスクを開く鍵（FVEK）の照合]")]
    for r in checks:
        L.append("  " + line(r))
        if r.get("fvek_file"):
            L.append(tr("    SHA-256: {sha}（dislocker の -k に渡せる形式）", sha=r.get("fvek_file_sha256")))
        for t in r.get("tried") or []:
            L.append(tr("    試した鍵: {src} → {res}", src=SOURCE_JA.get(t["source"], t["source"]),
                        res=tr("開けた") if t["ok"] else tr("開けない（{err}）", err=t.get("error") or "-")))
    L.append("")
    return L
