"""One acquisition job, independent of the GUI.

Order of operations:
  1. safety checks are re-run here (the GUI result is not trusted)
  2. the medium is re-identified, opened read-only, and re-identified through the open handle
  3. pipeline (read / hash / compress / write)
  4. format finalize + rename of ".partial" files only when the whole medium was read
  5. verification by re-reading the image
  6. TXT + JSON log
"""
from __future__ import annotations

import copy
import os
import platform
import sys
import threading
import time
import traceback

from .. import APP_NAME, __version__, i18n
from ..acqlog import report
from ..device import bitlocker_plan, defrag_pause, pcinfo
from ..i18n import tr
from ..device.identity import DiskFingerprint, VolumeFingerprint, recheck_disk, recheck_volume, verify_open_handle
from ..safety import checks
from ..winapi import fileinfo as fi
from ..winapi import storage
from . import dest_advice, reader
from .formats.base import PARTIAL, CommitError
from .pipeline import Pipeline, PipelineConfig
from .stop import Either as _Either

ACQ_MODE_TEXT = {
    "disk": tr("物理ディスク全体のセクタ単位取得"),
    "disk_bitlocker": tr("暗号化状態の物理ディスク取得（BitLocker 暗号化セクタをそのまま取得）"),
    "volume": tr("論理ボリューム全体のセクタ単位取得（未割当領域を含む）"),
    "volume_bitlocker": tr("復号済み論理ボリューム取得（Windows の BitLocker 復号を経由）"),
    "disk_range": tr("物理ディスクの一部（指定した範囲）のセクタ単位取得（BitLocker の復号済みボリュームの部分を除く）"),
    "image": tr("既存 RAW イメージの変換"),
}


def make_writer(spec: dict, size: int, sector_size: int):
    o = spec["output"]
    base = os.path.join(o["dest_dir"], o["base_name"])
    fmt = o["format"]
    if fmt == "RAW":
        from .formats.raw import RawWriter
        return RawWriter(base, o.get("segment_size", 0))
    if fmt == "E01":
        from .formats.ewf import EwfWriter
        s = spec["source"]
        meta = dict(spec.get("case", {}))
        meta.update({"version": f"S-Imager {__version__}"[:11], "platform": f"Windows {platform.release()}"[:23],
                     "model": s.get("model", ""), "serial": s.get("serial", "")})
        return EwfWriter(base, size, bytes_per_sector=sector_size, chunk_size=o.get("chunk_size", 32768),
                         compression=o.get("compression", "deflate"), level=o.get("level", 1),
                         segment_size=o.get("segment_size") or (1 << 62), meta=meta,
                         physical=s["kind"] == "disk" and not s.get("range"), removable=bool(s.get("removable")))
    if fmt == "AFF4":
        from .formats.aff4 import Aff4Writer
        s = spec["source"]
        dests = o.get("destinations") or [o["dest_dir"]]
        return Aff4Writer([os.path.join(d, o["base_name"]) for d in dests], size, sector_size,
                          compression=o.get("compression", "deflate"), level=o.get("level", 1),
                          chunk_size=o.get("chunk_size", 32768), chunks_per_segment=o.get("chunks_per_segment", 2048),
                          meta=dict(spec.get("case", {}), model=s.get("model", ""), serial=s.get("serial", ""),
                                    tool=f"{APP_NAME} {__version__}"))
    raise ValueError(tr("未対応の形式: {fmt}", fmt=fmt))


def _image_names(o: dict, base_name: str) -> list[str]:
    base = os.path.join(o["dest_dir"], base_name)
    fmt = o["format"]
    if fmt == "RAW":
        names = [base + (".001" if o.get("segment_size") else ".dd")]
    elif fmt == "E01":
        names = [base + ".E01"]
    else:
        dests = o.get("destinations") or [o["dest_dir"]]
        names = [os.path.join(d, base_name) + (".aff4" if len(dests) == 1 else f"_{i + 1}.aff4")
                 for i, d in enumerate(dests)]
    return names + [n + PARTIAL for n in names]


def planned_outputs(spec: dict) -> list[str]:
    """First output file names (for the overwrite check)."""
    o = spec["output"]
    plan = spec.get("bitlocker_plan") or {}
    names = _image_names(o, o["base_name"])
    if plan.get("choice") == bitlocker_plan.AUTO:
        vols = plan.get("volumes", [])
        numbers = range(1, 2 * len(vols) + 2)
        tails = [bitlocker_plan.range_tail(n) for n in numbers]
        for v in vols:
            tails += [bitlocker_plan.volume_tail(v["suffix"], n) for n in (None, *numbers)]
        for t in tails:
            names += _image_names(o, bitlocker_plan.join_name(o["base_name"], t))
    if (spec.get("memory_first") or {}).get("enabled"):
        mem = os.path.join(o["dest_dir"], o["base_name"] + ".mem")
        names += [mem, mem + PARTIAL]
    return names


def build_source_spec(spec: dict) -> tuple[checks.SourceSpec, list[str]]:
    s = spec["source"]
    msgs: list[str] = []
    if s["kind"] == "image":
        paths = s["image_paths"]
        disks: set[int] = set()
        for p in paths:
            disks.update(checks.paths.resolve_location(p).disk_numbers or [])
        return checks.SourceSpec("image", s.get("label", paths[0]), sorted(disks), image_paths=paths,
                                 identity_status=checks.SAFE), msgs
    status = checks.SAFE
    if s["kind"] == "disk":
        fp = DiskFingerprint(**s["fingerprint"])
        ok, why = fp.identifiable()
        if not ok:
            status = checks.UNKNOWN
            msgs.append(why)
        else:
            st, m, _cur = recheck_disk(fp)
            if st != "SAME":
                status = checks.UNSAFE
                msgs += m
        nums = [fp.number]
    else:
        vf = VolumeFingerprint(**s["volume_fingerprint"])
        diffs = recheck_volume(vf)
        if diffs:
            status = checks.UNSAFE
            msgs += diffs
        for d in s.get("member_fingerprints", []):
            st, m, _ = recheck_disk(DiskFingerprint(**d))
            if st != "SAME":
                status = checks.UNSAFE
                msgs += m
        nums = sorted({e[0] for e in vf.extents})
    return checks.SourceSpec(s["kind"], s.get("label", ""), nums, buses=s.get("buses", []),
                             identity_status=status, identity_messages=msgs), msgs


FAT_MAX_FILE = (4 << 30) - 1
FAT_NAMES = {"FAT", "FAT12", "FAT16", "FAT32"}


def _dest_volume_info(path: str) -> tuple[str | None, int | None]:
    """(file system name, free bytes) of the volume that will hold ``path``."""
    from ..safety.paths import nearest_existing
    from ..winapi import kernel as k
    anc = nearest_existing(path)
    if not anc:
        return None, None
    try:
        root = k.volume_path_name(anc)
        fs = k.volume_information(root)["filesystem"]
    except OSError:
        fs = None
    free = k.disk_free(fi.long_path(anc))
    return fs, (free[0] if free else None)


def source_size(spec: dict) -> int | None:
    s = spec["source"]
    if s.get("size"):
        return int(s["size"])
    if s["kind"] == "image":
        try:
            return sum(os.path.getsize(fi.long_path(p)) for p in s["image_paths"])
        except OSError:
            return None
    return None


def output_checks(spec: dict, lookup=None) -> list[checks.CheckItem]:
    """Destination file system limits (FAT32: 4 GiB per file) and free space."""
    lookup = lookup or _dest_volume_info
    o = spec["output"]
    size = source_size(spec)
    biggest = size
    plan_total = bitlocker_plan.plan_total_size(spec)
    plan_max = bitlocker_plan.plan_max_size(spec)
    if plan_total is not None:
        size = plan_total
    mem = memory_first_bytes(spec)
    fmt = o["format"]
    seg = o.get("segment_size") or 0
    dests = o.get("destinations") or [o["dest_dir"]]
    per_dest = -(-size // len(dests)) if size else None
    largest = None
    if size:
        largest = -(-biggest // len(dests)) if fmt == "AFF4" else (min(seg, biggest) if seg else biggest)
    uncompressed = o.get("compression", "none") == "none" or fmt == "RAW"
    items = []
    for i, d in enumerate(dests):
        if not d:
            continue
        label = tr("保存先{n}の容量・形式", n=i + 1) if len(dests) > 1 else tr("保存先の容量・ファイルシステム")
        fs, free = lookup(d)
        notes = [tr("ファイルシステム: {fs}", fs=fs or tr("不明")),
                 tr("空き容量: {free} bytes", free=free if free is not None else tr("不明")),
                 tr("最大ファイルサイズ見込み: {size} bytes", size=largest if largest is not None else tr("不明"))]
        if fs and fs.upper() in FAT_NAMES and (largest is None or largest > FAT_MAX_FILE):
            what = tr("分割サイズ") if fmt != "AFF4" else tr("AFF4 コンテナ（分割不可）")
            items.append(checks.CheckItem(
                tr("保存先"), label, checks.UNSAFE,
                tr("{fs} は 4 GiB を超えるファイルを作れません。{what}が 4 GiB を超えます", fs=fs, what=what)
                + (tr("（分割サイズを 4095 MiB 以下にしてください）") if fmt != "AFF4" else tr("（NTFS/exFAT の保存先を使ってください）")),
                path=d, notes=notes))
            continue
        need = per_dest
        if plan_max is not None and plan_total is not None:
            notes.append(tr("取得する量（無圧縮）: 通常 {normal} bytes ／ 最大 {most} bytes（復号した状態の取得が失敗・"
                            "検証不合格のときは、暗号化されたままの部分も取得するため）", normal=plan_total, most=plan_max))
        if need is not None and free is not None and free < need:
            if uncompressed:
                items.append(checks.CheckItem(tr("保存先"), label, checks.UNSAFE,
                                              tr("空き容量不足: 必要 {need} bytes > 空き {free} bytes", need=need, free=free),
                                              path=d, notes=notes))
                continue
            notes.append(tr("圧縮後のサイズは取得するまで分かりません。空き容量が取得元の容量より少ないため、途中で容量不足になる可能性があります"))
        items.append(checks.CheckItem(tr("保存先"), label, checks.SAFE,
                                      tr("{fs} / 空き容量 OK", fs=fs or tr("不明なファイルシステム"))
                                      if free is None or need is None or free >= need
                                      else tr("{fs} / 空き容量が取得元より少ない（圧縮前提）", fs=fs), path=d, notes=notes))
        if free is not None and need is not None and free >= need:
            most = -(-plan_max // len(dests)) if plan_max is not None else need
            if free < most:
                items.append(checks.CheckItem(tr("保存先"), label, checks.NOTICE,
                                              tr("復号した状態の取得が失敗したり検証に合格しなかったりして、暗号化されたままの部分も"
                                                 "取得することになると、最大 {short} 不足します（必要 最大 {most} ／ 空き {free}）",
                                                 short=_human(most - free), most=_human(most), free=_human(free)), path=d))
            elif mem and i == 0 and free < most + mem:
                items.append(checks.CheckItem(tr("保存先"), label, checks.NOTICE,
                                              tr("先に保全するメモリの分（{mem}）を足すと、空き容量が {short} 足りません。"
                                                 "途中で容量不足になる可能性があります", mem=_human(mem), short=_human(most + mem - free)),
                                              path=d))
    return items + name_check_items(spec)


def key_name_samples(spec: dict) -> list[str]:
    """The longest names the BitLocker key files can get (.bitlocker.txt, .BEK, .fvek)."""
    if not spec.get("bitlocker_keys"):
        return []
    from ..device.bitlocker_check import _safe
    base = spec["output"]["base_name"]
    out = [f"{base}.bitlocker_99.txt", f"{base}.{{00000000-0000-0000-0000-000000000000}}.BEK"]
    for t in spec.get("bitlocker_targets") or []:
        label = (t.get("mount_points") or [""])[0] or t.get("guid_path") or ""
        out.append(f"{base}.{_safe(label)}_99.fvek")
    return out


def name_check_items(spec: dict) -> list[checks.CheckItem]:
    base = spec["output"]["base_name"]
    return checks.name_items(base, planned_outputs(spec) + checks.log_name_samples(base) + key_name_samples(spec))


def memory_first_bytes(spec: dict) -> int:
    """Bytes the memory image written before the disk takes on the first destination (0 when not enabled)."""
    if not (spec.get("memory_first") or {}).get("enabled"):
        return 0
    try:
        from ..memory import job as memjob
        from ..memory import sysinfo
        total = sysinfo.total_physical()
        return int(total) + memjob.SPACE_MARGIN if total else 0
    except Exception:
        return 0


def _human(n) -> str:
    from ..acqlog.report import human
    return human(n)


def refresh_usb_write_blocker(source: dict) -> list[checks.CheckItem]:
    """Re-judge at job start whether the USB write blocker really covers the source; NOTICE rows when it does not."""
    if source.get("kind") not in ("disk", "volume"):
        return []
    from ..device import usb_writeblock as usb_wb
    try:
        source.setdefault("write_state", {})["usb_write_blocker"] = usb_wb.source_state(source)["text"]
        return usb_wb.notice_items(source)
    except Exception as e:
        source.setdefault("write_state", {})["usb_write_blocker"] = tr("判定不能（{reason}）", reason=e)
        return []


def work_paths(spec: dict) -> dict:
    wp = checks.standard_work_paths(spec["work_dir"], spec["log_dir"])
    return wp


def normalize_paths(spec: dict) -> dict:
    """Absolute, backslash-only paths (libewf rejects mixed separators in \\\\?\\ paths)."""
    n = lambda p: os.path.normpath(os.path.abspath(p)) if p else p
    o = spec["output"]
    o["dest_dir"] = n(o.get("dest_dir"))
    if o.get("destinations"):
        o["destinations"] = [n(d) for d in o["destinations"]]
    for key in ("work_dir", "log_dir"):
        spec[key] = n(spec.get(key))
    s = spec["source"]
    if s.get("image_paths"):
        s["image_paths"] = [n(p) for p in s["image_paths"]]
    return spec


class Job:
    side_note = True

    def __init__(self, spec: dict, emit, cancel: threading.Event | None = None, resolver=None,
                 embedded: bool = False, part_hook=None, verify_cancel: threading.Event | None = None):
        spec = normalize_paths(spec)
        self.spec = spec
        self.emit = emit
        self.cancel = cancel or threading.Event()
        self.verify_cancel = verify_cancel or threading.Event()
        self.resolver = resolver or checks.Resolver()
        self.embedded = embedded
        self.part_hook = part_hook
        self.parts: list[dict] = []
        self._numbers: dict = {}
        self._runs: list[tuple] = []
        self._ran = 0
        self._multi = False
        self._disk_frozen = False
        self._parts_finished = False
        self.result: dict = {"app": APP_NAME, "version": __version__, "language": i18n.LANG, "spec": spec, "status": "FAILED",
                             "verification": {"status": "NOT_VERIFIED"}, "read_errors": [], "messages": []}
        self._psutil = None
        self.log_info: dict | None = None
        self._log_safe: bool | None = None  # None until the write locations have been classified
        self.defrag = defrag_pause.Guard(spec["source"], self.log) if not embedded else None
        from .dest_guard import DestGuard
        try:
            self.guard = DestGuard.for_spec(spec)
        except Exception:
            self.guard = None

    @staticmethod
    def _dest_advisor(spec: dict, src):
        s = spec["source"]
        if s.get("kind") not in ("disk", "volume") or len(spec["output"].get("destinations") or []) >= 2:
            return None
        try:
            seek = storage.seek_penalty(src.handles[0])
        except Exception:
            seek = None
        name, mbps = bitlocker_plan.medium_speed(s.get("bus_type") or (s.get("buses") or [""])[0], seek)
        return dest_advice.Advisor(src.size, 0.0 if name == bitlocker_plan.UNKNOWN_MEDIUM else mbps * bitlocker_plan.MB)

    def log(self, msg: str) -> None:
        self.result["messages"].append(f"{time.strftime('%H:%M:%S')} {msg}")
        self.emit({"type": "log", "message": msg})

    def run(self) -> dict:
        r = self.result
        r["started"] = time.strftime("%Y-%m-%d %H:%M:%S%z")
        t0 = time.time()
        try:
            self._run()
        except Exception as e:
            r["status"] = "FAILED"
            r["messages"].append(tr("異常終了: {e}", e=e))
            r["traceback"] = traceback.format_exc()
        if self._multi:
            try:
                self._finish_parts()
            except Exception as e:
                r["messages"].append(tr("取得部分の集計に失敗: {e}", e=e))
        if self.defrag is not None:
            res = self.defrag.finish()
            if res:
                r["defrag_pause"] = res
        r["finished"] = time.strftime("%Y-%m-%d %H:%M:%S%z")
        r["total_elapsed"] = time.time() - t0
        if self.embedded:
            return r
        try:
            self._write_logs(final=True)
        except Exception as e:
            r["messages"].append(tr("ログ書き込み失敗: {e}", e=e))
            self.emit({"type": "log", "message": tr("ログ書き込み失敗: {e}", e=e)})
        self.emit({"type": "result", "result": report.jsonable(r)})
        return r

    def _write_logs(self, final: bool) -> None:
        if self.embedded:
            if self.part_hook and not final:
                self.part_hook(self)
            return
        if self._log_safe is None:  # the job ended before its safety check
            self._log_safe = checks.safe_to_write_logs(self.spec, self.resolver)
        if not self._log_safe:
            # The destination (log / crash / work folder) is the acquisition source disk or
            # could not be confirmed safe: write nothing there.  The full result, including the
            # safety report, still reaches the GUI through the "result" event.
            self.emit({"type": "log", "message": checks.LOG_WITHHELD})
            return
        r = self.result
        if self.guard is not None:
            self.guard.check(self.spec["log_dir"])
        r["log_updated"] = time.strftime("%Y-%m-%d %H:%M:%S%z")
        interim = self._multi and not final
        src = self._view() if interim else r
        self.log_info = report.write_logs(src, self.spec, self.log_info, create_side=self.side_note and not interim)
        r["libraries"] = src.get("libraries")
        r["log_files"] = self.log_info["files"]

    # ------------------------------------------------------------------
    def _run(self) -> None:
        spec, r = self.spec, self.result
        s, o = spec["source"], spec["output"]
        r["acquisition_mode"] = ACQ_MODE_TEXT.get(s.get("mode", s["kind"]), s["kind"])
        plan = self._plan()
        if plan:
            r["bitlocker_plan"] = bitlocker_plan.plan_summary(plan)
            self.log(tr("BitLocker ボリュームの取り方: {title}",
                        title=bitlocker_plan.mode_title(plan.get("mode"), plan.get("size_gb"))))
        self.emit({"type": "stage", "stage": "safety", "text": tr("安全確認")})
        src_spec, id_msgs = build_source_spec(spec)
        dests = o.get("destinations") or [o["dest_dir"]]
        rep = checks.run_checks(src_spec, dests, work_paths(spec), self.resolver, planned_outputs(spec))
        rep.items += output_checks(spec)
        rep.items += refresh_usb_write_blocker(s)
        if self.defrag is not None and defrag_pause.applies(s):
            self.defrag.info = defrag_pause.task_info()
            rep.items += defrag_pause.notice_items(s, self.defrag.info)
        rep.items = self._bitlocker_notices() + rep.items
        r["safety"] = rep.to_dict()
        # Decide, with the same resolver and source identity, whether logs/crash/tmp may be
        # written at all.  Unsafe here means the destination is on the source disk (or cannot
        # be confirmed); logs are then withheld rather than written onto the evidence.
        self._log_safe = checks.safe_to_write_logs(spec, self.resolver, source=src_spec)
        r["runtime_paths"] = [rp.__dict__ for rp in self.resolver.runtime_paths()
                              if rp.group == "app"][:8]
        if not rep.can_start:
            r["status"] = "BLOCKED"
            r["messages"].append(tr("安全確認で取得開始条件を満たしませんでした"))
            self.log(rep.text())
            return
        self.log(tr("安全確認: すべて SAFE"))
        for line in rep.notice_lines():
            self.log(line)
        if self.defrag is not None:
            self.defrag.start()

        if (spec.get("memory_first") or {}).get("enabled"):
            self._memory_first()
            if self.cancel.is_set():
                r["status"] = "CANCELLED"
                r["messages"].append(tr("メモリ保全中に中止されたため、ディスクの取得は行っていません"))
                r["verification"] = {"status": "INCOMPLETE", "messages": [tr("取得していないため検証していません")]}
                return

        if s["kind"] in ("disk", "volume") and spec.get("smart", True):
            self.emit({"type": "stage", "stage": "smart", "text": tr("SMART 情報を読み取っています")})
            from ..device import smart
            r["smart"] = smart.capture(s, self.log)

        if spec.get("bitlocker_keys"):
            self._bitlocker_keys()

        if plan:
            self._log_disk_layout()
            self._plan_parts(plan)
        if self._multi:
            self._run_parts()
            self._disk_parts(plan)
            self._run_parts()
        if not self._multi or any(p["kind"] == "disk" for p in self.parts):
            if self._multi and self.cancel.is_set():
                self.log(tr("{name}: 中止されたため実行しません", name=tr("ディスク全体")))
            else:
                self.emit({"type": "stage", "stage": "open", "text": tr("取得元を読み取り専用で開いています")})
                if s["kind"] == "image":
                    src = reader.open_image_files(s["image_paths"], s.get("sector_size", 512))
                else:
                    src = reader.open_device(s["device_path"], s["kind"], no_buffering=spec["perf"].get("no_buffering", False))
                if s.get("range"):
                    src = reader.window(src, int(s["range"]["offset"]), int(s["range"]["length"]))
                try:
                    self._acquire(src, src_spec)
                finally:
                    src.close()
                self._sync_disk_part()
                self._disk_frozen = True
        if self._multi:
            self._pc_info()
            self._finish_parts()

    def _memory_first(self) -> None:
        """Physical memory first (volatile data); a failure is recorded and the disk acquisition continues."""
        from ..memory import job as memjob
        r = self.result
        self.emit({"type": "stage", "stage": "memory", "text": tr("メモリを保全しています")})
        self.log(tr("ディスクの取得の前にメモリを保全します"))
        try:
            if self.guard is not None:
                self.guard.check(self.spec["output"]["dest_dir"])
            res = memjob.MemoryJob(memjob.embedded_spec(self.spec), self.emit, self.cancel, self.resolver,
                                   embedded=True, verify_cancel=self.verify_cancel).run()
        except Exception as e:
            res = {"status": "FAILED", "messages": [tr("メモリ保全で例外: {name}: {e}", name=type(e).__name__, e=e)],
                   "traceback": traceback.format_exc()}
        r["memory"] = {k_: v for k_, v in res.items() if k_ != "spec"}
        st = res.get("status")
        if st == "COMPLETE":
            vs = (res.get("verification") or {}).get("status")
            self.log(tr("メモリ保全: 完了（検証 {status}）", status=vs) if report.verify_shown(vs) else tr("メモリ保全: 完了"))
        elif st != "CANCELLED":
            self.log(tr("メモリ保全に失敗しました（{status}）。記録して、ディスクの取得は続行します: {messages}",
                        status=memjob.STATUS_JA.get(st, st), messages=" / ".join(res.get("messages", [])[-2:])))

    def _plan(self) -> dict | None:
        plan = self.spec.get("bitlocker_plan")
        return plan if plan and plan.get("choice") == bitlocker_plan.AUTO and plan.get("volumes") else None

    def _bitlocker_targets(self) -> list[dict]:
        """BitLocker volumes of the source: the GUI's choice, else every volume of the disk / the selected volume."""
        targets = self.spec.get("bitlocker_targets")
        if targets is None:
            s = self.spec["source"]
            targets = []
            if s["kind"] in ("disk", "volume"):
                from ..device import enumerate as en
                targets = bitlocker_plan.targets_for_source(s, en.list_volumes())
        return targets

    def _bitlocker_notices(self) -> list[checks.CheckItem]:
        try:
            items = bitlocker_plan.notice_items(self._bitlocker_targets())
            return items if self._scans_memory() else bitlocker_plan.without_memory(items)
        except Exception as e:
            return [bitlocker_plan.undetermined_item(e)]

    def _pc_info(self) -> None:
        """ディスクの保全の後に、その PC が動いている間にしか取れない情報と時計のずれを記録する（1 回だけ）。"""
        spec, r = self.spec, self.result
        if self.embedded or "pc_info" in r or not spec.get("pc_info", True) or not pcinfo.applies(spec["source"]):
            return
        self.emit({"type": "stage", "stage": "pcinfo", "text": tr("PC の情報（BIOS の識別番号・ネットワーク・プロセス）を記録しています")})
        r["pc_info"] = pcinfo.collect()
        self.log(tr("PC の情報を記録しました（接続中のディスク {d} 台・ネットワークアダプター {a} 個・プロセス {p} 個）",
                    d=len(r["pc_info"].get("disks") or []), a=len(r["pc_info"].get("adapters") or []),
                    p=len(r["pc_info"].get("processes") or [])))
        if spec.get("ntp", True):
            from ..device import clock, ntp
            self.emit({"type": "stage", "stage": "ntp", "text": tr("時刻サーバーに問い合わせています")})
            r["ntp"] = ntp.check()
            self.log(clock.ntp_text(r["ntp"]))

    def _bitlocker_keys(self) -> None:
        """Recovery keys of the target volumes into a separate file (read only; a failure never stops the job)."""
        from ..device import bitlocker_check
        from ..device import bitlocker_keys as bk
        spec, o = self.spec, self.spec["output"]
        self.emit({"type": "stage", "stage": "bitlocker", "text": tr("BitLocker の回復キーを取得しています")})
        try:
            targets = self._bitlocker_targets()
            if not targets and spec["source"]["kind"] == "image":
                return
            mem = self.result.get("memory") or {}
            image = (mem.get("output_files") or [None])[0] if mem.get("status") == "COMPLETE" else None
            if self.guard is not None:
                self.guard.check(o["dest_dir"])
            rec = bk.run_capture(targets, o["dest_dir"], o["base_name"], spec.get("case"), self.log,
                                 notices_for=bitlocker_plan.describe, app=APP_NAME,
                                 check_keys=lambda st, d, b, log: bitlocker_check.check_with_memory(
                                     st, d, b, log, image, self.emit, self.cancel.is_set,
                                     live=self._live_keys if self._scans_memory() and not image else None))
        except Exception as e:
            rec = {"volumes": [], "failures": [tr("回復キーの取得で例外: {name}: {e}", name=type(e).__name__, e=e)]}
            self.log(tr("BitLocker の回復キーを取得できませんでした: {name}: {e}。取得は続行します", name=type(e).__name__, e=e))
        self.result["bitlocker"] = rec

    def _scans_memory(self) -> bool:
        """Keys not found otherwise are searched for in the memory: from the memory image taken first, or else by
        reading the memory directly without saving it."""
        return bool((self.spec.get("memory_first") or {}).get("enabled") or self.spec.get("scan_memory"))

    def _live_keys(self) -> list[bytes]:
        from ..memory import job as memjob
        keys, rec = memjob.live_keys(self.spec, self.resolver, self.log, self.emit, self.cancel.is_set)
        self.result["memory_scan"] = rec
        return keys

    def _log_disk_layout(self) -> None:
        fp = self.spec["source"].get("fingerprint") or {}
        if not fp:
            return
        parts = [{"offset": p[0], "length": p[1], "type": p[2]} if isinstance(p, (list, tuple)) else p
                 for p in fp.get("partitions", [])]
        self.result["disk_layout"] = {
            "disk": fp.get("number"), "model": fp.get("model"), "serial": fp.get("serial"), "size": fp.get("size"),
            "logical_sector_size": fp.get("logical_sector_size"), "partition_style": fp.get("partition_style"),
            "disk_id": fp.get("disk_id"), "partitions": parts}
        self.log(tr("ディスク構成: PhysicalDrive{disk} {style} {n} パーティション（パーティション表の内容はログに記録しました）",
                    disk=fp.get('number'), style=fp.get('partition_style'), n=len(parts)))

    # ------------------------------------------------------------------ multi-part (BitLocker volumes)
    def _plan_parts(self, plan: dict) -> None:
        """With the keys checked, decide how each BitLocker volume is taken.  When any is taken decrypted, the job is
        split into parts: the decrypted volumes first (they cannot be read again once the PC is off), then the disk."""
        r = self.result
        decisions = bitlocker_plan.decide(plan, r.get("bitlocker") if self.spec.get("bitlocker_keys") else None)
        r["bitlocker_decisions"] = decisions
        vols = [v for v, d in zip(plan["volumes"], decisions) if d["decrypted"]]
        if not vols:
            for d in decisions:
                self.log(bitlocker_plan.decision_line(d))
            return
        self._multi = True
        s = self.spec["source"]
        self._numbers = bitlocker_plan.file_numbers(plan, decisions, int(s.get("size") or plan.get("disk_size") or 0))
        for v in vols:
            label = ", ".join(v.get("mount_points") or []) or v.get("label") or v["suffix"]
            n = (self._numbers.get("volumes") or {}).get(v["suffix"])
            self._add_part(bitlocker_plan.volume_name(label, n), "volume", v["suffix"], v["source"],
                           "volume_parts", {"suffix": v["suffix"], "volume": label, "number": n},
                           file=bitlocker_plan.volume_tail(v["suffix"], n))

    def _disk_parts(self, plan: dict) -> None:
        """After the decrypted volumes: the whole disk, or the ranges outside the volumes that were taken decrypted
        and are not read as they are on the disk.  A volume whose decrypted part did not complete is read too."""
        r, s = self.result, self.spec["source"]
        decisions = r["bitlocker_decisions"]
        if not self.cancel.is_set():
            bitlocker_plan.after_decrypted(decisions, {p["suffix"]: p["status"] for p in self.parts if p["kind"] == "volume"},
                                           {p["suffix"]: p["verification"] for p in self.parts if p["kind"] == "volume"})
        ranges, note = bitlocker_plan.disk_layout(plan, decisions, int(s.get("size") or plan.get("disk_size") or 0))
        dec = sum(int(v.get("size") or 0) for v, d in zip(plan.get("volumes") or [], decisions) if d["decrypted"])
        disk_bytes = sum(n for _o, n in ranges) if ranges is not None else int(s.get("size") or plan.get("disk_size") or 0)
        self.emit({"type": "parts_planned", "bytes": dec + disk_bytes})
        for d in decisions:
            self.log(bitlocker_plan.decision_line(d))
        if note:
            self.log(note)
        if ranges is None:
            self.parts.append({"name": tr("ディスク全体"), "kind": "disk", "status": "PENDING",
                               "verification": "NOT_VERIFIED", "output_files": []})
            return
        r["bitlocker_ranges"] = []
        nums = self._numbers.get("offsets") or {}
        for i, (off, ln) in enumerate(ranges, 1):
            n = nums.get(off) or len(nums) + i
            r["bitlocker_ranges"].append({"offset": off, "length": ln, "number": n})
            tail = bitlocker_plan.range_tail(n)
            src = dict(copy.deepcopy(s), range={"offset": off, "length": ln}, size=ln, mode="disk_range",
                       label=f"{s.get('label', '')} [{off}-{off + ln}]")
            self._add_part(bitlocker_plan.range_name(n, off, ln), "range", tail, src, "range_parts",
                           {"suffix": tail, "offset": off, "length": ln, "number": n})
        self.log(tr("ディスク全体のイメージは作りません。復号して取得したボリュームの部分を除き、ディスクを {n} か所に分けて元のまま取得します",
                    n=len(ranges)))

    def _add_part(self, name: str, kind: str, suffix: str, source: dict, key: str, base: dict, file: str = "") -> None:
        part = {"name": name, "kind": kind, "suffix": suffix, "file": file or suffix, "status": "PENDING",
                "verification": "NOT_VERIFIED", "output_files": []}
        self.parts.append(part)
        details = self.result.setdefault(key, [])
        details.append(dict(base, status="PENDING"))
        self._runs.append((part, copy.deepcopy(source), key, len(details) - 1, base))

    def _sync_disk_part(self) -> None:
        if not self._multi or self._disk_frozen:
            return
        p = next((x for x in self.parts if x["kind"] == "disk"), None)
        if p is None:
            return
        r = self.result
        p["status"] = r.get("status", "FAILED")
        p["verification"] = (r.get("verification") or {}).get("status", "NOT_VERIFIED")
        p["output_files"] = list(r.get("output_files") or [])

    def _view(self) -> dict:
        """Result with the parts aggregated, for log writes made before the job is finished."""
        self._sync_disk_part()
        view = dict(self.result)
        view["parts"] = [dict(p) for p in self.parts]
        view["status"] = aggregate_status([p["status"] for p in self.parts])
        view["verification"] = dict(self.result.get("verification") or {},
                                    status=aggregate_verification([p["verification"] for p in self.parts]))
        return view

    def _merge_part(self, run: tuple, res: dict) -> None:
        part, _src, key, idx, base = run
        detail = {k_: val for k_, val in res.items() if k_ not in ("spec", "libraries")}
        detail.update(base)
        self.result[key][idx] = detail
        part["status"] = res.get("status", "FAILED")
        part["verification"] = (res.get("verification") or {}).get("status", "NOT_VERIFIED")
        part["output_files"] = list(res.get("output_files") or [])

    def _run_parts(self) -> None:
        """The decrypted volumes and the disk ranges, each as its own embedded job."""
        base = self.spec["output"]["base_name"]
        runs, self._ran = self._runs[self._ran:], len(self._runs)
        for n, run in enumerate(runs):
            part, source = run[0], run[1]
            if self.cancel.is_set():
                self.log(tr("{name}: 中止されたため実行しません", name=part['name']))
                continue
            sub = copy.deepcopy(self.spec)
            for key in ("memory_first", "bitlocker_keys", "bitlocker_plan", "bitlocker_targets"):
                sub.pop(key, None)
            sub["bitlocker_targets"] = []
            if self.guard is not None:
                sub["dest_volumes"] = {k: v for k, v in self.guard.expected.items() if v}
            sub["source"] = copy.deepcopy(source)
            sub["output"]["base_name"] = bitlocker_plan.join_name(base, part["file"])
            if part["kind"] == "range":
                sub["smart"] = False
            if part["kind"] == "volume":
                sub["reverify_once"] = True
            self.log(tr("{name} の取得を開始します（{base}）", name=part['name'], base=sub['output']['base_name']))

            def emit(ev, name=part["name"], last=part["kind"] == "range" and n == len(runs) - 1):
                if ev.get("type") == "stage":
                    ev = dict(ev, text=f"[{name}] {ev.get('text', '')}")
                elif ev.get("type") == "acquired":
                    ev = dict(ev, final=last)
                self.emit(ev)

            def write_interim():
                try:
                    self._write_logs(final=False)
                except Exception as e:
                    self.result["messages"].append(tr("ログ書き込み失敗: {e}", e=e))

            def hook(job, run=run):
                self._merge_part(run, job.result)
                write_interim()
            res = Job(sub, emit, self.cancel, self.resolver, embedded=True, part_hook=hook,
                      verify_cancel=self.verify_cancel).run()
            self._merge_part(run, res)
            self.log(report.part_line(part['name'], res.get('status'), (res.get('verification') or {}).get('status')))
            write_interim()

    def _finish_parts(self) -> None:
        if not self._multi or self._parts_finished:
            return
        self._parts_finished = True
        self._sync_disk_part()
        r = self.result
        for p in self.parts:
            if p["status"] == "PENDING":
                p["status"], p["verification"] = "NOT_RUN", "INCOMPLETE"
        for d in r.get("volume_parts", []) + r.get("range_parts", []):
            if d.get("status") == "PENDING":
                d["status"] = "NOT_RUN"
        r["parts"] = [dict(p) for p in self.parts]
        r["status"] = aggregate_status([p["status"] for p in self.parts])
        ver = dict(r.get("verification") or {})
        ver["status"] = aggregate_verification([p["verification"] for p in self.parts])
        ver["messages"] = list(ver.get("messages") or []) + [
            report.part_line(p['name'], p['status'], p['verification']) for p in self.parts]
        r["verification"] = ver
        files = list(r.get("output_files") or [])
        for p in self.parts:
            if p["kind"] != "disk":
                files += [f for f in p["output_files"] if f not in files]
        r["output_files"] = files
        if r["status"] == "PARTIAL_PARTS":
            r["messages"].append(tr("一部の取得部分が完了していません。完了した部分のイメージは有効です（取得部分の一覧を参照）"))
        vols = [p for p in self.parts if p["kind"] == "volume"]
        risk = bitlocker_plan.decrypted_at_risk(r.get("bitlocker_decisions") or [], {p["suffix"]: p["status"] for p in vols},
                                                {p["suffix"]: p["verification"] for p in vols})
        if risk:
            r["bitlocker_decrypted_at_risk"] = risk
            msg = tr("【重要】ディスクを開く鍵を確かめられず、復号した状態のイメージが検証に合格していないボリュームがあります（{vols}）。"
                     "パソコンの電源を切る・再起動する・ボリュームをロックすると、再び復号できなくなる可能性があります。"
                     "電源を切る前に、復号済みボリュームの取り直しを検討してください", vols=", ".join(risk))
            self.log(msg)

    def _media_check(self, src: reader.Source):
        """Called periodically: confirm the handle still refers to the selected medium."""
        s = self.spec["source"]
        if s["kind"] != "disk":
            return None
        try:
            storage.device_number(src.handles[0])
        except OSError as e:
            return tr("取得元の存在確認に失敗（切断の可能性）: {e}", e=e)
        return None

    def _acquire(self, src: reader.Source, src_spec) -> None:
        spec, r = self.spec, self.result
        s, o = spec["source"], spec["output"]
        if s["kind"] == "disk":
            diffs = verify_open_handle(src.handles[0], DiskFingerprint(**s["fingerprint"]))
            if diffs:
                r["status"] = "BLOCKED"
                r["messages"] += [tr("開いたデバイスが選択した媒体と一致しません")] + diffs
                return
            self.log(tr("開いたハンドルで媒体の同一性を再確認: 一致"))
        expected = s.get("size")
        if expected and expected != src.size:
            if s.get("mode") == "volume_bitlocker" and 0 < expected - src.size <= max(64 << 20, expected // 100):
                self.log(tr("復号済みボリュームの容量はパーティションより小さくなっています（BitLocker のメタデータ領域）: "
                            "パーティション {expected} bytes / 復号済みボリューム {size} bytes", expected=expected, size=src.size))
            else:
                r["status"] = "BLOCKED"
                r["messages"].append(tr("容量が選択時と異なります: {expected} != {size}", expected=expected, size=src.size))
                return
        r["source_size"] = src.size
        r["sector_size"] = src.sector_size
        writer = make_writer(spec, src.size, src.sector_size)
        if self.guard is not None:
            writer.outputs.guard = self.guard.check
        writer.open()
        r["image"] = writer.describe()
        p = spec["perf"]
        cfg = PipelineConfig(block_size=p.get("block_size", 4 << 20), queue_depth=p.get("queue_depth", 8),
                             workers=p.get("workers", 4), buffer_mb=p.get("buffer_mb", 512),
                             hashes=tuple(spec.get("hashes", ("md5", "sha256"))),
                             auto_tune=bool(p.get("auto_tune", False)),
                             max_workers=max(p.get("workers", 4), min(16, os.cpu_count() or 4)),
                             max_queue_depth=max(p.get("queue_depth", 8), 32))
        if cfg.auto_tune:
            self.log(tr("自動最適化: 有効（開始値 圧縮ワーカー {workers}・キュー深度 {qd}、上限 {maxw}・{maxqd}）",
                        workers=cfg.workers, qd=cfg.queue_depth, maxw=cfg.max_workers, maxqd=cfg.max_queue_depth))
        r["pipeline_config"] = cfg.__dict__
        try:
            import psutil
            self._psutil = psutil.Process()
            self._psutil.cpu_percent(None)
            self._ncpu = psutil.cpu_count() or 1
        except Exception:
            self._psutil = None
        last_check = [time.time()]
        last_defrag = [0.0]
        pipe_holder = {}
        advisor = self._dest_advisor(spec, src)

        def progress(snap):
            now = time.time()
            if advisor is not None:
                adv = advisor.update(snap)
                if adv:
                    self.emit({"type": "dest_advice", "aff4": spec["output"].get("format") == "AFF4", **adv})
            if self.defrag is not None and now - last_defrag[0] > 60 and snap.get("elapsed") and snap.get("bytes_done"):
                last_defrag[0] = now
                avg = snap["bytes_done"] / snap["elapsed"]
                total = snap.get("total") or 0
                rest = (total - snap["bytes_done"]) / avg + (total / avg if spec.get("verify", True) else 0)
                self.defrag.check(rest)
            if self._psutil:
                snap["cpu_percent"] = self._psutil.cpu_percent(None) / self._ncpu
                snap["rss"] = self._psutil.memory_info().rss
            if time.time() - last_check[0] > 3:
                last_check[0] = time.time()
                err = self._media_check(src)
                if err:
                    self.log(err)
                    pipe_holder["pipe"].error = OSError(err)
                    self.cancel.set()
            snap["type"] = "progress"
            self.emit(snap)

        self.emit({"type": "stage", "stage": "acquire", "text": tr("取得中")})
        pipe = Pipeline(src, writer, cfg, progress=progress, cancel=self.cancel, log=self.log)
        pipe_holder["pipe"] = pipe
        res = pipe.run()
        r["read_errors"] = [e.to_dict() for e in src.errors]
        r["pipeline"] = res.__dict__
        if res.autotune:
            r["autotune"] = res.autotune
        r["acquisition_hashes"] = res.hashes
        r["acquired_ranges"] = res.acquired_ranges
        r["unacquired_ranges"] = [] if res.completed else [(res.acquired_ranges[0][1] if res.acquired_ranges else 0, src.size)]
        if not res.completed:
            writer.abort()
            r["status"] = res.status
            r["messages"].append(tr("取得未完了: {msg}", msg=res.message))
            r["output_files"] = [f + PARTIAL for f in writer.outputs.final_paths]
            r["verification"] = {"status": "INCOMPLETE", "messages": [tr("取得が完了していないため検証していません")]}
            return
        self.emit({"type": "stage", "stage": "finalize", "text": tr("イメージを確定しています")})
        writer.finalize(res.hashes, src.errors)
        try:
            files = writer.commit()
        except CommitError as e:
            r["status"] = "FAILED"
            r["messages"].append(str(e))
            r["output_files"] = writer.outputs.partial_paths
            r["unconfirmed_output_files"] = e.unconfirmed
            r["verification"] = {"status": "INCOMPLETE", "messages": [tr("イメージを確定できなかったため検証していません")]}
            return
        r["output_files"] = files
        r["status"] = res.status
        r["image"] = writer.describe()
        r["acquisition_finished"] = time.strftime("%Y-%m-%d %H:%M:%S%z")
        if r["read_errors"]:
            r["messages"].append(tr("読み取りエラーがあり、該当セクタはゼロ埋めされています。元媒体の完全取得ではありません。"))
        r["verification"] = {"status": "NOT_VERIFIED"}
        self.emit({"type": "acquired", "files": files, "status": res.status, "verify": bool(spec.get("verify", True)),
                   "final": True})
        # The acquisition itself is finished: write its log now so it survives an
        # interrupted or crashed verification.
        self._pc_info()
        try:
            self._write_logs(final=False)
            if self.result.get("log_files"):
                self.log(tr("保全（取得）ログを出力しました: {files}", files=", ".join(self.result["log_files"])))
        except Exception as e:
            r["messages"].append(tr("保全ログの書き込み失敗: {e}", e=e))
        if spec.get("verify", True):
            self.emit({"type": "stage", "stage": "verify", "text": tr("イメージを再読込して検証しています")})
            from ..verification.verify import verify

            v_t0 = time.perf_counter()
            v_last = [0.0]

            def vprog(n):
                now = time.perf_counter()
                if now - v_last[0] >= 0.5 or n >= src.size:
                    v_last[0] = now
                    self.emit({"type": "verify_progress", "bytes": n, "total": src.size, "elapsed": now - v_t0})
            v_start = time.strftime("%Y-%m-%d %H:%M:%S")
            stop = _Either(self.cancel, self.verify_cancel)
            changed = writer.outputs.changed_since_commit()
            if not changed:
                r["verification"] = verify(o["format"], files, res.hashes, src.size, cfg.hashes,
                                           independent=spec.get("verify_independent", True), progress=vprog,
                                           workers=cfg.workers, cancel=stop,
                                           container=spec.get("verify_container_hashes", True))
                changed = writer.outputs.changed_since_commit()
            if changed:
                r["verification"] = {"status": "FAIL", "messages": [
                    tr("確定したイメージファイルが検証の前後で同じファイルではありません")] + changed}
            elif spec.get("reverify_once") and r["verification"]["status"] in ("FAIL", "INCOMPLETE") and not stop.is_set():
                first = r["verification"]
                self.log(tr("検証が {status} でした。保存したイメージをもう一度読み直して検証します（1 回だけ）", status=first["status"]))
                self.emit({"type": "stage", "stage": "verify", "text": tr("イメージをもう一度読み直して検証しています")})
                second = verify(o["format"], files, res.hashes, src.size, cfg.hashes,
                                independent=spec.get("verify_independent", True), progress=vprog,
                                workers=cfg.workers, cancel=stop, container=spec.get("verify_container_hashes", True))
                changed = writer.outputs.changed_since_commit()
                if changed:
                    second = {"status": "FAIL", "messages": [
                        tr("確定したイメージファイルが検証の前後で同じファイルではありません")] + changed}
                second["first_attempt"] = {k_: first.get(k_) for k_ in ("status", "messages")}
                second["messages"] = [tr("1 回目の検証: {status}（{msg}）", status=first["status"],
                                         msg="; ".join(first.get("messages") or []) or "-"),
                                      tr("2 回目の検証: {status}", status=second["status"])] + list(second.get("messages") or [])
                self.log(tr("2 回目の検証: {status}", status=second["status"]))
                r["verification"] = second
            r["verification"]["started"] = v_start
            r["verification"]["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
            if r["verification"]["status"] not in ("PASS", "FAIL") and stop.is_set():
                r["verification"] = {"status": "SKIPPED"}
                self.emit({"type": "verify_skipped", "files": files})


def aggregate_status(statuses: list[str]) -> str:
    ok = ("COMPLETE", "COMPLETE_WITH_ERRORS")
    if not statuses:
        return "FAILED"
    if all(x in ok for x in statuses):
        return "COMPLETE_WITH_ERRORS" if "COMPLETE_WITH_ERRORS" in statuses else "COMPLETE"
    if any(x in ok for x in statuses):
        return "PARTIAL_PARTS"
    for x in statuses:
        if x not in ("PENDING", "NOT_RUN"):
            return x
    return "INCOMPLETE"


def aggregate_verification(statuses: list[str]) -> str:
    if "FAIL" in statuses:
        return "FAIL"
    if statuses and all(x == "PASS" for x in statuses):
        return "PASS"
    if "SKIPPED" in statuses:
        return "SKIPPED"
    if "INCOMPLETE" in statuses:
        return "INCOMPLETE"
    return "NOT_VERIFIED"
