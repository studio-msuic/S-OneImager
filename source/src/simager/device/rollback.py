"""Windows settings S-Imager changed and has not put back, gathered in one list with a way to put each back.

Each module keeps the value it found before its change (StorageDevicePolicies and the like), so a crash or a forced
end leaves a record behind; this reads those records.  Nothing is changed by reading.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ..i18n import tr

LEFT_BY_A_STOP = "stopped"      # changed only while a job runs: left over means the job did not end normally
KEPT = "kept"                   # switched by the examiner (may have been kept on purpose)


@dataclass
class Item:
    key: str
    label: str
    now: str
    after: str
    kind: str
    undo: Callable[[], None] = field(repr=False, default=lambda: None)
    note: str = ""


def _usb_writeblock(b) -> list[Item]:
    from . import usb_writeblock as wb
    st = wb.status(b.get("usb"), b.get("storage"))
    if st.get("enabled") is None:
        return []
    def undo():
        _raise_errors(wb.disable(b.get("usb"), b.get("storage"), lister=b.get("lister")))
    names = ", ".join(f"{d.get('model') or '-'} {d.get('serial') or ''}".strip() for d in st["disks"])
    later = tr("接続されていない機器は、次に接続したときに戻します")
    if st["managed"] and st["enabled"]:
        now = tr("有効（S-Imager が有効にしたもの）")
        if names:
            now += " / " + tr("読み取り専用にした USB ディスク: {names}", names=names)
        return [Item("usb_writeblock", tr("USB ライトブロッカー"), now, tr("有効にする前の状態"), KEPT, undo,
                     tr("読み取り専用にした USB ディスクも元に戻します") + " / " + later if names else "")]
    if st["disks"]:
        # Disks are made read-only only by the examiner's button, never by a job: kept, not left by a stop.
        return [Item("usb_disks", tr("読み取り専用にした USB ディスク"), names, tr("読み取り専用にする前の状態"), KEPT, undo,
                     later)]
    if st["san_managed"]:
        return [Item("usb_san", tr("新しいディスクの扱い（SAN ポリシー）"), st.get("san") or "-", tr("変更する前の状態"),
                     LEFT_BY_A_STOP, undo)]
    return []


def _raise_errors(st: dict) -> None:
    errs = st.get("errors") or []
    if errs:
        raise OSError("\n".join(str(e) for e in errs))


def _deny_read(b) -> list[Item]:
    from . import removable_read as rr
    st = rr.status(b.get("reg"))
    if not (st.get("managed") and st.get("enabled")):
        return []
    return [Item("deny_read", tr("USB メモリの読み取り拒否"), tr("有効（USB メモリにドライブ文字が付かず、開けません）"),
                 tr("有効にする前の状態"), KEPT, lambda: rr.disable(b.get("reg")))]


def _disk_timeout(b) -> list[Item]:
    from . import disk_timeout as dt
    st = dt.status(b.get("reg"))
    if not st.get("managed"):
        return []
    before = tr("{n} 秒", n=st["previous"]) if st.get("previous") is not None else tr("未設定（Windows の既定）")
    return [Item("disk_timeout", tr("Windows の読み取りの待ち時間"), tr("{n} 秒", n=st["seconds"]) if st["seconds"]
                 else "-", before, KEPT, lambda: dt.restore(b.get("reg")), tr("Windows の再起動後に効きます"))]


def _automount(b) -> list[Item]:
    from . import automount as am
    st = am.status(b.get("mount"))
    if not (st.get("managed") and st.get("enabled") is False):
        return []
    return [Item("automount", tr("自動マウント"), tr("無効（新しいボリュームにドライブ文字が付きません）"), tr("有効"), KEPT,
                 lambda: am.enable(b.get("mount")))]


def _defrag(b) -> list[Item]:
    from . import defrag_pause as dp
    from .removable_read import STATE_KEY, WinregBackend
    reg = b.get("reg") or WinregBackend()
    mark = reg.get(STATE_KEY, dp.MARK)
    if mark is None or (b.get("alive") or dp.owner_alive)(mark):
        return []
    run = b.get("run")
    return [Item("defrag", dp.LABEL, tr("自動実行を止めたまま"), tr("自動実行"), LEFT_BY_A_STOP,
                 (lambda: dp.restore(reg, run)) if run else (lambda: dp.restore(reg)))]


def _memory_driver(b) -> list[Item]:
    from ..memory import pmem
    stale = (b.get("stale_service") or pmem.stale_service)()
    if not stale:
        return []
    return [Item("memory_driver", tr("メモリ保全のドライバ（サービス {name}）", name=pmem.SERVICE_NAME), tr("登録されたまま"),
                 tr("登録を削除"), LEFT_BY_A_STOP, b.get("remove_service") or pmem.remove_stale_service)]


SOURCES = (_usb_writeblock, _deny_read, _disk_timeout, _automount, _defrag, _memory_driver)


def leftovers(backends: dict | None = None) -> tuple[list[Item], list[str]]:
    """(items, problems): a setting that cannot be read is reported, never guessed."""
    b = backends or {}
    items, problems = [], []
    for src in SOURCES:
        try:
            items += src(b)
        except Exception as e:
            problems.append(f"{src.__name__.strip('_')}: {type(e).__name__}: {e}")
    return items, problems


def undo(items: list[Item]) -> list[tuple[Item, str]]:
    """Puts back each item; returns (item, error text) for those that could not be put back."""
    failed = []
    for it in items:
        try:
            it.undo()
        except Exception as e:
            failed.append((it, f"{type(e).__name__}: {e}"))
    return failed
