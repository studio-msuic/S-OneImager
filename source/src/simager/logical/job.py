"""Logical acquisition job (AFF4-L), independent of the GUI.

  1. safety checks (the same rules as physical acquisition: nothing is written to a
     physical disk or network share that holds a source)
  2. media / CPU / RAM survey -> starting values for the Auto Performance Controller
  3. acquisition (logical.engine) into <name>.aff4.partial
  4. container finalize + rename, manifest.json / manifest.csv
  5. verification: S-Imager reader and pyaff4 (independent)
  6. TXT / JSON log (existing log folder rules)
"""
from __future__ import annotations

import os
import platform
import threading
import time
import traceback

from .. import APP_NAME, __version__, i18n
from ..acqlog import report
from ..i18n import tr
from ..engine.formats.aff4l import Aff4LWriter
from ..engine.formats.base import PARTIAL
from ..engine.stop import Either
from ..device import bitlocker_plan as bp
from ..device import clock
from ..safety import checks
from ..winapi import storage
from ..winapi import kernel as k
from ..winapi.fileinfo import is_link
from ..winapi.fileinfo import long_path as L
from . import manifest
from . import rawsource
from .engine import JobAbort, LogicalAcquisition

STATUS_JA = {
    "COMPLETE": tr("取得完了"),
    "PARTIAL": tr("部分取得（取得できなかった項目あり・manifest 参照）"),
    "CANCELLED": tr("ユーザーキャンセル（途中まで）"),
    "SOURCE_DISCONNECTED": tr("媒体切断（取得元に接続できなくなった）"),
    "DEST_DISCONNECTED": tr("保存先切断"),
    "DISK_FULL": tr("保存先の容量不足"),
    "DEST_ERROR": tr("保存先への書き込み失敗"),
    "AFF4_FAILED": tr("AFF4-L 生成失敗"),
    "BLOCKED": tr("安全確認により取得せず"),
    "FAILED": tr("異常終了"),
}
UNKNOWN = tr("不明")
INITIAL = {  # starting values only; the controller measures and adjusts during acquisition
    "HDD": {"read": 1, "metadata": 2, "enumerate": 1},
    "SSD": {"read": 4, "metadata": 4, "enumerate": 2},
    "NVMe": {"read": 6, "metadata": 6, "enumerate": 2},
    "NAS": {"read": 4, "metadata": 6, "enumerate": 4},
    "USB": {"read": 2, "metadata": 2, "enumerate": 1},
    UNKNOWN: {"read": 2, "metadata": 2, "enumerate": 1},
}
MAX_READ = {"HDD": 4, "USB": 8}


def planned_outputs(spec: dict) -> list[str]:
    o = spec["output"]
    base = os.path.join(o["dest_dir"], o["base_name"])
    names = [base + ".aff4", base + ".manifest.json", base + ".manifest.csv"]
    temps = [f"{base}.{i}.mft.tmp" for i in range(1, len(spec.get("sources", [])) + 1)]
    return names + [base + ".aff4" + PARTIAL] + temps


def last_access_setting() -> dict:
    """NtfsDisableLastAccessUpdate of this PC (read only)."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as key:
            v = int(winreg.QueryValueEx(key, "NtfsDisableLastAccessUpdate")[0])
    except OSError:
        return {"value": None, "text": tr("最終アクセス日時の更新設定を読み取れません")}
    state = tr("更新しない") if v & 1 else tr("更新する")
    mode = tr("システム管理") if v & 0x80000000 else tr("ユーザー設定")
    return {"value": v, "enabled": not v & 1,
            "text": tr("この PC は NTFS の最終アクセス日時を{state}設定です（{mode}、NtfsDisableLastAccessUpdate = 0x{v:08X}）",
                       state=state, mode=mode, v=v)}


def source_spec(paths: list[str], resolver) -> checks.SourceSpec:
    disks, shares = set(), []
    places = []
    for p in paths:
        places.append(p)
        if is_link(p):
            # a link is recorded, not followed: what is read is the link itself, on the disk of the folder holding it
            places.append(os.path.dirname(os.path.abspath(p)))
    for p in places:
        loc = resolver.resolve(p)
        if loc.kind == "network" and loc.unc_server:
            shares.append((loc.unc_server, loc.unc_share))
        disks.update(loc.disk_numbers or [])
    return checks.SourceSpec("logical", "; ".join(paths[:3]) + (" ..." if len(paths) > 3 else ""), sorted(disks),
                             image_paths=list(paths), identity_status=checks.SAFE, network_shares=shares)


def on_this_pc(medium: dict) -> bool:
    """取得元が取得を実行している PC の内蔵ディスク上か（USB・ネットワーク・種類不明は含めない）。"""
    return medium.get("kind") in ("SSD", "NVMe", "HDD") and not medium.get("usb_devices")


def all_on_this_pc(paths: list[str], resolver=None) -> bool:
    if not paths:
        return False
    try:
        resolver = resolver or checks.Resolver()
        return all(on_this_pc(medium_of(p, resolver)) for p in paths)
    except Exception:
        return False


def medium_of(path: str, resolver) -> dict:
    loc = resolver.resolve(path)
    if loc.kind == "network":
        return {"path": path, "kind": "NAS", "detail": tr("ネットワーク共有 {path}", path=loc.unc_path), "disks": []}
    kinds, details = [], []
    for n in loc.disk_numbers or []:
        try:
            h = k.open_query_handle(f"\\\\.\\PhysicalDrive{n}")
        except OSError as e:
            details.append(tr("PhysicalDrive{n}: 情報取得不可 {e}", n=n, e=e))
            continue
        try:
            d = storage.device_descriptor(h)
            bus = d.get("bus_type", "")
            pen = storage.seek_penalty(h)
            kind = ("USB" if bus == "USB" else "NVMe" if bus == "NVMe" else
                    "HDD" if pen else "SSD" if pen is False else UNKNOWN)
            kinds.append(kind)
            details.append(tr("PhysicalDrive{n}: {product} バス={bus} シーク遅延={pen}", n=n, product=d.get('product', ''),
                              bus=bus, pen=pen))
        except OSError as e:
            details.append(tr("PhysicalDrive{n}: 情報取得不可 {e}", n=n, e=e))
        finally:
            k.close(h)
    order = ["HDD", "USB", UNKNOWN, "SSD", "NVMe"]
    kind = min(kinds, key=order.index) if kinds else UNKNOWN
    usb = usb_devices_of(loc.disk_numbers or [], "USB" in kinds, details)
    return {"path": path, "kind": kind, "detail": "; ".join(details), "disks": loc.disk_numbers or [],
            "usb_devices": usb}


def usb_devices_of(disk_numbers: list[int], any_usb: bool, details: list[str]) -> list[dict]:
    """USB device each disk is connected through (instance ID etc.), as recorded for physical sources."""
    if not any_usb or not disk_numbers:
        return []
    from ..winapi import setupapi
    try:
        interfaces = setupapi.disk_interfaces()
    except OSError as e:
        details.append(tr("USB 機器の情報を取得できません: {e}", e=e))
        return []
    return [interfaces[n]["usb"] for n in disk_numbers if (interfaces.get(n) or {}).get("usb")]


def machine_info() -> dict:
    out = {"cpu": platform.processor() or platform.machine(), "logical_cpus": os.cpu_count()}
    try:
        import psutil
        vm = psutil.virtual_memory()
        out.update(ram_total=vm.total, ram_available=vm.available, physical_cpus=psutil.cpu_count(logical=False))
    except Exception:
        pass
    return out


def initial_values(media: list[dict], cpus: int, perf: dict) -> tuple[dict, dict]:
    slowest = min((m["kind"] for m in media), key=list(INITIAL).index) if media else UNKNOWN
    start = dict(INITIAL.get(slowest, INITIAL[UNKNOWN]))
    start["compress"] = max(1, min(cpus - 1, 4))
    start["queue_depth"] = int(perf.get("queue_depth", 64))
    if not perf.get("auto_tune", True):
        for key in ("read", "metadata", "enumerate", "compress"):
            if perf.get(f"{key}_workers"):
                start[key] = int(perf[f"{key}_workers"])
    mx = {"read": MAX_READ.get(slowest, 16), "metadata": 16, "enumerate": 8, "compress": max(1, cpus)}
    for key in start:
        if key in mx:
            start[key] = min(start[key], mx[key])
    return start, mx


def _mib(n) -> str:
    return f"{int(n) >> 20:,} MiB" if n is not None else "-"


def text_report(r: dict) -> str:
    L = [tr("{app} {version}  論理保全（AFF4-L）ログ", app=APP_NAME, version=__version__), "=" * 60]
    add = L.append
    add(tr("結果: {v}", v=STATUS_JA.get(r.get('status'), r.get('status'))))
    v = r.get("verification") or {}
    if report.verify_shown(v.get("status")):
        add(tr("検証: {v}", v=v["status"]))
    for rd in v.get("readers", []) if report.verify_shown(v.get("status")) else []:
        add(tr("  - {reader}: {status}  件数 {found}/{expected}  所要 {sec} 秒", reader=rd.get('reader'),
               status=rd.get('status'), found=rd.get('files_found'), expected=rd.get('files_expected'),
               sec=rd.get('elapsed', '-')))
        for pr in rd.get("problems", [])[:20]:
            add(f"      {pr}")
    add(tr("開始: {start}   終了: {end}", start=r.get('started'), end=r.get('finished')))
    add("")
    L += report.case_lines((r.get("spec") or {}).get("case"))
    L += clock.report_lines((r.get("spec") or {}).get("clock_check"), r.get("ntp"))
    add(tr("[取得元]"))
    for m in r.get("media", {}).get("sources", []):
        add(tr("  {path}  種別={kind}  {detail}", path=m['path'], kind=m['kind'], detail=m.get('detail', '')))
        L += ["  " + x for x in report.usb_source_lines({"usb_devices": m.get("usb_devices")})]
    d = r.get("media", {}).get("destination")
    if d:
        add(tr("[保存先] {path}  種別={kind}  {detail}", path=d['path'], kind=d['kind'], detail=d.get('detail', '')))
    L += report.bitlocker_sections(r)
    add(tr("[出力] {files}", files=', '.join(r.get('output_files', []))))
    if r.get("container_hashes"):
        add("")
        add(tr("[コンテナのハッシュ]（AFF4-L ファイル全体。ファイルごとのハッシュは manifest とコンテナ内に記録）"))
        add(tr("  サイズ : {n:,} bytes", n=r.get("container_size") or 0))
        for n, v in r["container_hashes"].items():
            add(f"  {n.upper():<7}: {v}")
    s = r.get("summary", {})
    add("")
    add(tr("[件数]"))
    for key, line in (("files", tr("  ファイル: {v}")), ("ads", tr("  ADS: {v}")), ("dirs", tr("  フォルダ: {v}")),
                      ("ok", tr("  取得済み: {v}")), ("changed", tr("  取得中に変更あり: {v}")),
                      ("not_read", tr("  内容を取得しなかった: {v}")), ("failed", tr("  失敗: {v}")),
                      ("bytes", tr("  取得した内容の合計バイト: {v}"))):
        add(line.format(v=s.get(key, '-')))
    comp = r.get("composition", {})
    if comp:
        add(tr("  構成: 平均 {avg} B / 中央値(概算) {med} B / 64KiB 未満 {small:.1f}% / 1GiB 以上 {huge:.2f}%",
               avg=comp.get('average'), med=comp.get('median_approx'), small=comp.get('small_ratio', 0) * 100,
               huge=comp.get('huge_ratio', 0) * 100))
    add("")
    add(tr("[自動最適化]"))
    at = r.get("autotune") or {}
    add(tr("  有効: {enabled}  開始値: {start}  上限: {maximum}", enabled=at.get('enabled'), start=at.get('start'),
           maximum=at.get('maximum')))
    add(tr("  メモリ上限: {text}", text=at.get('memory_text', '')))
    mem = at.get("memory") or {}
    if mem:
        hist = mem.get("history") or []
        add(tr("  メモリ上限の方式: {mode}  最終 {final}  変更 {n} 回", mode=mem.get('mode'), final=_mib(mem.get('final')),
               n=len(hist)))
        for x in hist[:100]:
            add(tr("    +{el}s {before} → {after}（{reason}）", el=x['elapsed'], before=_mib(x['before']),
                   after=_mib(x['after']), reason=x['reason']))
        if len(hist) > 100:
            add(tr("    …ほか {n} 回（JSON ログ参照）", n=len(hist) - 100))
    add(tr("  最終値: {v}", v=at.get('final')))
    for dcs in at.get("decisions", []):
        add(tr("  +{el}s {knob} {before}→{cand} {result} 比 {ratios} 律速={bn} CPU={cpu} : {reason}", el=dcs['elapsed'],
               knob=dcs['knob'], before=dcs['before'], cand=dcs['candidate'], result=dcs['result'],
               ratios=dcs['ratios'], bn=dcs['bottleneck'], cpu=dcs.get('cpu'), reason=dcs['reason']))
    dr = r.get("direct_read") or {}
    add("")
    add(tr("[セクタ直接読みと取得開始時の記録]"))
    if dr.get("last_access"):
        add(f"  {dr['last_access']}")
    for v in dr.get("volumes", []):
        if v.get("error"):
            add(tr("  {vol}（{fs}）: $MFT を保存できませんでした: {e}", vol=v["volume"], fs=v["filesystem"], e=v["error"]))
        else:
            add(tr("  {vol}（{fs}）: 取得開始 {t} に $MFT（{size:,} バイト、レコード {rs} バイト）を保存し、$LogFile・$UsnJrnl:$J と一緒にコンテナに格納",
                   vol=v["volume"], fs=v["filesystem"], t=v.get("started"), size=v.get("mft_size") or 0,
                   rs=v.get("record_size")))
            if v.get("usn_skipped"):
                add(tr("    $UsnJrnl:$J は {size:,} バイトのうち先頭 {skip:,} バイトがスパース（データなし）のため、その後ろを格納",
                       size=v.get("usn_size") or 0, skip=v["usn_skipped"]))
    for line in dr.get("fallback", []):
        add(f"  {line}")
    cnt = dr.get("counts") or {}
    add(tr("  読み取り経路: セクタ直接読み {raw} 件 / Windows 経由 {win} 件", raw=cnt.get("raw", 0), win=cnt.get("windows", 0)))
    for why, n in (dr.get("windows_reasons") or {}).items():
        add(tr("    Windows 経由 {n} 件: {why}", n=n, why=why))
    add("")
    add(tr("[書込み防止の保証範囲]"))
    add(tr("  取得元のファイル・フォルダは読み取り専用ハンドル（書込み権限なし）でのみ開きます。"))
    add(tr("  取得元の物理ディスク・共有へのログ・一時ファイル・キャッシュ・manifest の出力は安全確認で禁止しています。"))
    add(tr("  セクタ直接読みしたファイル・フォルダは、Windows のファイル機能で中身・一覧を読まないため、アクセス日時を変えません。"))
    add(tr("  Windows 経由で読んだファイル・フォルダは、この PC の設定によりアクセス日時が更新されることがあります（manifest の読み取り経路欄）。更新前の値は読む前に記録しています。"))
    if r.get("failures"):
        add("")
        add(tr("[取得できなかった項目（先頭 200 件、全件は manifest）]"))
        for f in r["failures"][:200]:
            add(f"  {f}")
    if r.get("messages"):
        add("")
        add(tr("[メッセージ]"))
        L += [f"  {m}" for m in r["messages"]]
    return "\n".join(L) + "\n"


def write_logs(r: dict, spec: dict, previous: dict | None = None) -> dict:
    os.makedirs(L(spec["log_dir"]), exist_ok=True)
    base = previous["base"] if previous else report.unique_base(
        os.path.join(spec["log_dir"], f"{spec['output']['base_name']}_{time.strftime('%Y%m%d_%H%M%S')}"))
    over = previous is not None
    data = report._scrub(report.jsonable(r))
    import json
    report._write(base + ".log.json", json.dumps(data, ensure_ascii=False, indent=2).encode(
        "utf-8", "backslashreplace").decode("utf-8"), "utf-8", over)
    report._write(base + ".log.txt", text_report(data).encode("utf-8", "backslashreplace").decode("utf-8"),
                  "utf-8-sig", over)
    return {"base": base, "files": [base + ".log.json", base + ".log.txt"]}


class LogicalJob:
    def __init__(self, spec: dict, emit, cancel: threading.Event | None = None, resolver=None,
                 verify_cancel: threading.Event | None = None):
        n = lambda p: os.path.normpath(os.path.abspath(p)) if p else p
        spec["sources"] = [n(p) for p in spec.get("sources", [])]
        spec["output"]["dest_dir"] = n(spec["output"]["dest_dir"])
        spec["work_dir"], spec["log_dir"] = n(spec["work_dir"]), n(spec["log_dir"])
        self.spec = spec
        self.emit = emit
        self.cancel = cancel or threading.Event()
        self.stop_verify = Either(self.cancel, verify_cancel)
        self.this_pc = False
        self.resolver = resolver or checks.Resolver()
        self.result: dict = {"app": APP_NAME, "version": __version__, "language": i18n.LANG, "mode": "logical",
                             "spec": spec,
                             "status": "FAILED", "verification": {"status": "NOT_VERIFIED"},
                             "messages": []}
        self.log_info = None
        self._log_safe: bool | None = None  # None until the write locations have been classified

    def log(self, msg: str) -> None:
        self.result["messages"].append(f"{time.strftime('%H:%M:%S')} {msg}")
        self.emit({"type": "log", "message": msg})

    def run(self) -> dict:
        r = self.result
        r["started"] = time.strftime("%Y-%m-%d %H:%M:%S%z")
        try:
            self._run()
        except Exception as e:
            r["status"] = "FAILED"
            r["messages"].append(tr("異常終了: {e}", e=e))
            r["traceback"] = traceback.format_exc()
        r["finished"] = time.strftime("%Y-%m-%d %H:%M:%S%z")
        if self._log_safe is None:
            self._log_safe = checks.safe_to_write_logs(self.spec, self.resolver)
        if not self._log_safe:
            self.emit({"type": "log", "message": checks.LOG_WITHHELD})
        else:
            try:
                base = report.unique_base(os.path.join(self.spec["log_dir"], f"{self.spec['output']['base_name']}_"
                                                       f"{time.strftime('%Y%m%d_%H%M%S')}"))
                r["log_files"] = [base + ".log.json", base + ".log.txt"]
                self.log_info = write_logs(r, self.spec, {"base": base})
            except Exception as e:
                self.emit({"type": "log", "message": tr("ログ書き込み失敗: {e}", e=e)})
        self.emit({"type": "result", "result": report.jsonable(r)})
        return r

    def _bitlocker_keys(self) -> None:
        """Recovery keys of the volumes that hold the sources, into a separate file (read only)."""
        from ..device import bitlocker_check
        from ..device import bitlocker_keys as bk
        spec, o = self.spec, self.spec["output"]
        self.emit({"type": "stage", "stage": "bitlocker", "text": tr("BitLocker の回復キーを取得しています")})
        try:
            targets = bp.targets_for_paths(spec["sources"], self.resolver)
            self.result["bitlocker"] = bk.run_capture(targets, o["dest_dir"], o["base_name"], spec.get("case"), self.log,
                                                      notices_for=bp.describe, app=APP_NAME,
                                                      check_keys=bitlocker_check.check_states)
        except Exception as e:
            self.result["bitlocker"] = {"volumes": [], "failures": [tr("回復キーの取得で例外: {t}: {e}", t=type(e).__name__, e=e)]}
            self.log(tr("BitLocker の回復キーを取得できませんでした: {t}: {e}。取得は続行します", t=type(e).__name__, e=e))

    def _container_hashes(self, path: str, algs) -> None:
        from ..verification.aff4l_verify import container_hashes
        self.emit({"type": "stage", "stage": "hash", "text": tr("AFF4-L コンテナのハッシュを計算しています")})
        total = os.path.getsize(L(path)) or 1
        t0 = time.perf_counter()
        got = container_hashes(path, algs, lambda n: self.emit({"type": "verify_progress", "bytes": n, "total": total,
                                                                "elapsed": time.perf_counter() - t0}), self.stop_verify)
        if got is None:
            return
        self.result.update(container_size=total, container_hashes=got)
        self.log(tr("コンテナのハッシュ: {v}", v="  ".join(f"{n.upper()}={v}" for n, v in got.items())))

    def _run(self) -> None:
        spec, r = self.spec, self.result
        o = spec["output"]
        clock_check = spec.pop("clock_check", None)
        self.emit({"type": "stage", "stage": "safety", "text": tr("安全確認")})
        src = source_spec(spec["sources"], self.resolver)
        self._log_safe = checks.safe_to_write_logs(spec, self.resolver, source=src)
        rep = checks.run_checks(src, [o["dest_dir"]], checks.standard_work_paths(spec["work_dir"], spec["log_dir"]),
                                self.resolver, planned_outputs(spec), base_name=o["base_name"])
        rep.items = bp.notice_items_for_paths(spec["sources"], self.resolver) + rep.items
        r["safety"] = rep.to_dict()
        if not rep.can_start:
            r["status"] = "BLOCKED"
            self.log(rep.text())
            return
        self.log(tr("安全確認: すべて SAFE"))
        for line in rep.notice_lines():
            self.log(line)

        perf = spec.get("perf", {})
        media = [medium_of(p, self.resolver) for p in spec["sources"]]
        dest = medium_of(o["dest_dir"], self.resolver)
        machine = machine_info()
        start, mx = initial_values(media, machine.get("logical_cpus") or 4, perf)
        r["media"] = {"sources": media, "destination": dest, "machine": machine}
        self.this_pc = bool(media) and all(on_this_pc(m) for m in media)
        if clock_check and self.this_pc:
            spec["clock_check"] = clock_check
        self.log(tr("取得元: {sources} / 保存先: {dest}",
                    sources=", ".join(tr("{path}（{kind}）", path=m['path'], kind=m['kind']) for m in media),
                    dest=dest['kind']))
        if spec.get("bitlocker_keys"):
            self._bitlocker_keys()
        la = last_access_setting()
        fallback: list[str] = []

        def note(msg: str) -> None:
            fallback.append(msg)
            self.log(msg)
        raw = rawsource.prepare(spec["sources"], note) if spec.get("direct_read", True) else None
        r["direct_read"] = {"last_access": la["text"], "last_access_value": la["value"], "fallback": fallback,
                            "volumes": []}
        self.log(la["text"])
        try:
            self._acquire(spec, r, o, start, mx, perf, raw)
        finally:
            for v in {id(v): v for v in raw or [] if v is not None}.values():
                v.close()

    def _acquire(self, spec, r, o, start, mx, perf, raw) -> None:
        path = os.path.join(o["dest_dir"], o["base_name"] + ".aff4")
        writer = Aff4LWriter(path, compression=o.get("compression", "deflate"), level=o.get("level", 1),
                             chunk_size=32768, tool=f"{APP_NAME} {__version__}")
        writer.open()
        acq = LogicalAcquisition(spec["sources"], writer, hashes=spec.get("hashes", ("md5", "sha256")),
                                 start=start, maximum=mx, buffer_mb=perf.get("buffer_mb", 1024),
                                 auto_tune=perf.get("auto_tune", True), log=self.log, cancel=self.cancel,
                                 read_block=perf.get("read_block_kib", 1024) << 10,
                                 memory_auto=bool(perf.get("memory_auto", False)), raw=raw,
                                 scratch=None if spec.get("start_record") is False
                                 else os.path.join(o["dest_dir"], o["base_name"]))
        if spec.get("start_record") is False and raw and any(raw):
            self.log(tr("取得開始時の記録（$MFT など）は、設定により行いません"))
        r["autotune"] = {"enabled": acq.auto_tune, "start": start, "maximum": mx, "memory_text": acq.budget_text,
                         "chunk_size": writer.chunk_size,
                         "memory": {"mode": tr("自動") if acq.governor else tr("手動"), "history": [],
                                    "final": acq.budget.limit},
                         "chunk_size_reason": tr("AFF4 の標準値 32 KiB に固定（取得中は変更しない。pyaff4・参照実装と同じ）")}
        self.log(tr("メモリ上限: {text}", text=acq.budget_text))
        self.log(tr("開始値: {start}（取得元の種別から決めた初期値。取得中に実測で調整します）", start=start) if acq.auto_tune
                 else tr("並列数（固定）: {start}", start=start))
        if not acq.backup_priv:
            self.log(tr("バックアップ特権を有効にできません（管理者でない等）。アクセス権のないファイルは取得不能として記録します"))
        self.emit({"type": "stage", "stage": "acquire", "text": tr("論理保全中")})
        last = [0.0]

        def progress(snap):
            now = time.monotonic()
            if now - last[0] >= 0.5:
                last[0] = now
                snap["type"] = "logical_progress"
                snap["cpu"] = _cpu()
                self.emit(snap)

        out = acq.run(progress)
        entries = sorted(acq.entries, key=lambda e: (e["original_path"].lower(), e["type"]))
        reasons: dict[str, int] = {}
        for e in entries:
            if e.get("read_via") == "windows" and e.get("read_note") and e.get("stored_path"):
                reasons[e["read_note"]] = reasons.get(e["read_note"], 0) + 1
        r["direct_read"].update(volumes=acq.phase1, windows_reasons=reasons, counts={
            via: sum(1 for e in entries if e.get("read_via") == via and e.get("stored_path")) for via in ("raw", "windows")})
        r["autotune"]["memory"].update(history=list(acq.governor.history) if acq.governor else [],
                                       final=acq.budget.limit)
        if acq.tuner:
            r["autotune"].update(final=acq.tuner.values(), decisions=[d.to_dict() for d in acq.tuner.decisions])
        comp = acq.stats.to_dict()
        r["composition"] = comp
        ok = [e for e in entries if e["status"] in ("OK", "CHANGED_DURING_READ") and e["type"] != "directory"]
        r["summary"] = {"files": sum(e["type"] == "file" for e in entries), "ads": sum(e["type"] == "ads" for e in entries),
                        "dirs": sum(e["type"] == "directory" for e in entries), "ok": len(ok),
                        "changed": sum(e["status"] == "CHANGED_DURING_READ" for e in entries),
                        "not_read": sum(e["status"] == "NOT_READ" for e in entries),
                        "failed": sum(e["status"] == "FAILED" for e in entries),
                        "bytes": sum(e["size"] or 0 for e in ok), "container_bytes": writer.bytes_out}
        r["failures"] = [f"{e['original_path']}: {e['status']}: {e.get('error')}" for e in entries
                         if e["status"] in ("FAILED", "NOT_READ", "CHANGED_DURING_READ")]
        abort = out["abort"]
        committed = False
        try:
            self.emit({"type": "stage", "stage": "finalize", "text": tr("AFF4-L コンテナを確定しています")})
            writer.finalize(notes=spec.get("case"))
            if abort is None and not out["cancelled"]:
                r["output_files"] = writer.commit()
                committed = True
            else:
                r["output_files"] = [path + PARTIAL]
        except OSError as e:
            writer.abort()
            r["output_files"] = [path + PARTIAL]
            if abort is None:
                abort = JobAbort("AFF4_FAILED", tr("AFF4-L の確定に失敗: {e}", e=e))
        if committed:
            self.emit({"type": "acquired", "files": r["output_files"][:1], "final": True})
            self._ntp()
            self._container_hashes(r["output_files"][0], acq.hash_names)
        header = {"app": APP_NAME, "version": __version__, "format": tr("AFF4-L 1.1（pyaff4 互換レイアウト）"),
                  "container": r["output_files"][0], "complete": committed, "sources": spec["sources"],
                  "case": spec.get("case", {}), "hashes": list(acq.hash_names),
                  "created": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        if r.get("container_hashes"):
            header.update(container_size=r["container_size"], container_hashes=r["container_hashes"])
        mbase = os.path.join(o["dest_dir"], o["base_name"]) + ("" if committed else ".INCOMPLETE")
        try:
            manifest.write(entries, mbase + ".manifest.json", mbase + ".manifest.csv", header)
            r["output_files"] += [mbase + ".manifest.json", mbase + ".manifest.csv"]
        except OSError as e:
            r["messages"].append(tr("manifest の書き込み失敗: {e}", e=e))
        if abort is not None:
            r["status"] = abort.status
            r["messages"].append(str(abort.args[0]) if abort.args else abort.status)
            r["verification"] = {"status": "INCOMPLETE", "messages": [tr("取得が完了していないため検証していません")]}
            return
        if out["cancelled"]:
            r["status"] = "CANCELLED"
            r["verification"] = {"status": "INCOMPLETE", "messages": [tr("キャンセルしたため検証していません")]}
            return
        r["status"] = "PARTIAL" if r["failures"] else "COMPLETE"
        if spec.get("verify", True):
            self.emit({"type": "stage", "stage": "verify", "text": tr("AFF4-L を再読込して検証しています")})
            from ..verification.aff4l_verify import verify
            total = r["summary"]["bytes"] or 1
            t0 = time.perf_counter()

            def vprog(n):
                self.emit({"type": "verify_progress", "bytes": n % (total + 1), "total": total,
                           "elapsed": time.perf_counter() - t0})
            r["verification"] = verify(r["output_files"][0], entries, acq.hash_names,
                                       independent=spec.get("verify_independent", True), progress=vprog,
                                       cancel=self.stop_verify)
            if r["verification"]["status"] not in ("PASS", "FAIL") and self.stop_verify.is_set():
                r["verification"] = {"status": "SKIPPED"}
                self.emit({"type": "verify_skipped", "files": r["output_files"][:1]})

    def _ntp(self) -> None:
        """Like physical acquisition: after the container is final, only for sources on this PC's own disks."""
        if not (self.spec.get("ntp") and self.this_pc) or self.cancel.is_set():
            return
        from ..device import ntp
        self.emit({"type": "stage", "stage": "ntp", "text": tr("時刻サーバーに問い合わせています")})
        self.result["ntp"] = ntp.check()
        self.log(clock.ntp_text(self.result["ntp"]))


def _cpu():
    try:
        import psutil
        return psutil.cpu_percent(None)
    except Exception:
        return None


def run_logical_job(spec: dict, emit, cancel, verify_cancel=None) -> dict:
    return LogicalJob(spec, emit, cancel, verify_cancel=verify_cancel).run()
