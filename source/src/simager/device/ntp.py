"""時刻サーバー（SNTP）に問い合わせて、取得を実行している PC の時計のずれを測る。"""
from __future__ import annotations

import datetime
import socket
import struct
import time

SERVERS = ("ntp.nict.jp", "time.windows.com", "time.google.com")
NTP_EPOCH = 2208988800
TIMEOUT = 2.0


def _resolve(server: str):
    return socket.getaddrinfo(server, 123, socket.AF_INET, socket.SOCK_DGRAM)[0][4]


def _udp():
    return socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


def _ts(b: bytes) -> float:
    sec, frac = struct.unpack("!II", b)
    return sec - NTP_EPOCH + frac / 2 ** 32


def query(server: str, timeout: float = TIMEOUT, now=time.time, resolve=_resolve, udp=_udp) -> dict:
    """offset_seconds は PC の時計 − サーバーの時刻（秒）。正なら PC が進んでいる。"""
    addr = resolve(server)
    s = udp()
    try:
        s.settimeout(timeout)
        t1 = now()
        s.sendto(b"\x23" + b"\0" * 47, addr)
        data, _ = s.recvfrom(512)
        t4 = now()
    finally:
        s.close()
    if len(data) < 48 or data[1] == 0 or (data[0] & 0x07) not in (4, 5):
        raise ValueError("invalid reply")
    t2, t3 = _ts(data[32:40]), _ts(data[40:48])
    return {"server": server, "address": addr[0], "stratum": data[1],
            "offset_seconds": round(((t1 - t2) + (t4 - t3)) / 2, 3),
            "delay_seconds": round((t4 - t1) - (t3 - t2), 3),
            "pc_time": datetime.datetime.fromtimestamp(t4).astimezone().isoformat(timespec="milliseconds"),
            "server_time": datetime.datetime.fromtimestamp(t3, datetime.timezone.utc).isoformat(timespec="milliseconds")}


def check(servers=SERVERS, q=query) -> dict:
    """先頭から順に試し、最初に答えたサーバーの結果を返す。どれも答えなければ server は None。"""
    errors = {}
    for sv in servers:
        try:
            return dict(q(sv), tried=list(errors) + [sv], errors=errors)
        except Exception as e:
            errors[sv] = str(e)[:120]
    return {"server": None, "tried": list(errors), "errors": errors}
