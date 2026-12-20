"""Classification of UNC destinations: loopback (this PC) vs independent remote server."""
from __future__ import annotations

import ipaddress
import os
import socket
import threading

from ..i18n import tr
from ..winapi import kernel as k

LOOPBACK_NAMES = {"localhost", ".", "?", "127.0.0.1", "::1", "wsl$", "wsl.localhost"}


def local_names() -> set[str]:
    names = {n.lower() for n in LOOPBACK_NAMES}
    for n in (socket.gethostname(), socket.getfqdn(), os.environ.get("COMPUTERNAME", "")):
        if n:
            names.add(n.lower())
            names.add(n.split(".")[0].lower())
    return names


def local_addresses() -> set[str]:
    addrs: set[str] = set()
    try:
        import psutil
        for lst in psutil.net_if_addrs().values():
            for a in lst:
                if a.family in (socket.AF_INET, socket.AF_INET6):
                    addrs.add(a.address.split("%")[0].lower())
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            addrs.add(info[4][0].split("%")[0].lower())
    except OSError:
        pass
    return addrs


def resolve(server: str, timeout: float = 5.0) -> list[str] | None:
    result: list = []
    done = threading.Event()

    def run():
        try:
            for info in socket.getaddrinfo(server, None):
                result.append(info[4][0].split("%")[0].lower())
        except OSError:
            pass
        done.set()

    threading.Thread(target=run, daemon=True).start()
    if not done.wait(timeout):
        return None
    return result or None


def classify_server(server: str) -> tuple[str, str]:
    """Return (kind, reason) where kind is loopback | remote | unknown."""
    s = server.strip("[]").lower()
    if not s:
        return "unknown", tr("サーバー名が空です")
    if s in local_names():
        return "loopback", tr("{server} はこのPC自身を指します", server=server)
    try:
        ip = ipaddress.ip_address(s)
        if ip.is_loopback or ip.is_unspecified:
            return "loopback", tr("{server} はループバックアドレスです", server=server)
    except ValueError:
        pass
    ips = resolve(s)
    if ips is None:
        return "unknown", tr("{server} の名前解決ができず、このPC自身でないことを確認できません", server=server)
    local = local_addresses()
    for a in ips:
        try:
            if ipaddress.ip_address(a).is_loopback:
                return "loopback", tr("{server} は {addr}（ループバック）に解決されます", server=server, addr=a)
        except ValueError:
            pass
        if a in local:
            return "loopback", tr("{server} はこのPCのアドレス {addr} に解決されます", server=server, addr=a)
    return "remote", tr("{server} は {addrs} に解決され、このPCのアドレスではありません", server=server, addrs=', '.join(sorted(set(ips))))


def loopback_share_local_path(share: str) -> tuple[str | None, str]:
    if len(share) == 2 and share[1] == "$" and share[0].isalpha():
        return f"{share[0].upper()}:\\", tr("管理共有")
    path, rc = k.local_share_path(share)
    if path:
        return path, "NetShareGetInfo"
    return None, tr("共有 {share} のローカルパスを取得できません (NetShareGetInfo rc={rc})", share=share, rc=rc)
