from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass

from ..i18n import tr

MB = 1024 * 1024


@dataclass
class Estimate:
    seconds: float | None
    bytes_per_second: float
    files_per_second: float
    lower_bound: bool = False
    low: float | None = None
    high: float | None = None
    rough: bool = False


@dataclass
class _Fit:
    per_file: float
    per_mb: float
    per_verify_mb: float
    evidence: float
    covariance: list[list[float]] | None
    file_only: float | None
    mb_only: float | None


class _Smoother:
    """予測した終了時刻を、時間に応じた重みでなだらかに追従させる。"""

    def __init__(self, time_constant: float):
        self.time_constant = time_constant
        self.value: float | None = None
        self.last: float | None = None

    def reset(self) -> None:
        self.value = None
        self.last = None

    def update(self, now: float, target: float, jump: bool = False) -> float:
        if self.value is None or self.last is None or jump:
            self.value = target
        else:
            weight = 1 - math.exp(-(now - self.last) / self.time_constant)
            self.value += weight * (target - self.value)
        self.last = now
        return self.value


class EtaEstimator:
    """残り時間を「1件あたり × 残り件数 + コピー元1MBあたり × 残り容量 + 検証1MBあたり × 残り検証量」で見積もる。

    バイト数だけで割ると、小さいファイルの区間と大きいファイルの区間で速度が大きく変わり、
    残り時間が乱高下する。また、コピー後の検証はコピー先を読むので、NAS からローカルへの
    コピーでは一瞬で終わり、ローカルから NAS では遅い。コピー元の読み取りと検証の読み取りを
    分けて数え、それぞれの所要時間を開始からの実績(古いほど軽く)から求める。
    実績を10秒程度にまとめてから求めるのは、1秒ごとの増分はばらつきが大きく、係数が小さく
    偏る(残り時間が短く出る)ため。係数を区別できないときは予測の幅(low〜high)を返し、
    完了件数が少なく1件あたりの時間が分からない間は、容量だけで計算した下限値を返す。
    """

    def __init__(
        self,
        half_life: float = 180.0,
        warmup: float = 8.0,
        smoothing: float = 10.0,
        step: float = 1.0,
        min_files: float = 20.0,
        rate_window: float = 30.0,
        range_threshold: float = 0.25,
        bucket: float = 10.0,
        calibrate: bool = False,
    ):
        self.decay = math.log(2) / half_life
        self.horizon = half_life * 10
        self.warmup = warmup
        self.step = step
        self.min_files = min_files
        self.rate_window = rate_window
        self.range_threshold = range_threshold
        self.smoothing = smoothing
        self.bucket = bucket
        self.calibrate = calibrate
        self.reset()

    def reset(self) -> None:
        self.samples: deque[tuple[float, int, int, int]] = deque()
        self.started: float | None = None
        self.point = _Smoother(self.smoothing)
        self.low = _Smoother(self.smoothing)
        self.high = _Smoother(self.smoothing)

    def update(
        self,
        now: float,
        files_done: int,
        bytes_done: int,
        total_files: int,
        total_bytes: int,
        verify_done: int = 0,
        verify_total: int = 0,
    ) -> Estimate:
        """bytes_done/total_bytes はコピー元から読んだ量、verify_done/verify_total は検証で読んだ量。"""
        if self.started is None:
            if files_done <= 0 and bytes_done <= 0 and verify_done <= 0:
                return Estimate(None, 0.0, 0.0)
            self.started = now
        if not self.samples or now - self.samples[-1][0] >= self.step:
            self.samples.append((now, files_done, bytes_done, verify_done))
        while len(self.samples) > 3 and now - self.samples[0][0] > self.horizon:
            self.samples.popleft()
        bytes_rate, files_rate = self._rates(now)
        if now - self.started < self.warmup or len(self.samples) < 4:
            return Estimate(None, bytes_rate, files_rate)

        fit = self._fit(now)
        remaining = [
            max(total_files - files_done, 0),
            max(total_bytes - bytes_done, 0) / MB,
            max(verify_total - verify_done, 0) / MB,
        ]
        coefficients = [fit.per_file, fit.per_mb, fit.per_verify_mb]

        if fit.evidence < self.min_files:
            per_mb = fit.mb_only if fit.mb_only is not None else fit.per_mb
            raw = per_mb * remaining[1] + fit.per_verify_mb * remaining[2]
            if raw <= 0:
                return Estimate(None, bytes_rate, files_rate)
            lower_bound = remaining[0] >= self.min_files
            finish = self.point.update(now, now + raw, jump=True)
            self.low.reset()
            self.high.reset()
            return Estimate(max(finish - now, 0.0), bytes_rate, files_rate, lower_bound=lower_bound)

        raw = sum(c * r for c, r in zip(coefficients, remaining))
        if raw <= 0 and any(remaining):
            return Estimate(None, bytes_rate, files_rate)
        spread = self._spread(fit, remaining, raw)
        finish = self.point.update(now, now + raw)
        if spread is None:
            self.low.reset()
            self.high.reset()
            return Estimate(max(finish - now, 0.0), bytes_rate, files_rate)
        low_raw, high_raw = spread
        if (high_raw - low_raw) / 2 > raw:
            self.low.reset()
            self.high.reset()
            return Estimate(max(finish - now, 0.0), bytes_rate, files_rate, rough=True)
        low = self.low.update(now, now + low_raw)
        high = self.high.update(now, now + high_raw)
        return Estimate(max(finish - now, 0.0), bytes_rate, files_rate, low=max(low - now, 0.0), high=max(high - now, 0.0))

    def _spread(self, fit: _Fit, remaining: list[float], raw: float) -> tuple[float, float] | None:
        if fit.covariance is None:
            options = [raw]
            verify_part = fit.per_verify_mb * remaining[2]
            if fit.file_only is not None:
                options.append(fit.file_only * remaining[0] + verify_part)
            if fit.mb_only is not None:
                options.append(fit.mb_only * remaining[1] + verify_part)
            low, high = min(options), max(options)
        else:
            variance = sum(remaining[i] * remaining[j] * fit.covariance[i][j] for i in range(3) for j in range(3))
            error = 1.5 * math.sqrt(max(variance, 0.0))
            low, high = max(raw - error, 0.0), raw + error
        if raw <= 0 or high <= 0:
            return None
        if (high - low) / max(raw, 1e-9) <= 2 * self.range_threshold:
            return None
        return low, high

    def _rates(self, now: float) -> tuple[float, float]:
        recent = [sample for sample in self.samples if now - sample[0] <= self.rate_window]
        if len(recent) < 2:
            return 0.0, 0.0
        first, last = recent[0], recent[-1]
        span = last[0] - first[0]
        if span <= 0:
            return 0.0, 0.0
        return max(last[2] - first[2], 0) / span, max(last[1] - first[1], 0) / span

    def _fit(self, now: float) -> _Fit:
        return fit_samples(list(self.samples), now, self.decay, self.bucket, self.calibrate)


def _bucketed(samples: list[tuple], bucket: float) -> list[tuple]:
    """1秒ごとの記録を bucket 秒ごとにまとめる。"""
    if bucket <= 0 or len(samples) < 2:
        return samples
    points = [samples[0]]
    for sample in samples[1:]:
        if sample[0] - points[-1][0] >= bucket:
            points.append(sample)
    last = samples[-1]
    if points[-1] is not last and last[0] - points[-1][0] >= bucket / 2:
        points.append(last)
    return points if len(points) >= 3 else samples


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float] | None:
    size = len(vector)
    rows = [row[:] + [value] for row, value in zip(matrix, vector)]
    scale = max((abs(value) for row in matrix for value in row), default=0.0) or 1.0
    for column in range(size):
        pivot = max(range(column, size), key=lambda index: abs(rows[index][column]))
        if abs(rows[pivot][column]) <= 1e-9 * scale:
            return None
        rows[column], rows[pivot] = rows[pivot], rows[column]
        for index in range(size):
            if index != column:
                factor = rows[index][column] / rows[column][column]
                rows[index] = [a - factor * b for a, b in zip(rows[index], rows[column])]
    return [rows[index][size] / rows[index][index] for index in range(size)]


def _inverse(matrix: list[list[float]]) -> list[list[float]] | None:
    size = len(matrix)
    columns = []
    for index in range(size):
        column = _solve(matrix, [1.0 if row == index else 0.0 for row in range(size)])
        if column is None:
            return None
        columns.append(column)
    return [[columns[j][i] for j in range(size)] for i in range(size)]


def fit_samples(
    samples: list[tuple],
    now: float,
    decay: float,
    bucket: float = 10.0,
    calibrate: bool = False,
) -> _Fit:
    """(時刻, 完了件数, コピー元バイト[, 検証バイト]) の推移から、各所要時間の係数を求める。"""
    points = [tuple(sample) + (0,) * (4 - len(sample)) for sample in _bucketed(samples, bucket)]
    increments = []
    totals = [0.0, 0.0, 0.0]
    total_t = 0.0
    weight_sum = 0.0
    for (t0, f0, b0, v0), (t1, f1, b1, v1) in zip(points, points[1:]):
        weight = math.exp(-decay * (now - t1))
        values = [f1 - f0, (b1 - b0) / MB, (v1 - v0) / MB]
        dt = t1 - t0
        increments.append((weight, dt, values))
        weight_sum += weight
        total_t += weight * dt
        for index in range(3):
            totals[index] += weight * values[index]
    evidence = totals[0]
    file_only = total_t / totals[0] if totals[0] > 0 else None
    mb_only = total_t / (totals[1] + totals[2]) if totals[1] + totals[2] > 0 else None

    active = [index for index in range(3) if totals[index] > 0]
    while active:
        size = len(active)
        matrix = [[0.0] * size for _ in range(size)]
        vector = [0.0] * size
        for weight, dt, values in increments:
            for i, a in enumerate(active):
                vector[i] += weight * dt * values[a]
                for j, b in enumerate(active):
                    matrix[i][j] += weight * values[a] * values[b]
        solution = _solve(matrix, vector)
        if solution is None:
            break
        if min(solution) < 0:
            active.pop(solution.index(min(solution)))
            continue
        coefficients = [0.0, 0.0, 0.0]
        for index, value in zip(active, solution):
            coefficients[index] = value
        factor = 1.0
        if calibrate:
            predicted = sum(c * t for c, t in zip(coefficients, totals))
            factor = total_t / predicted if predicted > 0 else 1.0
        residual = sum(w * (dt - sum(c * v for c, v in zip(coefficients, values))) ** 2 for w, dt, values in increments)
        sigma2 = residual / max(weight_sum - size, 1.0)
        covariance = None
        if size >= 2 and 0 in active and 1 in active:
            inverse = _inverse(matrix)
            if inverse is not None:
                covariance = [[0.0] * 3 for _ in range(3)]
                for i, a in enumerate(active):
                    for j, b in enumerate(active):
                        covariance[a][b] = sigma2 * inverse[i][j] * factor * factor
        return _Fit(
            coefficients[0] * factor,
            coefficients[1] * factor,
            coefficients[2] * factor,
            evidence,
            covariance,
            file_only,
            mb_only,
        )
    return _Fit(0.0, mb_only or 0.0, 0.0, evidence, None, file_only, mb_only)


def fit_costs(samples: list[tuple], now: float, half_life: float = 180.0) -> tuple[float, float]:
    """並列数の比較に使う重み(1件あたり・コピー元1MBあたりの時間)。"""
    fit = fit_samples(samples, now, math.log(2) / half_life)
    return fit.per_file, fit.per_mb


def _duration_text(seconds: float) -> str:
    if seconds < 10:
        return tr("まもなく")
    if seconds < 60:
        return tr("{n}秒", n=int(round(seconds / 10) * 10))
    if seconds < 3600:
        return tr("{n:d}分", n=round(seconds / 60))
    hours, rest = divmod(round(seconds / 60), 60)
    return tr("{h:d}時間{m:02d}分", h=hours, m=rest)


def _clock(now_clock: float, seconds: float) -> str:
    finish = time.localtime(now_clock + seconds)
    return f"{finish.tm_hour:02d}:{finish.tm_min:02d}"


def format_remaining(estimate: Estimate | None, now_clock: float | None = None) -> str:
    if estimate is None or estimate.seconds is None:
        return tr("計算中")
    if estimate.lower_bound:
        least = tr("1分弱") if estimate.seconds < 60 else _duration_text(estimate.seconds)
        return tr("少なくとも{least}(小さいファイルの所要時間を計測中)", least=least)
    if estimate.low is not None and estimate.high is not None:
        low, high = _duration_text(estimate.low), _duration_text(estimate.high)
        if low != high:
            text = tr("約{low}〜{high}", low=low, high=high)
            if now_clock is not None:
                text += tr("(終了予定 {t1}〜{t2})", t1=_clock(now_clock, estimate.low), t2=_clock(now_clock, estimate.high))
            return text
    text = _duration_text(estimate.seconds)
    text = text if text == tr("まもなく") else tr("約{text}", text=text)
    if estimate.rough:
        return text + tr("(目安: ファイル構成が変わるため変動します)")
    if now_clock is not None:
        text += tr("(終了予定 {t})", t=_clock(now_clock, estimate.seconds))
    return text
