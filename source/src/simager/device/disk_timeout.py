"""Windows disk timeout (disk.sys TimeOutValue): how long Windows waits for one read before retrying it.

Microsoft (KB 2806730): after the timeout the disk/class layer retries the I/O eight times, each waiting the full
TimeOutValue; the value is global (all disks). The previous value is kept next to the USB write blocker's
(StorageDevicePolicies), so restore puts back exactly what was there.
"""
from __future__ import annotations

from ..i18n import tr
from .removable_read import ABSENT, STATE_KEY, WinregBackend

KEY = r"SYSTEM\CurrentControlSet\Services\disk"
VALUE = "TimeOutValue"
PREV_VALUE = "SImagerPreviousDiskTimeOut"
ATTEMPTS = 9
MIN_SECONDS = 10
MAX_SECONDS = 300


def _backend(b):
    return b if b is not None else WinregBackend()


def status(backend=None) -> dict:
    b = _backend(backend)
    try:
        v = b.get(KEY, VALUE)
        prev = b.get(STATE_KEY, PREV_VALUE)
    except OSError as e:
        return {"seconds": None, "set": None, "managed": False, "previous": None, "error": str(e)}
    seconds = v if isinstance(v, int) else None
    return {"seconds": seconds, "set": v is not None, "managed": prev is not None,
            "previous": None if prev in (None, ABSENT) else prev, "error": ""}


def set_seconds(seconds: int, backend=None) -> dict:
    if not MIN_SECONDS <= int(seconds) <= MAX_SECONDS:
        raise ValueError(tr("待ち時間は {lo}〜{hi} 秒で指定してください", lo=MIN_SECONDS, hi=MAX_SECONDS))
    b = _backend(backend)
    if b.get(STATE_KEY, PREV_VALUE) is None:
        cur = b.get(KEY, VALUE)
        b.set(STATE_KEY, PREV_VALUE, ABSENT if cur is None else cur)
    b.set(KEY, VALUE, int(seconds))
    return status(b)


def restore(backend=None) -> dict:
    """Back to the value before the first change; without a record nothing is changed."""
    b = _backend(backend)
    prev = b.get(STATE_KEY, PREV_VALUE)
    if prev is None:
        return status(b)
    if prev == ABSENT:
        b.delete(KEY, VALUE)
    else:
        b.set(KEY, VALUE, prev)
    b.delete(STATE_KEY, PREV_VALUE)
    return status(b)


def fmt_wait(seconds: int) -> str:
    m, s = divmod(int(seconds), 60)
    return tr("{m} 分 {s} 秒", m=m, s=s) if m else tr("{s} 秒", s=s)


def describe(st: dict) -> str:
    if st.get("set") is None:
        return tr("判定不能（{reason}）", reason=st.get("error") or tr("状態を読めません"))
    if st["seconds"] is None:
        text = tr("値なし（Windows の既定値で動作）")
    else:
        text = tr("{n} 秒（応答しない 1 か所で最大 約 {total}）", n=st["seconds"], total=fmt_wait(st["seconds"] * ATTEMPTS))
    if st.get("managed"):
        before = tr("値なし") if st.get("previous") is None else tr("{n} 秒", n=st["previous"])
        text += tr("　本ツールで変更済み（変更前: {before}）", before=before)
    return text
