"""Acquisition pipeline.

reader thread (overlapped ReadFile, queue depth N)
    -> one hash thread per algorithm (consumes blocks in source order)
    -> compression thread pool (zlib/lz4/snappy release the GIL)
    -> writer thread (consumes compressed blocks strictly in source order)

Memory is bounded by a fixed pool of page-aligned buffers; when every buffer is
in flight the reader blocks (back-pressure).
"""
from __future__ import annotations

import collections
import hashlib
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import wait as wait_futures
from dataclasses import dataclass, field

from ..i18n import tr
from ..winapi import kernel as k
from .reader import Cancelled, DISCONNECT_ERRORS, ERROR_NAMES, Source, SourceDisconnected, _Slot

HASH_FACTORIES = {"md5": hashlib.md5, "sha1": hashlib.sha1, "sha256": hashlib.sha256}


def settle(fut) -> None:
    """Before a block's buffer goes back to the pool: a compression not started yet is cancelled, one running is waited
    for (C compressors read the buffer with the GIL released)."""
    if not fut.cancel():
        wait_futures([fut])


class Block:
    __slots__ = ("index", "offset", "length", "buf", "bad", "_refs", "_lock", "_pool")

    def __init__(self, index, offset, length, buf, pool):
        self.index, self.offset, self.length, self.buf = index, offset, length, buf
        self.bad: list[tuple[int, int]] = []
        self._refs = 0
        self._lock = threading.Lock()
        self._pool = pool

    @property
    def data(self) -> memoryview:
        return self.buf.view(self.length)

    def retain(self, n: int) -> None:
        self._refs = n

    def release(self) -> None:
        with self._lock:
            self._refs -= 1
            last = self._refs == 0
        if last:
            self._pool.put(self.buf)


@dataclass
class StageStats:
    busy: float = 0.0
    bytes: int = 0

    def add(self, dt: float, n: int) -> None:
        self.busy += dt
        self.bytes += n


@dataclass
class PipelineConfig:
    block_size: int = 4 << 20
    queue_depth: int = 8
    workers: int = 4
    buffer_mb: int = 512
    hashes: tuple = ("md5", "sha256")
    auto_tune: bool = False
    max_workers: int = 0
    max_queue_depth: int = 0


@dataclass
class PipelineResult:
    bytes_read: int = 0
    bytes_written: int = 0
    elapsed: float = 0.0
    hashes: dict = field(default_factory=dict)
    stages: dict = field(default_factory=dict)
    completed: bool = False
    status: str = "INCOMPLETE"
    message: str = ""
    acquired_ranges: list = field(default_factory=list)
    autotune: dict | None = None


class Pipeline:
    def __init__(self, source: Source, writer, cfg: PipelineConfig, progress=None, cancel: threading.Event | None = None,
                 log=None):
        self.src, self.writer, self.cfg = source, writer, cfg
        self.progress = progress
        self.log_cb = log
        self.cancel = cancel or threading.Event()
        source.cancel = self.cancel  # let in-flight reads be interrupted on abort
        bs = cfg.block_size
        ss = source.sector_size
        if bs % ss:
            raise ValueError("block size must be a multiple of the sector size")
        wbs = getattr(writer, "block_alignment", 0)
        if wbs and bs % wbs:
            raise ValueError(f"block size must be a multiple of the chunk size {wbs}")
        self.pool_workers = max(cfg.workers, cfg.max_workers if cfg.auto_tune else 0, 1)
        self.slot_count = max(cfg.queue_depth, cfg.max_queue_depth if cfg.auto_tune else 0, 1)
        self.workers_limit = max(1, cfg.workers)
        self.qd_limit = max(1, cfg.queue_depth)
        self._gate = threading.Condition()
        self._active = 0
        self.tuner = None
        n_bufs = max(self.slot_count + 2, (cfg.buffer_mb << 20) // bs)
        self.pool: queue.Queue = queue.Queue()
        self._buffers = [k.AlignedBuffer(bs) for _ in range(n_bufs)]
        for b in self._buffers:
            self.pool.put(b)
        self.n_bufs = n_bufs
        self.hashers = {h: HASH_FACTORIES[h]() for h in cfg.hashes}
        self.hash_q = {h: queue.Queue() for h in cfg.hashes}
        self.write_q: queue.Queue = queue.Queue()
        self.stats = {"read": StageStats(), "compress": StageStats(), "write": StageStats(),
                      **{f"hash_{h}": StageStats() for h in cfg.hashes}}
        self._lock = threading.Lock()
        self.error: BaseException | None = None
        self.bytes_read = 0
        self.bytes_hashed = {h: 0 for h in cfg.hashes}
        self.bytes_done = 0          # written (source bytes) in order
        self.bytes_out = 0           # bytes actually written to the destination
        self.t0 = 0.0

    # ------------------------------------------------------------------
    def _fail(self, e: BaseException) -> None:
        with self._lock:
            if self.error is None:
                self.error = e
        self.cancel.set()

    def _get_buffer(self):
        while True:
            if self.cancel.is_set():
                raise Cancelled()
            try:
                return self.pool.get(timeout=0.2)
            except queue.Empty:
                continue

    def _reader(self, executor: ThreadPoolExecutor) -> None:
        src, cfg = self.src, self.cfg
        size, bs = src.size, cfg.block_size
        slots = [_Slot() for _ in range(self.slot_count)]
        spare = _Slot()
        free = list(slots)
        pending: collections.deque = collections.deque()
        off, idx = 0, 0
        consumers = len(self.hash_q) + 1
        try:
            while off < size or pending:
                while len(pending) < self.qd_limit and off < size:
                    if self.cancel.is_set():
                        raise Cancelled()
                    buf = self._get_buffer()
                    n = min(bs, size - off)
                    blk = Block(idx, off, n, buf, self.pool)
                    pieces = list(src._pieces(off, n))
                    slot = free.pop()
                    t = time.perf_counter()
                    if len(pieces) == 1:
                        ext, foff, _b, _n = pieces[0]
                        err = src._start(slot, ext.handle, foff, buf.addr, n)
                        pending.append((blk, slot, ext.handle, err, False))
                    else:
                        pending.append((blk, slot, None, 0, True))
                    self.stats["read"].busy += time.perf_counter() - t
                    off += n
                    idx += 1
                blk, slot, h, err, sync = pending.popleft()
                t = time.perf_counter()
                if sync:
                    err = src.read_sync(blk.offset, blk.buf.addr, blk.length, slot)
                elif not err:
                    err, got = src._await(slot, h)
                    if not err and got != blk.length:
                        err = 38
                free.append(slot)
                if err:
                    # A read aborted by the user's cancel is a clean stop, not a bad sector.
                    if self.cancel.is_set():
                        raise Cancelled()
                    if err in DISCONNECT_ERRORS:
                        raise SourceDisconnected(err, tr("取得元が切断されました: {name} (offset {offset})", name=ERROR_NAMES.get(err, err), offset=blk.offset))
                    blk.bad = src.isolate_errors(blk.offset, blk.buf.addr, blk.length, err, spare)
                self.stats["read"].add(time.perf_counter() - t, blk.length)
                with self._lock:
                    self.bytes_read += blk.length
                blk.retain(consumers)
                for q in self.hash_q.values():
                    q.put(blk)
                self.write_q.put((blk, executor.submit(self._prepare, blk)))
        except BaseException as e:
            self._fail(e)
        finally:
            # Never release buffers the kernel may still write into.
            for blk, slot, h, err, sync in pending:
                if slot.pending and h:
                    k.CancelIoEx(h, None)
                    src._finish(slot, h)
                blk._pool.put(blk.buf)
            for q in self.hash_q.values():
                q.put(None)
            self.write_q.put(None)
            for s in slots + [spare]:
                k.close(s.event)

    def _prepare(self, blk: Block):
        with self._gate:
            while self._active >= self.workers_limit and self.error is None:
                self._gate.wait(0.2)
            self._active += 1
        try:
            if self.error is not None:
                return None
            t = time.perf_counter()
            out = self.writer.prepare(blk)
            self.stats["compress"].add(time.perf_counter() - t, blk.length)
            return out
        finally:
            with self._gate:
                self._active -= 1
                self._gate.notify_all()

    # -- auto tuning ---------------------------------------------------------
    def set_workers(self, n: int) -> None:
        with self._gate:
            self.workers_limit = max(1, min(int(n), self.pool_workers))
            self._gate.notify_all()

    def set_queue_depth(self, n: int) -> None:
        self.qd_limit = max(1, min(int(n), self.slot_count))

    def counters(self):
        return 0, self.bytes_done, None

    def health(self) -> dict:
        now = time.perf_counter()
        busy = {k_: v.busy for k_, v in self.stats.items()}
        prev = getattr(self, "_health_prev", None)
        self._health_prev = (now, busy)
        items = [it for it in list(self.write_q.queue) if it]
        waiting = sum(1 for it in items if not it[1].done())
        n = max(1, self.n_bufs)
        out = {"read_queue": len(items) / n, "compress_queue": waiting / n, "write_queue": (len(items) - waiting) / n}
        if prev:
            dt = max(now - prev[0], 1e-3)
            util = {k_: (busy[k_] - prev[1].get(k_, 0)) / dt for k_ in busy}
            out["read_util"] = min(1.0, util.get("read", 0))
            out["write_util"] = min(1.0, util.get("write", 0))
            out["compress_util"] = util.get("compress", 0) / max(1, self.workers_limit)
        return out

    def _hash_worker(self, name: str) -> None:
        h = self.hashers[name]
        st = self.stats[f"hash_{name}"]
        q = self.hash_q[name]
        while True:
            blk = q.get()
            if blk is None:
                return
            if self.error is None:
                t = time.perf_counter()
                h.update(blk.data)
                st.add(time.perf_counter() - t, blk.length)
                self.bytes_hashed[name] += blk.length
            blk.release()

    def _write_worker(self) -> None:
        st = self.stats["write"]
        while True:
            item = self.write_q.get()
            if item is None:
                return
            blk, fut = item
            try:
                if self.error is None:
                    payload = fut.result()
                    t = time.perf_counter()
                    n = self.writer.write(blk, payload)
                    st.add(time.perf_counter() - t, n)
                    with self._lock:
                        self.bytes_done += blk.length
                        self.bytes_out += n
            except BaseException as e:
                self._fail(e)
            finally:
                settle(fut)
                blk.release()

    # ------------------------------------------------------------------
    def snapshot(self) -> dict:
        now = time.perf_counter()
        el = max(now - self.t0, 1e-6)
        return {
            "elapsed": el,
            "total": self.src.size,
            "bytes_read": self.bytes_read,
            "bytes_done": self.bytes_done,
            "bytes_out": self.bytes_out,
            "hashed": dict(self.bytes_hashed),
            "buffers_in_use": self.n_bufs - self.pool.qsize(),
            "buffers_total": self.n_bufs,
            "read_errors": len(self.src.errors),
            "stage_busy": {k_: round(v.busy, 3) for k_, v in self.stats.items()},
            "workers": self.workers_limit,
            "queue_depth": self.qd_limit,
            **({"autotune": self.tuner.status()} if self.tuner else {}),
        }

    def run(self) -> PipelineResult:
        self.t0 = time.perf_counter()
        res = PipelineResult()
        with ThreadPoolExecutor(max_workers=self.pool_workers, thread_name_prefix="compress") as ex:
            threads = [threading.Thread(target=self._reader, args=(ex,), name="reader", daemon=True),
                       threading.Thread(target=self._write_worker, name="writer", daemon=True)]
            threads += [threading.Thread(target=self._hash_worker, args=(h,), name=f"hash-{h}", daemon=True)
                        for h in self.hashers]
            for t in threads:
                t.start()
            if self.cfg.auto_tune:
                self._start_tuner()
            while True:
                alive = [t for t in threads if t.is_alive()]
                if not alive:
                    break
                alive[0].join(0.5)
                if self.progress:
                    try:
                        self.progress(self.snapshot())
                    except Exception:
                        pass
                if self.cancel.is_set() and self.error is None:
                    self.error = Cancelled()
            for t in threads:
                t.join()
            if self.tuner:
                self.tuner.stop()
        res.elapsed = time.perf_counter() - self.t0
        res.bytes_read, res.bytes_written = self.bytes_read, self.bytes_out
        res.stages = {n: {"busy_s": round(s.busy, 3), "bytes": s.bytes,
                          "MBps_while_busy": round(s.bytes / s.busy / 1e6, 1) if s.busy else None,
                          "utilization": round(s.busy / res.elapsed, 3) if res.elapsed else None}
                      for n, s in self.stats.items()}
        res.acquired_ranges = [(0, self.bytes_done)] if self.bytes_done else []
        if self.tuner:
            res.autotune = {"decisions": [d.to_dict() for d in self.tuner.decisions],
                            "final": self.tuner.values(), "events": list(self.tune_events)}
        if self.error is None and self.bytes_done == self.src.size:
            res.completed = True
            res.status = "COMPLETE_WITH_ERRORS" if self.src.errors else "COMPLETE"
            res.hashes = {h: o.hexdigest() for h, o in self.hashers.items()}
        else:
            res.status = "CANCELLED" if isinstance(self.error, Cancelled) else "INCOMPLETE"
            res.message = str(self.error) if self.error else tr("未完了")
            self.error_obj = self.error
        for b in self._buffers:
            b.free()
        return res

    def _start_tuner(self) -> None:
        from ..tuning.controller import PHYSICAL, AutoPerformanceController, Knob, ResourceMonitor
        self.tune_events: list = []
        knobs = [Knob("compress_workers", tr("圧縮ワーカー数"), lambda: self.workers_limit, self.set_workers,
                      1, self.pool_workers, role="cpu"),
                 Knob("queue_depth", tr("読み込みキュー深度"), lambda: self.qd_limit, self.set_queue_depth,
                      1, self.slot_count, ladder=(1, 2, 4, 8, 16, 32, 64), role="queue")]
        # the buffer pool is fixed at start, so the memory limit is enforced by construction

        def emit(msg):
            self.tune_events.append(f"{time.strftime('%H:%M:%S')} {msg}")
            if self.log_cb:
                self.log_cb(msg)
        self.tuner = AutoPerformanceController(self, knobs, PHYSICAL, ResourceMonitor(), emit, tail_files=0)
        self.tuner.start()
