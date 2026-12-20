"""SCT Error Recovery Control, read timer only: "return current" and "set current" (volatile, lost at power-off).

Command layout follows smartmontools (atacmds.cpp ataGetSetSCTErrorRecoveryControltime): the SCT command is
written with SMART WRITE LOG to log 0xE0, the current value comes back in COUNT / LBA_LOW, and the SCT status
(SMART READ LOG 0xE0) is checked before and after.  Values are in 100 ms units; 0 means "no limit".
"""
from __future__ import annotations

import struct

from ..i18n import tr
from ..winapi import passthrough as pt


def identify(ch: pt.Channel) -> tuple[bytes | None, str]:
    r = ch.ata(pt.ATA_IDENTIFY, count=1, direction=pt.DATA_IN)
    if not r.ok or len(r.data) < 512:
        return None, r.message or tr("IDENTIFY DEVICE に失敗しました（エラー {err}）", err=r.err)
    return r.data, ""


def capabilities(ident: bytes) -> dict:
    w = struct.unpack_from("<256H", ident)
    return {"smart_supported": bool(w[82] & 0x01), "smart_enabled": bool(w[85] & 0x01),
            "sct": bool(w[206] & 0x01), "erc": (w[206] & 0x09) == 0x09}


def read_status(ch: pt.Channel) -> tuple[dict | None, str]:
    r = ch.ata(pt.ATA_SMART, pt.SMART_READ_LOG, 1, pt.SCT_LOG, pt.SMART_MID, pt.SMART_HIGH, pt.DATA_IN)
    if not r.ok or len(r.data) < 20:
        return None, r.message or tr("SCT 状態を読めません（エラー {err}）", err=r.err)
    fmt, = struct.unpack_from("<H", r.data, 0)
    ext, action, function = struct.unpack_from("<HHH", r.data, 14)
    if fmt not in (2, 3):
        return None, tr("SCT 状態の形式が不明です（{fmt}）", fmt=fmt)
    return {"format": fmt, "ext_status": ext, "action": action, "function": function}, ""


def _command(ch: pt.Channel, function: int, value: int = 0) -> tuple[pt.AtaResult | None, str]:
    st, msg = read_status(ch)
    if st is None:
        return None, msg
    if st["ext_status"] == 0xFFFF:
        return None, tr("媒体が別の SCT 命令を実行中です")
    payload = struct.pack("<HHHH", pt.SCT_ERC, function, pt.SCT_READ_TIMER,
                          value if function == pt.SCT_SET_CURRENT else 0) + bytes(504)
    r = ch.ata(pt.ATA_SMART, pt.SMART_WRITE_LOG, 1, pt.SCT_LOG, pt.SMART_MID, pt.SMART_HIGH, pt.DATA_OUT,
               data_out=payload, need_regs=function == pt.SCT_GET_CURRENT)
    if not r.ok:
        return None, r.message or tr("SCT 命令に失敗しました（エラー {err}）", err=r.err)
    st, msg = read_status(ch)
    if st is None:
        return None, msg
    if not (st["ext_status"] == 0 and st["action"] == pt.SCT_ERC and st["function"] == function):
        return None, tr("SCT 命令の結果が想定と違います（status=0x{s:04X} action={a} function={f}）",
                        s=st["ext_status"], a=st["action"], f=st["function"])
    return r, ""


def get_read_timer(ch: pt.Channel) -> tuple[int | None, str]:
    r, msg = _command(ch, pt.SCT_GET_CURRENT)
    if r is None:
        return None, msg
    regs = r.regs or {}
    if "count" not in regs or "lba_low" not in regs:
        return None, tr("ATA の出力レジスタが返されませんでした")
    if regs["count"] == 1 and regs["lba_low"] == pt.SCT_LOG:
        return None, tr("出力レジスタが送った値のままです（この接続ではパススルーが正しく返りません）")
    return regs["count"] | (regs["lba_low"] << 8), ""


def set_read_timer(ch: pt.Channel, value: int) -> str:
    _r, msg = _command(ch, pt.SCT_SET_CURRENT, value)
    return msg


def fmt(value: int | None) -> str:
    if value is None:
        return tr("不明")
    if value == 0:
        return tr("0（上限なし）")
    return tr("{sec:.1f} 秒", sec=value / 10)


def apply(ch: pt.Channel, value: int, st: dict | None = None) -> dict:
    """Read the current read timer, set ``value`` and read it back.  Nothing is set unless the old value is known.

    ``st`` is filled in place, so a caller can still restore after an exception part-way through.
    """
    st = {} if st is None else st
    st.update({"requested": value, "supported": None, "before": None, "set": None, "attempted": None, "restored": None,
               "messages": []})
    ident, msg = identify(ch)
    if ident is None:
        st["messages"].append(msg)
        return st
    cap = capabilities(ident)
    st["supported"] = cap["erc"]
    if not cap["erc"]:
        st["messages"].append(tr("この媒体は SCT ERC に対応していません"))
        return st
    if not cap["smart_enabled"]:
        st["messages"].append(tr("媒体の SMART が無効のため設定しません（SMART を有効にする変更はしません）"))
        return st
    before, msg = get_read_timer(ch)
    if before is None:
        st["messages"].append(tr("今の値を読めないため設定しません: {msg}", msg=msg))
        return st
    st["before"] = before
    st["attempted"] = value          # a set command went out: from here on the old value is put back at the end
    msg = set_read_timer(ch, value)
    if msg:
        st["messages"].append(tr("設定に失敗しました: {msg}", msg=msg))
        restore(ch, st)
        return st
    now, msg = get_read_timer(ch)
    if now != value:
        st["messages"].append(tr("設定後の値が一致しません（{now}）。元に戻します", now=fmt(now)))
        restore(ch, st)
        return st
    st["set"] = value                # recorded only when the value read back is the one asked for
    return st


def changed(st: dict | None) -> bool:
    """A set command was sent (whether or not it took): the old value must be put back."""
    return bool(st) and (st.get("set") is not None or st.get("attempted") is not None)


def restore(ch: pt.Channel, st: dict) -> None:
    if st.get("before") is None or not changed(st) or st.get("restored") is not None:
        return
    msg = set_read_timer(ch, st["before"])
    if msg:
        st["messages"].append(tr("元の値に戻せませんでした（電源を切ると元に戻ります）: {msg}", msg=msg))
        st["restored"] = False
        return
    now, msg = get_read_timer(ch)
    st["restored"] = now == st["before"]
    if not st["restored"]:
        st["messages"].append(tr("戻した後の値が一致しません（{now}）。電源を切ると元に戻ります", now=fmt(now)))
