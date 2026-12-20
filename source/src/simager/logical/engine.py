"""Logical acquisition into an AFF4-L container.

Stages (each a pool of threads; the active count of every pool is a knob of the
shared Auto Performance Controller):

  enumerate  -> directory walkers (os.scandir on \\\\?\\ paths, links are not followed)
  metadata   -> open read-only, times/attributes/IDs, owner/ACL (SDDL), ADS list, reparse data
  read       -> content in buffer-size reads, MD5/SHA-1/SHA-256, ZIP segment deflate
  compress   -> chunk compression for large files (aff4:ImageStream)
  writer     -> one thread appends members to the container in completion order

Memory: every block read from the source holds bytes of a shared budget until the
writer has written it, so queues cannot grow without limit.
Nothing is skipped to gain speed: every object gets the same metadata capture.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import queue
import threading
import time
import zlib
from collections import deque
from dataclasses import dataclass, field

from ..engine.formats.aff4l import SEGMENT_MAX, Aff4LWriter
from ..i18n import tr
from ..engine.reader import DISCONNECT_ERRORS
from ..tuning.controller import (AUTO_FLOOR, LOGICAL, AutoPerformanceController, Knob, ResourceMonitor, memory_budget,
                                 memory_ceiling)
from ..tuning.eta import EtaEstimator
from ..winapi import fileinfo as fi
from ..winapi import kernel as k
from . import rawsource as rs

HASHES = {"md5": hashlib.md5, "sha1": hashlib.sha1, "sha256": hashlib.sha256}
WOF_TAG, DEDUP_TAG = 0x80000017, 0x80000013
DEST_ERRORS = {112: "DISK_FULL", 39: "DISK_FULL", 53: "DEST_DISCONNECTED", 64: "DEST_DISCONNECTED",
               67: "DEST_DISCONNECTED", 59: "DEST_DISCONNECTED", 1231: "DEST_DISCONNECTED", 240: "DEST_DISCONNECTED"}
SMALL, HUGE = 64 << 10, 1 << 30
LOOKAHEAD = 3


class Cancelled(Exception):
    pass


class JobAbort(Exception):
    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status = status


@dataclass
class Obj:
    path: str                       # display path (no \\?\ prefix)
    kind: str = "file"              # file | dir | ads
    source_index: int = 0
    parent: str | None = None       # ads: host path
    stream: str | None = None       # ads: stream name
    size_hint: int = 0
    rec: dict = field(default_factory=dict)
    handle: int | None = None
    inode: int | None = None        # direct read: TSK address / MFT record
    seq: int | None = None
    item: object = None             # rawsource.RawItem from the direct listing
    reader: object = None           # direct read: object with read_into()/close()
    list_after: bool = False        # Windows listing: list the folder after its own times are recorded


class Budget:
    """Bytes of source data in flight (read but not yet written)."""

    def __init__(self, limit: int):
        self.limit = limit
        self.used = 0
        self.cv = threading.Condition()

    def acquire(self, n: int, cancel: threading.Event) -> int:
        with self.cv:
            while True:
                m = min(n, self.limit)
                if self.used + m <= self.limit or self.used <= 0:
                    break
                if cancel.is_set():
                    raise Cancelled()
                self.cv.wait(0.2)
            self.used += m
        return m

    def try_acquire(self, n: int, wait: float = 0.0) -> int | None:
        end = time.monotonic() + wait
        with self.cv:
            while True:
                m = min(n, self.limit)
                if self.used + m <= self.limit or self.used <= 0:
                    self.used += m
                    return m
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self.cv.wait(left)

    def set_limit(self, n: int) -> None:
        with self.cv:
            self.limit = int(n)
            self.cv.notify_all()

    def release(self, n: int) -> None:
        with self.cv:
            self.used -= n
            self.cv.notify_all()


class MemoryGovernor:
    """Automatic memory limit: follows what the read stage can hold, grows when it keeps hitting the limit,
    never exceeds what the OS can spare (re-measured every tick)."""
    TICK, GROW, HIGH, TICKS, SPARE = 2.0, 1.5, 0.9, 3, 64 << 20

    def __init__(self, acq: "LogicalAcquisition", ram=None, clock=time.monotonic):
        self.acq, self.clock, self.ram = acq, clock, ram or _ram
        self.growth, self.high, self.bound = 1.0, 0, False
        self.history: list[dict] = []
        self.t0 = self.last = clock()
        self.write_busy = acq.busy["write"]
        self.ceiling = 1 << 30
        self.text = tr("RAM 情報を取得できないため上限 1,024 MiB")
        self._ceiling()
        self.limit = self._target()
        acq.budget.set_limit(self.limit)

    def _ceiling(self) -> int:
        r = self.ram()
        if r is not None:
            total, avail = r
            self.ceiling, reserve = memory_ceiling(total, avail, self.acq.budget.used)
            self.text = tr("搭載 {total:.1f} GiB・空き {avail:.1f} GiB、OS 用に {reserve:.1f} GiB を残し上限 {limit:,} MiB",
                           total=total / 2**30, avail=avail / 2**30, reserve=reserve / 2**30,
                           limit=max(self.ceiling, AUTO_FLOOR) >> 20)
        return self.ceiling

    def demand(self) -> int:
        a = self.acq
        w = a.writer
        bevy = w.chunk_size * w.cps if w is not None else 32 << 20
        return a.pools["read"].limit * bevy * LOOKAHEAD + a.read_q_limit * a.read_block + self.SPARE

    def _target(self) -> int:
        self.bound = self.demand() * self.growth > self.ceiling
        return int(min(max(self.demand() * self.growth, AUTO_FLOOR), max(self.ceiling, AUTO_FLOOR)))

    def tick(self) -> None:
        now = self.clock()
        dt = now - self.last
        if dt < self.TICK:
            return
        self.last = now
        a, b = self.acq, self.acq.budget
        wb = a.busy["write"]
        write_bound = (wb - self.write_busy) / dt >= 0.85
        self.write_busy = wb
        self.high = self.high + 1 if b.used / max(1, b.limit) >= self.HIGH and not write_bound else 0
        was_bound = self.bound
        self._ceiling()
        grew = False
        if self.high >= self.TICKS:
            self.high = 0
            if self.demand() * self.growth < max(self.ceiling, AUTO_FLOOR):
                self.growth *= self.GROW
                grew = True
        old, new = b.limit, self._target()
        if new == old or (not grew and abs(new - old) < max(old // 10, 16 << 20)):
            return
        reason = (tr("上限付近で待ちが続いたため拡大") if grew and new > old else
                  tr("空きメモリが減ったため縮小") if new < old and self.bound else
                  tr("空きメモリが増えたため拡大") if new > old and was_bound else tr("読込ワーカー・読込単位に合わせて"))
        b.set_limit(new)
        self.limit = new
        self.history.append({"elapsed": round(now - self.t0, 1), "before": old, "after": new, "reason": reason})
        self.acq.log(tr("メモリ上限（自動）: {old:,} MiB → {new:,} MiB（{reason}）", old=old >> 20, new=new >> 20, reason=reason))


def _ram():
    try:
        import psutil
        vm = psutil.virtual_memory()
        return vm.total, vm.available
    except Exception:
        return None


class Pool:
    """``size`` threads, of which only ``limit`` run at a time (the rest wait)."""

    def __init__(self, name: str, size: int, limit: int, target):
        self.name, self.size, self.limit = name, size, max(1, min(limit, size))
        self.cv = threading.Condition()
        self.busy = 0.0
        self.threads = [threading.Thread(target=self._loop, args=(i, target), name=f"{name}-{i}", daemon=True)
                        for i in range(size)]

    def start(self):
        for t in self.threads:
            t.start()

    def set_limit(self, n: int) -> None:
        with self.cv:
            self.limit = max(1, min(int(n), self.size))
            self.cv.notify_all()

    def gate(self, slot: int, stop: threading.Event) -> bool:
        with self.cv:
            while slot >= self.limit and not stop.is_set():
                self.cv.wait(0.5)
        return not stop.is_set()

    def _loop(self, slot, target):
        target(self, slot)

    def join(self):
        for t in self.threads:
            t.join()


class SizeStats:
    """File-size composition: counts, bytes, log2 histogram for the median."""

    def __init__(self):
        self.files = self.dirs = self.bytes = self.ads = self.small = self.huge = self.reparse = 0
        self.hist = [0] * 64
        self.lock = threading.Lock()

    def add_file(self, size: int) -> None:
        with self.lock:
            self.files += 1
            self.bytes += size
            self.hist[max(0, size.bit_length())] += 1
            self.small += size < SMALL
            self.huge += size >= HUGE

    def median(self) -> int | None:
        with self.lock:
            n, half, acc = self.files, self.files / 2, 0
            if not n:
                return None
            for b, c in enumerate(self.hist):
                acc += c
                if acc >= half:
                    return (1 << b) - 1 if b else 0
        return None

    def to_dict(self) -> dict:
        med = self.median()
        with self.lock:
            f = self.files or 1
            return {"files": self.files, "dirs": self.dirs, "bytes": self.bytes, "ads": self.ads,
                    "reparse": self.reparse, "average": self.bytes // f if self.files else None,
                    "median_approx": med, "small_ratio": round(self.small / f, 4),
                    "huge_ratio": round(self.huge / f, 4)}


def _release(o: "Obj") -> None:
    k.close(o.handle)
    o.handle = None
    if o.reader is not None:
        try:
            o.reader.close()
        except Exception:
            pass


def classify_error(e: BaseException) -> str:
    code = getattr(e, "winerror", None)
    if code in DISCONNECT_ERRORS:
        return "SOURCE_DISCONNECTED"
    if code in (5,):
        return "ACCESS_DENIED"
    if code in (1314, 1307):
        return "PRIVILEGE"
    if code in (32, 33):
        return "SHARING_VIOLATION"
    if code in (2, 3):
        return "NOT_FOUND"
    return "READ_ERROR"


class _Ticket:
    def __init__(self, n: int):
        self.left, self.lock, self.ev = n, threading.Lock(), threading.Event()
        if n <= 0:
            self.ev.set()

    def done(self) -> None:
        with self.lock:
            self.left -= 1
            if self.left <= 0:
                self.ev.set()


class _Hashers:
    """One thread per hash algorithm for a large file; each sees the bevies in order (hashlib releases the GIL)."""

    def __init__(self, acq: "LogicalAcquisition", hs: dict):
        self.acq, self.dead, self.err = acq, threading.Event(), None
        self.qs = [queue.Queue(LOOKAHEAD + 2) for _ in hs]
        self.threads = [threading.Thread(target=self._run, args=(x, q, i == 0), name=f"hash-{n}", daemon=True)
                        for i, ((n, x), q) in enumerate(zip(hs.items(), self.qs))]
        for t in self.threads:
            t.start()

    def _run(self, x, q: queue.Queue, count: bool) -> None:
        while not self.dead.is_set():
            try:
                item = q.get(timeout=0.2)
            except queue.Empty:
                continue
            if item is None:
                return
            data, ticket = item
            t = time.perf_counter()
            try:
                x.update(data)
            except BaseException as e:
                self.err = e
            self.acq._add_busy("hash", time.perf_counter() - t, len(data) if count else 0)
            ticket.done()

    def _put(self, q: queue.Queue, item) -> None:
        while True:
            try:
                q.put(item, timeout=0.2)
                return
            except queue.Full:
                self.acq._check()

    def feed(self, data: memoryview) -> _Ticket:
        ticket = _Ticket(len(self.qs))
        for q in self.qs:
            self._put(q, (data, ticket))
        return ticket

    def finish(self) -> None:
        for q in self.qs:
            self._put(q, None)
        for t in self.threads:
            t.join()
        if self.err:
            raise self.err

    def abort(self) -> None:
        self.dead.set()
        for t in self.threads:
            t.join(5)


class LogicalAcquisition:
    def __init__(self, sources: list[str], writer: Aff4LWriter, *, hashes=("md5", "sha256"),
                 start: dict | None = None, maximum: dict | None = None, buffer_mb: int = 1024,
                 auto_tune: bool = True, log=None, cancel: threading.Event | None = None, profile=LOGICAL,
                 read_block: int = 1 << 20, memory_auto: bool = False, raw: list | None = None,
                 scratch: str | None = None):
        self.sources = sources
        self.vol_of = list(raw) if raw else [None] * len(sources)
        self.raw = list(self.vol_of)
        self.scratch = scratch
        self.phase1: list[dict] = []
        self.temp_files: list[str] = []
        self.pending_dirs = 0
        self.writer = writer
        self.hash_names = tuple(h for h in ("md5", "sha1", "sha256") if h in hashes)
        self.cancel = cancel or threading.Event()
        self.log = log or (lambda m: None)
        self.stop = threading.Event()
        start = dict(start or {})
        mx = {"enumerate": 8, "metadata": 16, "read": 16, "compress": max(1, os.cpu_count() or 4)}
        mx.update(maximum or {})
        self.max = mx
        self.budget_bytes, self.budget_text = memory_budget(buffer_mb)
        self.budget = Budget(self.budget_bytes)
        self.read_block = read_block
        self.read_q_limit = start.get("queue_depth", 64)
        self.auto_tune = auto_tune
        self.profile = profile
        self.stats = SizeStats()
        self.done_stats = {"files": 0, "bytes": 0, "objects": 0, "dirs": 0, "failed": 0, "changed": 0,
                           "not_read": 0, "ads": 0}
        self.busy = {"enumerate": 0.0, "metadata": 0.0, "read": 0.0, "hash": 0.0, "compress": 0.0, "write": 0.0}
        self.moved = {"read": 0, "hash": 0, "compress": 0, "write": 0, "metadata": 0}
        self.lock = threading.Lock()
        self.entries: list[dict] = []
        self.errors: list[str] = []
        self.enum_failures: dict[str, tuple[str, str, str, int]] = {}
        self.abort: JobAbort | None = None
        self.enum_done = threading.Event()
        self.dir_q: deque = deque()
        self.dir_cv = threading.Condition()
        self.dir_active = 0
        self.meta_q: queue.Queue = queue.Queue()
        self.meta_pending = 0
        self.read_q: queue.Queue = queue.Queue()
        self.write_q: queue.Queue = queue.Queue()
        self.compress_waiting = 0
        self.reading = 0
        self.seen: set[str] = set()
        self.t0 = time.monotonic()
        self.eta = EtaEstimator()
        self.tuner: AutoPerformanceController | None = None
        self.backup_priv = fi.enable_privilege("SeBackupPrivilege")
        self.sacl = fi.enable_privilege("SeSecurityPrivilege")
        self.pools = {
            "enumerate": Pool("enumerate", mx["enumerate"], start.get("enumerate", 2), self._enum_worker),
            "metadata": Pool("metadata", mx["metadata"], start.get("metadata", 4), self._meta_worker),
            "read": Pool("read", mx["read"], start.get("read", 4), self._read_worker),
            "compress": Pool("compress", mx["compress"], start.get("compress", 4), self._compress_worker),
        }
        self.compress_q: queue.Queue = queue.Queue()
        self.governor: MemoryGovernor | None = None
        if memory_auto:
            self.governor = MemoryGovernor(self)
            self.budget_bytes = self.budget.limit
            self.budget_text = tr("自動（開始 {start:,} MiB・上限 {limit:,} MiB。{text}。取得中に読込量と空きメモリに合わせて変更）",
                                  start=self.budget.limit >> 20, limit=max(self.governor.ceiling, AUTO_FLOOR) >> 20,
                                  text=self.governor.text)

    # ================================================================ helpers
    def _check(self):
        if self.cancel.is_set():
            raise Cancelled()
        if self.abort:
            raise self.abort

    def _fatal(self, status: str, message: str) -> None:
        with self.lock:
            if self.abort is None:
                self.abort = JobAbort(status, message)
                self.log(message)
        self.cancel.set()

    def _add_busy(self, stage: str, dt: float, n: int = 0) -> None:
        with self.lock:
            self.busy[stage] += dt
            if stage in self.moved:
                self.moved[stage] += n

    def _finish(self, rec: dict) -> None:
        with self.lock:
            self.entries.append(rec)
            d = self.done_stats
            d["objects"] += 1
            if rec["type"] == "directory":
                d["dirs"] += 1
            elif rec["type"] == "ads":
                d["ads"] += 1
            else:
                d["files"] += 1
            if rec["status"] in ("FAILED",):
                d["failed"] += 1
            if rec["status"] == "CHANGED_DURING_READ":
                d["changed"] += 1
            if rec["status"] == "NOT_READ":
                d["not_read"] += 1

    # ================================================================ enumeration
    def _push_meta(self, obj: Obj) -> None:
        with self.dir_cv:
            self.meta_pending += 1
        self.meta_q.put(obj)

    def _seed(self) -> None:
        roots = [os.path.normcase(os.path.abspath(s)) for s in self.sources]
        for i, src in enumerate(self.sources):
            p = os.path.abspath(src)
            key = roots[i]
            inside = any(key != r and key.startswith(r.rstrip(os.sep) + os.sep) for r in roots)
            if key in self.seen or inside:
                self.log(tr("取得元の重複を除外しました（他の取得元に含まれます）: {p}", p=p))
                continue
            self.seen.add(key)
            vol = self.raw[i]
            if vol is not None:
                try:
                    item = vol.lookup(p)
                    if item.is_link:
                        raise rs.RawError(tr("取得元そのものがリンク・リパースポイントです"))
                except rs.RawError as e:
                    self.log(tr("取得元をディスク上でたどれないため、Windows 経由で読み取ります: {p}（{e}）", p=p, e=e))
                    self.raw[i] = vol = None
            if vol is not None:
                if item.is_dir:
                    with self.stats.lock:
                        self.stats.dirs += 1
                    with self.dir_cv:
                        self.dir_q.append((p, i, item.inode))
                        self.dir_cv.notify()
                else:
                    self.stats.add_file(item.size or 0)
                self._push_meta(Obj(p, "dir" if item.is_dir else "file", i, inode=item.inode, seq=item.seq, item=item))
                continue
            try:
                st = os.stat(fi.long_path(p), follow_symlinks=False)
                is_dir = bool(getattr(st, "st_file_attributes", 0) & fi.FILE_ATTRIBUTE_DIRECTORY)
                size = st.st_size
            except OSError:
                is_dir, size = False, 0
            link = fi.is_link(p)
            if link:
                self.log(tr("取得元そのものがリンク（シンボリックリンク・ジャンクション）です。リンク先はたどらず、リンクの情報だけを記録します: {p}",
                            p=p))
            later = is_dir and not link
            if is_dir:
                with self.stats.lock:
                    self.stats.dirs += 1
            else:
                self.stats.add_file(size)
            if later:
                with self.dir_cv:
                    self.pending_dirs += 1
            self._push_meta(Obj(p, "dir" if is_dir else "file", i, list_after=later))

    def _enum_worker(self, pool: Pool, slot: int) -> None:
        while True:
            if not pool.gate(slot, self.stop):
                return
            with self.dir_cv:
                while not self.dir_q and (self.dir_active > 0 or self.pending_dirs > 0) and not self.stop.is_set():
                    self.dir_cv.wait(0.2)
                if self.stop.is_set():
                    return
                if not self.dir_q:
                    self.enum_done.set()
                    self.dir_cv.notify_all()
                    return
                d, si, inode = self.dir_q.popleft()
                self.dir_active += 1
            t = time.perf_counter()
            try:
                if inode is None:
                    self._scan_dir(d, si)
                else:
                    self._scan_dir_raw(d, si, inode)
            finally:
                self._add_busy("enumerate", time.perf_counter() - t)
                with self.dir_cv:
                    self.dir_active -= 1
                    self.dir_cv.notify_all()

    def _scan_dir(self, d: str, si: int) -> None:
        # back-pressure: keep at most ~200k discovered-but-unprocessed objects in memory
        while self.meta_pending > 200_000 and not self.stop.is_set():
            time.sleep(0.05)
        try:
            with os.scandir(fi.long_path(d)) as it:
                for e in it:
                    p = os.path.join(d, e.name)
                    try:
                        st = e.stat(follow_symlinks=False)
                        attrs, fsize = st.st_file_attributes, st.st_size
                        is_dir = e.is_dir(follow_symlinks=False)
                    except OSError:
                        attrs, fsize, is_dir = 0, 0, False
                    if is_dir:
                        with self.stats.lock:
                            self.stats.dirs += 1
                    else:
                        self.stats.add_file(fsize)
                    later = is_dir and not attrs & fi.FILE_ATTRIBUTE_REPARSE_POINT
                    if later:
                        with self.dir_cv:
                            self.pending_dirs += 1
                    self._push_meta(Obj(p, "dir" if is_dir else "file", si, list_after=later))
        except OSError as e:
            self._enum_failed(d, si, e)

    def _enum_failed(self, d: str, si: int, e: BaseException) -> None:
        self.errors.append(tr("フォルダを列挙できません: {d}: {e}", d=d, e=e))
        with self.lock:
            self.enum_failures[os.path.normcase(os.path.abspath(d))] = (tr("列挙失敗: {e}", e=e), classify_error(e), d, si)

    def _scan_dir_raw(self, d: str, si: int, inode: int) -> None:
        while self.meta_pending > 200_000 and not self.stop.is_set():
            time.sleep(0.05)
        try:
            items = self.raw[si].list_dir(inode)
        except rs.RawError as e:
            self._enum_failed(d, si, e)
            return
        for it in items:
            p = os.path.join(d, it.name)
            if it.is_dir:
                with self.stats.lock:
                    self.stats.dirs += 1
                if not it.is_link:
                    with self.dir_cv:
                        self.dir_q.append((p, si, it.inode))
                        self.dir_cv.notify()
            else:
                self.stats.add_file(it.size or 0)
            self._push_meta(Obj(p, "dir" if it.is_dir else "file", si, inode=it.inode, seq=it.seq, item=it))

    def _merge_enum_failures(self) -> None:
        """One entry per folder: the listing failure joins the folder's own record (or becomes it if there is none)."""
        with self.lock:
            dirs = {os.path.normcase(os.path.abspath(e["original_path"])): e for e in self.entries if e["type"] == "directory"}
            for key, (err, cls, path, si) in self.enum_failures.items():
                rec = dirs.get(key)
                if rec is None:
                    rec = self._base_rec(Obj(path, "dir", si)) | {"status": "FAILED", "error": err, "error_class": cls}
                    self.entries.append(rec)
                elif rec["status"] == "FAILED":
                    rec["error"] = tr("{a} ／ {b}", a=rec['error'], b=err)
                else:
                    rec.update(status="FAILED", error=err, error_class=cls)
                    self.done_stats["failed"] += 1
                rec["unavailable"]["listing"] = err

    # ================================================================ metadata
    def _base_rec(self, o: Obj) -> dict:
        return {"original_path": o.path if o.kind != "ads" else f"{o.parent}:{o.stream}",
                "type": {"file": "file", "dir": "directory", "ads": "ads"}[o.kind],
                "source_index": o.source_index, "stored_path": None, "size": None, "hashes": {},
                "created": None, "modified": None, "accessed": None, "changed": None,
                "attributes": None, "attribute_names": [], "owner": None, "owner_sid": None, "group_sid": None,
                "sddl": None, "ads": [], "reparse": None, "file_id": None, "links": None,
                "status": "PENDING", "error": None, "unavailable": {},
                "acquisition_method": None, "acquired_at": None,
                "read_via": None, "read_note": None, "mft_record": None,
                "disk_created": None, "disk_modified": None, "disk_accessed": None, "disk_changed": None,
                "fn_created": None, "fn_modified": None, "fn_accessed": None, "fn_changed": None, "disk_note": None}

    def _meta_worker(self, pool: Pool, slot: int) -> None:
        while True:
            if not pool.gate(slot, self.stop):
                return
            try:
                o = self.meta_q.get(timeout=0.2)
            except queue.Empty:
                if self.enum_done.is_set() and self.meta_pending <= 0:
                    return
                if self.stop.is_set():
                    return
                continue
            t = time.perf_counter()
            try:
                self._metadata(o)
            except (Cancelled, JobAbort):
                pass
            except Exception as e:
                rec = o.rec or self._base_rec(o)
                rec.update(status="FAILED", error=tr("内部エラー: {t}: {e}", t=type(e).__name__, e=e), error_class="INTERNAL")
                self._finish(rec)
            finally:
                self._add_busy("metadata", time.perf_counter() - t, 1)
                with self.dir_cv:
                    if o.list_after:
                        self.dir_q.append((o.path, o.source_index, None))
                        self.pending_dirs -= 1
                        self.dir_cv.notify_all()
                    self.meta_pending -= 1

    def _metadata(self, o: Obj) -> None:
        rec = o.rec = self._base_rec(o)
        rec["acquired_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        raw = self.raw[o.source_index] if o.inode is not None else None
        want_data = o.kind == "file" and raw is None
        h = None
        try:
            try:
                h = fi.open_object(o.path, want_data=want_data, want_sacl=self.sacl)
            except OSError as e:
                if self.sacl and getattr(e, "winerror", 0) in (5, 1314):
                    h = fi.open_object(o.path, want_data=want_data, want_sacl=False)
                    rec["unavailable"]["sacl"] = str(e)
                else:
                    raise
            md = fi.handle_metadata(h)
        except OSError as e:
            k.close(h)
            cls = classify_error(e)
            if cls == "SOURCE_DISCONNECTED" and not os.path.exists(fi.long_path(self.sources[o.source_index])):
                self._fatal("SOURCE_DISCONNECTED", tr("取得元に接続できません（媒体切断の可能性）: {e}", e=e))
                return
            rec.update(status="FAILED", error=tr("開けません: {e}", e=e), error_class=cls)
            self._finish(rec)
            return
        rec.update(size=md["size"] if o.kind != "dir" else None, attributes=md["attributes"],
                   attribute_names=fi.attribute_names(md["attributes"]), file_id=md["file_id"], links=md["links"],
                   allocation_size=md["allocation_size"], created_ft=md["created_ft"], modified_ft=md["modified_ft"],
                   accessed_ft=md["accessed_ft"], changed_ft=md["changed_ft"],
                   created=fi.filetime_iso(md["created_ft"]), modified=fi.filetime_iso(md["modified_ft"]),
                   accessed=fi.filetime_iso(md["accessed_ft"]), changed=fi.filetime_iso(md["changed_ft"]))
        rec["unavailable"].update(md.get("unavailable", {}))
        fid = rs.parse_file_id(md.get("file_id"))
        self._disk_times(o, rec, fid)
        same = raw is not None and self._same_object(o, md, fid, raw)
        encrypted = bool(md["attributes"] & fi.FILE_ATTRIBUTE_ENCRYPTED)
        sec = fi.security(h, self.sacl and "sacl" not in rec["unavailable"])
        rec.update(owner=sec.get("owner"), owner_sid=sec.get("owner_sid"), group_sid=sec.get("group_sid"),
                   sddl=sec.get("sddl"), sacl_included=sec.get("sacl", False))
        if sec.get("error"):
            rec["unavailable"]["security"] = sec["error"]
        if sec.get("owner_note"):
            rec["unavailable"]["owner_name"] = sec["owner_note"]
        is_reparse = bool(md["attributes"] & fi.FILE_ATTRIBUTE_REPARSE_POINT)
        if is_reparse:
            rec["reparse"] = fi.reparse_target(h)
            with self.stats.lock:
                self.stats.reparse += 1
        streams, serr = fi.streams(o.path) if o.kind != "ads" else ([], None)
        if serr:
            rec["unavailable"]["ads"] = serr
        rec["ads"] = [{"name": n, "size": s} for n, s in streams]
        tag = md.get("reparse_tag") or getattr(o.item, "reparse_tag", None) or 0   # WOF hides its tag from Windows
        ads_raw = same and raw.ntfs and not encrypted and tag != WOF_TAG
        for n, s in streams:
            with self.stats.lock:
                self.stats.ads += 1
            self._push_meta_ads(o, n, s, ads_raw)
        if o.kind == "dir":
            k.close(h)
            rec.update(status="METADATA_ONLY", acquisition_method=tr("メタデータのみ（フォルダ）"))
            self._finish(rec)
            return
        if is_reparse and tag not in (WOF_TAG, DEDUP_TAG):
            k.close(h)
            rec.update(status="NOT_READ", acquisition_method=tr("リンク情報のみ（リンク先はたどらない）"),
                       error=tr("リパースポイント（シンボリックリンク・ジャンクション等）のため内容は取得せず"))
            self._finish(rec)
            return
        if md["attributes"] & fi.NOT_CONTENT_SAFE:
            k.close(h)
            rec.update(status="NOT_READ", acquisition_method=tr("メタデータのみ"),
                       error=tr("クラウド上のみ・オフラインのファイル。読むとダウンロード（取得元の変更）が起きるため内容は取得せず"))
            self._finish(rec)
            return
        if encrypted:
            rec["unavailable"]["efs"] = tr("EFS 暗号化ファイル: 復号済みの内容を読み取ります（読めない場合はエラーとして記録）")
        if raw is not None:
            why = (tr("EFS 暗号化ファイル（ディスク上は暗号化されているため、Windows が復号した内容を読む）") if encrypted else
                   tr("WOF 圧縮ファイル（Windows が展開した内容を読む）") if tag == WOF_TAG else
                   tr("重複除去されたファイル（Windows が組み立てた内容を読む）") if tag == DEDUP_TAG else
                   None if same else
                   tr("ディスク上の記録が Windows の示す状態と異なる（書き出し前の変更、または一覧の後の変更）"))
            if why is None:
                o.reader = raw.open_file(o.inode, o.seq)
                rec["read_via"] = "raw"
            else:
                k.close(h)
                rec.update(read_via="windows", read_note=why)
                try:
                    h = fi.open_object(o.path, want_data=True)
                except OSError as e:
                    rec.update(status="FAILED", error=tr("Windows 経由で開けません（{why}）: {e}", why=why, e=e),
                               error_class=classify_error(e))
                    self._finish(rec)
                    return
        else:
            rec["read_via"] = "windows"
        o.handle = h
        self._put_read(o)

    def _same_object(self, o: Obj, md: dict, fid, raw) -> bool:
        """The path still names the object found by the direct listing, and the disk shows its current state."""
        it = o.item
        if it is None:
            return False
        if raw.ntfs:
            if fid is None or (fid[1], fid[2]) != (o.inode, o.seq):
                return False
            if raw.serial is not None and fid[0] != raw.serial & 0xFFFFFFFF:
                return False
            if o.kind == "file" and it.times.get("modified") != md["modified_ft"]:
                return False
        return o.kind != "file" or it.size == md["size"]

    def _disk_times(self, o: Obj, rec: dict, fid) -> None:
        vol = self.vol_of[o.source_index]
        if vol is None:
            return
        if not vol.ntfs:
            if o.item is not None:
                t = o.item.times
                rec.update(disk_created=fi.filetime_iso(t.get("created")), disk_modified=fi.filetime_iso(t.get("modified")),
                           disk_accessed=fi.filetime_iso(t.get("accessed")))
            return
        if vol.snapshot is None or fid is None:
            return
        if vol.serial is not None and fid[0] != vol.serial & 0xFFFFFFFF:
            return
        self._fill_from_snapshot(rec, vol, fid[1], fid[2])

    @staticmethod
    def _fill_from_snapshot(rec: dict, vol, num: int, seq: int | None) -> None:
        rec["mft_record"] = f"{num}" if seq is None else f"{num}-{seq}"
        r = vol.snapshot.record(num)
        if r is None:
            rec["disk_note"] = tr("取得開始時の $MFT にこのレコードはありません（取得開始後に作られた）")
        elif r["torn"]:
            rec["disk_note"] = tr("取得開始時の $MFT のこのレコードは書き込みの途中だったため、日時を読めません")
        elif not r["in_use"] or (seq is not None and r["seq"] != seq):
            rec["disk_note"] = tr("取得開始時の $MFT では別のファイルでした（取得開始後に作り直された）")
        else:
            if r["si"]:
                c, m, ch, a = r["si"]
                rec.update(disk_created=fi.filetime_iso(c), disk_modified=fi.filetime_iso(m),
                           disk_changed=fi.filetime_iso(ch), disk_accessed=fi.filetime_iso(a))
            if r["fn"]:
                c, m, ch, a = r["fn"]
                rec.update(fn_created=fi.filetime_iso(c), fn_modified=fi.filetime_iso(m),
                           fn_changed=fi.filetime_iso(ch), fn_accessed=fi.filetime_iso(a))
            else:
                rec["disk_note"] = tr("$FILE_NAME が基本レコードにありません（属性リストの先。日時は記録していません）")

    def _put_read(self, o: Obj) -> None:
        """Queue depth bounds the number of opened-but-unread objects (open handles)."""
        while self.read_q.qsize() >= self.read_q_limit:
            if self.cancel.is_set() or self.abort:
                _release(o)
                raise Cancelled()
            time.sleep(0.005)
        self.read_q.put(o)

    def _push_meta_ads(self, host: Obj, name: str, size: int, raw: bool = False) -> None:
        o = Obj(host.path, "ads", host.source_index, parent=host.path, stream=name, size_hint=size)
        rec = self._base_rec(o)
        rec.update(size=size, acquired_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                   **{key: host.rec.get(key) for key in ("created", "modified", "accessed", "changed", "mft_record",
                                                         "disk_created", "disk_modified", "disk_accessed",
                                                         "disk_changed", "fn_created", "fn_modified", "fn_accessed",
                                                         "fn_changed")})
        o.rec = rec
        if raw:
            o.reader = self.raw[host.source_index].open_file(host.inode, host.seq, stream=name)
            rec["read_via"] = "raw"
            self._put_read(o)
            return
        rec["read_via"] = "windows"
        try:
            o.handle = fi.open_stream(host.path, name)
        except OSError as e:
            rec.update(status="FAILED", error=tr("ADS を開けません: {e}", e=e), error_class=classify_error(e))
            self._finish(rec)
            return
        self._put_read(o)

    # ================================================================ read / hash
    def _read_worker(self, pool: Pool, slot: int) -> None:
        while True:
            if not pool.gate(slot, self.stop):
                return
            try:
                with self.lock:
                    o = self.read_q.get_nowait()
                    self.reading += 1
            except queue.Empty:
                if self._upstream_done() or self.stop.is_set():
                    return
                time.sleep(0.01)
                continue
            try:
                self._read_object(o)
            except (Cancelled, JobAbort):
                _release(o)
            except Exception as e:
                _release(o)
                o.rec.update(status="FAILED", error=tr("内部エラー: {t}: {e}", t=type(e).__name__, e=e),
                             error_class="INTERNAL")
                self._finish(o.rec)
            finally:
                with self.lock:
                    self.reading -= 1

    def _upstream_done(self) -> bool:
        return self.enum_done.is_set() and self.meta_pending <= 0 and self.read_q.empty()

    def _read_object(self, o: Obj) -> None:
        rec, h = o.rec, o.handle
        size = rec["size"] or 0
        hs = {n: HASHES[n]() for n in self.hash_names}
        urn, member = self.writer.image_urn(rec["original_path"])
        rec["stored_path"] = member
        stream = size > SEGMENT_MAX
        rd = o.reader.read_into if o.reader is not None else (lambda c, n: fi.read_into(h, c, n))
        try:
            if not stream:
                data, got = self._read_small(rd, size)
                t = time.perf_counter()
                for x in hs.values():
                    x.update(data)
                self._add_busy("hash", time.perf_counter() - t, got)
                if got > SEGMENT_MAX:
                    raise OSError(0, tr("読み取り中にサイズが増えました"))
                t = time.perf_counter()
                payload, method, crc = self.writer.segment_payload(data)
                self._add_busy("compress", time.perf_counter() - t, got)
                held = self.budget.acquire(max(got, 1), self.cancel)
                self.write_q.put(("member", member, payload, method, crc, got, held))
                total = got
            else:
                total = self._read_stream(rd, member, hs)
            if o.kind == "file" and h:
                after = fi.basic(h)
                size_now = fi.handle_metadata(h)["size"]
                if (after["modified_ft"], after["changed_ft"], size_now) != (rec["modified_ft"], rec["changed_ft"], size):
                    rec["status"] = "CHANGED_DURING_READ"
                    rec["error"] = tr("取得中にファイルが変更されました（取得した内容は読み取った時点のもの）: 更新 {modified} / サイズ {size}",
                                      modified=fi.filetime_iso(after['modified_ft']), size=size_now)
        except (OSError, rs.RawError) as e:
            cls = classify_error(e)
            _release(o)
            if isinstance(e, rs.RawError) and not os.path.exists(fi.long_path(self.sources[o.source_index])):
                cls = "SOURCE_DISCONNECTED"
            if cls == "SOURCE_DISCONNECTED":
                self._fatal("SOURCE_DISCONNECTED", tr("取得元の読み込み中に切断されました: {path}: {e}", path=rec['original_path'], e=e))
                return
            rec.update(status="FAILED", error=tr("読み取り失敗: {e}", e=e), error_class=cls, stored_path=None)
            self._finish(rec)
            return
        _release(o)
        rec["size"] = total
        rec["hashes"] = {n: x.hexdigest() for n, x in hs.items()}
        if rec["status"] == "PENDING":
            rec["status"] = "OK"
        member_kind = "aff4:ImageStream" if stream else "aff4:ZipSegment"
        if o.reader is not None:
            rec["acquisition_method"] = tr("{kind}（セクタ直接読み・{detail}）",
                                           kind=tr("ADS 読み取り") if o.kind == "ads" else tr("ファイル読み取り"),
                                           detail=member_kind)
        else:
            rec["acquisition_method"] = tr(
                "{kind}（{detail}）", kind=tr("ADS 読み取り") if o.kind == "ads" else tr("通常読み取り"),
                detail=(tr("バックアップ特権・") if self.backup_priv else "") + member_kind)
        self.write_q.put(("record", urn, rec, stream))

    def _read_small(self, rd, size: int) -> tuple[bytes, int]:
        """Whole content of a file expected to fit a ZIP segment (one extra byte detects growth)."""
        cap = SEGMENT_MAX + 1
        buf = bytearray(min(max(size, 0) + 1, cap))
        got = 0
        t = time.perf_counter()
        while got < cap:
            self._check()
            if got == len(buf):
                buf.extend(bytes(min(len(buf) * 2, cap) - len(buf)))
            c = (ctypes.c_char * (len(buf) - got)).from_buffer(buf, got)
            n = rd(c, len(buf) - got)
            del c
            if n == 0:
                break
            got += n
        self._add_busy("read", time.perf_counter() - t, got)
        return bytes(buf[:got]), got

    def _read_stream(self, rd, member: str, hs: dict) -> int:
        w = self.writer
        bevy_raw = w.chunk_size * w.cps
        pend: deque = deque()                # (bevy_no, held, jobs, ticket) read but not yet handed to the writer
        hashers = _Hashers(self, hs)
        bevy_no, total = 0, 0
        try:
            while True:
                self._check()
                while len(pend) >= LOOKAHEAD:
                    self._hand_off(member, pend[0])
                    pend.popleft()
                held = self.budget.try_acquire(bevy_raw)
                while held is None:          # never wait for memory while holding bevies the writer has not seen
                    self._check()
                    if pend:
                        self._hand_off(member, pend[0])
                        pend.popleft()
                        held = self.budget.try_acquire(bevy_raw, 0.05)
                    else:
                        held = self.budget.try_acquire(bevy_raw, 0.2)
                buf = bytearray(bevy_raw)
                got = 0
                t = time.perf_counter()
                try:
                    while got < bevy_raw:
                        step = min(self.read_block, bevy_raw - got)
                        c = (ctypes.c_char * step).from_buffer(buf, got)
                        n = rd(c, step)
                        del c
                        if n == 0:
                            break
                        got += n
                except BaseException:
                    self.budget.release(held)
                    raise
                self._add_busy("read", time.perf_counter() - t, got)
                if got == 0:
                    self.budget.release(held)
                    break
                data = memoryview(buf)[:got]
                try:
                    ticket = hashers.feed(data)
                    pend.append((bevy_no, held, self._compress_submit(data), ticket))
                except BaseException:
                    self.budget.release(held)
                    raise
                bevy_no += 1
                total += got
                if got < bevy_raw:
                    break
            while pend:
                self._hand_off(member, pend[0])
                pend.popleft()
            hashers.finish()
        except BaseException:
            for _no, held, jobs, _tk in pend:
                for box in jobs:
                    box[2] = True
                self.budget.release(held)
            hashers.abort()
            raise
        return total

    def _hand_off(self, member: str, item: tuple) -> None:
        """Wait for the bevy's hashing and compression, then queue its members (the budget goes with the last one)."""
        no, held, jobs, ticket = item
        while not ticket.ev.wait(0.2):
            self._check()
        chunks = self._compress_collect(jobs)
        members = self.writer.bevy_members(member, no, chunks)
        for i, (name, payload) in enumerate(members):
            self.write_q.put(("member", name, payload, 0, zlib.crc32(payload), len(payload),
                              held if i == len(members) - 1 else 0))

    def _compress_submit(self, data: memoryview) -> list:
        cs = self.writer.chunk_size
        piece = max(cs, (min(len(data), 4 << 20) // cs) * cs)
        jobs = []
        for off in range(0, len(data), piece):
            box: list = [None, threading.Event(), False]
            with self.lock:
                self.compress_waiting += 1
            self.compress_q.put((data[off:off + piece], box))
            jobs.append(box)
        return jobs

    def _compress_collect(self, jobs: list) -> list[bytes]:
        out = []
        for box in jobs:
            while not box[1].wait(0.2):
                self._check()
            if isinstance(box[0], BaseException):
                raise box[0]
            out += box[0]
        return out

    def _compress_parallel(self, data: memoryview) -> list[bytes]:
        return self._compress_collect(self._compress_submit(data))

    def _compress_worker(self, pool: Pool, slot: int) -> None:
        while True:
            if not pool.gate(slot, self.stop):
                return
            try:
                data, box = self.compress_q.get(timeout=0.2)
            except queue.Empty:
                if self.stop.is_set():
                    return
                continue
            t = time.perf_counter()
            try:
                box[0] = [] if box[2] else self.writer.compress_chunks(data)
            except BaseException as e:
                box[0] = e
            self._add_busy("compress", time.perf_counter() - t, len(data))
            with self.lock:
                self.compress_waiting -= 1
            box[1].set()

    # ================================================================ writer
    def _writer_loop(self) -> None:
        while True:
            item = self.write_q.get()
            if item is None:
                return
            try:
                if item[0] == "member":
                    _t, name, payload, method, crc, usize, held = item
                    try:
                        if self.abort is None:
                            t = time.perf_counter()
                            self.writer.write_member(name, payload, method, crc, usize)
                            self._add_busy("write", time.perf_counter() - t, len(payload))
                    finally:
                        if held:
                            self.budget.release(held)
                else:
                    _t, urn, rec, stream = item
                    if self.abort is None:
                        self.writer.add_record(urn, rec, stream)
                        self._finish(rec)
            except OSError as e:
                code = getattr(e, "winerror", None) or getattr(e, "errno", None)
                status = DEST_ERRORS.get(code, "DEST_ERROR")
                self._fatal(status, tr("保存先への書き込みに失敗しました（{status}）: {e}", status=status, e=e))

    # ================================================================ progress / tuning
    def counters(self):
        with self.lock:
            files = self.done_stats["objects"]
            nbytes = self.moved["read"]
        total = self.stats.files + self.stats.dirs + self.stats.ads if self.enum_done.is_set() else None
        return files, nbytes, total

    def health(self) -> dict:
        now = time.perf_counter()
        with self.lock:
            busy = dict(self.busy)
        prev = getattr(self, "_hprev", None)
        self._hprev = (now, busy)
        rl = self.pools["read"].limit
        h = {"read_queue": min(1.0, self.read_q.qsize() / max(1, self.read_q_limit)),
             "metadata_queue": min(1.0, self.meta_pending / 1000),
             "write_queue": self.budget.used / max(1, self.budget.limit),
             "compress_queue": min(1.0, self.compress_waiting / max(1, self.pools["compress"].limit * 2)),
             "enumerating": not self.enum_done.is_set()}
        if prev:
            dt = max(now - prev[0], 1e-3)
            u = {s: (busy[s] - prev[1][s]) / dt for s in busy}
            h["read_util"] = min(1.0, u["read"] / rl)
            h["metadata_util"] = min(1.0, u["metadata"] / self.pools["metadata"].limit)
            h["enumerate_util"] = min(1.0, u["enumerate"] / self.pools["enumerate"].limit)
            h["write_util"] = min(1.0, u["write"])
        return h

    def set_queue_depth(self, n: int) -> None:
        self.read_q_limit = max(1, int(n))

    def set_read_block(self, kib: int) -> None:
        self.read_block = max(64, int(kib)) << 10

    def knobs(self) -> list[Knob]:
        p = self.pools
        ks = [Knob("read_workers", tr("ファイル読込ワーカー"), lambda: p["read"].limit, p["read"].set_limit,
                   1, p["read"].size, role="read"),
              Knob("metadata_workers", tr("メタデータワーカー"), lambda: p["metadata"].limit, p["metadata"].set_limit,
                   1, p["metadata"].size, role="metadata"),
              Knob("enumerate_workers", tr("フォルダ列挙ワーカー"), lambda: p["enumerate"].limit, p["enumerate"].set_limit,
                   1, p["enumerate"].size, role="enumerate"),
              Knob("compress_workers", tr("圧縮ワーカー"), lambda: p["compress"].limit, p["compress"].set_limit,
                   1, p["compress"].size, role="cpu"),
              Knob("read_block_kib", tr("読込バッファ(KiB)"), lambda: self.read_block >> 10, self.set_read_block,
                   256, 8192, ladder=(256, 512, 1024, 2048, 4096, 8192), role="buffer")]
        return ks

    def snapshot(self) -> dict:
        now = time.monotonic()
        files, nbytes, total = self.counters()
        comp = self.stats.to_dict()
        with self.lock:
            done = dict(self.done_stats)
            busy = dict(self.busy)
            moved = dict(self.moved)
        est = self.eta.update(now, files, nbytes, comp["files"] + comp["dirs"] + comp["ads"], comp["bytes"])
        el = now - self.t0
        snap = {"elapsed": el, "discovered": comp, "done": done, "bytes_read": nbytes,
                "bytes_out": self.writer.bytes_out, "enumeration_complete": self.enum_done.is_set(),
                "workers": {n: p.limit for n, p in self.pools.items()},
                "read_block": self.read_block, "memory_budget": self.budget.limit, "memory_used": self.budget.used,
                "queues": {"metadata": self.meta_pending, "read": self.read_q.qsize(), "write": self.write_q.qsize(),
                           "compress": self.compress_waiting},
                "stage_busy": {s: round(v, 3) for s, v in busy.items()},
                "stage_bytes": moved,
                "eta_seconds": est.seconds, "eta_low": est.low, "eta_high": est.high,
                "eta_rough": est.rough, "eta_lower_bound": est.lower_bound,
                "eta_provisional": not self.enum_done.is_set(),
                "files_per_second": est.files_per_second, "bytes_per_second": est.bytes_per_second}
        if self.tuner:
            snap["autotune"] = self.tuner.status()
        return snap

    # ================================================================ run
    # ================================================================ start-of-acquisition record ($MFT etc.)
    def _phase1(self) -> None:
        if not self.scratch:
            return
        done: set[int] = set()
        for si, vol in enumerate(self.vol_of):
            if vol is None or not vol.ntfs or id(vol) in done or self.cancel.is_set():
                continue
            done.add(id(vol))
            info = {"volume": vol.root, "device": vol.device, "filesystem": vol.kind,
                    "started": time.strftime("%Y-%m-%d %H:%M:%S%z")}
            self.phase1.append(info)
            tmp = f"{self.scratch}.{len(done)}.mft.tmp"
            t = time.monotonic()
            self.log(tr("取得開始時の記録として {root} の $MFT を保存しています", root=vol.root))
            try:
                size = rs.copy_mft(vol, fi.long_path(tmp), self.cancel)
                self.temp_files.append(tmp)
                vol.snapshot = rs.MftSnapshot(fi.long_path(tmp), vol.record_size)
            except (rs.RawError, OSError) as e:
                if os.path.exists(fi.long_path(tmp)) and tmp not in self.temp_files:
                    self.temp_files.append(tmp)
                if self.cancel.is_set():
                    return
                info["error"] = str(e)
                self.log(tr("$MFT を保存できませんでした（{root}）: {e}。ファイルごとの取得開始時の日時は記録できません",
                            root=vol.root, e=e))
                continue
            info.update(mft_size=size, seconds=round(time.monotonic() - t, 1), record_size=vol.record_size)
            self.log(tr("$MFT を保存しました: {root}（{size:,} バイト、{sec:.1f} 秒）", root=vol.root, size=size,
                        sec=info["seconds"]))
            self._queue_system(vol, si, tmp, info)

    def _queue_system(self, vol, si: int, tmp: str, info: dict) -> None:
        root = vol.root.rstrip("\\") + "\\"
        note = tr("取得開始時の記録（セクタ直接読み）")
        items = [(root + "$MFT", 0, rs.FileReader(fi.long_path(tmp)), info["mft_size"], None, 0)]
        for name, num in (("$LogFile", 2),):
            try:
                it = vol.lookup(root + name)
                items.append((root + name, num, vol.open_file(num, None), it.size or 0, None, 0))
            except rs.RawError as e:
                self.log(tr("{name} を読み取れません: {e}", name=name, e=e))
        try:
            uj = vol.lookup(root + "$Extend\\$UsnJrnl")
            jsize, skip = vol.stream_layout(uj.inode, "$J")
            items.append((root + "$Extend\\$UsnJrnl", uj.inode, vol.open_file(uj.inode, None, "$J", skip),
                          jsize - skip, "$J", skip))
            info["usn_size"], info["usn_skipped"] = jsize, skip
        except rs.RawError as e:
            info["usn_error"] = str(e)
            self.log(tr("変更記録 $UsnJrnl:$J はありません（または読み取れません）: {e}", e=e))
        for path, num, reader, size, stream, skip in items:
            o = Obj(path, "ads" if stream else "file", si, parent=path if stream else None, stream=stream, reader=reader)
            rec = self._base_rec(o)
            rec.update(size=size, read_via="raw", acquired_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                       attributes=0, read_note=note)
            self._fill_from_snapshot(rec, vol, num, None)
            if skip:
                rec["read_note"] = tr("{note}。先頭 {skip:,} バイトはスパース（データなし）のため格納せず、{skip:,} バイト目以降を格納",
                                      note=note, skip=skip)
                rec["stream_offset"] = skip
            o.rec = rec
            self.stats.add_file(size)
            self._put_read(o)

    def run(self, progress=None) -> dict:
        wt = threading.Thread(target=self._writer_loop, name="aff4l-writer", daemon=True)
        wt.start()
        try:
            self._phase1()
        except Cancelled:
            pass
        self._seed()
        for p in self.pools.values():
            p.start()
        if self.auto_tune:
            mon = ResourceMonitor(lambda: self.budget.limit, lambda: self.budget.used)
            self.tuner = AutoPerformanceController(self, self.knobs(), self.profile, mon, self.log)
            self.tuner.start()
        try:
            while True:
                self.pools["read"].threads[0].join(0.5)
                if self.governor:
                    try:
                        self.governor.tick()
                    except Exception:
                        pass
                if progress:
                    try:
                        progress(self.snapshot())
                    except Exception:
                        pass
                if self.cancel.is_set():
                    break
                if self._upstream_done() and self.reading == 0:
                    break
        finally:
            self.stop.set()
            if self.tuner:
                self.tuner.stop()
            for p in self.pools.values():
                p.join()
            while True:                      # handles of objects that were never read
                try:
                    o = self.read_q.get_nowait()
                except queue.Empty:
                    break
                _release(o)
            self.write_q.put(None)
            wt.join()
            for v in {id(v): v for v in self.vol_of if v is not None}.values():
                if v.snapshot is not None:
                    v.snapshot.close()
            for tmp in self.temp_files:
                try:
                    os.remove(fi.long_path(tmp))
                except OSError as e:
                    self.log(tr("一時ファイルを削除できません: {p}: {e}", p=tmp, e=e))
        self._merge_enum_failures()
        if progress:
            progress(self.snapshot())
        return {"cancelled": self.cancel.is_set() and self.abort is None, "abort": self.abort}

