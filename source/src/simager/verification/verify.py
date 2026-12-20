"""Post-acquisition verification (chapter 17).

The image is re-read, the media stream is restored in sector order and hashed,
and the result is compared with the hashes computed while reading the source.
Container file hashes (the E01/AFF4 files themselves) are reported separately.

Parallel layout (same idea as acquisition):
  N readers restore blocks concurrently (libewf threads / pyaff4 processes)
  -> blocks are handed on strictly in media order
  -> one thread per hash algorithm (MD5 and SHA-256 run at the same time)
  container file SHA-256 runs concurrently in its own thread.
MD5 itself is sequential by definition, so it is the upper bound (~0.9 GB/s per core).
"""
from __future__ import annotations

import collections
import hashlib
import os
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from ..engine.pipeline import HASH_FACTORIES
from ..i18n import tr
from ..winapi import fileinfo as fi
from ..winapi.fileinfo import long_path as L

PASS, FAIL, INCOMPLETE, NOT_VERIFIED = "PASS", "FAIL", "INCOMPLETE", "NOT_VERIFIED"
ITEM_SIZE = tr("サイズ")
BLOCK = 8 << 20


class _Hashes:
    """Sequential hasher (kept for simple callers and tests)."""

    def __init__(self, names):
        self.h = {n: HASH_FACTORIES[n]() for n in names}
        self.size = 0

    def update(self, b) -> None:
        for h in self.h.values():
            h.update(b)
        self.size += len(b)

    def hex(self) -> dict:
        return {n: h.hexdigest() for n, h in self.h.items()}


class _ParallelHashes:
    """One thread per algorithm; ``update`` hands the block to every hash thread in order."""

    def __init__(self, names, depth: int = 8):
        self.h = {n: HASH_FACTORIES[n]() for n in names}
        self.size = 0
        self.q = {n: queue.Queue(maxsize=depth) for n in names}
        self.busy = {n: 0.0 for n in names}
        self.t = [threading.Thread(target=self._run, args=(n,), daemon=True) for n in names]
        for t in self.t:
            t.start()

    def _run(self, n):
        h, q = self.h[n], self.q[n]
        while True:
            b = q.get()
            if b is None:
                return
            t = time.perf_counter()
            h.update(b)
            self.busy[n] += time.perf_counter() - t

    def update(self, b) -> None:
        for q in self.q.values():
            q.put(b)
        self.size += len(b)

    def close(self) -> None:
        for q in self.q.values():
            q.put(None)
        for t in self.t:
            t.join()

    def hex(self) -> dict:
        return {n: h.hexdigest() for n, h in self.h.items()}


def ordered_parallel(fetch, offsets, workers: int, submit=None, depth: int = 2):
    """Yield fetch(off) results in offset order while up to depth*workers fetches run concurrently."""
    it = iter(offsets)
    pending = collections.deque()
    ex = None
    if submit is None:
        ex = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="verify")
        submit = lambda off: ex.submit(fetch, off)  # noqa: E731
    try:
        for _ in range(max(1, workers * depth)):
            off = next(it, None)
            if off is None:
                break
            pending.append(submit(off))
        while pending:
            fut = pending.popleft()
            data = fut.result() if hasattr(fut, "result") else fut.get()
            off = next(it, None)
            if off is not None:
                pending.append(submit(off))
            yield data
    finally:
        for f in pending:
            if hasattr(f, "cancel"):
                f.cancel()
        if ex is not None:
            ex.shutdown(wait=True, cancel_futures=True)


def container_hashes(files: list[str], progress=None, cancel=None) -> dict:
    out = {}
    for p in files:
        h = hashlib.sha256()
        with open(L(p), "rb", buffering=0) as f:
            while b := f.read(8 << 20):
                if cancel is not None and cancel.is_set():
                    raise VerifyCancelled()
                h.update(b)
        out[os.path.basename(p)] = {"sha256": h.hexdigest(), "size": os.path.getsize(L(p))}
    return out


def _read_raw(files, hs, progress):
    """One sequential pass: media hashes and each file's own SHA-256 together."""
    per_file = {}
    for p in files:
        fh = hashlib.sha256()
        with open(L(p), "rb", buffering=0) as f:
            while b := f.read(BLOCK):
                fh.update(b)
                hs.update(b)
                if progress:
                    progress(hs.size)
        per_file[os.path.basename(p)] = {"sha256": fh.hexdigest(), "size": os.path.getsize(L(p))}
    return per_file


def _read_ewf_libewf(files, hs, progress, workers):
    files = [os.path.normpath(os.path.abspath(f)) for f in files]
    import pyewf
    names = [L(n) for n in files]
    first = pyewf.handle()
    first.open(names)
    try:
        size = first.get_media_size()

        errors = []

        def _stored(name):
            try:
                return first.get_hash_value(name) or ""
            except Exception as e:
                errors.append(tr("イメージ内に格納された {algo} を読み取れませんでした: {e}", algo=name, e=e))
                return ""
        info = {"media_size": size, "stored_md5": _stored("MD5"), "stored_sha1": _stored("SHA1"),
                "stored_sha256": _stored("SHA256"), "readers": workers, "stored_errors": errors}
    finally:
        first.close()
    local = threading.local()
    handles, lock = [], threading.Lock()

    def fetch(off):
        h = getattr(local, "h", None)
        if h is None:
            h = pyewf.handle()
            h.open(names)
            local.h = h
            with lock:
                handles.append(h)
        n = min(BLOCK, size - off)
        b = h.read_buffer_at_offset(n, off)
        if len(b) != n:
            raise IOError(tr("libewf: 読み込み長不足 offset={off} ({got} != {n})", off=off, got=len(b), n=n))
        return b

    try:
        for b in ordered_parallel(fetch, range(0, size, BLOCK), workers):
            hs.update(b)
            if progress:
                progress(hs.size)
    finally:
        for h in handles:
            h.close()
    return tr("libewf {ver} (pyewf, 並列 {workers} 読み取り)", ver=pyewf.get_version(), workers=workers), info


def _read_ewf_internal(files, hs, progress):
    from .ewf_reader import iter_media, open_ewf
    img = open_ewf(files)
    for b in iter_media(img):
        hs.update(b)
        if progress and hs.size % (8 << 20) == 0:
            progress(hs.size)
    return tr("S-Imager 内蔵 EWF リーダー（非独立）"), {"media_size": img.media_size, "stored_md5": img.md5,
                                                 "stored_sha1": img.sha1, "done_section": img.done}


def _read_aff4(files, hs, progress, independent, workers):
    from ..engine.formats.aff4_set import inspect
    from . import aff4_verify
    aset = inspect(files)
    if independent and workers > 1:
        return aff4_verify.read_pyaff4_parallel(files, hs, progress, workers, aset=aset)
    return aff4_verify.read(files, hs, progress, independent, aset=aset)


class VerifyCancelled(Exception):
    pass


class _CancellableHashes:
    """Wraps the hash sink so every restored block checks for cancellation."""

    def __init__(self, inner, cancel):
        self.inner, self.cancel = inner, cancel

    def update(self, b) -> None:
        if self.cancel is not None and self.cancel.is_set():
            raise VerifyCancelled()
        self.inner.update(b)

    @property
    def size(self) -> int:
        return self.inner.size


def verify(fmt: str, files: list[str], expected: dict, expected_size: int | None, hash_names=("md5", "sha256"),
           independent: bool = True, progress=None, workers: int | None = None, cancel=None,
           container: bool = True) -> dict:
    """Re-read the image and compare.  No process can write, rename or delete the files while they are read.

    ``expected``: reference hashes (e.g. from acquisition).  Hashes stored inside the
    image (E01 hash/digest, AFF4 aff4:hash) are compared as well.  With no reference
    at all the result is NOT_VERIFIED (hashes are still computed and reported).
    ``container``: also hash each image file as a whole (reads every file once more; a failure here is reported
    as ``container_error`` and does not change the result).
    """
    t0 = time.perf_counter()
    workers = max(1, workers or min(8, os.cpu_count() or 4))
    res = {"status": NOT_VERIFIED, "reader": "", "restored_hashes": {}, "container_hashes": {},
           "restored_size": 0, "messages": [], "workers": workers, "comparisons": []}
    missing = [f for f in files if not os.path.isfile(L(f))]
    if missing:
        res["status"] = INCOMPLETE
        res["messages"].append(tr("イメージファイルがありません: {missing}", missing=missing))
        return res
    try:
        hold = fi.HoldFiles(files).open()
    except OSError as e:
        res["status"] = INCOMPLETE
        res["messages"].append(tr("検証中にイメージが書き換えられないよう固定できないため、検証しませんでした"
                                  "（他のプログラムが書き込み用に開いている可能性があります）: {e}", e=e))
        return res
    try:
        return _verify_held(fmt, files, expected, expected_size, hash_names, independent, progress, workers, cancel,
                            res, t0, container)
    finally:
        hold.close()


def _verify_held(fmt, files, expected, expected_size, hash_names, independent, progress, workers, cancel, res, t0,
                 container=True):
    cont: dict = {}
    cont_thread = None
    if fmt != "RAW" and container:
        def run_container():
            try:
                cont["value"] = container_hashes(files, cancel=cancel)
            except VerifyCancelled:
                cont["error"] = tr("中断")
            except Exception as e:
                cont["error"] = f"{type(e).__name__}: {e}"
        cont_thread = threading.Thread(target=run_container, daemon=True)
        cont_thread.start()
    hs = _ParallelHashes(hash_names)
    sink = _CancellableHashes(hs, cancel)
    info: dict = {}
    failed = None
    cancelled = False
    try:
        if fmt == "RAW":
            reader = tr("ファイル連結読み取り")
            got = _read_raw(files, sink, progress)
            if container:
                cont["value"] = got
        elif fmt == "E01":
            if independent:
                try:
                    reader, info = _read_ewf_libewf(files, sink, progress, workers)
                except ImportError:
                    res["messages"].append(tr("libewf が利用できないため内蔵リーダーで検証しました"))
                    hs.close()
                    hs = _ParallelHashes(hash_names)
                    sink = _CancellableHashes(hs, cancel)
                    reader, info = _read_ewf_internal(files, sink, progress)
            else:
                reader, info = _read_ewf_internal(files, sink, progress)
        elif fmt.startswith("AFF4"):
            reader, info = _read_aff4(files, sink, progress, independent, workers)
        else:
            raise ValueError(fmt)
    except VerifyCancelled:
        cancelled = True
    except Exception as e:
        failed = e
    finally:
        hs.close()
    if cont_thread is not None:
        cont_thread.join()
    res["elapsed"] = time.perf_counter() - t0
    res["restored_size"] = hs.size
    if cancelled:
        res["status"] = INCOMPLETE
        res["messages"].append(tr("検証を中断しました（{n} バイト読み込み時点）。イメージの正常性は確認されていません", n=hs.size))
        return res
    if failed is not None:
        res["status"] = FAIL
        res["messages"].append(tr("イメージの読み込みに失敗: {e}", e=failed))
        return res
    res["reader"] = reader
    res["reader_info"] = info
    res["restored_hashes"] = hs.hex()
    res["hash_busy_s"] = {n: round(v, 3) for n, v in hs.busy.items()}
    ok = True
    cmp = res["comparisons"]
    if expected_size is not None:
        good = hs.size == expected_size
        cmp.append({"item": ITEM_SIZE, "reference": tr("取得時"), "expected": expected_size, "actual": hs.size, "match": good})
        if not good:
            ok = False
            res["messages"].append(tr("復元サイズ不一致: {got} != {exp}", got=hs.size, exp=expected_size))
    for n, v in (expected or {}).items():
        v = (v or "").strip().lower()
        if v and n in res["restored_hashes"]:
            good = res["restored_hashes"][n] == v
            cmp.append({"item": n.upper(), "reference": tr("取得時/指定値"), "expected": v,
                        "actual": res["restored_hashes"][n], "match": good})
            if not good:
                ok = False
                res["messages"].append(tr("{algo} 不一致: 基準={ref} 検証時={got}", algo=n.upper(), ref=v, got=res['restored_hashes'][n]))
    # Hashes stored inside the image.  ``stored_hashes`` carries every algorithm the
    # reader found (MD5 / SHA1 / SHA256); the legacy ``stored_md5`` / ``stored_sha1`` /
    # ``stored_sha256`` keys are folded in so older readers keep working.  Every stored
    # hash we can recompute is compared, so a stored SHA-256 is never skipped.
    stored = {k_: (v_ or "") for k_, v_ in (info.get("stored_hashes") or {}).items()}
    for key, n in (("stored_md5", "md5"), ("stored_sha1", "sha1"), ("stored_sha256", "sha256")):
        if info.get(key):
            stored.setdefault(n, info[key])
    for n, sv in stored.items():
        if (sv or "").strip("0") and n not in res["restored_hashes"]:
            res["messages"].append(tr("イメージ内に格納された {algo} は照合していません（このハッシュは計算していません）", algo=n.upper()))
    res["messages"] += info.get("stored_errors") or []
    for n in ("md5", "sha1", "sha256"):
        sv = (stored.get(n) or "").lower()
        if sv and sv.strip("0") and n in res["restored_hashes"]:
            good = res["restored_hashes"][n] == sv
            cmp.append({"item": n.upper(), "reference": tr("イメージ内格納値"), "expected": sv,
                        "actual": res["restored_hashes"][n], "match": good})
            if not good:
                ok = False
                res["messages"].append(tr("イメージ内格納 {algo} と復元データが不一致: 格納={stored}", algo=n.upper(), stored=sv))
    hash_cmp = [c for c in cmp if c["item"] != ITEM_SIZE]
    if not ok:
        res["status"] = FAIL
    elif not hash_cmp:
        res["status"] = NOT_VERIFIED
        res["messages"].append(tr("照合できる基準ハッシュがないため、ハッシュの計算のみ行いました（検証未実施）"))
    else:
        res["status"] = PASS
    res["verify_elapsed"] = time.perf_counter() - t0
    if "value" in cont:
        res["container_hashes"] = cont["value"]
    if "error" in cont:
        res["container_error"] = cont["error"]
        res["messages"].append(tr("コンテナハッシュ計算失敗: {e}", e=cont['error']))
    res["elapsed"] = time.perf_counter() - t0
    return res
