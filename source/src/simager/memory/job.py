"""Physical memory acquisition of the running PC with the WinPmem driver (Velocidex, Apache-2.0).

  1. safety checks: the destination, work and log folders must be on a physical disk other
     than the one that holds Windows; administrator rights are required; \\\\.\\pmem must not exist
  2. the driver is taken out of the bundled winpmem_mini resources (the EXE is never executed),
     registered as service SImagerPmem (Windows' own "pmem" service is never touched) and read
     by S-Imager itself; unreadable pages are zero-filled and recorded
  3. hashes are computed while <name>.mem.partial is written; the driver is unloaded and its service
     deleted; the file is renamed to <name>.mem (never overwritten) and re-read for verification
  4. TXT / JSON log
"""
from __future__ import annotations

import contextlib
import ctypes
import hashlib
import msvcrt
import os
import queue
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from .. import APP_NAME, __version__, config, i18n
from ..acqlog import report
from ..device import clock
from ..engine.formats.base import PARTIAL
from ..engine.stop import Either
from ..i18n import tr
from ..safety import checks
from ..winapi import fileinfo as fi
from ..winapi import kernel as k
from ..winapi.fileinfo import long_path as L
from ..winapi import scm
from . import pmem, sysinfo

WINPMEM_EXE = "winpmem_mini_x64_rc2.exe"
WINPMEM_RELEASE = "v4.0.rc1"
WINPMEM_DRIVER_VERSION = "2.0.1"
SERVICE_NAME = pmem.SERVICE_NAME
WINDOWS_PMEM = "pmem"
SOURCE_LABEL = tr("物理メモリ（稼働中のシステム）")
FAT_NAMES = {"FAT", "FAT12", "FAT16", "FAT32"}
FAT_MAX_FILE = (4 << 30) - 1
SPACE_MARGIN = 2 << 30
HASH_NAMES = ("md5", "sha1", "sha256")
CHUNK = 16 << 20
MODES = (pmem.MODE_PTE, pmem.MODE_PHYSICAL)
MAX_ERROR_ROWS = 2000

STATUS_JA = {
    "COMPLETE": tr("取得完了"),
    "CANCELLED": tr("ユーザーキャンセル（途中まで・.partial を残しています）"),
    "BLOCKED": tr("安全確認により取得せず"),
    "FAILED": tr("異常終了"),
}


def winpmem_path() -> str:
    return config.asset_path(os.path.join("winpmem", WINPMEM_EXE))


def make_driver(note):
    """The driver controller (replaced by a fake in the tests)."""
    return pmem.Driver(note)


def service_state(name: str) -> bool | None:
    return scm.service_exists(name)


def device_exists() -> bool:
    return pmem.device_exists()


def stale_service() -> bool | None:
    return pmem.stale_service()


def remove_stale_service() -> None:
    pmem.remove_stale_service()


def registry_runs():
    return pmem.registry_runs()


def planned_outputs(spec: dict) -> list[str]:
    o = spec["output"]
    final = os.path.join(o["dest_dir"], o["base_name"] + ".mem")
    return [final, final + PARTIAL]


def system_disks(resolver) -> tuple[list[int], str]:
    root = os.environ.get("SystemRoot") or k.windows_directory()
    loc = resolver.resolve(root)
    return checks.paths.write_disks(loc) if hasattr(loc, "vhd_hosts") else sorted(loc.disk_numbers or []), root


def source_spec(resolver) -> checks.SourceSpec:
    disks, _root = system_disks(resolver)
    return checks.SourceSpec("memory", SOURCE_LABEL, disks, identity_status=checks.SAFE if disks else checks.UNKNOWN,
                             identity_messages=[] if disks else [tr("Windows が入っている物理ディスクを特定できません")])


def _dest_volume_info(path: str):
    from ..engine.job import _dest_volume_info as info
    return info(path)


def driver_check() -> checks.CheckItem:
    try:
        data = pmem.driver_bytes(winpmem_path())
    except OSError as e:
        return checks.CheckItem(tr("実行環境"), tr("同梱ドライバ"), checks.UNSAFE,
                                tr("同梱の WinPmem からドライバを読めません: {err}", err=e))
    sha = hashlib.sha256(data).hexdigest()
    if sha != pmem.DRIVER_SHA256_X64:
        return checks.CheckItem(tr("実行環境"), tr("同梱ドライバ"), checks.UNSAFE,
                                tr("同梱ドライバの SHA-256 が想定と異なります（{sha}）。同梱物が差し替えられた可能性があります", sha=sha))
    return checks.CheckItem(tr("実行環境"), tr("同梱ドライバ"), checks.SAFE,
                            tr("WinPmem ドライバ {ver}（SHA-256 一致）", ver=WINPMEM_DRIVER_VERSION),
                            notes=[f"SHA-256: {sha}"])


def expected_image_size() -> int | None:
    """Size of the .mem file: up to the end of the highest physical memory range (holes for hardware reserved areas
    are written as zeros), so it can be well above the installed memory."""
    total = sysinfo.total_physical()
    runs = registry_runs()
    end = max((s + n for s, n in runs), default=0) if runs else 0
    return max(end, total or 0) or None


def output_checks(spec: dict, lookup=None) -> list[checks.CheckItem]:
    lookup = lookup or _dest_volume_info
    o = spec["output"]
    items = []
    total = sysinfo.total_physical()
    image = expected_image_size()
    fs, free = lookup(o["dest_dir"]) if o["dest_dir"] else (None, None)
    notes = [tr("ファイルシステム: {fs}", fs=fs or tr("不明")),
             tr("空き容量: {free} bytes", free=free if free is not None else tr("不明")),
             tr("搭載メモリ: {total} bytes", total=total if total is not None else tr("不明")),
             tr("イメージの大きさ（見込み）: {size} bytes", size=image if image is not None else tr("不明")),
             tr("イメージは、ハードウェア予約領域の分だけ搭載メモリより大きくなります")]
    if image and fs and fs.upper() in FAT_NAMES and image + SPACE_MARGIN > FAT_MAX_FILE:
        items.append(checks.CheckItem(tr("保存先"), tr("保存先の容量・ファイルシステム"), checks.UNSAFE,
                                      tr("{fs} は 4 GiB を超えるファイルを作れません（NTFS/exFAT の保存先を使ってください）", fs=fs),
                                      path=o["dest_dir"], notes=notes))
    elif image and free is not None and free < image + SPACE_MARGIN:
        items.append(checks.CheckItem(tr("保存先"), tr("保存先の容量・ファイルシステム"), checks.UNSAFE,
                                      tr("空き容量不足: 必要 {need} bytes（イメージの大きさ + 余裕 2 GiB）> 空き {free} bytes",
                                         need=image + SPACE_MARGIN, free=free),
                                      path=o["dest_dir"], notes=notes))
    else:
        items.append(checks.CheckItem(tr("保存先"), tr("保存先の容量・ファイルシステム"), checks.SAFE,
                                      tr("{fs} / 空き容量 OK", fs=fs or tr("不明なファイルシステム")) if free is not None
                                      else tr("空き容量を確認できません"), path=o["dest_dir"], notes=notes))
    items.append(driver_check())
    if device_exists():
        items.append(checks.CheckItem(tr("実行環境"), tr("メモリ取得ドライバ"), checks.UNSAFE,
                                      tr("{dev} が既に存在します（別のメモリ取得ツールが動作中の可能性）。"
                                         "そのツールを終了してから実行してください", dev=pmem.DEVICE_PATH)))
    stale = stale_service()
    if stale is None:
        items.append(checks.CheckItem(tr("実行環境"), tr("ドライバのサービス名"), checks.UNSAFE,
                                      tr("サービス名 {name} が S-Imager 以外の用途で登録されています", name=SERVICE_NAME)))
    elif stale:
        items.append(checks.CheckItem(tr("実行環境"), tr("ドライバのサービス名"), checks.SAFE,
                                      tr("前回の実行で残ったサービス {name} の登録を、開始時に削除します", name=SERVICE_NAME)))
    win = service_state(WINDOWS_PMEM)
    items.append(checks.CheckItem(
        tr("実行環境"), tr("Windows の pmem サービス"), checks.SAFE,
        tr("Windows 標準の {name} サービスには触れません（{state}・実行前後の登録をログに記録）", name=WINDOWS_PMEM,
           state=tr("登録あり") if win else tr("登録なし") if win is False else tr("登録状態は不明")),
        notes=[tr("ドライバは S-Imager 専用のサービス名 {name} で読み込み、取得後に登録を削除します", name=SERVICE_NAME)]))
    return items


def driver_dir(spec: dict, res) -> tuple[str | None, bool]:
    """(folder for the driver file, True when it is the destination folder).  Windows cannot load a driver from the
    network, and the disk holding Windows is never written to: with a network work folder the destination folder is
    used if it is on another local disk; otherwise there is no place (None)."""
    tmp = os.path.join(spec["work_dir"], "tmp")
    if res.resolve(tmp).kind != "network":
        return tmp, False
    dest = (spec.get("output") or {}).get("dest_dir")
    if dest:
        loc = res.resolve(dest)
        disks = set(checks.location_disks(loc))
        sysd, _root = system_disks(res)
        if loc.kind != "network" and disks and sysd and not disks & set(sysd):
            return dest, True
    return None, False


def safety_report(spec: dict, resolver=None, lookup=None) -> checks.SafetyReport:
    res = resolver or checks.Resolver()
    o = spec["output"]
    rep = checks.run_checks(source_spec(res), [o["dest_dir"]] if o["dest_dir"] else [],
                            checks.standard_work_paths(spec["work_dir"], spec["log_dir"]), res, planned_outputs(spec),
                            base_name=o["base_name"])
    rep.items += output_checks(spec, lookup)
    where, in_dest = driver_dir(spec, res)
    why = tr("Windows はドライバをネットワーク上から読み込めません（Windows 本体の権限では NAS のパスワードが使えないため）")
    if in_dest:
        rep.items.append(checks.CheckItem(
            tr("実行環境"), tr("ドライバの置き場所"), checks.SAFE,
            tr("作業フォルダがネットワーク上のため、ドライバを保存先の {dir} に一時的に置き、読み込んだら削除します"
               "（置いた場所・時刻・SHA-256 と削除した時刻をログに記録）", dir=where), path=where, notes=[why]))
    elif where is None:
        rep.items.append(checks.CheckItem(
            tr("実行環境"), tr("ドライバの置き場所"), checks.UNSAFE,
            tr("作業フォルダがネットワーク上で、保存先も Windows の入っていないローカルのディスクではないため、"
               "ドライバを置ける場所がありません。作業フォルダか保存先を USB ディスクなどにしてください"), notes=[why]))
    return rep


def full_safety_report(spec: dict, resolver=None, bl_provider=None) -> checks.SafetyReport:
    """``safety_report`` plus the BitLocker notices of every volume of this PC (informational rows)."""
    from ..device import bitlocker_plan as bp
    rep = safety_report(spec, resolver)
    rep.items = bp.notice_items(None, bl_provider) + rep.items
    return rep


def embedded_spec(spec: dict) -> dict:
    """Memory job spec derived from a physical acquisition spec (same destination, name and case)."""
    mf = spec.get("memory_first") or {}
    o = spec["output"]
    return {"mode": "memory", "output": {"dest_dir": o["dest_dir"], "base_name": o["base_name"]},
            "hashes": list(mf.get("hashes") or config.DEFAULTS["memory_hashes"]),
            "verify": bool(mf.get("verify", spec.get("verify", True))),
            "case": dict(spec.get("case") or {}), "work_dir": spec["work_dir"], "log_dir": spec["log_dir"]}


def preview_item(spec: dict, resolver=None) -> checks.CheckItem:
    """Information row for the physical safety table; never blocks the disk acquisition."""
    try:
        rep = safety_report(embedded_spec(spec), resolver)
    except Exception as e:
        return checks.CheckItem(tr("メモリ保全"), tr("事前確認"), checks.SAFE,
                                tr("メモリ保全の事前確認に失敗しました（{err}）。ディスクの取得は続行します",
                                   err=f"{type(e).__name__}: {e}"))
    if rep.can_start:
        return checks.CheckItem(tr("メモリ保全"), tr("事前確認"), checks.SAFE, tr("取得の前にメモリを保全できます"))
    bad = [f"{i.label}: {i.message}" for i in rep.items if i.status != checks.SAFE]
    return checks.CheckItem(tr("メモリ保全"), tr("事前確認"), checks.SAFE,
                            tr("メモリ保全は実行されません（ディスクの取得のみ続行します）: {reasons}",
                               reasons=" / ".join(bad[:3])),
                            notes=bad)


def _open_share_all(path: str):
    h = k.open_read_share_all(L(path))
    try:
        fd = msvcrt.open_osfhandle(h, os.O_RDONLY | os.O_BINARY)
    except OSError:
        k.close(h)
        raise
    return open(fd, "rb", buffering=0)


def hash_file(path: str, names, progress=None, cancel: threading.Event | None = None, block: int = 16 << 20):
    """(hex digests or None when cancelled, bytes read)."""
    hs = {n: hashlib.new(n) for n in names}
    buf = bytearray(block)
    mv = memoryview(buf)
    done = 0
    with _open_share_all(path) as f:
        while True:
            if cancel is not None and cancel.is_set():
                return None, done
            n = f.readinto(buf)
            if not n:
                break
            for h in hs.values():
                h.update(mv[:n])
            done += n
            if progress:
                progress(done)
    return {n: h.hexdigest() for n, h in hs.items()}, done


def sha256_of(path: str) -> str | None:
    try:
        return hash_file(path, ("sha256",))[0]["sha256"]
    except OSError:
        return None


def segments(runs, chunk: int = CHUNK):
    """(offset, length, is_ram) pieces of the image: zero padding before each run, then the run itself."""
    pos = 0
    for start, length in runs:
        if start > pos:
            for off in range(pos, start, chunk):
                yield off, min(chunk, start - off), False
        for off in range(start, start + length, chunk):
            yield off, min(chunk, start + length - off), True
        pos = start + length


class _Reader:
    """Reads one piece; on failure re-reads page by page, zero-fills what cannot be read and records it."""

    def __init__(self, drv, errors: list, size: int = CHUNK):
        self.drv = drv
        self.errors = errors
        self.buf = ctypes.create_string_buffer(size)
        self.page = ctypes.create_string_buffer(pmem.PAGE)
        self.bad_bytes = 0

    def read(self, off: int, n: int) -> bytes:
        try:
            if self.drv.read(off, self.buf, n) == n:
                return ctypes.string_at(self.buf, n)
        except OSError:
            pass
        out = bytearray(n)
        for p in range(0, n, pmem.PAGE):
            m = min(pmem.PAGE, n - p)
            try:
                got = self.drv.read(off + p, self.page, m)
                out[p:p + got] = ctypes.string_at(self.page, got)
                if got == m:
                    continue
                why = f"{got}/{m} bytes"
            except OSError as e:
                why = str(e)
            self._bad(off + p, m, why)
        return bytes(out)

    def _bad(self, off: int, n: int, why: str) -> None:
        self.bad_bytes += n
        last = self.errors[-1] if self.errors else None
        if last and last["offset"] + last["length"] == off:
            last["length"] += n
        elif len(self.errors) < MAX_ERROR_ROWS:
            self.errors.append({"offset": off, "length": n, "error": why, "time": time.strftime("%H:%M:%S")})


class DriverError(Exception):
    """The driver could not be put in place; nothing was loaded."""


@contextlib.contextmanager
def driver_session(spec: dict, resolver, r: dict, step, log):
    """The bundled driver, loaded under S-Imager's own service name and opened; afterwards it is unloaded, its service
    deleted and its file removed.  ``r`` receives tool / driver / service."""
    exe = winpmem_path()
    ddir, on_pc = driver_dir(spec, resolver)
    if ddir is None:
        raise DriverError(tr("ドライバを置ける場所がありません（作業フォルダがネットワーク上で、保存先も使えません）"))
    driver_path = os.path.join(ddir, f"simager_pmem_{os.getpid()}_{int(time.time())}.sys")
    r["tool"] = {"name": tr("WinPmem ドライバ（Velocidex/WinPmem, Apache-2.0）"), "release": WINPMEM_RELEASE,
                 "file": exe, "sha256": sha256_of(exe), "driver_version": WINPMEM_DRIVER_VERSION,
                 "method": tr("同梱 EXE のリソースからドライバを取り出し、S-Imager が直接読み込んで読み取り（EXE は実行しない）")}
    drv = {"service_name": SERVICE_NAME, "device": pmem.DEVICE_PATH, "version": WINPMEM_DRIVER_VERSION,
           "path": driver_path, "sha256": None, "placed_in_dest": on_pc}
    svc = {"windows_pmem_before": service_state(WINDOWS_PMEM), "before": service_state(SERVICE_NAME)}
    r["driver"], r["service"] = drv, svc
    if stale_service():
        try:
            remove_stale_service()
            step(tr("前回の実行で残ったサービス {name} の登録を削除しました", name=SERVICE_NAME))
        except OSError as e:
            raise DriverError(tr("前回の実行で残ったサービス {name} を削除できません: {err}", name=SERVICE_NAME, err=e)) from e
    try:
        os.makedirs(L(ddir), exist_ok=True)
        drv.update(pmem.extract_driver(exe, driver_path))
        if on_pc:
            step(tr("作業フォルダがネットワーク上のため、ドライバを保存先に置きました: {path}（SHA-256 {sha}）",
                    path=driver_path, sha=drv['sha256']))
        else:
            step(tr("ドライバを作業フォルダに取り出しました: {path}（SHA-256 {sha}）", path=driver_path, sha=drv['sha256']))
    except (OSError, ValueError) as e:
        raise DriverError(tr("ドライバを取り出せません: {err}", err=e)) from e
    d = make_driver(step)
    loaded = removed = False

    def remove_driver_file() -> bool:
        try:
            os.remove(L(driver_path))
        except OSError as e:
            drv["note"] = tr("ドライバファイルを削除できませんでした: {err}", err=e)
            return False
        drv.pop("note", None)
        step(tr("取り出したドライバファイルを削除しました"))
        return True

    try:
        image_path = pmem.kernel_image_path(driver_path)
        if os.path.normcase(image_path.replace("\\??\\", "")) != os.path.normcase(driver_path):
            drv["kernel_path"] = image_path
            log(tr("ドライバはこの実体パスで登録します: {path}", path=image_path))
        d.load(image_path)
        loaded = True
        if on_pc:
            removed = remove_driver_file()
        d.open()
        yield d
    finally:
        if loaded:
            try:
                d.unload()
            except OSError as e:
                log(tr("ドライバの解放・登録削除に失敗しました: {err}（再起動で解放されます）", err=e))
        if not removed:
            remove_driver_file()
        svc["after"] = service_state(SERVICE_NAME)
        svc["windows_pmem_after"] = service_state(WINDOWS_PMEM)
        if svc["windows_pmem_before"] and svc["windows_pmem_after"] is False:
            log(tr("注意: 実行前に存在した Windows の {name} サービスの登録が実行後に見つかりません", name=WINDOWS_PMEM))


def memory_runs(d, r: dict, log) -> list[tuple[int, int]] | None:
    """The physical memory ranges, from the driver or else from the registry (None: neither)."""
    reg = registry_runs()
    r["registry_ranges"] = [{"start": s, "length": n} for s, n in reg or []]
    try:
        info = d.info()
        bad = pmem.check_runs(info["runs"])
        if bad:
            raise ValueError(bad)
        runs, src = info["runs"], "driver"
        r["kernel"] = {"cr3": info["cr3"], "nt_build": info["nt_build"], "kernel_base": info["kernel_base"]}
    except (OSError, ValueError) as e:
        log(tr("ドライバからメモリ範囲を取得できません（{err}）。Windows のレジストリの値を使います", err=e))
        if not reg or pmem.check_runs(reg):
            return None
        runs, src = reg, "registry"
    r["memory_ranges"] = [{"start": s, "length": n} for s, n in runs]
    r["ranges_source"] = src
    r["ranges_match_registry"] = None if reg is None else list(runs) == list(reg)
    log(tr("メモリ範囲 {n} 件（{src}）、イメージの大きさ {size}", n=len(runs),
           src=tr("ドライバ") if src == 'driver' else tr("レジストリ"),
           size=report.human(runs[-1][0] + runs[-1][1])))
    return runs


def set_read_mode(d, r: dict, log) -> None:
    errs = []
    for m in MODES:
        try:
            d.set_mode(m)
            r["read_mode"] = pmem.MODE_JA[m]
            if m == pmem.MODE_PHYSICAL:
                r["read_mode_note"] = tr(
                    "この方式では、読めないページをドライバが 0 で埋め、エラーとして通知しません"
                    "（{mode} が使えなかったため: {errs}）", mode=pmem.MODE_JA[pmem.MODE_PTE], errs=' / '.join(errs))
                log(r["read_mode_note"])
            log(tr("読み取り方式: {mode}", mode=pmem.MODE_JA[m]))
            return
        except OSError as e:
            errs.append(f"{pmem.MODE_JA[m]}: {e}")
    raise OSError(0, tr("読み取り方式を設定できません: {errs}", errs=" / ".join(errs)))


def live_keys(spec: dict, resolver, log, emit, cancelled=lambda: False) -> tuple[list[bytes], dict]:
    """AES keys found by reading the memory of this PC directly, without writing an image; and what was done."""
    from ..device import bitlocker_memscan as ms
    rec: dict = {"image_saved": False, "system_changes": []}
    keys: list[bytes] = []
    emit({"type": "stage", "stage": "bitlocker", "text": tr("メモリから BitLocker の鍵を探しています（メモリは保存しません）")})
    log(tr("メモリから BitLocker の鍵を探します（メモリのイメージは保存しません）"))
    t0 = last = time.perf_counter()

    def step(msg):
        rec["system_changes"].append({"time": time.strftime("%Y-%m-%d %H:%M:%S%z"), "action": msg})
        log(msg)

    def progress(done, total, _found):
        nonlocal last
        now = time.perf_counter()
        if now - last >= 0.5 or done >= total:
            last = now
            emit({"type": "memory_progress", "phase": "keyscan", "bytes": done, "total": total, "elapsed": now - t0})
    try:
        with driver_session(spec, resolver, rec, step, log) as d:
            runs = memory_runs(d, rec, log)
            if runs is None:
                rec["error"] = tr("メモリ範囲を特定できません（ドライバ・レジストリとも）")
            else:
                set_read_mode(d, rec, log)
                errors: list = []
                reader = _Reader(d, errors, CHUNK + ms.OVERLAP)
                keys = ms.scan_ranges(reader.read, runs, progress, cancelled)
                rec["scanned_bytes"] = sum(n for _s, n in runs)
                rec["unreadable_bytes"] = reader.bad_bytes
    except (DriverError, OSError) as e:
        rec["error"] = str(e)
    except Exception as e:
        rec["error"] = f"{type(e).__name__}: {e}"
    rec["elapsed"] = time.perf_counter() - t0
    rec["candidates"] = len(keys)
    if rec.get("error"):
        log(tr("メモリから鍵を探せませんでした: {err}", err=rec["error"]))
    else:
        log(tr("メモリから AES の鍵の候補を {n} 個見つけました（{sec:.0f} 秒。メモリは保存していません）",
               n=len(keys), sec=rec["elapsed"]))
    return keys, rec


class MemoryJob:
    def __init__(self, spec: dict, emit, cancel: threading.Event | None = None, resolver=None, embedded: bool = False,
                 verify_cancel: threading.Event | None = None):
        n = lambda p: os.path.normpath(os.path.abspath(p)) if p else p
        spec["output"]["dest_dir"] = n(spec["output"]["dest_dir"])
        spec["work_dir"], spec["log_dir"] = n(spec["work_dir"]), n(spec["log_dir"])
        self.spec = spec
        self.emit = emit
        self.cancel = cancel or threading.Event()
        self.verify_cancel = verify_cancel
        self.resolver = resolver or checks.Resolver()
        self.embedded = embedded
        self.result: dict = {"app": APP_NAME, "version": __version__, "language": i18n.LANG, "mode": "memory", "spec": spec,
                             "status": "FAILED", "verification": {"status": "NOT_VERIFIED"}, "messages": []}
        self.log_info = None
        self._log_safe: bool | None = None  # None until the write locations have been classified

    def log(self, msg: str) -> None:
        self.result["messages"].append(f"{time.strftime('%H:%M:%S')} {msg}")
        self.emit({"type": "log", "message": msg})

    def step(self, msg: str) -> None:
        self.result.setdefault("system_changes", []).append({"time": time.strftime("%Y-%m-%d %H:%M:%S%z"), "action": msg})
        self.log(msg)

    def run(self) -> dict:
        r = self.result
        r["started"] = time.strftime("%Y-%m-%d %H:%M:%S%z")
        try:
            self._run()
        except Exception as e:
            r["status"] = "FAILED"
            r["messages"].append(tr("異常終了: {err}", err=e))
            r["traceback"] = traceback.format_exc()
        r["finished"] = time.strftime("%Y-%m-%d %H:%M:%S%z")
        if not self.embedded:
            if self._log_safe is None:
                self._log_safe = checks.safe_to_write_logs(self.spec, self.resolver)
            if not self._log_safe:
                self.emit({"type": "log", "message": checks.LOG_WITHHELD})
            else:
                try:
                    base = report.unique_base(os.path.join(self.spec["log_dir"], f"{self.spec['output']['base_name']}_"
                                                           f"{time.strftime('%Y%m%d_%H%M%S')}"))
                    r["log_files"] = [base + ".log.json", base + ".log.txt"]
                    self.log_info = write_logs(r, self.spec, {"base": base})
                except Exception as e:
                    self.emit({"type": "log", "message": tr("ログ書き込み失敗: {err}", err=e)})
            self.emit({"type": "result", "result": report.jsonable(r)})
        return r

    def _run(self) -> None:
        spec, r = self.spec, self.result
        self.emit({"type": "stage", "stage": "safety", "text": tr("安全確認")})
        r["machine"] = sysinfo.facts()
        self._log_safe = checks.safe_to_write_logs(spec, self.resolver, source=source_spec(self.resolver))
        rep = full_safety_report(spec, self.resolver)
        r["safety"] = rep.to_dict()
        if not rep.can_start:
            r["status"] = "BLOCKED"
            self.log(rep.text())
            return
        self.log(tr("安全確認: すべて SAFE"))
        for line in rep.notice_lines():
            self.log(line)
        self._acquire()
        if not self.embedded and spec.get("pc_info", True) and not self.cancel.is_set():
            from ..device import pcinfo
            self.emit({"type": "stage", "stage": "pcinfo", "text": tr("PC の情報（BIOS の識別番号・ネットワーク・プロセス）を記録しています")})
            r["pc_info"] = pcinfo.collect()
            if spec.get("ntp", True):
                from ..device import ntp
                self.emit({"type": "stage", "stage": "ntp", "text": tr("時刻サーバーに問い合わせています")})
                r["ntp"] = ntp.check()
                self.log(clock.ntp_text(r["ntp"]))
        if spec.get("bitlocker_keys") and not self.cancel.is_set():
            self._bitlocker_keys()

    def _bitlocker_keys(self) -> None:
        """Recovery keys of every BitLocker volume of this PC, captured together with the memory image."""
        from ..device import bitlocker_keys as bk
        from ..device import bitlocker_plan as bp
        spec, o = self.spec, self.spec["output"]
        self.emit({"type": "stage", "stage": "bitlocker", "text": tr("BitLocker の回復キーを取得しています")})
        try:
            self.result["bitlocker"] = bk.run_capture(None, o["dest_dir"], o["base_name"], spec.get("case"), self.log,
                                                      notices_for=bp.describe, app=APP_NAME,
                                                      check_keys=self._check_keys)
        except Exception as e:
            self.result["bitlocker"] = {"volumes": [],
                                        "failures": [tr("回復キーの取得で例外: {err}", err=f"{type(e).__name__}: {e}")]}
            self.log(tr("BitLocker の回復キーを取得できませんでした: {err}", err=f"{type(e).__name__}: {e}"))

    def _check_keys(self, states, dest_dir: str, base: str, log) -> list:
        """FVEK check of every unlocked BitLocker volume; the keys not found otherwise are searched for in the memory
        image just acquired."""
        from ..device import bitlocker_check as bc
        files = self.result.get("output_files") or []
        image = files[0] if files and self.result.get("status") == "COMPLETE" else None
        return bc.check_with_memory(states, dest_dir, base, log, image, self.emit, self.cancel.is_set)

    # ------------------------------------------------------------------
    def _fail(self, msg: str, why: str = tr("取得に失敗したため検証していません")) -> None:
        self.result["status"] = "FAILED"
        self.result["messages"].append(msg)
        self.result["verification"] = {"status": "INCOMPLETE", "messages": [why]}

    def _acquire(self) -> None:
        spec, r = self.spec, self.result
        o = spec["output"]
        final, part = planned_outputs(spec)
        tmp = os.path.join(spec["work_dir"], "tmp")
        for d in (tmp, o["dest_dir"]):
            os.makedirs(L(d), exist_ok=True)
        self.emit({"type": "stage", "stage": "memory", "text": tr("メモリを保全しています")})
        outcome = None
        try:
            with driver_session(spec, self.resolver, r, self.step, self.log) as d:
                runs = self._ranges(d)
                if runs:
                    set_read_mode(d, r, self.log)
                    outcome = self._copy(d, runs, part)
        except DriverError as e:
            return self._fail(str(e))
        except OSError as e:
            self._fail(tr("メモリの取得に失敗しました: {err}", err=e))
        if outcome is None:
            return
        hashes, size = outcome
        r["output_files"] = [part] if os.path.exists(L(part)) else []
        r["output_size"] = size
        if hashes is None:
            r["status"] = "CANCELLED"
            r["messages"].append(tr("取得を中止しました（{part} は不完全なまま残しています）", part=part))
            r["verification"] = {"status": "INCOMPLETE", "messages": [tr("中止したため検証していません")]}
            return
        r["acquisition_hashes"] = hashes
        self._finish(part, final, size)

    def _ranges(self, d) -> list[tuple[int, int]] | None:
        runs = memory_runs(d, self.result, self.log)
        if runs is None:
            self._fail(tr("メモリ範囲を特定できません（ドライバ・レジストリとも）"))
        return runs

    def _copy(self, d, runs, part: str):
        """(hashes or None when cancelled, bytes written)."""
        r = self.result
        names = [h for h in self.spec.get("hashes", ("md5", "sha256")) if h in HASH_NAMES] or ["md5", "sha256"]
        hs = {n: hashlib.new(n) for n in names}
        total = runs[-1][0] + runs[-1][1]
        errors: list = []
        reader = _Reader(d, errors)
        q: queue.Queue = queue.Queue(maxsize=4)
        zero = bytes(CHUNK)
        failure: list = []
        stop = threading.Event()

        def produce():
            try:
                for off, n, ram in segments(runs):
                    if self.cancel.is_set() or stop.is_set():
                        break
                    q.put(reader.read(off, n) if ram else zero[:n])
            except BaseException as e:
                failure.append(e)
            finally:
                q.put(None)

        r["acquisition_started"] = time.strftime("%Y-%m-%d %H:%M:%S%z")
        t0 = time.perf_counter()
        last = 0.0
        written = 0
        th = threading.Thread(target=produce, daemon=True)
        th.start()
        try:
            with open(L(part), "xb") as f, ThreadPoolExecutor(len(hs)) as pool:
                while True:
                    data = q.get()
                    if data is None:
                        break
                    futs = [pool.submit(h.update, data) for h in hs.values()]
                    f.write(data)
                    for fu in futs:
                        fu.result()
                    written += len(data)
                    now = time.perf_counter()
                    if now - last >= 0.5 or written >= total:
                        last = now
                        self.emit({"type": "memory_progress", "phase": "acquire", "bytes": written, "total": total,
                                   "elapsed": now - t0})
                f.flush()
                os.fsync(f.fileno())
        except BaseException:
            stop.set()
            while th.is_alive():
                try:
                    q.get(timeout=0.1)
                except queue.Empty:
                    pass
            raise
        th.join()
        r["acquisition_elapsed"] = time.perf_counter() - t0
        r["acquisition_read_finished"] = time.strftime("%Y-%m-%d %H:%M:%S%z")
        r["read_errors"] = errors
        r["read_error_bytes"] = reader.bad_bytes
        if failure:
            raise failure[0]
        if reader.bad_bytes:
            msg = tr("読み取れなかったメモリ {size}（{n} か所）は 0 で埋めて記録しました。"
                     "物理メモリの完全な取得ではありません", size=report.human(reader.bad_bytes), n=len(errors))
            self.log(msg)
        if self.cancel.is_set() and written < total:
            return None, written
        return {n: h.hexdigest() for n, h in hs.items()}, written

    def _finish(self, part: str, final: str, size: int) -> None:
        spec, r = self.spec, self.result
        names = list(r["acquisition_hashes"])
        if os.path.exists(L(final)):
            r["status"] = "FAILED"
            r["messages"].append(tr("完成名のファイルが既に存在するため改名しません（上書きしません）: {path}", path=final))
            return
        os.rename(L(part), L(final))
        r["output_files"] = [final]
        r["status"] = "COMPLETE"
        r["acquisition_finished"] = time.strftime("%Y-%m-%d %H:%M:%S%z")
        self.log(tr("メモリイメージを確定しました: {path}（{size}）", path=final, size=report.human(size)))
        if not spec.get("verify", True):
            return
        self.emit({"type": "stage", "stage": "verify", "text": tr("メモリイメージを再読込して検証しています")})
        v_start = time.strftime("%Y-%m-%d %H:%M:%S")
        t1 = time.perf_counter()
        last = [0.0]

        def prog(n):
            now = time.perf_counter()
            if now - last[0] >= 0.5 or n >= size:
                last[0] = now
                self.emit({"type": "memory_progress", "phase": "verify", "bytes": n, "total": size, "elapsed": now - t1})
                self.emit({"type": "verify_progress", "bytes": n, "total": size, "elapsed": now - t1})
        hold = fi.HoldFiles([final])
        try:
            hold.open()
        except OSError as e:
            r["verification"] = {"started": v_start, "status": "INCOMPLETE", "messages": [
                tr("検証中にイメージが書き換えられないよう固定できないため、検証しませんでした"
                   "（他のプログラムが書き込み用に開いている可能性があります）: {e}", e=e)]}
            return
        try:
            again, read2 = hash_file(final, names, prog, Either(self.cancel, self.verify_cancel))
        finally:
            hold.close()
        if again is None:
            r["verification"] = {"status": "SKIPPED"}
            self.emit({"type": "verify_skipped", "files": [final]})
            return
        v = {"started": v_start, "finished": time.strftime("%Y-%m-%d %H:%M:%S"), "elapsed": time.perf_counter() - t1,
             "reader": tr("S-Imager（ファイルの再読込）"), "restored_hashes": again}
        ok = again == r["acquisition_hashes"] and read2 == size
        v.update(status="PASS" if ok else "FAIL",
                 messages=[] if ok else [tr("再読込のハッシュまたはサイズが取得時と一致しません")])
        r["verification"] = v


def _yn(v):
    return tr("存在する") if v else tr("存在しない") if v is False else tr("不明")


def report_lines(m: dict, with_safety: bool = True) -> list[str]:
    L: list[str] = []
    add = L.append
    mc = m.get("machine") or {}
    add(tr("[取得元]"))
    add(tr("  種別           : {v}", v=SOURCE_LABEL))
    add(tr("  コンピューター名: {v}", v=mc.get('computer_name', '-')))
    add(f"  OS             : {mc.get('os', '-')}")
    tp = mc.get("total_physical")
    add(tr("  搭載メモリ     : {size} ({bytes} bytes)", size=report.human(tp), bytes=tp) if tp
        else tr("  搭載メモリ     : -"))
    add(tr("  起動時刻(概算) : {v}", v=mc.get('boot_time', '-')))
    kn = m.get("kernel") or {}
    if kn:
        add(tr("  カーネル       : NtBuildNumber {nt}  KernBase 0x{kb:X}  CR3 0x{cr3:X}", nt=kn.get('nt_build'),
               kb=kn.get('kernel_base', 0), cr3=kn.get('cr3', 0)))
    add("")
    add(tr("[出力]"))
    for f in m.get("output_files", []):
        add(tr("  出力ファイル   : {file}", file=f))
    if m.get("output_size") is not None:
        add(tr("  サイズ         : {size} ({bytes} bytes)", size=report.human(m.get('output_size')), bytes=m.get('output_size')))
    else:
        add(tr("  サイズ         : -"))
    add(tr("  取得開始/終了  : {start} ～ {end}", start=m.get('acquisition_started', '-'),
           end=m.get('acquisition_read_finished') or m.get('finished', '-')))
    if m.get("acquisition_elapsed") is not None:
        add(tr("  読み取り所要   : {sec:.1f} 秒（読み取りと同時にハッシュを計算）", sec=m['acquisition_elapsed']))
    if m.get("read_mode"):
        add(tr("  読み取り方式   : {v}", v=m['read_mode']))
    if m.get("read_mode_note"):
        add(tr("  方式の注意     : {v}", v=m['read_mode_note']))
    add(tr("  読めなかった量 : {size}（0 で埋めた範囲 {n} か所）", size=report.human(m.get('read_error_bytes') or 0),
           n=len(m.get('read_errors') or [])))
    add("")
    add(tr("[ハッシュ]"))
    for n, v in (m.get("acquisition_hashes") or {}).items():
        add(tr("  取得時 {algo:<7}: {value}", algo=n.upper(), value=v))
    ver = m.get("verification") or {}
    if report.verify_shown(ver.get("status")):
        for n, v in (ver.get("restored_hashes") or {}).items():
            add(tr("  検証時 {algo:<7}: {value}", algo=n.upper(), value=v))
        add(tr("  検証結果       : {result}", result=report.VERIFY_JA.get(ver.get('status'), ver.get('status'))))
        for msg in ver.get("messages", []):
            add(tr("  検証メッセージ : {msg}", msg=msg))
    add("")
    if m.get("memory_ranges"):
        src = {"driver": tr("ドライバ（MmGetPhysicalMemoryRanges）"),
               "registry": tr("Windows のレジストリ")}.get(m.get("ranges_source"), "-")
        match = m.get("ranges_match_registry")
        add(tr("[メモリ範囲] {n} 件（取得元: {src}{match}）", n=len(m['memory_ranges']), src=src,
               match="" if match is None else tr("・レジストリと一致") if match else tr("・レジストリと不一致")))
        for rg in m["memory_ranges"]:
            add(f"  Start 0x{rg['start']:012X} - Length 0x{rg['length']:012X}")
        add(tr("  範囲の間はイメージ内で 0 で埋めています（ファイル内の位置 = 物理アドレス）"))
        add("")
    if m.get("read_errors"):
        add(tr("[読み取れなかった範囲（0 で埋めた）]"))
        for e in m["read_errors"][:200]:
            add(f"  {e['time']}  0x{e['offset']:012X} + 0x{e['length']:X}  {e['error']}")
        add("")
    t, d, s = m.get("tool") or {}, m.get("driver") or {}, m.get("service") or {}
    add(tr("[メモリ保全に伴う処理]"))
    add(tr("  使用ドライバ   : {name}  リリース {release}  版 {ver}", name=t.get('name', '-'),
           release=t.get('release', '-'), ver=d.get('version', '-')))
    add(tr("  方法           : {v}", v=t.get('method', '-')))
    add(tr("  取り出し元     : {v}", v=t.get('file', '-')))
    add(tr("  取り出し元 SHA-256: {v}", v=t.get('sha256', '-')))
    add(tr("  サービス名     : {name}（デバイス {dev}）", name=d.get('service_name', '-'), dev=d.get('device', '-')))
    add(tr("  ドライバファイル: {v}", v=d.get('path', '-')))
    if d.get("placed_in_dest"):
        add(tr("  ドライバの置き場所: 保存先フォルダ（作業フォルダがネットワーク上のため。Windows はドライバをネットワーク上から読み込めません）"))
    if d.get("kernel_path"):
        add(tr("  登録した実体パス: {v}", v=d["kernel_path"]))
    add(tr("  ドライバ SHA-256: {v}", v=d.get('sha256') or '-'))
    if d.get("note"):
        add(tr("  ドライバ備考   : {v}", v=d['note']))
    add(tr("  {name} の登録: 実行前 {before} / 実行後 {after}", name=d.get('service_name', '-'),
           before=_yn(s.get('before')), after=_yn(s.get('after'))))
    add(tr("  Windows の pmem サービス: 実行前 {before} / 実行後 {after}（操作していません）",
           before=_yn(s.get('windows_pmem_before')), after=_yn(s.get('windows_pmem_after'))))
    for c in m.get("system_changes") or []:
        add(f"  {c['time']}  {c['action']}")
    add(tr("  ドライバのロードとサービス登録により、取得対象のメモリ・レジストリ・イベントログは変化します。"
           "これはメモリ保全で避けられない処理で、行った操作を上に時刻つきで記録しています。"))
    add("")
    if with_safety:
        saf = m.get("safety") or {}
        add(tr("[安全確認]"))
        add(tr("  総合判定       : {v}", v=saf.get('overall', '-')))
        for it in saf.get("items", []):
            add(f"  [{it['status']:<7}] {it['category']} / {it['label']}: {it['message']}"
                + (f"  ({it['path']})" if it.get("path") else ""))
        add("")
    return L


def text_report(r: dict) -> str:
    L = [tr("{app} {version}  メモリ保全ログ", app=APP_NAME, version=__version__), "=" * 60]
    add = L.append
    add(tr("結果: {v}", v=STATUS_JA.get(r.get('status'), r.get('status'))))
    add(tr("開始: {start}   終了: {end}", start=r.get('started'), end=r.get('finished')))
    add("")
    L += report.case_lines((r.get("spec") or {}).get("case"))
    L += clock.report_lines((r.get("spec") or {}).get("clock_check"), r.get("ntp"))
    L += report_lines(r)
    L += report.bitlocker_sections(r)
    if r.get("messages"):
        add(tr("[メッセージ]"))
        L += [f"  {m}" for m in r["messages"]]
    if r.get("pc_info"):
        from ..device.pcinfo import report_lines as pc_lines
        add("")
        L += pc_lines(r["pc_info"])
    return "\n".join(L) + "\n"


def write_logs(r: dict, spec: dict, previous: dict) -> dict:
    import json
    os.makedirs(L(spec["log_dir"]), exist_ok=True)
    base = previous["base"]
    data = report._scrub(report.jsonable(r))
    report._write(base + ".log.json", json.dumps(data, ensure_ascii=False, indent=2).encode(
        "utf-8", "backslashreplace").decode("utf-8"), "utf-8", False)
    report._write(base + ".log.txt", text_report(data).encode("utf-8", "backslashreplace").decode("utf-8"),
                  "utf-8-sig", False)
    return {"base": base, "files": [base + ".log.json", base + ".log.txt"]}


def run_memory_job(spec: dict, emit, cancel, verify_cancel=None) -> dict:
    return MemoryJob(spec, emit, cancel, verify_cancel=verify_cancel).run()
