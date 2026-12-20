"""レスキュー取得ジョブ（GUI 非依存）。

  1. 安全確認（engine.job の build_source_spec / checks.run_checks を流用）+ 保存先の容量確認
  2. 取得元を読み取り専用で開き、媒体の同一性を開いたハンドルで再確認
  3. 新規実行（一時スパース RAW + マップを作成）または再開（マップ読込 + 同一性・整合性確認）
  4. RescueEngine（単一スレッド読み取り）
     自動再開（rescue.auto_reconnect）: 取得元が切断されたら、同じ媒体が再び現れるのを待ち、
     識別情報・安全確認・再開確認をやり直して 3 から続ける（手動の再開を自動で繰り返すのと同じ）。
     同じ位置で same_spot_limit 回切断した範囲は読めない範囲として後回しにする。
  5. 完了時: RAW は <base>.dd へ改名、E01/AFF4 は既存の物理 Job を一時 RAW を取得元として実行
  6. レスキューログ（TXT/JSON）: 毎回のログは <base>_rescue_logs フォルダに残し、
     ログ保存先の直下の <base>.rescue.log.* は最新の結果で置き換える（安全確認で止まった回は置き換えない）

取得元には一切書かない。一時 RAW・マップ・ログは保存先とログフォルダにだけ作る。
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import traceback

from .. import APP_NAME, __version__, i18n
from ..acqlog import report
from ..device import defrag_pause, disk_timeout
from ..device.identity import DiskFingerprint, find_medium, verify_open_handle
from ..engine import job as job_mod
from ..engine import reader
from ..engine.job import Job
from ..engine.stop import Either
from ..i18n import tr
from ..safety import checks
from ..winapi import fileinfo as fi
from ..winapi.fileinfo import long_path as L
from ..device import sct_erc
from ..winapi import passthrough as pt
from . import affected
from . import passthrough_reader as ptr
from . import rescue_map as rm
from . import resume
from .engine import RescueEngine, RescueOptions, quarantine
from .store import RescueStore

STATUS_JA = {
    "COMPLETE": tr("取得完了（不良セクタなし）"),
    "COMPLETE_WITH_BAD_SECTORS": tr("取得完了（読み取れなかったセクタあり・ゼロ埋め・元媒体の完全取得ではない）"),
    "CANCELLED": tr("中止（再開可能。一時ファイルとマップを保持）"),
    "SOURCE_DISCONNECTED": tr("取得元の切断（再開可能。不良セクタとは記録していません）"),
    "DISK_FULL": tr("保存先の容量不足（再開可能）"),
    "DEST_DISCONNECTED": tr("保存先の切断（再開可能）"),
    "DEST_ERROR": tr("保存先への書き込み失敗（再開可能）"),
    "RESUME_MISMATCH": tr("再開を拒否（媒体または一時ファイルが保存時と一致しない）"),
    "BLOCKED": tr("安全確認により取得せず"),
    "FAILED": tr("異常終了"),
}
RESUMABLE = ("CANCELLED", "SOURCE_DISCONNECTED", "DISK_FULL", "DEST_DISCONNECTED", "DEST_ERROR")
HASH_CHUNK = 4 << 20
AFFECTED_TEXT_ROWS = 200
HISTORY_SUFFIX = "_rescue_logs"
PT_TIMEOUT = 10
PT_KINDS = ("disk",)
AUTO_DEFAULTS = {"reconnect_wait": 600.0, "reconnect_settle": 3.0, "reconnect_poll": 1.0, "same_spot_limit": 3,
                 "idle_rounds": 5}
RECONNECT_JA = {"RECONNECTED": tr("再接続・再開"), "TIMEOUT": tr("待ち時間切れ"), "CANCELLED": tr("利用者が中止"),
                "BLOCKED": tr("安全確認で停止"), "NO_PROGRESS": tr("進まないため停止"), "STOPPED": tr("再開せず終了")}
ZERO_FILL_NOTE = tr("読み取れなかった領域は出力イメージ内でゼロで埋められています。このゼロ埋めは元媒体の実際の内容ではなく、"
                    "イメージの内容だけでは本物のゼロ領域と区別できません。区別できるのはレスキューマップと本ログの不良範囲表だけです。")


class _ConvertJob(Job):
    """一時 RAW を取得元として E01/AFF4 を作る。レスキューで読めなかった範囲を読み取りエラーとして書き込みに渡す。"""
    side_note = False

    def __init__(self, *a, bad_errors=(), **kw):
        super().__init__(*a, **kw)
        self._bad_errors = list(bad_errors)

    def _acquire(self, src, src_spec):
        src.errors.extend(self._bad_errors)
        return super()._acquire(src, src_spec)


class _ReconnectBlocked(Exception):
    def __init__(self, rep: checks.SafetyReport):
        self.text = rep.text()
        self.lines = [f"[{it.status}] {it.category} / {it.label}: {it.message}" for it in rep.items
                      if it.status != checks.SAFE]
        super().__init__(self.text)


def fmt_wait(sec) -> str:
    sec = int(float(sec))
    if sec >= 60 and sec % 60 == 0:
        return tr("{n} 分", n=sec // 60)
    return tr("{n} 秒", n=sec)


def open_source_device(path: str, spec: dict):
    """A failing disk is read unbuffered: the cache manager would widen a sector read to a page (marking good
    neighbours bad) and read ahead into bad areas, also while a pass goes backwards."""
    return reader.open_device(path, "disk", no_buffering=(spec.get("perf") or {}).get("no_buffering", True))


def volume_key(path: str, volume_path_name=None) -> str:
    """The volume a path is on (a folder mounted from another volume counts as that volume)."""
    p = os.path.abspath(path)
    if volume_path_name is None:
        from ..winapi import kernel as k
        volume_path_name = k.volume_path_name
    try:
        return fi.display_path(volume_path_name(L(p))).rstrip("\\").lower()
    except OSError:
        d = os.path.splitdrive(p)[0].lower()
        return d or p.lower()


class RescueJob:
    def __init__(self, spec: dict, emit, cancel: threading.Event | None = None, resolver=None,
                 verify_cancel: threading.Event | None = None):
        spec = job_mod.normalize_paths(spec)
        rc = spec.setdefault("rescue", {})
        if rc.get("resume_map"):
            rc["resume_map"] = os.path.normpath(os.path.abspath(rc["resume_map"]))
        self.spec = spec
        self.emit = emit
        self.cancel = cancel or threading.Event()
        self.verify_cancel = verify_cancel or threading.Event()
        self.resolver = resolver
        self.space_lookup = job_mod._dest_volume_info
        self.result: dict = {"app": APP_NAME, "version": __version__, "language": i18n.LANG, "spec": spec, "status": "FAILED",
                             "mode": "rescue", "verification": {"status": "NOT_VERIFIED"}, "messages": [],
                             "bad_ranges": [], "files": {}}
        self.log_info: dict | None = None
        self._log_safe: bool | None = None  # None until the write locations have been classified
        self._src = None
        self._reconnects: list[dict] = []
        self._eng_total = {"reads": 0, "errors": 0, "elapsed": 0.0, "bytes_recovered": 0}
        self.defrag = defrag_pause.Guard(spec["source"], self.log)
        self._defrag_t = 0.0

    def log(self, msg: str) -> None:
        self.result["messages"].append(f"{time.strftime('%H:%M:%S')} {msg}")
        self.emit({"type": "log", "message": msg})

    def stage(self, key: str, text: str) -> None:
        self.emit({"type": "stage", "stage": key, "text": text})

    # ------------------------------------------------------------------
    def run(self) -> dict:
        r = self.result
        r["started"] = time.strftime("%Y-%m-%d %H:%M:%S%z")
        t0 = time.time()
        try:
            self._run()
        except Exception as e:
            r["status"] = "FAILED"
            r["messages"].append(tr("異常終了: {err}", err=f"{type(e).__name__}: {e}"))
            r["traceback"] = traceback.format_exc()
        res = self.defrag.finish()
        if res:
            r["defrag_pause"] = res
        r["finished"] = time.strftime("%Y-%m-%d %H:%M:%S%z")
        r["total_elapsed"] = time.time() - t0
        try:
            self._write_logs()
        except Exception as e:
            r["messages"].append(tr("ログ書き込み失敗: {err}", err=e))
            self.emit({"type": "log", "message": tr("ログ書き込み失敗: {err}", err=e)})
        self.emit({"type": "result", "result": report.jsonable(r)})
        return r

    def _rescue_progress(self, snap: dict) -> None:
        now = time.time()
        if now - self._defrag_t > 60 and snap.get("eta_seconds"):
            self._defrag_t = now
            speed = (snap.get("speed_mbps") or 0) * 1e6
            verify = snap.get("size", 0) / speed if speed and self.spec.get("verify", True) else 0
            self.defrag.check(snap["eta_seconds"] + verify)
        self.emit({"type": "rescue_progress", **snap})

    # -- safety / space -------------------------------------------------
    def _base(self) -> str:
        o = self.spec["output"]
        return os.path.join(o["dest_dir"], o["base_name"])

    def _space_items(self, size: int, store_bytes: int) -> list[checks.CheckItem]:
        o, rc = self.spec["output"], self.spec["rescue"]
        fmt = o["format"]
        dests = o.get("destinations") or [o["dest_dir"]]
        ratio = float(rc.get("final_space_ratio", 1.0))

        def key(p):
            return volume_key(p)
        need: dict[str, dict] = {}

        def add(path, n, what):
            e = need.setdefault(key(path), {"path": path, "bytes": 0, "parts": []})
            e["bytes"] += n
            e["parts"].append(f"{what} {n:,} B")
        add(o["dest_dir"], store_bytes, tr("一時 RAW（媒体容量分）"))
        if fmt != "RAW":
            per = -(-size // len(dests))
            for d in dests:
                add(d, int(per * ratio), tr("最終イメージ（{fmt}・圧縮なし見込み）", fmt=fmt))
        items = []
        for e in need.values():
            fs, free = self.space_lookup(e["path"])
            notes = [tr("ファイルシステム: {fs}", fs=fs or tr("不明")),
                     tr("空き容量: {free} bytes", free=free if free is not None else tr("不明")),
                     tr("必要容量の内訳: {parts}", parts=" + ".join(e["parts"]))]
            label = tr("レスキュー保存先の容量")
            if free is None:
                items.append(checks.CheckItem(tr("保存先"), label, checks.UNKNOWN, tr("空き容量を確認できません"),
                                              path=e["path"], notes=notes))
            elif fs and fs.upper() in job_mod.FAT_NAMES and size > job_mod.FAT_MAX_FILE:
                items.append(checks.CheckItem(tr("保存先"), label, checks.UNSAFE,
                                              tr("{fs} は 4 GiB を超える一時 RAW を作れません（NTFS/exFAT の保存先を使ってください）",
                                                 fs=fs),
                                              path=e["path"], notes=notes))
            elif free < e["bytes"]:
                items.append(checks.CheckItem(
                    tr("保存先"), label, checks.UNSAFE,
                    tr("空き容量不足: 必要 {need:,} bytes > 空き {free:,} bytes（一時 RAW は媒体容量分、"
                       "E01/AFF4 では最終イメージの分も必要です）", need=e['bytes'], free=free),
                    path=e["path"], notes=notes))
            else:
                items.append(checks.CheckItem(tr("保存先"), label, checks.SAFE,
                                              tr("空き容量 OK（必要 {need:,} bytes）", need=e['bytes']),
                                              path=e["path"], notes=notes))
        return items

    # -- main ---------------------------------------------------------
    def _run(self) -> None:
        spec, r = self.spec, self.result
        s, o, rc = spec["source"], spec["output"], spec["rescue"]
        r["acquisition_mode"] = tr("レスキュー取得（ddrescue 方式・不良セクタを回避して読める範囲を先に取得）")
        if s["kind"] not in ("disk", "image"):
            r["status"] = "BLOCKED"
            r["messages"].append(tr("レスキュー取得は物理ディスク（または試験用イメージ）のみ対応です: {kind}", kind=s['kind']))
            return
        if o["format"] not in ("RAW", "E01", "AFF4"):
            r["status"] = "BLOCKED"
            r["messages"].append(tr("未対応の出力形式: {fmt}", fmt=o['format']))
            return
        base = self._base()
        self.stage("safety", tr("安全確認"))
        src_spec, _msgs = job_mod.build_source_spec(spec)
        self._log_safe = checks.safe_to_write_logs(spec, self.resolver, source=src_spec)
        items = job_mod.refresh_usb_write_blocker(s)
        if defrag_pause.applies(s):
            self.defrag.info = defrag_pause.task_info()
            items += defrag_pause.notice_items(s, self.defrag.info)
        rep = self._safety_report(src_spec, items)
        r["safety"] = rep.to_dict()
        if not rep.can_start:
            r["status"] = "BLOCKED"
            r["messages"].append(tr("安全確認で取得開始条件を満たしませんでした"))
            self.log(rep.text())
            return
        self.log(tr("安全確認: すべて SAFE"))
        self.defrag.start()
        dt = disk_timeout.status()
        r["disk_timeout"] = dict(dt, text=disk_timeout.describe(dt))
        self.log(tr("Windows の読み取りの待ち時間: {text}", text=r["disk_timeout"]["text"]))
        if s["kind"] == "disk" and spec.get("smart", True):
            self.stage("smart", tr("SMART 情報を読み取っています"))
            from ..device import smart
            r["smart"] = smart.capture(s, self.log)

        self.stage("open", tr("取得元を読み取り専用で開いています"))
        if s["kind"] == "image":
            src = reader.open_image_files(s["image_paths"], s.get("sector_size", 512))
        else:
            src = open_source_device(s["device_path"], spec)
        self._src = src
        try:
            self._rescue(src, base)
        finally:
            if self._src is not None:
                self._src.close()

    def _safety_report(self, src_spec, usb_items) -> checks.SafetyReport:
        spec = self.spec
        o, rc = spec["output"], spec["rescue"]
        base = self._base()
        resume_path = rc.get("resume_map")
        temp_files = [] if resume_path else [base + ".rescue.raw", base + rm.MAP_SUFFIX, base + rm.JOURNAL_SUFFIX]
        dests = o.get("destinations") or [o["dest_dir"]]
        rep = checks.run_checks(src_spec, dests, job_mod.work_paths(spec), self.resolver,
                                job_mod.planned_outputs(spec) + temp_files, base_name=o["base_name"])
        rep.items += usb_items
        p = rc.get("passthrough")
        if p and spec["source"].get("kind") in PT_KINDS:
            erc = tr("SCT ERC（読み取り）を {v} に設定し、終了時に元の値へ戻します（電源を切ると戻る設定）",
                     v=sct_erc.fmt(p["erc"])) if p.get("erc") is not None else tr("SCT ERC は変更しません")
            rep.add(tr("取得元"), tr("強化読み取り（パススルー）"), checks.NOTICE,
                    tr("取得元を書き込みもできるハンドルで開きます。送る命令は読み取り・識別と SCT ERC だけです"
                       "（1 命令の待ち時間の上限 {t} 秒）。{erc}", t=p.get("timeout", PT_TIMEOUT), erc=erc))
        size_hint = job_mod.source_size(spec)
        remaining = size_hint or 0
        if resume_path and os.path.isfile(L(resume_path)):
            try:
                pre = rm.RescueMap.load(resume_path[:-len(rm.MAP_SUFFIX)], readonly=True)
                remaining = pre.size - pre.bytes_in(rm.FINISHED)
                size_hint = size_hint or pre.size
            except rm.RescueMapError:
                pass
        if size_hint:
            rep.items += self._space_items(size_hint, remaining)
        else:
            rep.add(tr("保存先"), tr("レスキュー保存先の容量"), checks.UNKNOWN,
                    tr("媒体容量が分からないため空き容量を確認できません"))
        return rep

    def _rescue(self, src, base: str) -> None:
        spec, r = self.spec, self.result
        s, rc = spec["source"], spec["rescue"]
        if s["kind"] == "disk":
            diffs = verify_open_handle(src.handles[0], DiskFingerprint(**s["fingerprint"]))
            if diffs:
                r["status"] = "BLOCKED"
                r["messages"] += [tr("開いたデバイスが選択した媒体と一致しません")] + diffs
                return
            self.log(tr("開いたハンドルで媒体の同一性を再確認: 一致"))
        expected = s.get("size")
        if expected and expected != src.size:
            r["status"] = "BLOCKED"
            r["messages"].append(tr("容量が選択時と異なります: {expected} != {actual}", expected=expected, actual=src.size))
            return
        r["source_size"] = src.size
        r["sector_size"] = src.sector_size
        identity = resume.build_identity(s, src)
        r["media_identity"] = identity
        auto = self._auto()
        if auto:
            r["auto_reconnect"] = dict(auto)
            self.log(tr("切断時の自動再開: 有効（再接続を最大 {wait} 待つ / 同じ位置で {n} 回切断したら後回し）",
                        wait=fmt_wait(auto["reconnect_wait"]), n=auto["same_spot_limit"] or "-"))
        idle = 0
        while True:
            got = self._round(src, base, identity, auto)
            if got is None:
                return
            res, rec, map_path, store_path = got
            if rec is None:
                return
            idle = 0 if (res.bytes_recovered or rec.get("quarantined")) else idle + 1
            if idle >= max(int(auto["idle_rounds"]), int(auto["same_spot_limit"] or 0) + 2):
                rec["result"] = "NO_PROGRESS"
                self._stop_auto(tr("再接続しても {n} 回続けて何も読めなかったため、自動再開を止めました", n=idle),
                                map_path, store_path)
                return
            self.spec["rescue"]["resume_map"] = map_path
            src.close()
            self._src = None
            src = self._wait_reconnect(auto, rec)
            if src is None:
                self._stop_auto("", map_path, store_path)
                return
            self._src = src
            identity = resume.build_identity(self.spec["source"], src)

    def _auto(self) -> dict | None:
        rc = self.spec["rescue"]
        if not rc.get("auto_reconnect"):
            return None
        return {k_: rc.get(k_, v) for k_, v in AUTO_DEFAULTS.items()}

    def _round(self, src, base: str, identity: dict, auto):
        """取得 1 回分。None は再開できずに終わった（理由は result に記録済み）。"""
        spec, r = self.spec, self.result
        rc = spec["rescue"]
        store = rmap = None
        created_store = False
        try:
            if rc.get("resume_map"):
                got = self._open_resume(src, identity)
                if got is None:
                    return None
                rmap, store = got
            else:
                fp = spec["source"].get("fingerprint") or {}
                path = base + ".rescue.raw"
                self.stage("prepare", tr("一時 RAW とマップを作成しています（{size}）", size=report.human(src.size)))
                t_prep = time.time()
                os.makedirs(L(os.path.dirname(path)), exist_ok=True)
                store = RescueStore.create(path, src.size)
                created_store = True
                if not store.sparse:
                    self.log(tr("警告: 保存先がスパースファイルに対応していないため、一時 RAW は全領域を確保します"))
                rmap = rm.RescueMap.create(base, src.size, src.sector_size, fp.get("physical_sector_size"),
                                           identity, path, store.file_id())
                created_store = False
                self.log(tr("一時 RAW とマップを作成しました: {path}（{sec:.1f} 秒）", path=path, sec=time.time() - t_prep))
            r["files"] = {"store": store.path, "map": rmap.map_path, "journal": rmap.journal_path}
            res = self._engine_and_finish(src, store, rmap, defer=auto is not None)
            rec = None
            if auto and res.status == "SOURCE_DISCONNECTED" and not self.cancel.is_set():
                rec = self._note_disconnect(rmap, res, auto)
                try:
                    rmap.commit()
                except OSError as e:
                    r["status"] = "DEST_ERROR"
                    self._stop_auto(tr("マップの保存に失敗しました: {err}", err=e), rmap.map_path, store.path)
                    return None
            return res, rec, rmap.map_path, store.path
        finally:
            if rmap is not None:
                rmap.close()
            if store is not None:
                store.close()
            if created_store:
                try:
                    os.remove(L(base + ".rescue.raw"))
                except OSError:
                    pass

    # -- automatic resume after a disconnection --------------------------
    def _note_disconnect(self, rmap: rm.RescueMap, res, auto: dict) -> dict:
        d = res.disconnect or {}
        off, length = d.get("offset"), d.get("length") or 0
        spots = dict(rmap.meta.get("disconnect_spots") or {})
        key = f"{off}:{length}"
        count = spots.get(key, 0) + 1
        spots[key] = count
        rmap.set_meta("disconnect_spots", spots)
        quarantined = None
        limit = int(auto["same_spot_limit"] or 0)
        if limit and length and count >= limit:
            quarantined = quarantine(rmap, off, length, d.get("error") or 0, d.get("pass") or "")
            if quarantined:
                self.log(tr("同じ位置（{off:,}・{n:,} B）で {count} 回切断したため、この範囲を読めない範囲として後回しにします（{state}）",
                            off=off, n=length, count=count, state=rm.STATE_JA.get(quarantined, quarantined)))
        rec = {"round": len(self._reconnects) + 1, "disconnected": rm.now_iso(), "pass": d.get("pass"),
               "offset": off, "length": length, "error": d.get("error"), "recovered": res.bytes_recovered,
               "spot_count": count, "quarantined": quarantined, "result": "STOPPED", "waited": None,
               "device_path": None}
        self._reconnects.append(rec)
        self.result["reconnects"] = self._reconnects
        self.emit({"type": "rescue_reconnect", "count": len(self._reconnects), "offset": off})
        return rec

    def _stop_auto(self, why: str, map_path: str, store_path: str) -> None:
        r = self.result
        if why:
            r["messages"].append(why)
            self.emit({"type": "log", "message": why})
        if r["status"] not in RESUMABLE:
            return
        r["messages"].append(tr("再開用マップ: {map}（一時 RAW: {store}）。同じ設定で resume_map にこのマップを指定して再開できます。",
                                map=map_path, store=store_path))
        r["verification"] = {"status": "INCOMPLETE", "messages": [tr("取得が完了していないため検証していません")]}

    def _wait_reconnect(self, auto: dict, rec: dict):
        """同じ媒体が再び現れるのを待って開き直す。開けなければ None（理由は rec と result に記録）。"""
        r = self.result
        self.stage("reconnect", tr("取得元の再接続を待っています（{n} 回目の切断・最大 {wait}）", n=rec["round"],
                                   wait=fmt_wait(auto["reconnect_wait"])))
        t0 = time.monotonic()
        noted: set[str] = set()
        while True:
            if self.cancel.is_set():
                rec["result"] = "CANCELLED"
                r["status"] = "CANCELLED"
                r["messages"].append(tr("ユーザーにより中止されました"))
                break
            try:
                src, notes = self._try_reopen(auto)
            except _ReconnectBlocked as e:
                rec["result"] = "BLOCKED"
                r["messages"] += [tr("再接続後の安全確認で取得開始条件を満たさないため、再開しませんでした")] + e.lines
                self.log(e.text)
                break
            for m in notes:
                if m not in noted:
                    noted.add(m)
                    self.log(m)
            if src is not None:
                rec.update(result="RECONNECTED", waited=round(time.monotonic() - t0, 1),
                           device_path=self.spec["source"].get("device_path") or ", ".join(
                               self.spec["source"].get("image_paths", [])))
                self.log(tr("取得元が再接続されました（{sec:.0f} 秒後）。同じ媒体であることを確認して続きから再開します",
                            sec=rec["waited"]))
                return src
            if time.monotonic() - t0 >= float(auto["reconnect_wait"]):
                rec["result"] = "TIMEOUT"
                r["messages"].append(tr("{wait} 待っても取得元が再接続されませんでした", wait=fmt_wait(auto["reconnect_wait"])))
                break
            self.cancel.wait(float(auto["reconnect_poll"]))
        rec["waited"] = round(time.monotonic() - t0, 1)
        return None

    def _try_reopen(self, auto: dict):
        spec = self.spec
        s = spec["source"]
        if s["kind"] == "image":
            if not all(os.path.isfile(L(p)) for p in s["image_paths"]):
                return None, []
            if self.cancel.wait(float(auto["reconnect_settle"])):
                return None, []
            self._recheck_safety()
            try:
                return reader.open_image_files(s["image_paths"], s.get("sector_size", 512)), []
            except OSError:
                return None, []
        expected = DiskFingerprint(**s["fingerprint"])
        _d, fp, notes = find_medium(expected)
        if fp is None:
            return None, notes
        if self.cancel.wait(float(auto["reconnect_settle"])):
            return None, []
        d2, fp2, _ = find_medium(expected, numbers=[fp.number])
        if fp2 is None:
            return None, []
        self._adopt(d2, fp2)
        self._recheck_safety()
        try:
            src = open_source_device(fp2.path, spec)
        except OSError:
            return None, []
        diffs = verify_open_handle(src.handles[0], fp2)
        if diffs:
            src.close()
            return None, [tr("開いたデバイスが選択した媒体と一致しません")] + diffs
        if s.get("size") and src.size != s["size"]:
            src.close()
            return None, [tr("容量が選択時と異なります: {expected} != {actual}", expected=s.get("size"), actual=src.size)]
        return src, []

    def _adopt(self, d, fp: DiskFingerprint) -> None:
        s = self.spec["source"]
        old = DiskFingerprint(**s["fingerprint"])
        if old.number != fp.number:
            self.log(tr("取得元は PhysicalDrive{a} から PhysicalDrive{b} に変わりました（媒体の識別情報は一致）",
                        a=old.number, b=fp.number))
        if old.interface_path != fp.interface_path:
            self.log(tr("取得元の接続先（デバイスインターフェイス）が変わりました: {a} → {b}",
                        a=old.interface_path or "-", b=fp.interface_path or "-"))
        s["fingerprint"] = fp.to_dict()
        s["device_path"] = fp.path
        if getattr(d, "usb", None):
            s["usb"] = d.usb

    def _recheck_safety(self) -> None:
        src_spec, _msgs = job_mod.build_source_spec(self.spec)
        rep = self._safety_report(src_spec, job_mod.refresh_usb_write_blocker(self.spec["source"]))
        if not rep.can_start:
            raise _ReconnectBlocked(rep)

    def _open_resume(self, src, identity):
        r, rc = self.result, self.spec["rescue"]
        mp = rc["resume_map"]
        if not mp.endswith(rm.MAP_SUFFIX):
            r["status"] = "BLOCKED"
            r["messages"].append(tr("再開するマップのファイル名が不正です（{suffix} で終わる必要があります）: {path}",
                                    suffix=rm.MAP_SUFFIX, path=mp))
            return None
        self.stage("resume", tr("再開前の同一性・整合性を確認しています"))
        try:
            rmap = rm.RescueMap.load(mp[:-len(rm.MAP_SUFFIX)])
        except (rm.RescueMapError, OSError) as e:
            r["status"] = "RESUME_MISMATCH"
            r["messages"].append(tr("マップを読み込めません: {err}", err=e))
            return None
        if rmap.journal_discarded:
            self.log(tr("マップのジャーナル末尾 {n} 行が壊れていたため破棄しました（それ以前の状態は保持）",
                        n=rmap.journal_discarded))
        r["resume"] = {"map": mp, "journal_discarded": rmap.journal_discarded,
                       "journal_replayed": rmap.journal_replayed}
        path = rmap.header.get("image_path")
        if not path or not os.path.isfile(L(path)):
            r["status"] = "RESUME_MISMATCH"
            r["messages"].append(tr("保存先の一時 RAW が見つかりません: {path}", path=path))
            rmap.close()
            return None
        store = RescueStore.open_existing(path, rmap.size)
        chk = resume.check_resume(rmap, identity, src, store, mode=rc.get("resume_check", "sample"))
        r["resume"].update(reasons=chk.reasons, warnings=chk.warnings, store_checked=chk.store_checked,
                           source_checked=chk.source_checked, reset=[list(x) for x in chk.reset])
        for w in chk.warnings:
            self.log(tr("再開確認: {msg}", msg=w))
        if chk.reasons:
            r["status"] = "RESUME_MISMATCH"
            r["messages"] += [tr("再開を拒否しました（取得済みデータの混在を防ぐため）")] + chk.reasons
            rmap.close()
            store.close()
            return None
        self.log(tr("再開確認: 識別情報一致 / 取得元の確認チャンク {src} 件 / 一時 RAW の確認チャンク {store} 件",
                    src=chk.source_checked, store=chk.store_checked))
        return rmap, store

    def _options(self) -> RescueOptions:
        rc = self.spec["rescue"]
        kw = {k_: rc[k_] for k_ in ("block_size", "skip_min", "skip_max", "reverse", "retries", "fp_chunk",
                                     "sync_bytes", "sync_seconds", "progress_interval", "passes", "sector_size") if k_ in rc}
        return RescueOptions(**kw)

    def _engine_and_finish(self, src, store: RescueStore, rmap: rm.RescueMap, defer: bool = False):
        spec, r = self.spec, self.result
        opts = self._options()
        r["rescue_options"] = dict(opts.__dict__)
        if spec["rescue"].get("finish_now"):
            r["finished_early"] = True
            note = tr("利用者の指示により、残りの範囲を読まずに取得を終了しました。読めていない範囲はゼロ埋めし、"
                      "[読み取れなかった範囲] に状態とともに記録しています。")
            r["messages"].append(note)
            self.log(note)
        pt_rec = self._attach_passthrough(src)
        self.stage("rescue", tr("レスキュー取得中"))
        eng = RescueEngine(src, store, rmap, opts, progress=self._rescue_progress, log=self.log, cancel=self.cancel)
        try:
            res = eng.run()
        finally:
            if pt_rec is not None:
                ptr.detach(src, pt_rec, self.log)
        tot = self._eng_total
        for key in tot:
            tot[key] += getattr(res, key)
        r["engine"] = {"status": res.status, **tot}
        r["passes"] = res.passes
        r["map_summary"] = res.stats
        r["bad_ranges"] = res.bad_ranges
        r["status"] = res.status
        if defer and res.status == "SOURCE_DISCONNECTED" and not self.cancel.is_set():
            self.log(res.message)
            return res
        if res.message:
            r["messages"].append(res.message)
        if res.status in RESUMABLE or res.status == "FAILED":
            r["messages"].append(tr("再開用マップ: {map}（一時 RAW: {store}）。同じ設定で resume_map にこのマップを指定して再開できます。",
                                    map=rmap.map_path, store=store.path))
            r["verification"] = {"status": "INCOMPLETE", "messages": [tr("取得が完了していないため検証していません")]}
            return res
        self._finalize(src, store, rmap, res)
        if r["status"] == "COMPLETE_WITH_BAD_SECTORS":
            self._find_affected(r["output_files"][0] if spec["output"]["format"] == "RAW" else store.path)
        return res

    def _attach_passthrough(self, src):
        p = self.spec["rescue"].get("passthrough")
        if not p:
            return None
        s = self.spec["source"]
        rounds = self.result.setdefault("passthrough", {"settings": dict(p), "rounds": []})["rounds"]
        if s["kind"] not in PT_KINDS:
            rounds.append({"used": False, "reason": tr("物理ディスク以外のため使いません")})
            return None
        self.stage("passthrough", tr("強化読み取り（パススルー）を準備しています"))
        try:
            rec = ptr.attach(src, s["device_path"], int(p.get("timeout", PT_TIMEOUT)), p.get("erc"), self.log)
        except Exception as e:
            rec = {"used": False, "reason": f"{type(e).__name__}: {e}"}
        rounds.append(rec)
        if rec["used"]:
            self.log(tr("強化読み取り: 使用（1 命令の待ち時間の上限 {t} 秒・1 回の転送 {n:,} B）",
                        t=rec["timeout"], n=rec["max_transfer"]))
            return rec
        self.log(tr("強化読み取りを使えないため、通常の読み取りで続けます: {why}", why=rec["reason"]))
        return None

    def _find_affected(self, image: str) -> None:
        r = self.result
        self.stage("affected", tr("読めていない範囲に当たるファイルを調べています"))
        keys, names = affected.keys_from(
            [image, os.path.join(self.spec["output"]["dest_dir"], "x")], self.spec["rescue"].get("bitlocker_key_files") or [])
        if names:
            self.log(tr("BitLocker の鍵の候補: {names}", names=", ".join(names)))
        try:
            a = affected.find_affected(L(image), r["sector_size"], r["bad_ranges"], self.cancel.is_set, keys=keys)
        except Exception as e:
            r["affected"] = {"error": f"{type(e).__name__}: {e}"}
            self.log(tr("読めていない範囲に当たるファイルを調べられませんでした: {err}", err=e))
            return
        r["affected"] = a
        self.log(tr("読めていない範囲に当たるファイル・フォルダ: {n:,} 件", n=len(a["files"])))

    # -- finalize -----------------------------------------------------------
    def _hash_file(self, path: str, algs, total: int, stop=None):
        stop = stop or self.cancel
        hs = {a: hashlib.new(a) for a in algs}
        done, t0, last = 0, time.perf_counter(), 0.0
        with open(L(path), "rb", buffering=0) as f:
            while True:
                if stop.is_set():
                    return None
                b = f.read(HASH_CHUNK)
                if not b:
                    break
                for h in hs.values():
                    h.update(b)
                done += len(b)
                now = time.perf_counter()
                if now - last >= 0.5:
                    last = now
                    self.emit({"type": "verify_progress", "bytes": done, "total": total, "elapsed": now - t0})
        return {a: h.hexdigest() for a, h in hs.items()}

    def _read_errors(self, bad: list[dict], store_path: str) -> list:
        return [reader.ReadError(b["timestamp"], store_path, b["offset"], b["sectors"], b["error_code"], b["retries"],
                                 tr("ゼロ埋め（レスキュー取得で読み取り不能）") if b["state"] in (rm.BAD, rm.RETRY_PENDING)
                                 else tr("ゼロ埋め（レスキュー取得を打ち切ったため未読み取り）")) for b in bad]

    def _finalize(self, src, store: RescueStore, rmap: rm.RescueMap, res) -> None:
        spec, r = self.spec, self.result
        o = spec["output"]
        store.sync()
        store.close()
        bad = res.bad_ranges
        done_status = "COMPLETE_WITH_BAD_SECTORS" if bad else "COMPLETE"
        algs = tuple(spec.get("hashes", ("md5", "sha256")))
        if bad:
            r["messages"].append(ZERO_FILL_NOTE)
        if o["format"] == "RAW":
            self.stage("hash", tr("一時 RAW 全体のハッシュを計算しています"))
            hashes = self._hash_file(store.path, algs, src.size)
            if hashes is None:
                r["status"] = "CANCELLED"
                r["messages"].append(tr("ハッシュ計算中に中止されました。一時 RAW とマップは保持しています。"))
                return
            r["acquisition_hashes"] = hashes
            final = self._base() + ".dd"
            if os.path.exists(L(final)):
                r["status"] = "FAILED"
                r["messages"].append(tr("出力先に同名ファイルがあるため改名しません: {path}（一時 RAW は保持）", path=final))
                return
            os.rename(L(store.path), L(final))
            rmap.set_meta("final_image", final)
            rmap.commit(force_snapshot=True)
            r["output_files"] = [final]
            r["image"] = {"format": "RAW", "compression": tr("なし")}
            self.log(tr("一時 RAW を {path} へ改名しました", path=final))
            r["status"] = done_status
            if spec.get("verify", True):
                self.stage("verify", tr("出力ファイルを再読込して検証しています"))
                hold = fi.HoldFiles([final])
                try:
                    hold.open()
                except OSError as e:
                    r["verification"] = {"status": "INCOMPLETE", "messages": [
                        tr("検証中にイメージが書き換えられないよう固定できないため、検証しませんでした"
                           "（他のプログラムが書き込み用に開いている可能性があります）: {e}", e=e)]}
                    return
                try:
                    again = self._hash_file(final, algs, src.size, Either(self.cancel, self.verify_cancel))
                finally:
                    hold.close()
                if again is None:
                    r["verification"] = {"status": "SKIPPED"}
                    self.emit({"type": "verify_skipped", "files": [final]})
                else:
                    ok = again == hashes
                    r["verification"] = {"status": "PASS" if ok else "FAIL", "restored_hashes": again,
                                         "reader": tr("ファイル再読込（RAW）")}
                    if not ok:
                        r["status"] = "FAILED"
                        r["messages"].append(tr("出力ファイルの再読込ハッシュが一致しません"))
            else:
                r["verification"] = {"status": "NOT_VERIFIED"}
            return
        self._convert(store, bad, done_status)

    def _convert(self, store: RescueStore, bad: list[dict], done_status: str) -> None:
        spec, r = self.spec, self.result
        s, o = spec["source"], spec["output"]
        case = dict(spec.get("case", {}))
        if bad:
            case["notes"] = (case.get("notes", "") + " " if case.get("notes") else "") + \
                tr("レスキュー取得: 読み取れなかった範囲 {n} 件はゼロ埋め", n=len(bad))
        inner = {
            "source": {"kind": "image", "mode": "image", "image_paths": [store.path], "sector_size": r["sector_size"],
                       "label": s.get("label", "") or tr("レスキュー一時 RAW"), "model": s.get("model", ""),
                       "serial": s.get("serial", "")},
            "output": dict(o), "perf": spec.get("perf") or {"block_size": 4 << 20, "queue_depth": 8, "workers": 4,
                                                            "buffer_mb": 128},
            "hashes": list(spec.get("hashes", ("md5", "sha256"))), "verify": spec.get("verify", True),
            "verify_independent": spec.get("verify_independent", True), "case": case,
            "work_dir": spec["work_dir"], "log_dir": self._history_dir(),
        }

        def emit_inner(ev):
            if ev.get("type") != "result":
                self.emit(ev)
        self.stage("convert", tr("一時 RAW から {fmt} を作成しています", fmt=o['format']))
        cj = _ConvertJob(inner, emit_inner, self.cancel, self.resolver, bad_errors=self._read_errors(bad, store.path),
                         verify_cancel=self.verify_cancel)
        r2 = cj.run()
        ver = r2.get("verification", {})
        r["output_files"] = r2.get("output_files", [])
        r["image"] = r2.get("image", {})
        r["acquisition_hashes"] = r2.get("acquisition_hashes", {})
        r["verification"] = ver
        r["convert_job"] = {"status": r2.get("status"), "log_files": r2.get("log_files", []),
                            "messages": r2.get("messages", []), "pipeline": r2.get("pipeline")}
        verify_ok = ver.get("status") in ("PASS", "SKIPPED") or not spec.get("verify", True)
        if r2.get("status") in ("COMPLETE", "COMPLETE_WITH_ERRORS") and verify_ok:
            r["status"] = done_status
            r["messages"].append(
                tr("一時 RAW（{path}）は最終イメージを作った後も削除していません（証拠由来のデータのため自動削除しません）。"
                   "不要になった場合は運用手順に従って手動で削除してください。", path=store.path))
            if bad:
                r["messages"].append(tr("E01 は error2 セクション、AFF4 は取得完了状態（Completed Errors）で読み取り不能範囲を示しますが、"
                                        "AFF4 は範囲の一覧を持たないため、範囲の詳細は本ログとマップを参照してください。"))
        elif r2.get("status") == "CANCELLED":
            r["status"] = "CANCELLED"
            r["messages"].append(tr("最終イメージ作成中に中止されました。一時 RAW とマップは保持しています。"))
        else:
            r["status"] = "FAILED"
            r["messages"].append(tr("最終イメージの作成または検証に失敗しました（{status} / 検証 {ver}）。"
                                    "一時 RAW は保持しています: {path}", status=r2.get('status'), ver=ver.get('status'),
                                    path=store.path))
            r["messages"] += r2.get("messages", [])[-5:]

    # -- logs -----------------------------------------------------------
    def _write_logs(self) -> None:
        r, spec = self.result, self.spec
        if self._log_safe is None:  # the job ended before its safety check
            self._log_safe = checks.safe_to_write_logs(spec, self.resolver)
        if not self._log_safe:
            self.emit({"type": "log", "message": checks.LOG_WITHHELD})
            return
        hist = self._history_dir()
        os.makedirs(L(hist), exist_ok=True)
        r["libraries"] = report.library_versions()
        r["log_history_dir"] = hist
        name = spec["output"]["base_name"]
        stamp = time.strftime("%Y%m%d_%H%M%S")
        files, _ = self._write_set(report.unique_base(os.path.join(hist, f"{name}_rescue_{stamp}")), False)
        top = []
        if r["status"] != "BLOCKED":
            top, txt = self._write_set(os.path.join(spec["log_dir"], name + ".rescue"), True)
            side = self._base() + ".rescue.log.txt"
            if os.path.normcase(os.path.abspath(side)) != os.path.normcase(os.path.abspath(top[-1])):
                try:
                    report._write(side, txt, "utf-8-sig", True)
                    top.append(side)
                except OSError:
                    pass
        r["log_files"] = top + files

    def _history_dir(self) -> str:
        return os.path.join(self.spec["log_dir"], self.spec["output"]["base_name"] + HISTORY_SUFFIX)

    def _write_set(self, base: str, overwrite: bool) -> tuple[list[str], str]:
        r = self.result
        files = []
        aff = r.get("affected") or {}
        csv_path = base + ".affected_files.csv"
        if aff.get("files"):
            aff["csv"] = csv_path
            report._write(csv_path, affected.to_csv(aff["files"]), "utf-8-sig", overwrite)
            files.append(csv_path)
        elif overwrite and os.path.exists(L(csv_path)):
            os.remove(L(csv_path))
        data = report._scrub(report.jsonable(r))
        txt = text_report(data)
        report._write(base + ".log.json", json.dumps(data, ensure_ascii=False, indent=2), "utf-8", overwrite)
        report._write(base + ".log.txt", txt, "utf-8-sig", overwrite)
        return files + [base + ".log.json", base + ".log.txt"], txt


def fmt_error(code) -> str:
    return pt.describe(code) if pt.is_sense_code(code) else str(code)


def passthrough_summary(p: dict | None) -> tuple[str, str]:
    """One or two plain lines for the result screen, and a level: "ok", "warn" or "error"."""
    rounds = (p or {}).get("rounds") or []
    if not rounds:
        return "", ""
    used = [x for x in rounds if x.get("used")]
    unused = [x for x in rounds if not x.get("used")]
    level, lines = "ok", []
    if not used:
        level = "warn"
        lines.append(tr("強化読み取りは使えず、通常の読み取りで取得しました: {why}", why=unused[-1].get("reason", "")))
    elif unused:
        level = "warn"
        lines.append(tr("強化読み取り: {n} 回のうち {m} 回は使えず、通常の読み取りで取得しました: {why}",
                        n=len(rounds), m=len(unused), why=unused[-1].get("reason", "")))
    else:
        lines.append(tr("強化読み取り: 使用（1 命令の待ち時間の上限 {t} 秒）", t=used[-1].get("timeout")))
    if (p.get("settings") or {}).get("erc") is not None and used:
        ercs = [x.get("erc") or {} for x in used]
        if any(sct_erc.changed(e) and e.get("restored") is not True for e in ercs):
            level = "error"
            lines.append(tr("SCT ERC を元の値に戻せませんでした。HDD の電源を切ると元の値に戻ります（詳細はログ）"))
        elif all(e.get("set") is None for e in ercs):
            level = "warn" if level == "ok" else level
            why = next((m for e in ercs for m in e.get("messages") or []), "")
            lines.append(tr("SCT ERC は設定しませんでした: {why}", why=why))
        else:
            e = next(e for e in ercs if e.get("set") is not None)
            lines.append(tr("SCT ERC: {v} に設定し、終了時に元の値（{b}）へ戻しました", v=sct_erc.fmt(e["set"]),
                            b=sct_erc.fmt(e["before"])))
    return "\n".join(lines), level


def passthrough_lines(p: dict | None) -> list[str]:
    if not p:
        return []
    st = p.get("settings") or {}
    erc = sct_erc.fmt(st["erc"]) if st.get("erc") is not None else tr("変更しない")
    out = [tr("[強化読み取り（パススルー）]"),
           tr("  設定           : 1 命令の待ち時間の上限 {t} 秒 / SCT ERC（読み取り） {erc}",
              t=st.get("timeout", PT_TIMEOUT), erc=erc)]
    for i, x in enumerate(p.get("rounds") or [], 1):
        if not x.get("used"):
            out.append(tr("  {i} 回目: 使わず通常の読み取り（{why}）", i=i, why=x.get("reason", "")))
        else:
            out.append(tr("  {i} 回目: 使用 {a} ～ {b} / 1 回の転送 {n:,} B / 読み取り命令 {reads:,} 回 / 待ち時間切れ {to} 回",
                          i=i, a=x.get("attached", ""), b=x.get("detached", ""), n=x.get("max_transfer", 0),
                          reads=x.get("reads", 0), to=x.get("timeouts", 0)))
            for desc, n in (x.get("sense") or {}).items():
                out.append(tr("    媒体の応答 {desc}: {n:,} 回", desc=desc, n=n))
        for c in x.get("checks") or []:
            out.append(tr("    開始前の確認: {c}", c=c))
        e = x.get("erc")
        if e:
            out.append(tr("    SCT ERC: 対応 {sup} / 元の値 {before} / 設定 {set} / 元に戻した {restored}",
                          sup=e.get("supported"), before=sct_erc.fmt(e.get("before")), set=sct_erc.fmt(e.get("set")),
                          restored=e.get("restored")))
            for m in e.get("messages") or []:
                out.append(f"      {m}")
    out.append("")
    return out


def text_report(r: dict) -> str:
    spec = r.get("spec", {})
    s, o, rc = spec.get("source", {}), spec.get("output", {}), spec.get("rescue", {})
    human = report.human
    L = []
    add = L.append
    add(tr("{app} レスキュー取得ログ   バージョン {version}", app=r.get('app'), version=r.get('version')))
    add("=" * 72)
    add(tr("開始日時         : {v}", v=r.get('started', '-')))
    add(tr("終了日時         : {v}", v=r.get('finished', '-')))
    add(tr("結果             : {status}  {text}", status=r.get('status'), text=STATUS_JA.get(r.get('status'), '')))
    if r.get("log_history_dir"):
        add(tr("各回のログ       : {v}", v=r["log_history_dir"]))
    add("")
    L += report.case_lines(spec.get("case"))
    add(tr("[取得元]"))
    add(tr("  種別           : {v}", v=r.get('acquisition_mode', s.get('kind'))))
    add(tr("  対象           : {v}", v=s.get('label', '')))
    add(tr("  デバイスパス   : {v}", v=s.get('device_path') or ', '.join(s.get('image_paths', []))))
    L += report.usb_source_lines(s)
    add(tr("  容量           : {size} ({bytes} bytes)", size=human(r.get('source_size')), bytes=r.get('source_size')))
    add(tr("  セクタサイズ   : {v}", v=r.get('sector_size')))
    for k_, v in (r.get("media_identity") or {}).items():
        add(tr("  識別情報 {key:<18}: {v}", key=k_, v=v))
    ws = s.get("write_state") or {}
    if ws.get("usb_write_blocker"):
        add(tr("  USBライトブロッカー: {v}", v=ws["usb_write_blocker"]))
    if ws.get("automount"):
        add(tr("  自動マウント   : {v}", v=ws["automount"]))
    L += report.history_lines(s)
    add("")
    L += report.smart_sections(r)
    add(tr("[レスキュー設定]"))
    for k_, v in (r.get("rescue_options") or {}).items():
        add(f"  {k_:<15}: {v}")
    if rc.get("resume_map"):
        add(tr("  再開元マップ   : {v}", v=rc['resume_map']))
    rs = r.get("resume")
    if rs:
        add(tr("  ジャーナル再生 : {replayed} 行 / 破棄 {discarded} 行", replayed=rs.get('journal_replayed'),
               discarded=rs.get('journal_discarded')))
        add(tr("  再開時の確認   : 取得元チャンク {src} 件 / 一時RAWチャンク {store} 件"
               " / 未試行へ戻したチャンク {reset} 件", src=rs.get('source_checked'), store=rs.get('store_checked'),
               reset=len(rs.get('reset', []))))
        for x in rs.get("reasons", []):
            add(tr("  拒否理由       : {v}", v=x))
        for x in rs.get("warnings", []):
            add(tr("  確認の注記     : {v}", v=x))
    ar = r.get("auto_reconnect")
    if ar:
        add(tr("  切断時の自動再開: 有効（再接続を最大 {wait} 待つ / 同じ位置で {n} 回切断したら後回し）",
               wait=fmt_wait(ar.get("reconnect_wait", 0)), n=ar.get("same_spot_limit") or "-"))
    add("")
    L += passthrough_lines(r.get("passthrough"))
    rcs = r.get("reconnects") or []
    if ar or rcs:
        add(tr("[切断と自動再開] {n} 回", n=len(rcs)))
        if rcs:
            add("  " + tr("回  切断日時  パス  位置(bytes)  長さ(bytes)  エラー  同じ位置の回数  直前の回収(bytes)  後回し  "
                          "待ち(秒)  結果  再開時のデバイス"))
        for x in rcs:
            add(f"  {x.get('round')}  {x.get('disconnected')}  {x.get('pass') or '-'}  {x.get('offset')}  {x.get('length')}  "
                f"{x.get('error')}  {x.get('spot_count')}  {x.get('recovered')}  {x.get('quarantined') or '-'}  "
                f"{x.get('waited') if x.get('waited') is not None else '-'}  "
                f"{RECONNECT_JA.get(x.get('result'), x.get('result'))}  {x.get('device_path') or '-'}")
        add("")
    add(tr("[実行環境・安全確認]"))
    saf = r.get("safety", {})
    add(tr("  総合判定       : {v}", v=saf.get('overall', '-')))
    if r.get("disk_timeout"):
        add(tr("  Windows の待ち時間: {v}", v=r["disk_timeout"].get("text")))
    for it in saf.get("items", []):
        add(f"  [{it['status']:<7}] {it['category']} / {it['label']}: {it['message']}"
            + (f"  ({it['path']})" if it.get("path") else ""))
    add("")
    add(tr("[パス]"))
    for p in r.get("passes", []):
        add(tr("  {label:<28} {start} ～ {end}  回収 {size}  読み取りエラー {n} 回", label=p.get('label', p.get('name')),
               start=p.get('started', ''), end=p.get('finished', ''), size=human(p.get('bytes_recovered')),
               n=p.get('errors')))
    eng = r.get("engine", {})
    if eng:
        add(tr("  読み取り回数 {reads} / 読み取りエラー {errors} / 今回の回収 {size} / 所要 {sec:.1f} 秒",
               reads=eng.get('reads'), errors=eng.get('errors'), size=human(eng.get('bytes_recovered')),
               sec=eng.get('elapsed', 0)))
    add("")
    ms = r.get("map_summary") or {}
    add(tr("[マップ要約]"))
    for st_, n in (ms.get("bytes") or {}).items():
        add(f"  {st_:<14}: {human(n)} ({n} bytes)")
    if ms:
        add(tr("  取得済み割合   : {good:.4f} %   不良割合: {bad:.4f} %   範囲数: {n}", good=ms.get('good_pct', 0),
               bad=ms.get('bad_pct', 0), n=ms.get('ranges')))
    for k_, v in (r.get("files") or {}).items():
        add(f"  {k_:<14}: {v}")
    add("")
    bad = r.get("bad_ranges", [])
    add(tr("[読み取れなかった範囲] {n} 件", n=len(bad)))
    if bad:
        add("  offset(bytes)  length(bytes)  sector  sectors  error  retries  pass  time  state")
    for b in bad:
        add(f"  {b['offset']}  {b['length']}  {b['sector']}  {b['sectors']}  {fmt_error(b['error_code'])}  {b['retries']}  "
            f"{b['pass']}  {b['timestamp']}  {b['state']}")
    if bad:
        add("  " + ZERO_FILL_NOTE)
    add("")
    aff = r.get("affected")
    if aff:
        add(tr("[読めていない範囲に当たるファイル]"))
        if aff.get("error"):
            add(tr("  調べられませんでした: {err}", err=aff["error"]))
        else:
            L.extend(affected.summary_lines(aff, human))
            files = aff.get("files", [])
            if files:
                add("  " + tr("パーティション  パス  影響バイト数  ファイルサイズ  最初の位置  状態"))
            for f in files[:AFFECTED_TEXT_ROWS]:
                add(f"  {f['partition'] if f['partition'] is not None else '-'}  {f['path']}{f['stream']}  "
                    f"{f['affected']}  {f['size']}  {f['first_offset']}  {','.join(f['states'])}")
            if len(files) > AFFECTED_TEXT_ROWS:
                add(tr("  ほか {n:,} 件", n=len(files) - AFFECTED_TEXT_ROWS))
            if aff.get("csv"):
                add(tr("  全件の一覧: {path}", path=aff["csv"]))
        add("")
    add(tr("[出力]"))
    add(tr("  形式           : {v}", v=o.get('format')))
    add(tr("  保存先         : {v}", v=', '.join(o.get('destinations') or [o.get('dest_dir', '')])))
    for f in r.get("output_files", []):
        add(tr("  出力ファイル   : {file}", file=f))
    L += report.image_lines(r.get("image"))
    for n, v in (r.get("acquisition_hashes") or {}).items():
        add(tr("  イメージ {algo:<7}: {value}", algo=n.upper(), value=v))
    ver = r.get("verification", {})
    if report.verify_shown(ver.get("status")):
        add(tr("  検証結果       : {result}", result=report.VERIFY_JA.get(ver.get('status'), ver.get('status'))))
        for n, v in (ver.get("restored_hashes") or {}).items():
            add(tr("  検証時 {algo:<7}: {value}", algo=n.upper(), value=v))
        for m in ver.get("messages", []):
            add(tr("  検証メッセージ : {msg}", msg=m))
    cj = r.get("convert_job")
    if cj:
        add(tr("  変換ジョブ結果 : {status}   ログ: {logs}", status=cj.get('status'),
               logs=', '.join(cj.get('log_files', []))))
    add("")
    add(tr("[ライブラリ]"))
    for k_, v in (r.get("libraries") or {}).items():
        add(f"  {k_}: {v}")
    if r.get("messages"):
        add("")
        add(tr("[メッセージ]"))
        for m in r["messages"]:
            add(f"  {m}")
    return "\n".join(L) + "\n"


def run_rescue_job(spec: dict, emit, cancel, verify_cancel=None) -> dict:
    return RescueJob(spec, emit, cancel, verify_cancel=verify_cancel).run()


def preview_report(spec: dict, resolver=None) -> checks.SafetyReport:
    """The safety check RescueJob runs before opening the source, for the GUI (changes nothing)."""
    import copy
    from ..device import usb_writeblock as usb_wb
    job = RescueJob(copy.deepcopy(spec), lambda _ev: None, resolver=resolver)
    src_spec, _msgs = job_mod.build_source_spec(job.spec)
    return job._safety_report(src_spec, usb_wb.notice_items(job.spec["source"]) + defrag_pause.notice_items(job.spec["source"]))
