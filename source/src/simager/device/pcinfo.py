"""取得する PC がいま動いている間にしか取れない情報（BIOS の識別番号、今のネットワーク、接続中の機器、動いているプロセス）。

ディスクのイメージから後で分かるもの（OS のインストール日時など）は取らない。Windows の管理情報（WMI）を
この プロセスの中から読むだけで、別のプログラムは起動しない（PowerShell 等の実行痕跡を増やさない）。
"""
from __future__ import annotations

import datetime
import re
import time
import unicodedata

from ..i18n import tr

EXTERNAL_BUSES = {"USB", "SD", "MMC", "FILEBACKEDVIRTUAL", "VIRTUAL", "ISCSI", "NVMEOF", "FIBRECHANNEL", "SPACES"}
CIMV2, STD = r"root\cimv2", r"root\StandardCimv2"
TCP_STATES = {1: "Closed", 2: "Listen", 3: "SynSent", 4: "SynReceived", 5: "Established", 6: "FinWait1", 7: "FinWait2",
              8: "CloseWait", 9: "Closing", 10: "LastAck", 11: "TimeWait", 12: "DeleteTCB", 100: "Bound"}
NEIGHBOR_STATES = {0: "Unreachable", 1: "Incomplete", 2: "Probe", 3: "Delay", 4: "Stale", 5: "Reachable", 6: "Permanent"}
SESSION_STATES = {0: "Active", 1: "Connected", 2: "ConnectQuery", 3: "Shadow", 4: "Disconnected", 5: "Idle",
                  6: "Listen", 7: "Reset", 8: "Down", 9: "Init"}

QUERIES = {
    "system": (CIMV2, "Win32_ComputerSystem", "Name Domain PartOfDomain UserName Manufacturer Model SystemSKUNumber "
               "TotalPhysicalMemory", ""),
    "product": (CIMV2, "Win32_ComputerSystemProduct", "IdentifyingNumber UUID", ""),
    "bios": (CIMV2, "Win32_BIOS", "SerialNumber Manufacturer SMBIOSBIOSVersion ReleaseDate", ""),
    "board": (CIMV2, "Win32_BaseBoard", "Manufacturer Product SerialNumber", ""),
    "enclosure": (CIMV2, "Win32_SystemEnclosure", "SerialNumber SMBIOSAssetTag", ""),
    "os": (CIMV2, "Win32_OperatingSystem", "Caption Version LastBootUpTime LocalDateTime", ""),
    "cpu": (CIMV2, "Win32_Processor", "Name", ""),
    "adapters": (CIMV2, "Win32_NetworkAdapter", "Index Name NetConnectionID MACAddress PhysicalAdapter NetEnabled",
                 "MACAddress IS NOT NULL"),
    "ipconfig": (CIMV2, "Win32_NetworkAdapterConfiguration",
                 "Index IPAddress DHCPEnabled DHCPServer DefaultIPGateway DNSServerSearchOrder", "IPEnabled = TRUE"),
    "profiles": (STD, "MSFT_NetConnectionProfile", "Name InterfaceAlias NetworkCategory", ""),
    "shares": (CIMV2, "Win32_NetworkConnection", "LocalName RemoteName UserName ConnectionState", ""),
    "disks": (CIMV2, "Win32_DiskDrive", "Index Model SerialNumber Size InterfaceType", ""),
    "processes": (CIMV2, "Win32_Process", "ProcessId ParentProcessId Name ExecutablePath CommandLine CreationDate", ""),
    "tcp": (STD, "MSFT_NetTCPConnection", "LocalAddress LocalPort RemoteAddress RemotePort State OwningProcess", ""),
    "neighbors": (STD, "MSFT_NetNeighbor", "IPAddress LinkLayerAddress State InterfaceAlias", ""),
    "dns": (STD, "MSFT_DNSClientCache", "Entry Name Data Type", ""),
}


def applies(source: dict) -> bool:
    """その PC の内蔵ディスク（またはそのボリューム）を取るとき。USB 等でつないだ媒体は、つないだ PC の情報になるので除く。"""
    if source.get("kind") not in ("disk", "volume"):
        return False
    if source.get("system"):
        return True
    if source.get("removable"):
        return False
    buses = [b for b in (source.get("buses") or [source.get("bus_type")]) if b]
    return bool(buses) and not any(str(b).replace(" ", "").upper() in EXTERNAL_BUSES for b in buses)


def _plain(v):
    if isinstance(v, (tuple, list)):
        return [_plain(x) for x in v]
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    return str(v)


def wmi_query(namespace: str, cls: str, fields: str, where: str) -> list[dict]:
    import win32com.client
    svc = win32com.client.GetObject(rf"winmgmts:{{impersonationLevel=impersonate}}!\\.\{namespace}")
    names = fields.split()
    wql = f"SELECT {', '.join(names)} FROM {cls}" + (f" WHERE {where}" if where else "")
    out = []
    for o in svc.ExecQuery(wql):
        row = {}
        for n in names:
            try:
                row[n] = _plain(getattr(o, n))
            except Exception:
                row[n] = None
        out.append(row)
    return out


def wts_sessions() -> list[dict]:
    import win32ts
    h = win32ts.WTS_CURRENT_SERVER_HANDLE
    out = []
    for s in win32ts.WTSEnumerateSessions(h):
        sid = s["SessionId"]
        try:
            user = win32ts.WTSQuerySessionInformation(h, sid, win32ts.WTSUserName)
            domain = win32ts.WTSQuerySessionInformation(h, sid, win32ts.WTSDomainName)
        except Exception:
            user = domain = ""
        out.append({"id": sid, "station": s.get("WinStationName", ""), "state": s.get("State"),
                    "user": user, "domain": domain})
    return out


def collect(query=None, sessions=None) -> dict:
    query = query or wmi_query
    sessions = sessions or wts_sessions
    out = {"collected_at": time.strftime("%Y-%m-%d %H:%M:%S%z"),
           "collected_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
           "errors": {}}
    try:
        import pythoncom
        pythoncom.CoInitialize()
    except Exception:
        pass
    for key, (ns, cls, fields, where) in QUERIES.items():
        try:
            out[key] = query(ns, cls, fields, where)
        except Exception as e:
            out[key] = []
            out["errors"][key] = str(e)[:200]
    try:
        out["sessions"] = sessions()
    except Exception as e:
        out["sessions"] = []
        out["errors"]["sessions"] = str(e)[:200]
    return out


WMI_TIME = re.compile(r"(\d{14})(?:\.(\d{1,6}))?([+-]\d{3})?")


def wmi_time(s) -> str:
    """WMI の日時（20261207123456.500000+540）を「現地 (UTC …)」で。"""
    if not s:
        return "-"
    m = WMI_TIME.match(str(s))
    if not m:
        return str(s)
    t = datetime.datetime.strptime(m.group(1), "%Y%m%d%H%M%S")
    if m.group(3):
        t = t.replace(tzinfo=datetime.timezone(datetime.timedelta(minutes=int(m.group(3)))))
        u = t.astimezone(datetime.timezone.utc)
        return f"{t.strftime('%Y-%m-%d %H:%M:%S %z')} (UTC {u.strftime('%Y-%m-%d %H:%M:%S')})"
    return t.strftime("%Y-%m-%d %H:%M:%S")


def _v(x) -> str:
    if isinstance(x, list):
        x = ", ".join(str(i) for i in x if i not in (None, ""))
    if x is None or str(x).strip() == "":
        return "-"
    return str(x).strip()


def _pad(s: str, width: int) -> str:
    w = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)
    return s + " " * max(0, width - w)


def _first(info: dict, key: str) -> dict:
    rows = info.get(key) or []
    return rows[0] if rows else {}


def _int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def report_lines(info: dict | None) -> list[str]:
    if not info:
        return []
    L = [tr("[取得した PC（動いている間にしか取れない情報）]"),
         tr("  Windows の管理情報（WMI）を読み取り専用で取得。値は Windows が返したそのままです。")]

    def add(label, value):
        L.append(f"  {_pad(label, 28)}: {value}")
    sy, pr, bi, bb, en, os_ = (_first(info, k) for k in ("system", "product", "bios", "board", "enclosure", "os"))
    add(tr("記録日時（PC の時計）"), tr("{local}（UTC {utc}）", local=info.get("collected_at", "-"), utc=info.get("collected_at_utc", "-")))
    add(tr("コンピューター名（照合用）"), _v(sy.get("Name")))
    add(tr("OS（照合用）"), f"{_v(os_.get('Caption'))} {_v(os_.get('Version'))}")
    add(tr("最後の起動日時"), wmi_time(os_.get("LastBootUpTime")))
    add(tr("ドメイン"), _v(sy.get("Domain")) + (tr("（ドメイン参加）") if sy.get("PartOfDomain") else ""))
    add(tr("メーカー / 機種"), f"{_v(sy.get('Manufacturer'))} / {_v(sy.get('Model'))}")
    add("SKU", _v(sy.get("SystemSKUNumber")))
    add(tr("本体のシリアル番号"), _v(pr.get("IdentifyingNumber")))
    add("UUID", _v(pr.get("UUID")))
    add(tr("BIOS のシリアル番号"), _v(bi.get("SerialNumber")))
    add("BIOS", f"{_v(bi.get('Manufacturer'))} {_v(bi.get('SMBIOSBIOSVersion'))} {wmi_time(bi.get('ReleaseDate'))}")
    add(tr("マザーボード"), tr("{vendor} {product}  シリアル {serial}", vendor=_v(bb.get("Manufacturer")),
                              product=_v(bb.get("Product")), serial=_v(bb.get("SerialNumber"))))
    add(tr("筐体のシリアル番号"), _v(en.get("SerialNumber")))
    add(tr("資産タグ"), _v(en.get("SMBIOSAssetTag")))
    add("CPU", _v([c.get("Name") for c in info.get("cpu") or []]))
    mem = _int(sy.get("TotalPhysicalMemory"))
    add(tr("物理メモリ"), f"{mem:,} bytes" if mem is not None else "-")

    sess = info.get("sessions") or []
    L.append(tr("  サインイン中のセッション（{n} 件）", n=sum(1 for s in sess if s.get("user"))))
    for s in sess:
        if s.get("user"):
            L.append(f"    - {_v(s.get('domain'))}\\{s['user']}  {_v(s.get('station'))}  "
                     f"{SESSION_STATES.get(s.get('state'), s.get('state'))}  (session {s.get('id')})")

    cfg = {_int(c.get("Index")): c for c in info.get("ipconfig") or []}
    ads = info.get("adapters") or []
    L.append(tr("  ネットワークアダプター（MAC アドレスのあるもの {n} 個）", n=len(ads)))
    for a in ads:
        c = cfg.get(_int(a.get("Index")), {})
        kind = tr("物理") if a.get("PhysicalAdapter") else tr("仮想")
        state = tr("接続中") if a.get("NetEnabled") else tr("未接続・無効")
        L.append(f"    - {_v(a.get('NetConnectionID'))}: {_v(a.get('Name'))}")
        L.append(tr("      MAC {mac}  {kind}  {state}", mac=_v(a.get("MACAddress")), kind=kind, state=state))
        if c.get("IPAddress"):
            L.append(tr("      IP {ip}  DHCP {dhcp}", ip=_v(c.get("IPAddress")),
                        dhcp=tr("有効（サーバー {s}）", s=_v(c.get("DHCPServer"))) if c.get("DHCPEnabled") else tr("無効")))
            L.append(tr("      ゲートウェイ {gw}  DNS {dns}", gw=_v(c.get("DefaultIPGateway")), dns=_v(c.get("DNSServerSearchOrder"))))
    prof = info.get("profiles") or []
    L.append(tr("  接続中のネットワーク（{n} 件。Wi‑Fi は SSID）", n=len(prof)))
    for p in prof:
        L.append(f"    - {_v(p.get('InterfaceAlias'))}: {_v(p.get('Name'))}")
    shares = info.get("shares") or []
    L.append(tr("  ネットワークドライブ・共有への接続（{n} 件）", n=len(shares)))
    for s in shares:
        L.append(f"    - {_v(s.get('LocalName'))} -> {_v(s.get('RemoteName'))}  {_v(s.get('UserName'))}  {_v(s.get('ConnectionState'))}")
    disks = sorted(info.get("disks") or [], key=lambda d: _int(d.get("Index")) or 0)
    L.append(tr("  接続中のディスク（{n} 台。USB の外付けを含む）", n=len(disks)))
    for d in disks:
        size = _int(d.get("Size"))
        L.append(tr("    - PhysicalDrive{i}: {model}  シリアル {serial}  {size}  {iface}", i=_v(d.get("Index")),
                    model=_v(d.get("Model")), serial=_v(d.get("SerialNumber")),
                    size=f"{size:,} bytes" if size is not None else "-", iface=_v(d.get("InterfaceType"))))

    procs = info.get("processes") or []
    names = {_int(p.get("ProcessId")): p.get("Name") for p in procs}
    tcp = [t for t in info.get("tcp") or [] if _int(t.get("State")) != 100]
    L.append(tr("  TCP の接続・待ち受け（{n} 件）", n=len(tcp)))
    for t in sorted(tcp, key=lambda t: (_int(t.get("State")) or 0, str(t.get("LocalAddress")), _int(t.get("LocalPort")) or 0)):
        pid = _int(t.get("OwningProcess"))
        st = _int(t.get("State"))
        remote = "" if st == 2 else f" -> {_v(t.get('RemoteAddress'))}:{_v(t.get('RemotePort'))}"
        L.append(f"    - {TCP_STATES.get(st, t.get('State'))}  {_v(t.get('LocalAddress'))}:{_v(t.get('LocalPort'))}{remote}"
                 f"  PID {pid} {_v(names.get(pid))}")
    nb = [n for n in info.get("neighbors") or [] if _int(n.get("State")) in (1, 2, 3, 4, 5)
          and _v(n.get("LinkLayerAddress")).replace("-", "").strip("0") not in ("", "-")]
    L.append(tr("  ARP・近隣キャッシュ（同じネットワークの機器の MAC。{n} 件）", n=len(nb)))
    for n in nb:
        L.append(f"    - {_v(n.get('InterfaceAlias'))}  {_v(n.get('IPAddress'))}  {_v(n.get('LinkLayerAddress'))}  "
                 f"{NEIGHBOR_STATES.get(_int(n.get('State')), n.get('State'))}")
    dns = info.get("dns") or []
    L.append(tr("  DNS キャッシュ（{n} 件）", n=len(dns)))
    for d in dns:
        L.append(f"    - {_v(d.get('Entry'))}  {_v(d.get('Data'))}")
    L.append(tr("  プロセス（{n} 個）", n=len(procs)))
    for p in sorted(procs, key=lambda p: _int(p.get("ProcessId")) or 0):
        L.append(tr("    - PID {pid} (親 {ppid})  {name}  起動 {start}", pid=_v(p.get("ProcessId")),
                    ppid=_v(p.get("ParentProcessId")), name=_v(p.get("Name")), start=wmi_time(p.get("CreationDate"))))
        if p.get("CommandLine") or p.get("ExecutablePath"):
            L.append(f"        {_v(p.get('CommandLine') or p.get('ExecutablePath'))}")
    for key, err in (info.get("errors") or {}).items():
        L.append(tr("  （{key} は取得できませんでした: {err}）", key=key, err=err))
    L.append("")
    return L
