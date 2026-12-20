"""保存先 1 台の書き込みが追いつかないとき、保存先を 2 台にしてやり直すとどれだけ早く終わるかを見積もる。"""
from __future__ import annotations

import collections

WARMUP = 600
WINDOW = 300
RECENT = 60
SAMPLE = 10
PEAK_SPAN = 30
WRITE_BUSY = 0.85
MIN_SAVING = 3600
MIN_RATIO = 0.3
RESTART = 600


class Advisor:
    def __init__(self, total: int, source_speed: float = 0.0):
        self.total = total
        self.source_speed = source_speed
        self.samples: collections.deque = collections.deque()
        self.peak = 0.0
        self.fired = False

    def _at(self, t: float, span: float):
        for s in reversed(self.samples):
            if t - s[0] >= span:
                return s
        return None

    def update(self, snap: dict) -> dict | None:
        if self.fired:
            return None
        t = snap.get("elapsed")
        if t is None:
            return None
        if self.samples and t - self.samples[-1][0] < SAMPLE:
            return None
        cur = (t, snap.get("bytes_done", 0), dict(snap.get("stage_busy") or {}), max(1, snap.get("workers") or 1))
        p = self._at(t, PEAK_SPAN)
        self.samples.append(cur)
        if p is not None:
            self.peak = max(self.peak, (cur[1] - p[1]) / (t - p[0]))
        while len(self.samples) > 2 and t - self.samples[1][0] >= WINDOW:
            self.samples.popleft()
        if t < WARMUP:
            return None
        a = self.samples[0]
        if t - a[0] < WINDOW * 0.9:
            return None
        r = self._at(t, RECENT)
        if r is None or _util(r, cur, "write") < WRITE_BUSY or _util(a, cur, "write") < WRITE_BUSY:
            return None
        speed = (cur[1] - a[1]) / (t - a[0])
        if speed <= 0:
            return None
        caps = [2 * speed, max(self.peak, self.source_speed)]
        for key in cur[2]:
            if key.startswith("hash_"):
                u = _util(a, cur, key)
                if u > 0:
                    caps.append(speed / u)
        u = _util(a, cur, "compress") / cur[3]
        if u > 0.05:
            caps.append(speed / u)
        speed2 = min(caps)
        if speed2 <= speed:
            return None
        rest = (self.total - cur[1]) / speed
        redo = RESTART + self.total / speed2
        saving = rest - redo
        if saving < MIN_SAVING or saving < MIN_RATIO * rest:
            return None
        self.fired = True
        return {"saving": saving, "rest": rest, "redo": redo, "speed": speed, "speed2": speed2}


def _util(a, b, key: str) -> float:
    dt = b[0] - a[0]
    return (b[2].get(key, 0) - a[2].get(key, 0)) / dt if dt > 0 else 0.0


def span_text(sec: float) -> str:
    from ..i18n import tr
    m = max(10, int(round(sec / 600.0)) * 10)
    h, m = divmod(m, 60)
    if h and m:
        return tr("{h} 時間 {m} 分", h=h, m=m)
    if h == 1:
        return tr("1 時間")
    return tr("{h} 時間", h=h) if h else tr("{m} 分", m=m)


def message(adv: dict, aff4: bool) -> str:
    from ..i18n import tr
    how = tr("保存先を 2 台にして") if aff4 else tr("形式を AFF4 にして保存先を 2 台（分散保存）にして")
    return tr("保存先の書き込みが追いついていません。{how}やり直すと、約 {saving} 早く終わる見込みです"
              "（このまま続けると残り約 {rest}、2 台でやり直すと約 {redo}）",
              how=how, saving=span_text(adv["saving"]), rest=span_text(adv["rest"]), redo=span_text(adv["redo"]))
