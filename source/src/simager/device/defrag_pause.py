"""Pauses Windows "Optimize Drives" (task \\Microsoft\\Windows\\Defrag\\ScheduledDefrag) during an acquisition when
its next run is near.

Next run = the source's last retrim (Defrag event 258), or the task's last run when that is unknown, plus the task's
maintenance period (P7D by default; Windows runs it in idle time once the period has passed).  Near = within 24 hours,
or within the expected end of the acquisition when that is later.  The engine's PID is kept in StorageDevicePolicies,
so a killed engine is undone by the GUI.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import subprocess

from ..i18n import tr
from .removable_read import STATE_KEY, WinregBackend

TASK_PATH = "\\Microsoft\\Windows\\Defrag\\"
TASK_NAME = "ScheduledDefrag"
TASK = TASK_PATH + TASK_NAME
MARK = "SImagerPausedScheduledDefrag"
DEFAULT_PERIOD = datetime.timedelta(days=7)
MIN_WINDOW = datetime.timedelta(hours=24)
MARGIN = datetime.timedelta(hours=1)
NO_WINDOW = 0x08000000
LABEL = tr("ドライブの最適化（トリム）")
PS = ("$t=Get-ScheduledTask -TaskPath '{p}' -TaskName '{n}' -ErrorAction Stop; $i=$t|Get-ScheduledTaskInfo; "
      "[pscustomobject]@{{enabled=$t.Settings.Enabled; period=[string]$t.Settings.MaintenanceSettings.Period; "
      "last=if($i.LastRunTime -and $i.LastRunTime.Year -gt 2000){{$i.LastRunTime.ToUniversalTime().ToString('o')}}"
      "else{{''}}}}|ConvertTo-Json -Compress")
PERIOD_RE = re.compile(r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")


def _decode(b) -> str:
    if isinstance(b, str):
        return b
    try:
        return (b or b"").decode("mbcs", "replace")
    except LookupError:
        return (b or b"").decode("utf-8", "replace")


def parse_period(s: str | None) -> datetime.timedelta | None:
    m = PERIOD_RE.fullmatch((s or "").strip())
    if not m or not any(m.groups()):
        return None
    y, mo, w, d, h, mi, se = (int(g or 0) for g in m.groups())
    return datetime.timedelta(days=y * 365 + mo * 30 + w * 7 + d, hours=h, minutes=mi, seconds=se) or None


def parse_time(s: str | None) -> datetime.datetime | None:
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", s or "")
    if not m:
        return None
    t = datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")
    tz = re.search(r"([+-]\d\d:\d\d|Z)$", s.strip())
    if tz and tz.group(1) != "Z":
        sign = 1 if tz.group(1)[0] == "+" else -1
        hh, mm = tz.group(1)[1:].split(":")
        return t.replace(tzinfo=datetime.timezone(sign * datetime.timedelta(hours=int(hh), minutes=int(mm))))
    return t.replace(tzinfo=datetime.timezone.utc)


def task_info(run=subprocess.run) -> dict:
    try:
        p = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                 PS.format(p=TASK_PATH, n=TASK_NAME)], capture_output=True, timeout=60, creationflags=NO_WINDOW)
        out = _decode(p.stdout).strip()
        d = json.loads(out.splitlines()[-1]) if p.returncode == 0 and out else None
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return {"enabled": None, "period": None, "last_run": None, "error": str(e)}
    if not isinstance(d, dict):
        return {"enabled": None, "period": None, "last_run": None,
                "error": _decode(p.stderr).strip().splitlines()[0][:200] if _decode(p.stderr).strip() else tr("予約タスクを読めません")}
    return {"enabled": bool(d.get("enabled")), "period": parse_period(d.get("period")),
            "last_run": parse_time(d.get("last")), "error": ""}


def plan(trim_time: str | None, info: dict, now: datetime.datetime | None = None,
         remaining: float | None = None) -> dict:
    now = now or datetime.datetime.now(datetime.timezone.utc)
    period = info.get("period") or DEFAULT_PERIOD
    trim = parse_time(trim_time)
    basis = trim or info.get("last_run")
    window = MIN_WINDOW
    if remaining:
        window = max(window, datetime.timedelta(seconds=remaining) + MARGIN)
    due = basis + period if basis else None
    return {"basis": basis, "basis_kind": "trim" if trim else ("task" if basis else ""), "period": period,
            "due": due, "window": window, "near": due is None or due - now <= window}


def _local(t: datetime.datetime | None) -> str:
    return t.astimezone().strftime("%Y-%m-%d %H:%M") if t else "-"


def _span(d: datetime.timedelta) -> str:
    h = d.total_seconds() / 3600
    return tr("{n} 日", n=f"{h / 24:g}") if h >= 72 and h % 24 == 0 else tr("{n} 時間", n=f"{h:.0f}")


def describe(p: dict) -> str:
    if p["due"] is None:
        return tr("前回のトリムが分からないため、次回の予定を計算できません")
    kind = tr("前回のトリム") if p["basis_kind"] == "trim" else tr("前回の最適化")
    return tr("{kind} {basis} ＋ 周期 {period} → 次回予定 {due} 頃", kind=kind, basis=_local(p["basis"]),
              period=_span(p["period"]), due=_local(p["due"]))


def next_text(trim_time: str | None, info: dict | None, now: datetime.datetime | None = None) -> str:
    if not info or info.get("error") or info.get("enabled") is None:
        return tr("予約タスクを読み取れませんでした")
    if info.get("enabled") is False:
        return tr("「ドライブの最適化」の予約タスクは無効です（自動では実行されません）")
    now = now or datetime.datetime.now(datetime.timezone.utc)
    p = plan(trim_time, info, now)
    if p["due"] is None:
        return describe(p)
    left = p["due"] - now
    if left.total_seconds() <= 0:
        return tr("{text}（予定を過ぎています。いつ実行されてもおかしくありません）", text=describe(p))
    h = int(left.total_seconds() // 3600)
    if h >= 24:
        rel = tr("{d} 日 {h} 時間", d=h // 24, h=h % 24) if h % 24 else tr("{d} 日", d=h // 24)
    else:
        rel = tr("{h} 時間", h=h) if h > 1 else tr("1 時間") if h else tr("1 時間以内")
    return tr("{text}（あと {rel}）", text=describe(p), rel=rel)


def reason(p: dict) -> str:
    return tr("{text}（{window}以内）", text=describe(p), window=_span(p["window"]))


def _started(pid: int) -> float | None:
    try:
        import psutil
        return psutil.Process(pid).create_time()
    except Exception:
        return None


def owner_mark(pid: int | None = None) -> str:
    """"pid:start time" of the engine, so that another process given the same number later is not taken for it."""
    pid = os.getpid() if pid is None else pid
    t = _started(pid)
    return f"{pid}:{t:.3f}" if t is not None else str(pid)


def owner_alive(mark, started=_started) -> bool:
    try:
        text = str(mark)
        pid_s, _, t_s = text.partition(":")
        pid = int(pid_s)
    except ValueError:
        return False
    t = started(pid)
    if t is None:
        return False
    return not t_s or abs(t - float(t_s)) < 1.0


def pause(info: dict, backend=None, run=subprocess.run) -> bool:
    """True when the task is (now) disabled by S-Imager; False when it was already disabled by someone else."""
    b = backend if backend is not None else WinregBackend()
    if b.get(STATE_KEY, MARK) is not None:
        b.set(STATE_KEY, MARK, owner_mark())
        return True
    if info.get("enabled") is False:
        return False
    b.set(STATE_KEY, MARK, owner_mark())
    try:
        _schtasks("/DISABLE", run)
    except Exception:
        b.delete(STATE_KEY, MARK)
        raise
    return True


def restore(backend=None, run=subprocess.run) -> bool:
    b = backend if backend is not None else WinregBackend()
    if b.get(STATE_KEY, MARK) is None:
        return False
    _schtasks("/ENABLE", run)
    b.delete(STATE_KEY, MARK)
    return True


def restore_leftover(backend=None, run=subprocess.run, alive=None) -> bool:
    """For the GUI: re-enables the task when the engine that paused it is gone (killed or crashed)."""
    try:
        b = backend if backend is not None else WinregBackend()
        mark = b.get(STATE_KEY, MARK)
        if mark is None:
            return False
        alive = alive or owner_alive
        if str(mark).partition(":")[0] != str(os.getpid()) and alive(mark):
            return False
        return restore(b, run)
    except Exception:
        return False


def _schtasks(action: str, run) -> None:
    p = run(["schtasks.exe", "/Change", "/TN", TASK, action], capture_output=True, timeout=60, creationflags=NO_WINDOW)
    if p.returncode:
        raise OSError((_decode(p.stderr) or _decode(p.stdout)).strip() or f"schtasks {p.returncode}")


def applies(source: dict) -> bool:
    return source.get("kind") in ("disk", "volume")


def notice_items(source: dict, info: dict | None = None, now=None, admin: bool | None = None) -> list:
    from ..safety import checks
    if not applies(source):
        return []
    info = info if info is not None else task_info()
    if info.get("enabled") is False:
        return []
    p = plan(source.get("trim_time"), info, now)
    if not p["near"]:
        return []
    if admin is None:
        from ..winapi import kernel
        admin = kernel.is_admin()
    msg = (tr("{reason}。保全の間は「ドライブの最適化」の予約タスクを止め、終わったら元に戻します", reason=reason(p)) if admin else
           tr("{reason}。予約タスクを止めるには管理者として起動してください", reason=reason(p)))
    return [checks.CheckItem(tr("取得元"), LABEL, checks.NOTICE, msg)]


class Guard:
    """Used by the acquisition engines: start() after the safety check, tick() with the remaining time, finish() last."""

    def __init__(self, source: dict, log, backend=None, run=subprocess.run, info=None, clock=None):
        self.source, self.log, self.backend, self.run = source, log, backend, run
        self.info = info
        self.clock = clock or (lambda: datetime.datetime.now(datetime.timezone.utc))
        self.paused = False
        self.failed = False
        self.result: dict = {}

    def start(self) -> None:
        if not applies(self.source):
            return
        if self.info is None:
            self.info = task_info(self.run)
        if self.info.get("error"):
            self.result = {"error": self.info["error"]}
        self.check(None)

    def check(self, remaining: float | None) -> None:
        if self.paused or self.failed or self.info is None or self.info.get("enabled") is False and not self._ours():
            return
        p = plan(self.source.get("trim_time"), self.info, self.clock(), remaining)
        self.result.update(due=_local(p["due"]) if p["due"] else "", reason=describe(p))
        if not p["near"]:
            return
        try:
            self.paused = pause(self.info, self.backend, self.run)
        except Exception as e:
            self.failed = True
            self.result.update(paused=False, error=str(e))
            self.log(tr("「ドライブの最適化」の予約タスクを止められませんでした（{err}）。{reason}", err=e, reason=reason(p)))
            return
        if self.paused:
            self.result.update(paused=True, paused_at=_local(self.clock()))
            self.log(tr("{reason}。保全の間、「ドライブの最適化」の予約タスクを止めました", reason=reason(p)))

    def _ours(self) -> bool:
        try:
            b = self.backend if self.backend is not None else WinregBackend()
            return b.get(STATE_KEY, MARK) is not None
        except OSError:
            return False

    def finish(self) -> dict:
        if self.paused:
            try:
                restore(self.backend, self.run)
                self.result.update(restored=True)
                self.log(tr("「ドライブの最適化」の予約タスクを元に戻しました"))
            except Exception as e:
                self.result.update(restored=False, restore_error=str(e))
                self.log(tr("「ドライブの最適化」の予約タスクを元に戻せませんでした（{err}）。"
                            "タスク スケジューラで \\Microsoft\\Windows\\Defrag\\ScheduledDefrag を有効にしてください", err=e))
            self.paused = False
        return self.result
