"""取得を実行している PC の時計と、手元の正しい時計（電波時計・スマホ等）のずれ。"""
from __future__ import annotations

import datetime

from ..i18n import tr


def next_minute(now: datetime.datetime) -> datetime.time:
    t = (now + datetime.timedelta(seconds=20)).replace(second=0, microsecond=0) + datetime.timedelta(minutes=1)
    return t.time()


def measure(pc: datetime.datetime, ref: datetime.time) -> float:
    """pc - 基準（秒）。正なら PC の時計が進んでいる。日付は差が一番小さくなる日にする（0 時をまたぐとき）。"""
    base = pc.replace(hour=ref.hour, minute=ref.minute, second=ref.second, microsecond=0)
    cands = [base + datetime.timedelta(days=d) for d in (-1, 0, 1)]
    best = min(cands, key=lambda c: abs((pc - c).total_seconds()))
    return (pc - best).total_seconds()


def _span(sec: float) -> str:
    n = int(round(abs(sec)))
    if n < 60:
        return tr("{n} 秒", n=n)
    if n < 86400:
        return tr("{n} 秒（約 {m} 分 {s} 秒）", n=n, m=n // 60, s=n % 60)
    return tr("{n} 秒（約 {d} 日 {h} 時間 {m} 分）", n=n, d=n // 86400, h=n % 86400 // 3600, m=n % 3600 // 60)


def offset_text(sec: float) -> str:
    if abs(sec) < 1:
        return tr("PC の時計のずれは 1 秒未満です")
    amount = _span(sec)
    return tr("PC の時計は {amount}進んでいます", amount=amount) if sec > 0 else tr("PC の時計は {amount}遅れています", amount=amount)


def ntp_text(n: dict) -> str:
    if n.get("server"):
        return tr("時刻サーバー {server}: {text}（{sec:+.3f} 秒、往復 {delay:.3f} 秒）", server=n["server"],
                  text=offset_text(n["offset_seconds"]), sec=n["offset_seconds"], delay=n.get("delay_seconds", 0))
    return tr("時刻サーバーに接続できませんでした（{servers}）", servers=", ".join(n.get("tried") or []))


def report_lines(c: dict | None, ntp: dict | None = None) -> list[str]:
    if not c and not ntp:
        return []
    L = [tr("[時刻の照合]")]
    if ntp:
        if ntp.get("server"):
            L += [tr("  時刻サーバー     : {server}（{addr}、stratum {st}）", server=ntp["server"], addr=ntp.get("address", "-"),
                     st=ntp.get("stratum", "-")),
                  tr("  サーバーの時刻   : {v}", v=ntp.get("server_time", "-")),
                  tr("  その瞬間の PC    : {v}", v=ntp.get("pc_time", "-")),
                  tr("  ずれ             : {text}（{sec:+.3f} 秒。＋は PC が進み。往復 {delay:.3f} 秒）",
                     text=offset_text(ntp["offset_seconds"]), sec=ntp["offset_seconds"], delay=ntp.get("delay_seconds", 0))]
        else:
            L.append(tr("  時刻サーバー     : 接続できませんでした（{servers}）", servers=", ".join(ntp.get("tried") or [])))
    if c:
        off = c.get("offset_seconds", 0)
        L += [tr("  方法             : 取得を実行した PC の時計を基準の時計と見比べて測定"),
              tr("  基準             : {v}", v=c.get("reference_source") or "-"),
              tr("  基準の時刻       : {v}", v=c.get("reference_time", "-")),
              tr("  その瞬間の PC    : {v}", v=c.get("pc_time", "-")),
              tr("  ずれ             : {text}（{sec:+.1f} 秒。＋は PC が進み）", text=offset_text(off), sec=off)]
    L.append("")
    return L
