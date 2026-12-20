"""Auto Performance Controller shared by physical and logical acquisition.

The controller changes one parameter (knob) at a time, measures the current and
the candidate value alternately in short windows, and keeps the candidate only
when every round shows an improvement.  Otherwise the previous value is restored
(rollback).  Alternating A/B windows cancel slow drifts such as a change in the
file-size mix or another program's load.  Throughput is measured as weighted
work (seconds per file and per MB fitted from recent progress), so a window full
of small files and a window with one large file are compared fairly.

The bottleneck classification decides which knob is worth trying and which
directions are forbidden (e.g. no more readers while the writer queue is full).
Nothing here reduces what is acquired; only parallelism, queues and buffers move.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Protocol

from ..i18n import tr
from .eta import MB, fit_costs

LADDER = (1, 2, 3, 4, 6, 8, 12, 16, 24, 32)


@dataclass
class Knob:
    name: str
    label: str
    get: Callable[[], int]
    set: Callable[[int], None]
    minimum: int = 1
    maximum: int = 16
    ladder: tuple = LADDER
    role: str = "read"          # read | metadata | enumerate | cpu | queue | buffer


@dataclass
class Profile:
    """Independent tuning parameters per acquisition kind."""
    name: str
    window: float = 15.0
    settle: float = 3.0
    rounds: int = 3
    gain: float = 1.08
    keep_down: float = 0.98
    outlier: float = 3.0
    warmup: float = 15.0
    reprobe: float = 120.0
    cpu_high: float = 85.0
    allow_increase: bool = True


PHYSICAL = Profile("physical", window=10.0, settle=2.0, warmup=10.0, reprobe=90.0)
LOGICAL = Profile("logical")
RESCUE = Profile("rescue", allow_increase=False)


class Target(Protocol):
    def counters(self) -> tuple[int, int, int | None]: ...

    def health(self) -> dict: ...


@dataclass
class Decision:
    elapsed: float
    knob: str
    before: int
    candidate: int
    ratios: list
    median: float | None
    result: str                 # accepted | rolled_back | discarded | aborted
    reason: str
    bottleneck: str
    cpu: float | None = None
    memory_used: float | None = None

    def to_dict(self) -> dict:
        return dict(self.__dict__)


BOTTLENECK_TEXT = {
    "write": tr("保存先の書き込み"),
    "cpu": tr("CPU（圧縮・ハッシュ）"),
    "memory": tr("メモリ上限"),
    "read": tr("取得元の読み込み"),
    "metadata": tr("メタデータ取得（ACL・所有者・ADS）"),
    "enumerate": tr("ファイル列挙"),
    "balanced": tr("明確な律速なし"),
    "unknown": tr("判定中"),
}


def classify(h: dict, cpu_high: float = 85.0) -> str:
    """Bottleneck from queue fill ratios (0..1), stage utilisation (0..1) and CPU/memory."""
    if h.get("memory_fill", 0) >= 0.9:
        return "memory"
    if h.get("write_queue", 0) >= 0.8 or h.get("write_util", 0) >= 0.85:
        return "write"
    cpu = h.get("cpu")
    if cpu is not None and cpu >= cpu_high:
        return "cpu"
    if h.get("compress_queue", 0) >= 0.8 and cpu is not None and cpu >= cpu_high * 0.8:
        return "cpu"
    if h.get("enumerating") and h.get("metadata_queue", 1) <= 0.1 and h.get("enumerate_util", 0) >= 0.5:
        return "enumerate"
    if "metadata_queue" in h and h.get("read_queue", 1) <= 0.1 and h.get("metadata_util", 0) >= 0.5:
        return "metadata"
    if h.get("read_util", 0) >= 0.6 or h.get("read_queue", 1) <= 0.1:
        return "read"
    if not h:
        return "unknown"
    return "balanced"


def forbidden(bottleneck: str, knob: Knob, direction: int) -> str | None:
    """Reason why this move must not be tried now, or None."""
    if direction < 0:
        return None
    if bottleneck == "memory":
        return tr("メモリ上限に近いため増やさない")
    if bottleneck == "write" and knob.role in ("read", "metadata", "enumerate", "queue", "buffer"):
        return tr("保存先の書き込みが律速のため読込側を増やさない")
    if bottleneck == "cpu" and knob.role in ("read", "cpu", "metadata", "enumerate"):
        return tr("CPU 高負荷のため増やさない")
    return None


def priority(bottleneck: str, knobs: list[Knob]) -> list[Knob]:
    first = {"read": ("read", "queue", "buffer"), "metadata": ("metadata", "read"), "enumerate": ("enumerate",),
             "cpu": ("cpu",), "write": ("read", "cpu"), "balanced": ("read", "cpu", "metadata")}.get(bottleneck, ())
    return sorted(knobs, key=lambda k: first.index(k.role) if k.role in first else len(first))


def ladder_step(value: int, direction: int, knob: Knob) -> int | None:
    steps = [v for v in knob.ladder if knob.minimum <= v <= knob.maximum]
    if value not in steps:
        steps = sorted(set(steps) | {value})
    i = steps.index(value) + direction
    return steps[i] if 0 <= i < len(steps) else None


class AutoPerformanceController:
    def __init__(self, target: Target, knobs: list[Knob], profile: Profile, monitor=None,
                 emit: Callable[[str], None] | None = None, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] | None = None, tail_files: int = 64):
        self.target = target
        self.knobs = knobs
        self.p = profile
        self.monitor = monitor
        self.emit = emit or (lambda m: None)
        self.clock = clock
        self.stop_event = threading.Event()
        self._sleep = sleep or (lambda s: self.stop_event.wait(s))
        self.samples: deque = deque(maxlen=3600)
        self.decisions: list[Decision] = []
        self.started = clock()
        self.state = tr("待機中")
        self.bottleneck = "unknown"
        self.tail_files = tail_files
        self._thread: threading.Thread | None = None

    # ---------------------------------------------------------------- lifecycle
    def start(self) -> None:
        self._thread = threading.Thread(target=self.run, name="autotune", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(5)

    def values(self) -> dict:
        return {k.name: k.get() for k in self.knobs}

    def status(self) -> dict:
        return {"state": self.state, "bottleneck": self.bottleneck,
                "bottleneck_text": BOTTLENECK_TEXT.get(self.bottleneck, self.bottleneck), "values": self.values(),
                "changes": sum(1 for d in self.decisions if d.result == "accepted"),
                "trials": len(self.decisions)}

    # ---------------------------------------------------------------- measuring
    def _health(self) -> dict:
        h = dict(self.target.health() or {})
        if self.monitor is not None:
            h.update(self.monitor.snapshot())
        return h

    def _sample(self):
        files, nbytes, total = self.target.counters()
        now = self.clock()
        self.samples.append((now, files, nbytes))
        return now, files, nbytes, total

    def _wait(self, seconds: float, guard: bool = False) -> str | None:
        """Wait while sampling.  Returns None, "stopped" or a guard reason."""
        end = self.clock() + seconds
        while not self.stop_event.is_set():
            left = end - self.clock()
            if left <= 0:
                return None
            self._sleep(min(1.0, left))
            self._sample()
            if guard:
                h = self._health()
                if h.get("memory_fill", 0) >= 1.0:
                    return tr("メモリ上限に達した")
        return "stopped"

    def _weights(self) -> tuple[float, float]:
        per_file, per_mb = fit_costs(list(self.samples), self.clock())
        if per_file <= 0 and per_mb <= 0:
            return 1.0, 1.0
        return per_file, per_mb

    def _measure(self, knob: Knob, value: int, weights) -> tuple[float | None, str | None]:
        knob.set(value)
        why = self._wait(self.p.settle, guard=True)
        if why:
            return None, why
        a = self._sample()
        why = self._wait(self.p.window, guard=True)
        if why:
            return None, why
        b = self._sample()
        dt = b[0] - a[0]
        if dt <= 0:
            return None, tr("計測時間なし")
        per_file, per_mb = weights
        work = per_file * (b[1] - a[1]) + per_mb * (b[2] - a[2]) / MB
        return work / dt, None

    def _tail(self) -> bool:
        files, _nbytes, total = self.target.counters()
        if total is None:
            return False
        return total - files < self.tail_files

    def compare(self, knob: Knob, current: int, candidate: int):
        weights = self._weights()
        ratios = []
        for _ in range(self.p.rounds):
            rates = []
            for v in (current, candidate):
                r, why = self._measure(knob, v, weights)
                if r is None:
                    knob.set(current)
                    return None, why
                rates.append(r)
            if rates[0] <= 0:
                knob.set(current)
                return None, tr("現在値で処理が進まなかった")
            ratios.append(rates[1] / rates[0])
        knob.set(current)
        return ratios, None

    # ---------------------------------------------------------------- deciding
    def _record(self, knob, before, cand, ratios, median, result, reason, h):
        d = Decision(round(self.clock() - self.started, 1), knob.name, before, cand,
                     [round(r, 3) for r in ratios or []], round(median, 3) if median else None, result, reason,
                     self.bottleneck, h.get("cpu"), h.get("memory_fill"))
        self.decisions.append(d)
        return d

    def try_step(self, knob: Knob, direction: int) -> bool:
        current = knob.get()
        cand = ladder_step(current, direction, knob)
        if cand is None or self._tail():
            return False
        if direction > 0 and not self.p.allow_increase:
            return False
        h = self._health()
        self.bottleneck = classify(h, self.p.cpu_high)
        why = forbidden(self.bottleneck, knob, direction)
        if why:
            return False
        self.state = tr("{label} {cur} → {cand} を試行中", label=knob.label, cur=current, cand=cand)
        ratios, abort = self.compare(knob, current, cand)
        if ratios is None:
            if abort != "stopped":
                self._record(knob, current, cand, [], None, "aborted", abort or tr("計測できず"), h)
                self.emit(tr("自動最適化: {label} {cur} → {cand} の試行を中止（{abort}）。{cur} に戻しました", label=knob.label, cur=current, cand=cand, abort=abort))
            return False
        median = sorted(ratios)[len(ratios) // 2]
        pct = (median - 1) * 100
        if any(r > self.p.outlier or r < 1 / self.p.outlier for r in ratios):
            self._record(knob, current, cand, ratios, median, "discarded",
                         tr("比較中に処理内容が大きく変わったため判定しない"), h)
            self.emit(tr("自動最適化: {label} {cur} → {cand} は比較不能（ファイル構成の急変）。{cur} のまま", label=knob.label, cur=current, cand=cand))
            return False
        if cand > current:
            ok = median >= self.p.gain and min(ratios) >= 1.0
            reason = (tr("全往復で改善・中央値 {pct:+.0f}%", pct=pct) if ok else
                      tr("改善が不十分（中央値 {pct:+.0f}%、最小 {minpct:+.0f}%）", pct=pct, minpct=(min(ratios) - 1) * 100))
        else:
            ok = median >= self.p.keep_down and min(ratios) >= 0.9
            reason = (tr("減らしても処理量を維持（中央値 {pct:+.0f}%）", pct=pct) if ok else tr("減らすと低下（中央値 {pct:+.0f}%）", pct=pct))
        if ok:
            knob.set(cand)
            self._record(knob, current, cand, ratios, median, "accepted", reason, h)
            self.emit(tr("自動最適化: {label} {cur} → {cand}（{reason}）", label=knob.label, cur=current, cand=cand, reason=reason))
        else:
            knob.set(current)
            self._record(knob, current, cand, ratios, median, "rolled_back", reason, h)
            self.emit(tr("自動最適化: {label} {cur} → {cand} を試行、{reason}のため {cur} に戻しました", label=knob.label, cur=current, cand=cand, reason=reason))
        return ok

    def run(self) -> None:
        try:
            self.state = tr("計測中（初期値で様子見）")
            self._sample()
            if self._wait(self.p.warmup):
                return
            while not self.stop_event.is_set() and not self._tail():
                h = self._health()
                self.bottleneck = classify(h, self.p.cpu_high)
                moved = False
                for knob in priority(self.bottleneck, self.knobs):
                    for direction in (1, -1):
                        while not self.stop_event.is_set() and self.try_step(knob, direction):
                            moved = True
                        if moved:
                            break
                    if moved or self.stop_event.is_set():
                        break
                self.state = tr("監視中（{text}）", text=BOTTLENECK_TEXT.get(self.bottleneck, ""))
                if self._wait(self.p.reprobe):
                    return
            self.state = tr("終盤のため調整を終了")
        except Exception as e:  # never let tuning break an acquisition; report it
            self.state = tr("自動最適化を停止（内部エラー: {e}）", e=e)
            self.emit(self.state)


@dataclass
class ResourceMonitor:
    """CPU (whole machine, %), process memory against the budget, available RAM."""
    budget_bytes: int | Callable[[], int] = 0
    used: Callable[[], int] | None = None
    _psutil: object = field(default=None, repr=False)

    def __post_init__(self):
        try:
            import psutil
            self._psutil = psutil
            psutil.cpu_percent(None)
        except Exception:
            self._psutil = None

    def snapshot(self) -> dict:
        out: dict = {}
        ps = self._psutil
        if ps is not None:
            out["cpu"] = ps.cpu_percent(None)
            out["available_ram"] = ps.virtual_memory().available
        limit = self.budget_bytes() if callable(self.budget_bytes) else self.budget_bytes
        if limit and self.used is not None:
            out["memory_fill"] = self.used() / limit
        return out


def memory_budget(user_cap_mb: int, total: int | None = None, available: int | None = None) -> tuple[int, str]:
    """Upper limit for queues and buffers.

    Leaves the larger of 2 GiB or 25 % of the installed RAM to Windows and other
    programs, uses at most half of what is left, and never more than the user's cap.
    """
    cap = max(64, int(user_cap_mb)) << 20
    if total is None or available is None:
        try:
            import psutil
            vm = psutil.virtual_memory()
            total, available = vm.total, vm.available
        except Exception:
            return cap, tr("RAM 情報を取得できないため設定値 {cap} MiB を上限にします", cap=user_cap_mb)
    reserve = max(2 << 30, total // 4)
    usable = max(0, available - reserve) // 2
    budget = max(64 << 20, min(cap, usable))
    return budget, tr("搭載 {total:.1f} GiB・空き {avail:.1f} GiB、OS 用に {reserve:.1f} GiB を残し上限 {budget} MiB（設定上限 {cap} MiB）",
                    total=total / 2**30, avail=available / 2**30, reserve=reserve / 2**30, budget=budget >> 20,
                    cap=user_cap_mb)


AUTO_CAP, AUTO_FLOOR = 8 << 30, 128 << 20


def memory_ceiling(total: int, available: int, held: int = 0) -> tuple[int, int]:
    """(ceiling, reserve) for the automatic limit: what is left after the OS reserve, halved, at most 8 GiB.

    ``held`` is what this program already holds (it is part of the RAM it may keep using)."""
    reserve = max(2 << 30, total // 4)
    return min(AUTO_CAP, max(0, available + held - reserve) // 2), reserve
