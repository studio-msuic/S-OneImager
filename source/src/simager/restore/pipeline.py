"""復元の並列化部品: 複数の入力からの先読み（順番どおりに返す）、アルゴリズムごとのハッシュスレッド、復元先への複数同時 I/O。"""
from __future__ import annotations

import collections
import queue
import threading

from ..engine.pipeline import HASH_FACTORIES
from ..i18n import tr


class OrderedReader:
    """同じ内容を別々に開いた入力（1 つ以上）から、ブロックを並行に読み、オフセット順に (offset, data) を返す。"""

    def __init__(self, inputs: list, size: int, block: int):
        self.inputs, self.size, self.block = inputs, size, block
        self.count = -(-size // block)
        self.window = len(inputs) * 2 + 2
        self.cond = threading.Condition()
        self.results: dict[int, bytes] = {}
        self.next = 0
        self.consumed = 0
        self.error: BaseException | None = None
        self.stopped = False
        self.threads = [threading.Thread(target=self._work, args=(inp,), name=f"restore-read-{i}", daemon=True)
                        for i, inp in enumerate(inputs)]
        for t in self.threads:
            t.start()

    def _work(self, inp) -> None:
        try:
            while True:
                with self.cond:
                    while not self.stopped and self.next - self.consumed >= self.window:
                        self.cond.wait(0.2)
                    if self.stopped or self.next >= self.count:
                        return
                    idx = self.next
                    self.next += 1
                off = idx * self.block
                n = min(self.block, self.size - off)
                data = inp.read(off, n)
                if len(data) != n:
                    raise OSError(tr("入力から {n} バイトを読み取れませんでした (offset={off})", n=n, off=off))
                with self.cond:
                    self.results[idx] = data
                    self.cond.notify_all()
        except BaseException as e:
            with self.cond:
                if self.error is None:
                    self.error = e
                self.stopped = True
                self.cond.notify_all()

    def __iter__(self):
        for idx in range(self.count):
            with self.cond:
                while idx not in self.results and self.error is None and not self.stopped:
                    self.cond.wait(0.2)
                if self.error is not None:
                    raise self.error
                if idx not in self.results:
                    return
                data = self.results.pop(idx)
                self.consumed = idx + 1
                self.cond.notify_all()
            yield idx * self.block, data

    def close(self) -> None:
        with self.cond:
            self.stopped = True
            self.cond.notify_all()
        for t in self.threads:
            t.join(10)


class Hashers:
    """アルゴリズムごとに 1 スレッドでハッシュを計算する（hashlib は大きなバッファで GIL を手放す）。"""

    def __init__(self, names):
        self.names = tuple(names)
        self.hashers = {n: HASH_FACTORIES[n]() for n in self.names}
        self.queues = {n: queue.Queue(maxsize=6) for n in self.names}
        self.threads = [threading.Thread(target=self._work, args=(n,), name=f"restore-hash-{n}", daemon=True)
                        for n in self.names]
        for t in self.threads:
            t.start()

    def _work(self, name: str) -> None:
        h, q = self.hashers[name], self.queues[name]
        while True:
            data = q.get()
            if data is None:
                return
            h.update(data)

    def update(self, data) -> None:
        for q in self.queues.values():
            q.put(data)

    def finish(self) -> dict:
        for q in self.queues.values():
            q.put(None)
        for t in self.threads:
            t.join()
        return {n: h.hexdigest() for n, h in self.hashers.items()}

    def abort(self) -> None:
        for q in self.queues.values():
            while True:
                try:
                    q.get_nowait()
                except queue.Empty:
                    break
            q.put(None)
        for t in self.threads:
            t.join(10)


class IoQueue:
    """復元先へ最大 depth 個の I/O を同時に出す。バッファは I/O が終わるまで使い回さない。"""

    def __init__(self, target, buffers: list):
        self.t = target
        self.free = list(buffers)
        self.depth = len(buffers)
        self.pending: collections.deque = collections.deque()

    def _complete_oldest(self) -> None:
        p, buf, own, done = self.pending.popleft()
        try:
            self.t.end(p)
        finally:
            if own:
                self.free.append(buf)
        if done:
            done(buf)

    def _slot(self) -> None:
        while len(self.pending) >= self.depth:
            self._complete_oldest()

    def write(self, offset: int, fill, n: int) -> None:
        """fill(buf) でバッファを用意してから書く。"""
        self._slot()
        buf = self.free.pop()
        try:
            fill(buf)
            p = self.t.begin_write(offset, buf, n)
        except BaseException:
            self.free.append(buf)
            raise
        self.pending.append((p, buf, True, None))

    def write_shared(self, offset: int, buf, n: int) -> None:
        """書き換えないバッファ（ゼロ）をそのまま書く。"""
        self._slot()
        self.pending.append((self.t.begin_write(offset, buf, n), buf, False, None))

    def read(self, offset: int, n: int, done) -> None:
        """読み終わったら done(buf) を順番どおりに呼ぶ。"""
        self._slot()
        buf = self.free.pop()
        try:
            p = self.t.begin_read(offset, buf, n)
        except BaseException:
            self.free.append(buf)
            raise
        self.pending.append((p, buf, True, done))

    def drain(self) -> None:
        while self.pending:
            self._complete_oldest()

    def abandon(self) -> None:
        """失敗・中止時: 出した I/O が終わるのを待つ（バッファを解放する前に必ず呼ぶ）。"""
        while self.pending:
            p, buf, own, _done = self.pending.popleft()
            try:
                self.t.end(p)
            except Exception:
                pass
            if own:
                self.free.append(buf)
