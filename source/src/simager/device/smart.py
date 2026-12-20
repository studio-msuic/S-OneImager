"""SMART / NVMe health of a physical disk (read only).

Sources:
  1. NVMe Health Information log (0x02) via IOCTL_STORAGE_QUERY_PROPERTY on a query handle
     (access 0, no data access)                                                   [any user]
  2. WMI MSFT_StorageReliabilityCounter (root\\Microsoft\\Windows\\Storage)          [admin]
  3. WMI MSStorageDriver_FailurePredictStatus / FailurePredictData (root\\wmi)     [admin]
The disk is never opened with write access and no ATA pass-through command is sent by this module.
"""
from __future__ import annotations

import struct
import threading
import unicodedata

from .. import crashlog
from ..i18n import tr
from ..winapi import kernel as k
from ..winapi import storage

OK, WARN, BAD = "ok", "warn", "bad"
RANK = {OK: 0, WARN: 1, BAD: 2}
NO_SMART_BUSES = {"Virtual", "FileBackedVirtual", "Spaces", "iSCSI", "NVMeoF", "FibreChannel"}
# Intel RST and SAS HBAs report RAID / SAS / SCSI for a single NVMe or SATA disk, so both protocols are tried there.
PROBE_NVME = {"NVMe", "RAID", "SAS", "SCSI", "Unknown"}
PROBE_ATA = {"SATA", "ATA", "RAID", "SAS", "SCSI", "Unknown"}

StorageDeviceProtocolSpecificProperty = 50
ProtocolTypeNvme = 3
NVMeDataTypeLogPage = 2
NVME_LOG_HEALTH = 0x02
NVME_HEALTH_LEN = 512
SPSD_LEN = 40

NVME_CRITICAL_BITS = {0: tr("予備領域がしきい値を下回っています"), 1: tr("温度がしきい値を超えています"),
                      2: tr("信頼性が低下しています（媒体エラー等）"), 3: tr("読み取り専用モードになっています"),
                      4: tr("揮発性メモリのバックアップが失敗しています"), 5: tr("永続メモリ領域が読み取り専用です")}

ATA_NAMES = {
    1: tr("読み取りエラー率"), 3: tr("スピンアップ時間"), 4: tr("起動・停止回数"), 5: tr("代替処理済みセクタ数"),
    7: tr("シークエラー率"), 9: tr("通電時間"), 10: tr("スピンアップ再試行回数"), 12: tr("電源投入回数"),
    177: tr("ウェアレベリング回数"), 183: tr("SATA ダウンシフト回数"), 184: tr("エンドツーエンドエラー"),
    187: tr("訂正不能エラー数（報告）"), 188: tr("コマンドタイムアウト"), 190: tr("温度（気流）"),
    192: tr("電源断による退避回数"), 193: tr("ロード・アンロード回数"), 194: tr("温度"),
    196: tr("代替処理発生回数"), 197: tr("代替処理保留中のセクタ数"), 198: tr("オフラインで訂正不能なセクタ数"),
    199: tr("UltraDMA CRC エラー数"), 231: tr("SSD 寿命残り"), 233: tr("メディア消耗指標"),
    241: tr("総書き込み量"), 242: tr("総読み込み量"),
}
# Non-zero raw values that matter most for a failing disk (Backblaze and vendor guidance).
ATA_BAD_IF_NONZERO = {187, 197, 198}
ATA_WARN_IF_NONZERO = {5, 184, 188, 196, 199}


def _item(key: str, label: str, value, level: str = OK, raw=None) -> dict:
    return {"key": key, "label": label, "value": value, "level": level, "raw": raw if raw is not None else value}


def _u128(data: bytes, off: int) -> int:
    lo, hi = struct.unpack_from("<QQ", data, off)
    return lo | (hi << 64)


# ------------------------------------------------------------------ pure parsers
def parse_nvme_health(data: bytes) -> dict:
    if len(data) < 200:
        raise ValueError(f"NVMe health log too short: {len(data)}")
    temps = [t for t in struct.unpack_from("<8H", data, 200) if t] if len(data) >= 216 else []
    return {
        "critical_warning": data[0],
        "temperature_k": struct.unpack_from("<H", data, 1)[0],
        "available_spare": data[3],
        "available_spare_threshold": data[4],
        "percentage_used": data[5],
        "data_units_read": _u128(data, 32),
        "data_units_written": _u128(data, 48),
        "host_read_commands": _u128(data, 64),
        "host_write_commands": _u128(data, 80),
        "controller_busy_minutes": _u128(data, 96),
        "power_cycles": _u128(data, 112),
        "power_on_hours": _u128(data, 128),
        "unsafe_shutdowns": _u128(data, 144),
        "media_errors": _u128(data, 160),
        "error_log_entries": _u128(data, 176),
        "warning_temp_minutes": struct.unpack_from("<I", data, 192)[0],
        "critical_temp_minutes": struct.unpack_from("<I", data, 196)[0],
        "temperature_sensors_k": temps,
    }


def _celsius(kelvin: int) -> int | None:
    return kelvin - 273 if kelvin else None


def _tb(units: int) -> str:
    return f"{units * 512000 / 1e12:.2f} TB"


def nvme_items(h: dict) -> list[dict]:
    cw = h["critical_warning"]
    if cw:
        why = " / ".join(text for bit, text in NVME_CRITICAL_BITS.items() if cw & (1 << bit)) or f"0x{cw:02X}"
        items = [_item("critical_warning", tr("重大警告"), why, BAD, f"0x{cw:02X}")]
    else:
        items = [_item("critical_warning", tr("重大警告"), tr("なし"), OK, "0x00")]
    c = _celsius(h["temperature_k"])
    items.append(_item("temperature", tr("温度"), f"{c} °C" if c is not None else "-",
                       WARN if c is not None and c >= 70 else OK, h["temperature_k"]))
    spare, thr = h["available_spare"], h["available_spare_threshold"]
    items.append(_item("available_spare", tr("予備領域の残り"), tr("{v} %（しきい値 {t} %）", v=spare, t=thr),
                       BAD if thr and spare < thr else OK, spare))
    used = h["percentage_used"]
    items.append(_item("percentage_used", tr("寿命の使用率"), f"{used} %", BAD if used >= 100 else WARN if used >= 90 else OK, used))
    me = h["media_errors"]
    items.append(_item("media_errors", tr("媒体・データ整合性エラー"), me, WARN if me else OK))
    items.append(_item("power_on_hours", tr("通電時間"), tr("{h} 時間", h=h["power_on_hours"]), OK, h["power_on_hours"]))
    items.append(_item("power_cycles", tr("電源投入回数"), h["power_cycles"]))
    items.append(_item("unsafe_shutdowns", tr("不正な電源断"), h["unsafe_shutdowns"]))
    items.append(_item("data_units_read", tr("総読み込み量"), _tb(h["data_units_read"]), OK, h["data_units_read"]))
    items.append(_item("data_units_written", tr("総書き込み量"), _tb(h["data_units_written"]), OK, h["data_units_written"]))
    items.append(_item("error_log_entries", tr("エラーログ件数"), h["error_log_entries"]))
    return items


def parse_ata_attributes(vendor_specific: bytes, thresholds: bytes | None = None) -> list[dict]:
    """ATA SMART READ DATA table (as returned in MSStorageDriver_FailurePredictData.VendorSpecific)."""
    thr = {}
    if thresholds:
        for i in range(30):
            off = 2 + i * 12
            if off + 2 <= len(thresholds) and thresholds[off]:
                thr[thresholds[off]] = thresholds[off + 1]
    out = []
    for i in range(30):
        off = 2 + i * 12
        if off + 12 > len(vendor_specific):
            break
        aid = vendor_specific[off]
        if aid == 0:
            continue
        flags = struct.unpack_from("<H", vendor_specific, off + 1)[0]
        cur, worst = vendor_specific[off + 3], vendor_specific[off + 4]
        raw = int.from_bytes(vendor_specific[off + 5:off + 11], "little")
        out.append({"id": aid, "name": ATA_NAMES.get(aid, tr("ベンダー固有")), "flags": flags, "current": cur,
                    "worst": worst, "threshold": thr.get(aid), "raw": raw})
    return out


def ata_level(a: dict) -> str:
    t = a.get("threshold")
    if t and a["current"] and a["current"] <= t and a["flags"] & 1:
        return BAD
    raw = a["raw"] & 0xFFFFFFFF if a["id"] in ATA_BAD_IF_NONZERO | ATA_WARN_IF_NONZERO else a["raw"]
    if a["id"] in ATA_BAD_IF_NONZERO and raw:
        return BAD
    if a["id"] in ATA_WARN_IF_NONZERO and raw:
        return WARN
    if a["id"] == 194 and (a["raw"] & 0xFF) >= 55:
        return WARN
    return OK


def ata_items(attrs: list[dict]) -> list[dict]:
    items = []
    for a in attrs:
        raw = a["raw"]
        if a["id"] in (190, 194):
            value = f"{raw & 0xFF} °C"
        elif a["id"] == 9:
            value = tr("{h} 時間", h=raw & 0xFFFFFFFF)
        elif a["id"] in ATA_BAD_IF_NONZERO | ATA_WARN_IF_NONZERO:
            value = raw & 0xFFFFFFFF
        else:
            value = raw
        items.append(_item(f"ata_{a['id']}", f"{a['id']} {a['name']}", value, ata_level(a), raw))
    return items


RELIABILITY_FIELDS = (
    ("Temperature", tr("温度"), "°C"), ("TemperatureMax", tr("最高温度"), "°C"),
    ("PowerOnHours", tr("通電時間"), "h"), ("StartStopCycleCount", tr("起動・停止回数"), ""),
    ("ReadErrorsUncorrected", tr("訂正不能な読み取りエラー"), ""), ("ReadErrorsTotal", tr("読み取りエラー（合計）"), ""),
    ("ReadErrorsCorrected", tr("訂正済みの読み取りエラー"), ""),
    ("WriteErrorsUncorrected", tr("訂正不能な書き込みエラー"), ""), ("WriteErrorsTotal", tr("書き込みエラー（合計）"), ""),
    ("Wear", tr("寿命の使用率"), "%"), ("ReadLatencyMax", tr("最大読み取り遅延"), "ms"),
)


def reliability_items(rc: dict) -> list[dict]:
    items = []
    for key, label, unit in RELIABILITY_FIELDS:
        v = rc.get(key)
        if v is None or (key in ("Temperature", "TemperatureMax") and v == 0):
            continue
        level = OK
        if key in ("ReadErrorsUncorrected", "WriteErrorsUncorrected") and v:
            level = WARN
        elif key == "Wear":
            level = BAD if v >= 100 else WARN if v >= 90 else OK
        elif key == "Temperature" and v >= 70:
            level = WARN
        items.append(_item(f"rc_{key}", label, f"{v} {unit}".strip(), level, v))
    return items


RELIABILITY_MEANINGFUL = ("PowerOnHours", "StartStopCycleCount", "ReadErrorsUncorrected", "ReadErrorsTotal",
                          "ReadErrorsCorrected", "WriteErrorsUncorrected", "WriteErrorsTotal")


def reliability_meaningful(rc: dict) -> bool:
    """USB bridges answer with an all-zero counter; that is no data, not a healthy disk."""
    return bool(rc.get("Temperature")) or any(rc.get(k_) for k_ in RELIABILITY_MEANINGFUL)


def overall(items: list[dict], predict_failure: bool | None = None) -> str:
    worst = max((RANK[i["level"]] for i in items), default=0)
    if predict_failure:
        worst = RANK[BAD]
    return {0: OK, 1: WARN, 2: BAD}[worst]


SUMMARY = {OK: tr("異常の兆候はありません"), WARN: tr("注意が必要な値があります"),
           BAD: tr("故障の兆候があります。読める範囲を先に取得してください")}


# ------------------------------------------------------------------ readers
def nvme_health_log(h: int) -> bytes:
    spsd = struct.pack("<IIIIIIIIII", ProtocolTypeNvme, NVMeDataTypeLogPage, NVME_LOG_HEALTH, 0,
                       SPSD_LEN, NVME_HEALTH_LEN, 0, 0, 0, 0)
    q = struct.pack("<II", StorageDeviceProtocolSpecificProperty, 0) + spsd + b"\0" * NVME_HEALTH_LEN
    out = k.ioctl(h, storage.IOCTL_STORAGE_QUERY_PROPERTY, q, len(q), grow=False)
    off, length = struct.unpack_from("<II", out, 8 + 16)
    start = 8 + off
    if length < 200 or start + length > len(out):
        raise OSError(f"NVMe health log: unexpected layout offset={off} length={length} size={len(out)}")
    return out[start:start + length]


def read_nvme(number: int) -> dict:
    h = k.open_query_handle(rf"\\.\PhysicalDrive{number}")
    try:
        return parse_nvme_health(nvme_health_log(h))
    finally:
        k.close(h)


StorageDeviceTrimProperty = 8
StorageDeviceLBProvisioningProperty = 11
NVMeDataTypeIdentify = 1
ProtocolTypeAta = 2
AtaDataTypeIdentify = 1
DEALLOC_READ = {"zeros": tr("ゼロが返る"), "ones": tr("FFh が返る"), "unknown": tr("不明（媒体が報告しない）")}


def parse_lb_provisioning(buf: bytes) -> dict:
    flags = buf[8]
    max_lba, max_desc = struct.unpack_from("<II", buf, 32) if len(buf) >= 40 else (None, None)
    return {"thin_provisioning": bool(flags & 1), "read_zeros": bool(flags & 2),
            "optimal_unmap_granularity": struct.unpack_from("<Q", buf, 16)[0] if len(buf) >= 24 else None,
            "max_unmap_lba_count": max_lba}


def parse_nvme_dlfeat(dlfeat: int) -> str:
    return {1: "zeros", 2: "ones"}.get(dlfeat & 7, "unknown")


def parse_ata_identify_trim(ident: bytes) -> dict:
    w69 = struct.unpack_from("<H", ident, 69 * 2)[0]
    w169 = struct.unpack_from("<H", ident, 169 * 2)[0]
    read = "zeros" if w69 & (1 << 5) else "unknown"
    return {"trim_supported": bool(w169 & 1), "drat": bool(w69 & (1 << 14)), "rzat": bool(w69 & (1 << 5)),
            "deallocated_read": read}


def _protocol_data(h: int, protocol: int, data_type: int, value: int, sub: int, length: int) -> bytes:
    spsd = struct.pack("<IIIIIIIIII", protocol, data_type, value, sub, SPSD_LEN, length, 0, 0, 0, 0)
    q = struct.pack("<II", StorageDeviceProtocolSpecificProperty, 0) + spsd + b"\0" * length
    out = k.ioctl(h, storage.IOCTL_STORAGE_QUERY_PROPERTY, q, len(q), grow=False)
    off, got = struct.unpack_from("<II", out, 8 + 16)
    start = 8 + off
    if got == 0 or start + got > len(out):
        raise OSError(f"protocol data: unexpected layout offset={off} length={got} size={len(out)}")
    return out[start:start + got]


def _os_delete_notify() -> dict:
    import winreg
    out = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as key:
            for name, fs in (("DisableDeleteNotification", "NTFS"), ("RefsDisableDeleteNotification", "ReFS")):
                try:
                    out[fs] = not bool(winreg.QueryValueEx(key, name)[0])
                except OSError:
                    pass
    except OSError:
        pass
    return out


def read_trim(number: int, bus: str) -> dict:
    """TRIM / deallocate behaviour; query handle only."""
    t: dict = {"errors": []}
    h = k.open_query_handle(rf"\\.\PhysicalDrive{number}")
    try:
        try:
            buf = k.ioctl(h, storage.IOCTL_STORAGE_QUERY_PROPERTY,
                          struct.pack("<II4s", StorageDeviceTrimProperty, 0, b"\0" * 4), 16, grow=False)
            t["trim_enabled"] = bool(buf[8])
        except OSError as e:
            t["errors"].append(f"StorageDeviceTrimProperty: {e}")
        try:
            buf = k.ioctl(h, storage.IOCTL_STORAGE_QUERY_PROPERTY,
                          struct.pack("<II4s", StorageDeviceLBProvisioningProperty, 0, b"\0" * 4), 64, grow=False)
            t["lb_provisioning"] = parse_lb_provisioning(buf)
        except OSError as e:
            t["errors"].append(f"StorageDeviceLBProvisioningProperty: {e}")
        if bus in PROBE_NVME:
            try:
                ns = _protocol_data(h, ProtocolTypeNvme, NVMeDataTypeIdentify, 0, 1, 4096)
                t["nvme_dlfeat"] = ns[33]
                t["deallocated_read"] = parse_nvme_dlfeat(ns[33])
            except OSError as e:
                t["errors"].append(f"NVMe Identify Namespace: {e}")
        if bus in PROBE_ATA and "nvme_dlfeat" not in t:
            try:
                t["ata"] = parse_ata_identify_trim(_protocol_data(h, ProtocolTypeAta, AtaDataTypeIdentify, 0, 0, 512))
                t["deallocated_read"] = t["ata"]["deallocated_read"]
            except OSError as e:
                t["errors"].append(f"ATA IDENTIFY: {e}")
    finally:
        k.close(h)
    if "deallocated_read" not in t and (t.get("lb_provisioning") or {}).get("read_zeros"):
        t["deallocated_read"] = "zeros"
    t["os_delete_notify"] = _os_delete_notify()
    return t


def trim_state(t: dict | None) -> str:
    if not t or "trim_enabled" not in t:
        return tr("不明")
    if not t["trim_enabled"]:
        return tr("無効または非対応")
    text = tr("有効")
    read = t.get("deallocated_read")
    if read and read != "unknown":
        text += tr("（解放された領域を読むと{what}）", what=DEALLOC_READ[read])
    return text


def trim_text(t: dict | None) -> str:
    return "TRIM: " + trim_state(t)


def trim_lines(t: dict | None) -> list[str]:
    if not t:
        return []
    L = [tr("  TRIM           : {v}", v=trim_state(t))]
    if t.get("deallocated_read"):
        L.append(tr("  解放領域の読出し: {v}", v=DEALLOC_READ[t["deallocated_read"]]))
    if "nvme_dlfeat" in t:
        L.append(f"  NVMe DLFEAT    : 0x{t['nvme_dlfeat']:02X}")
    a = t.get("ata")
    if a:
        L.append(tr("  ATA IDENTIFY   : TRIM 対応 {trim} / DRAT {drat} / RZAT {rzat}", trim=a["trim_supported"],
                    drat=a["drat"], rzat=a["rzat"]))
    lbp = t.get("lb_provisioning")
    if lbp:
        L.append(tr("  論理ブロックプロビジョニング: シン {thin} / ReadZeros {rz} / 最大 UNMAP {n} ブロック",
                    thin=lbp["thin_provisioning"], rz=lbp["read_zeros"], n=lbp["max_unmap_lba_count"]))
    for fs, on in (t.get("os_delete_notify") or {}).items():
        L.append(tr("  OS の TRIM 通知({fs}): {v}", fs=fs, v=tr("有効") if on else tr("無効")))
    if t.get("trim_enabled"):
        L.append(tr("  注記           : TRIM が有効な SSD では、削除済みデータが取得前に媒体内部で消去されている"
                    "ことがあります。その領域はイメージ上ゼロ等になります。"))
    for e in t.get("errors") or []:
        L.append(tr("  取得できなかった情報: {v}", v=e))
    return L


def _wmi(namespace: str):
    import win32com.client
    return win32com.client.GetObject(rf"winmgmts:{{impersonationLevel=impersonate}}!\\.\{namespace}")


def read_reliability(number: int) -> dict | None:
    with crashlog.suspended():
        svc = _wmi(r"root\Microsoft\Windows\Storage")
        for pd in svc.ExecQuery(f"SELECT * FROM MSFT_PhysicalDisk WHERE DeviceId = '{int(number)}'"):
            for rc in svc.ExecQuery(f"ASSOCIATORS OF {{{pd.Path_.RelPath}}} "
                                    "WHERE AssocClass = MSFT_PhysicalDiskToStorageReliabilityCounter"):
                out = {}
                for key, _l, _u in RELIABILITY_FIELDS:
                    try:
                        v = getattr(rc, key)
                    except AttributeError:
                        continue
                    if v is not None:
                        out[key] = int(v)
                return out
    return None


def _instance_matches(wmi_instance: str, pnp_instance: str) -> bool:
    a = wmi_instance.upper()
    b = pnp_instance.upper()
    return bool(b) and (a == b or a.startswith(b + "_"))


def read_failure_predict(instance_id: str) -> dict | None:
    if not instance_id:
        return None
    with crashlog.suspended():
        svc = _wmi(r"root\wmi")
        out: dict = {}
        for o in svc.ExecQuery("SELECT * FROM MSStorageDriver_FailurePredictStatus"):
            if _instance_matches(str(o.InstanceName), instance_id):
                out["predict_failure"] = bool(o.PredictFailure)
                out["reason"] = int(o.Reason or 0)
        if not out:
            return None
        data = thr = None
        for o in svc.ExecQuery("SELECT * FROM MSStorageDriver_FailurePredictData"):
            if _instance_matches(str(o.InstanceName), instance_id):
                data = bytes(o.VendorSpecific or b"")
        try:
            for o in svc.ExecQuery("SELECT * FROM MSStorageDriver_FailurePredictThresholds"):
                if _instance_matches(str(o.InstanceName), instance_id):
                    thr = bytes(o.VendorSpecific or b"")
        except Exception:
            pass
        if data:
            out["attributes"] = parse_ata_attributes(data, thr)
        return out


def _err(e: Exception) -> str:
    return f"{type(e).__name__}: {e}"


def read_disk(disk) -> dict:
    """disk: DiskInfo or a dict with number / bus_type / instance_id.  Never raises."""
    get = disk.get if isinstance(disk, dict) else (lambda n, d=None: getattr(disk, n, d))
    number, bus, inst = get("number"), get("bus_type") or "", get("instance_id") or ""
    st: dict = {"disk": number, "bus_type": bus, "available": False, "health": None, "summary": "",
                "methods": [], "items": [], "attributes": [], "predict_failure": None, "reasons": []}
    admin = k.is_admin()
    st["admin"] = admin
    try:
        st["trim"] = read_trim(number, bus)
    except Exception as e:
        st["reasons"].append(tr("TRIM 情報: {e}", e=_err(e)))
    if bus in NO_SMART_BUSES:
        st["summary"] = tr("この種類のディスクには SMART 情報がありません")
        st["reasons"].append(tr("接続方式 {bus} は SMART の対象外です", bus=bus))
        return st
    try:
        import pythoncom
        pythoncom.CoInitialize()
    except Exception:
        pass
    items: list[dict] = []
    if bus in PROBE_NVME:
        try:
            nv = read_nvme(number)
            st["nvme"] = nv
            items += nvme_items(nv)
            st["methods"].append(tr("NVMe Health 情報（IOCTL_STORAGE_QUERY_PROPERTY・照会用ハンドル）"))
        except Exception as e:
            st["reasons"].append(tr("NVMe Health 情報: {e}", e=_err(e)))
    if admin:
        try:
            fp = read_failure_predict(inst)
            if fp is None:
                st["reasons"].append(tr("WMI MSStorageDriver_FailurePredictStatus: 該当なし"))
            else:
                st["predict_failure"] = fp.get("predict_failure")
                if "nvme" in st:
                    # Windows fills this table for NVMe from the health log; the log itself is the original.
                    st["wmi_nvme_attributes"] = fp.get("attributes") or []
                else:
                    st["attributes"] = fp.get("attributes") or []
                if st["predict_failure"] is not None:
                    items.insert(0, _item("predict_failure", tr("故障予測"),
                                          tr("故障の予兆あり") if st["predict_failure"] else tr("予兆なし"),
                                          BAD if st["predict_failure"] else OK, st["predict_failure"]))
                items += ata_items(st["attributes"])
                st["methods"].append("WMI MSStorageDriver_FailurePredict*")
        except Exception as e:
            st["reasons"].append(tr("WMI MSStorageDriver_FailurePredict*: {e}", e=_err(e)))
        try:
            rc = read_reliability(number)
            if rc and not reliability_meaningful(rc):
                st["reliability"] = rc
                st["reasons"].append(tr("WMI MSFT_StorageReliabilityCounter: 有効な値なし（温度・通電時間・エラー数が空）"))
            elif rc and "nvme" in st:
                # Recorded only: on NVMe it disagreed with the health log (60 °C / Wear 0 vs 43 °C / 9 % used).
                st["reliability"] = rc
            elif rc:
                st["reliability"] = rc
                have = {i["label"] for i in items}
                items += [i for i in reliability_items(rc) if i["label"] not in have]
                st["methods"].append("WMI MSFT_StorageReliabilityCounter")
            else:
                st["reasons"].append(tr("WMI MSFT_StorageReliabilityCounter: 該当なし"))
        except Exception as e:
            st["reasons"].append(tr("WMI MSFT_StorageReliabilityCounter: {e}", e=_err(e)))
    st["items"] = items
    if items:
        st["available"] = True
        st["health"] = overall(items, st["predict_failure"])
        st["summary"] = SUMMARY[st["health"]]
    elif not admin:
        st["summary"] = tr("管理者として起動すると表示されます")
    else:
        st["summary"] = tr("この接続では SMART 情報を取得できません")
    return st


def read_disk_with_timeout(disk, timeout: float = 60.0) -> dict:
    """A failing disk can stall SMART queries; give up after ``timeout`` seconds and carry on."""
    box: dict = {}
    t = threading.Thread(target=lambda: box.setdefault("r", read_disk(disk)), daemon=True, name="smart")
    t.start()
    t.join(timeout)
    if "r" in box:
        return box["r"]
    number = disk.get("number") if isinstance(disk, dict) else getattr(disk, "number", None)
    return {"disk": number, "available": False, "health": None, "items": [], "attributes": [], "methods": [],
            "summary": tr("SMART 情報の読み取りが {sec} 秒以内に終わりませんでした", sec=int(timeout)),
            "reasons": [tr("タイムアウト（{sec} 秒）", sec=int(timeout))], "predict_failure": None}


def source_disks(source: dict) -> list[dict]:
    """Physical disks behind an acquisition source spec (disk: itself, volume: its member disks)."""
    if source.get("kind") == "disk":
        fp = source.get("fingerprint") or {}
        if fp.get("number") is None:
            return []
        return [{"number": fp["number"], "instance_id": fp.get("instance_id", ""), "bus_type": source.get("bus_type", ""),
                 "serial": fp.get("serial", "")}]
    if source.get("kind") == "volume":
        buses = source.get("buses") or []
        out = []
        for i, fp in enumerate(source.get("member_fingerprints") or []):
            out.append({"number": fp.get("number"), "instance_id": fp.get("instance_id", ""),
                        "bus_type": buses[i] if i < len(buses) else "", "serial": fp.get("serial", "")})
        return [d for d in out if d["number"] is not None]
    return []


def capture(source: dict, log=None, timeout: float = 60.0) -> list[dict]:
    """Read SMART of every disk behind ``source`` for the acquisition log.  Never raises."""
    import time
    out = []
    for d in source_disks(source):
        st = read_disk_with_timeout(d, timeout)
        st["read_at"] = time.strftime("%Y-%m-%d %H:%M:%S%z")
        out.append(st)
        if log:
            msg = tr("SMART: PhysicalDrive{disk} {summary}", disk=d["number"], summary=st.get("summary"))
            short = short_text(st)
            log(msg + (f" ({short})" if short else ""))
    return out


# ------------------------------------------------------------------ text for logs / screens
LEVEL_MARK = {OK: "", WARN: tr("［注意］"), BAD: tr("［要注意］")}


def _pad(text: str, width: int) -> str:
    w = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)
    return text + " " * max(0, width - w)


def report_lines(st: dict | None) -> list[str]:
    if not st:
        return []
    L = [tr("[SMART]")]
    L.append(tr("  対象           : PhysicalDrive{disk}（{bus}）", disk=st.get("disk"), bus=st.get("bus_type") or "-"))
    L.append(tr("  判定           : {summary}", summary=st.get("summary") or "-"))
    if st.get("read_at"):
        L.append(tr("  読み取り日時   : {v}", v=st["read_at"]))
    for m in st.get("methods") or []:
        L.append(tr("  取得方法       : {v}", v=m))
    for i in st.get("items") or []:
        if i["key"].startswith("ata_"):
            continue
        L.append(f"  {LEVEL_MARK.get(i['level'], '')}{i['label']}: {i['value']}")
    attrs = st.get("attributes") or []
    if attrs:
        L.append("   ID  " + _pad(tr("項目"), 32) + "  cur  worst  thr  raw")
        for a in attrs:
            mark = LEVEL_MARK.get(ata_level(a), "")
            L.append(f"  {a['id']:>3}  {_pad(a['name'], 32)}  {a['current']:>3}  {a['worst']:>5}  "
                     f"{a['threshold'] if a.get('threshold') is not None else '-':>3}  {a['raw']}  {mark}")
    L += trim_lines(st.get("trim"))
    for r in st.get("reasons") or []:
        L.append(tr("  取得できなかった情報: {v}", v=r))
    L.append("")
    return L


def short_text(st: dict | None) -> str:
    if not st:
        return ""
    picks = [i for i in st.get("items") or [] if i["level"] != OK]
    keys = ("temperature", "rc_Temperature", "ata_194", "power_on_hours", "rc_PowerOnHours", "ata_9",
            "percentage_used", "rc_Wear", "available_spare")
    picks += [i for i in st.get("items") or [] if i["key"] in keys and i["level"] == OK]
    seen, parts = set(), []
    for i in picks:
        if i["label"] in seen:
            continue
        seen.add(i["label"])
        parts.append(f"{LEVEL_MARK.get(i['level'], '')}{i['label']} {i['value']}")
    return " / ".join(parts[:6])
