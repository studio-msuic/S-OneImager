"""イメージ復元エンジン（GUI なし）: 証拠イメージを別の物理ディスクへセクタ単位で書き戻し、読み戻して照合する。

書き込み順: 先頭ブロックと復元先末尾 1 MiB をゼロにする → 先頭ブロック以外のイメージ → （指定時）残り領域のゼロ埋め
→ 最後に先頭ブロック（パーティション表）。途中で止まっても、Windows がパーティションを認識してマウントしないようにするため。
I/O は複数を同時に出し、順序が要る所（最初のゼロ書きの後、先頭を書く前、最後）で装置のキャッシュを確定（flush）する。
"""
from __future__ import annotations

import json
import os
import threading
import time
import traceback

from .. import APP_NAME, __version__, i18n
from ..acqlog import report
from ..convert.inputs import InputError
from ..engine.pipeline import HASH_FACTORIES
from ..i18n import tr
from ..safety import checks
from ..winapi.fileinfo import long_path as L

MIB = 1 << 20
BLOCK = 4 * MIB
TAIL_WIPE = MIB
DEPTH = 8
READERS = {"E01": 4, "Ex01": 4, "RAW": 2, "VHD": 2, "VHDX": 2, "PhysicalDrive": 2}
STATUS_JA = {"COMPLETE": tr("復元完了"), "CANCELLED": tr("復元中止"), "BLOCKED": tr("復元せず（事前確認で中止）"),
             "FAILED": tr("異常終了")}
INPUT_MISMATCH = tr("復元済み・入力不一致")


def outcome_text(r: dict) -> str:
    """The headline of a restore: a complete write whose input did not match is never shown as plain "complete"."""
    st = r.get("status")
    if st == "COMPLETE" and r.get("input_check_result") == "FAIL":
        return INPUT_MISMATCH
    return STATUS_JA.get(st, st or "-")
CATEGORY = tr("復元先")


class Refused(Exception):
    """書き込みを始めない。"""


class Cancelled(Exception):
    pass


class TargetChanged(Exception):
    pass


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S%z")


def align_up(n: int, a: int) -> int:
    return -(-n // a) * a


def disk_label(d) -> str:
    size = report.human(d.size) if d.size else "-"
    serial = f" S/N {d.serial}" if d.serial else ""
    return f"PhysicalDrive{d.number}  {d.model or '-'}{serial}  {size}"


def fp_label(fp: dict) -> str:
    serial = f" S/N {fp['serial']}" if fp.get("serial") else ""
    size = report.human(fp["size"]) if fp.get("size") else "-"
    return f"PhysicalDrive{fp.get('number')}  {fp.get('model') or '-'}{serial}  {size}"


def volume_label(v) -> str:
    return ", ".join(v.mount_points) or v.guid_path


def target_spec(disk, source_disk=None) -> dict:
    """spec の source（ログ・作業フォルダが復元先やコピー元と同じディスクかの判定に使う）。"""
    from ..device.identity import DiskFingerprint
    out = {"kind": "disk", "label": disk_label(disk), "fingerprint": DiskFingerprint.from_disk(disk).to_dict()}
    if source_disk is not None:
        out["extra_disk_numbers"] = [source_disk.number]
    return out


def _where(res, path: str, number: int, source_number: int | None = None) -> tuple[str, str, list[str]]:
    st, msg, _disks, notes = checks.classify_path(res, path, checks.SourceSpec("disk", "", [number]))
    if st == checks.UNSAFE:
        return st, tr("復元先と同じ物理ディスク（PhysicalDrive{n}）上にあります", n=number), notes
    if st == checks.SAFE and source_number is not None:
        st, msg, _disks, notes = checks.classify_path(res, path, checks.SourceSpec("disk", "", [source_number]))
        if st == checks.UNSAFE:
            return st, tr("コピー元と同じ物理ディスク（PhysicalDrive{n}）上にあります", n=source_number), notes
    if st == checks.SAFE:
        return st, tr("復元先・コピー元と別の場所です") if source_number is not None else tr("復元先と別の場所です"), notes
    return st, msg, notes


def write_place_problems(spec: dict, target_number: int, source_number: int | None = None, res=None) -> list[str]:
    """The log and work folders, checked before anything is created or saved there (empty = may go on)."""
    res = res or checks.Resolver()
    out = []
    for label, p in ((tr("ログ保存先"), spec.get("log_dir")), (tr("作業フォルダ"), spec.get("work_dir"))):
        if not p:
            out.append(tr("{label}: パスが設定されていません", label=label))
            continue
        try:
            st, msg, _notes = _where(res, p, target_number, source_number)
        except Exception as e:
            st, msg = checks.UNKNOWN, f"{type(e).__name__}: {e}"
        if st != checks.SAFE:
            out.append(tr("{label}: {msg}（{path}）", label=label, msg=msg, path=p))
    return out


def preflight(inp, disk, vols, system_disks, spec: dict, res, admin: bool, runtime_paths=(),
              source_disk=None) -> checks.SafetyReport:
    """書き込み前の確認。SAFE 以外が 1 つでもあれば書き込まない。"""
    rep = checks.SafetyReport()
    n = disk.number
    sn = source_disk.number if source_disk is not None else None
    rep.add(tr("実行環境"), tr("管理者権限"), checks.SAFE if admin else checks.UNSAFE,
            tr("管理者として実行中") if admin else tr("管理者権限がないためディスクへ書き込めません"))
    if sn is not None:
        if sn == n:
            rep.add(tr("コピー元"), tr("ディスク"), checks.UNSAFE, tr("コピー元と復元先が同じディスクです"))
        else:
            rep.add(tr("コピー元"), tr("ディスク"), checks.SAFE, tr("PhysicalDrive{n} を読み取り専用で開きます", n=sn))
        if source_disk.is_system or sn in system_disks:
            rep.add(tr("コピー元"), tr("システムディスク"), checks.NOTICE,
                    tr("動作中の Windows のディスクです。書き込み中の内容が変わるため、複製は一時点の状態になりません"))
    if disk.is_system or n in system_disks:
        rep.add(CATEGORY, tr("システムディスク"), checks.UNSAFE, tr("Windows が入っているディスクには書き込みません"))
    else:
        rep.add(CATEGORY, tr("システムディスク"), checks.SAFE, tr("Windows が入っているディスクではありません"))
    if disk.os_read_only or disk.writable is False:
        rep.add(CATEGORY, tr("書き込み可否"), checks.UNSAFE,
                tr("復元先が書き込み禁止です（USB ライトブロッカー、書き込み防止スイッチ、ディスクの読み取り専用属性など）"))
    else:
        rep.add(CATEGORY, tr("書き込み可否"), checks.SAFE if disk.writable else checks.NOTICE,
                tr("書き込み可能") if disk.writable else tr("書き込みできるかを確認できません（書き込み時に失敗した場合は中止します）"))
    if not disk.size or disk.size < inp.size:
        rep.add(CATEGORY, tr("容量"), checks.UNSAFE, tr("復元先の容量（{t}）がコピー元（{i}）より小さいです",
                                                       t=report.human(disk.size), i=report.human(inp.size)))
    else:
        rep.add(CATEGORY, tr("容量"), checks.SAFE, tr("復元先 {t} ≧ コピー元 {i}", t=report.human(disk.size),
                                                     i=report.human(inp.size)))
    ss = disk.logical_sector_size
    if not ss:
        rep.add(CATEGORY, tr("セクタサイズ"), checks.UNKNOWN, tr("復元先のセクタサイズを取得できません"))
    elif ss != inp.sector_size:
        rep.add(CATEGORY, tr("セクタサイズ"), checks.UNSAFE,
                tr("復元先のセクタサイズ（{t}）がコピー元（{i}）と違います。パーティションの位置がずれるため書き込みません",
                   t=ss, i=inp.sector_size))
    else:
        rep.add(CATEGORY, tr("セクタサイズ"), checks.SAFE, tr("{n} バイト（コピー元と同じ）", n=ss))
    mine = [v for v in vols if n in v.disk_numbers]
    multi = [v for v in mine if len(v.disk_numbers) > 1]
    if multi:
        rep.add(CATEGORY, tr("ボリューム"), checks.UNSAFE,
                tr("復元先に、複数のディスクにまたがるボリュームがあります: {v}", v=", ".join(map(volume_label, multi))))
    else:
        rep.add(CATEGORY, tr("ボリューム"), checks.SAFE,
                tr("書き込み前にロックしてマウントを解除するボリューム: {n} 個", n=len(mine)),
                notes=[volume_label(v) for v in mine])
    for p in inp.files:
        st, msg, notes = _where(res, p, n)
        rep.add(tr("入力イメージ"), os.path.basename(p), st, msg, path=p, notes=notes)
    places = {tr("ログ保存先"): spec.get("log_dir"), tr("作業フォルダ"): spec.get("work_dir")}
    for label, p in places.items():
        if not p:
            rep.add(tr("作業領域"), label, checks.UNKNOWN, tr("パスが設定されていません"))
            continue
        st, msg, notes = _where(res, p, n, sn)
        rep.add(tr("作業領域"), label, st, msg, path=p, notes=notes)
    on_target = [rp.path for rp in runtime_paths if rp.group == "app" and n in checks.location_disks(res.resolve(rp.path))]
    if on_target:
        rep.add(tr("実行ファイル"), tr("実行元ディスク"), checks.UNSAFE, tr("本ツールが復元先ディスク上にあります"),
                notes=on_target[:5])
    else:
        rep.add(tr("実行ファイル"), tr("実行元ディスク"), checks.SAFE, tr("復元先と別のディスクです"))
    return rep


class WinEnv:
    """実機の Windows。テストでは差し替える。"""

    def open_input(self, path: str, sector_size=None, extra=()):
        from ..convert.inputs import open_input
        return open_input(path, sector_size, extra=extra)

    def open_source_disk(self, disk):
        from .source import DiskInput
        return DiskInput(disk)

    def hold(self, files):
        from ..winapi import fileinfo as fi
        return fi.HoldFiles(files).open()

    def file_state(self, files) -> dict:
        from ..winapi import fileinfo as fi
        return fi.file_state(files)

    def is_admin(self) -> bool:
        from ..winapi import kernel as k
        return k.is_admin()

    def resolver(self):
        return checks.Resolver()

    def recheck(self, fp: dict):
        from ..device import enumerate as en
        from ..device.identity import DiskFingerprint, recheck_disk
        st, msgs, _cur = recheck_disk(DiskFingerprint(**fp))
        return st, msgs, (en.query_disk(fp["number"]) if st == "SAME" else None)

    def volumes(self) -> list:
        from ..device import enumerate as en
        return en.list_volumes()

    def system_disks(self) -> set:
        from ..device import enumerate as en
        return en.system_disk_numbers()

    def lock(self, device_paths: list[str]):
        from .target import VolumeLocks
        locks = VolumeLocks()
        try:
            for p in device_paths:
                locks.lock(p)
        except BaseException:
            locks.close()
            raise
        return locks

    def open_target(self, fp: dict, sector_size: int):
        from ..device.identity import DiskFingerprint, verify_open_handle
        from .target import DiskTarget
        t = DiskTarget(fp["path"], sector_size).open()
        try:
            diffs = verify_open_handle(t.handle, DiskFingerprint(**fp))
        except OSError as e:
            diffs = [str(e)]
        if diffs:
            t.close()
            raise TargetChanged("; ".join(diffs))
        return t

    def buffer(self, size: int):
        from .target import buffer
        return buffer(size)


class _Restore:
    def __init__(self, spec: dict, emit, cancel: threading.Event, env=None):
        self.spec = spec
        self.emit = emit
        self.cancel = cancel
        self.env = env or WinEnv()
        self.inp = None
        self.hold = None
        self.locks = None
        self.target = None
        self.bufs = []
        self.inputs: list = []
        self.r: dict = {"app": APP_NAME, "version": __version__, "language": i18n.LANG, "tool": f"{APP_NAME} {__version__}",
                        "status": "FAILED", "verification_result": "NOT_VERIFIED", "target_written": False,
                        "messages": [], "warnings": [], "log_files": []}

    def log(self, msg: str) -> None:
        self.r["messages"].append(f"{time.strftime('%H:%M:%S')} {msg}")
        self.emit({"type": "log", "message": msg})

    def stage(self, name: str, text: str) -> None:
        self.emit({"type": "stage", "stage": name, "text": text})

    def warn(self, msg: str) -> None:
        self.r["warnings"].append(msg)
        self.log(tr("注意: {msg}", msg=msg))

    def run(self) -> dict:
        r = self.r
        r["restore_started"] = _now()
        t0 = time.time()
        try:
            self._run()
        except Refused as e:
            r["status"] = "BLOCKED"
            self.log(tr("復元を開始しません: {e}", e=e))
        except Cancelled:
            r["status"] = "CANCELLED"
            self.log(tr("復元を中止しました"))
        except Exception as e:
            r["status"] = "FAILED"
            self.log(tr("異常終了: {e}", e=e))
            r["traceback"] = traceback.format_exc()
        finally:
            self._cleanup()
        r["target_state"] = self._target_state()
        r["restore_finished"] = _now()
        r["elapsed"] = time.time() - t0
        try:
            self._write_logs()
        except Exception as e:
            r["messages"].append(tr("ログ書き込み失敗: {e}", e=e))
            self.emit({"type": "log", "message": tr("ログ書き込み失敗: {e}", e=e)})
        self.emit({"type": "result", "result": report.jsonable(r)})
        return r

    def _target_state(self) -> str:
        r = self.r
        if not r["target_written"]:
            return tr("復元先には何も書き込んでいません")
        if r["status"] == "COMPLETE":
            return tr("コピー元の全セクタを書き込みました")
        if r.get("write_complete"):
            return tr("コピー元の全セクタを書き込みましたが、読み戻し照合は終わっていません")
        return tr("途中まで書き込んだ状態です。先頭（パーティション表）はゼロのため、Windows からは未初期化のディスクに見えます。"
                  "このディスクを証拠として扱わないでください")

    def _cleanup(self) -> None:
        if self.target is not None:
            try:
                self.target.close()
            except Exception:
                pass
            self.target = None
        if self.locks is not None:
            self.locks.close()
            self.locks = None
        for b in self.bufs:
            try:
                b.free()
            except Exception:
                pass
        self.bufs = []
        for extra in self.inputs[1:]:
            try:
                extra.close()
            except Exception:
                pass
        self.inputs = []
        if self.inp is not None:
            try:
                self.inp.close()
            except Exception:
                pass
            self.inp = None
        if self.hold is not None:
            self.hold.close()
            self.hold = None

    # -- main flow ----------------------------------------------------------------
    def _run(self) -> None:
        spec, r, env = self.spec, self.r, self.env
        fp = (spec.get("target") or {}).get("fingerprint") or {}
        src_fp = (spec.get("source_disk") or {}).get("fingerprint")
        if not spec.get("input") and not src_fp:
            raise Refused(tr("コピー元（イメージまたはディスク）が指定されていません"))
        if fp.get("number") is None or not fp.get("path"):
            raise Refused(tr("復元先ディスクが指定されていません"))
        r["spec"] = spec
        r["kind"] = "d2d" if src_fp else "image"
        r["target"] = {"number": fp["number"], "path": fp["path"], "model": fp.get("model"), "serial": fp.get("serial"),
                       "size": fp.get("size"), "logical_sector_size": fp.get("logical_sector_size"),
                       "label": tr("{label}（選択時の情報）", label=fp_label(fp))}
        src_disk = None
        if src_fp:
            self.stage("open", tr("コピー元ディスクを読み取り専用で開いています"))
            st, msgs, src_disk = env.recheck(src_fp)
            if st != "SAME" or src_disk is None:
                raise Refused(tr("コピー元が選択時のディスクと一致しません。一覧を更新して選び直してください: {m}",
                                 m="; ".join(msgs) or st))
            try:
                self.inp = inp = env.open_source_disk(src_disk)
            except OSError as e:
                raise Refused(tr("コピー元ディスクを開けません: {e}", e=e))
            r["source_disk"] = {"number": src_disk.number, "path": src_disk.path, "label": disk_label(src_disk),
                                "model": src_disk.model, "serial": src_disk.serial, "bus": src_disk.bus_type,
                                "size": src_disk.size, "logical_sector_size": src_disk.logical_sector_size}
        else:
            self.stage("open", tr("入力イメージを読み取り専用で開いています"))
            try:
                self.input_path = os.path.normpath(os.path.abspath(spec["input"]))
                self.inp = inp = env.open_input(self.input_path, spec.get("sector_size"), spec.get("input_extra") or ())
            except InputError as e:
                raise Refused(str(e))
        r["source_image"] = list(inp.files)
        try:
            self.hold = env.hold(inp.files)
        except OSError as e:
            raise Refused(tr("復元中に入力イメージが書き換えられないよう固定できません: {e}", e=e))
        before = env.file_state(inp.files)
        r["source_format"] = inp.format_name
        r["source_size"] = inp.size
        r["sector_size"] = inp.sector_size
        r["source_info"] = inp.describe()
        r["known_bad_ranges"] = [list(x) for x in inp.known_bad_ranges]
        r["case"] = {k_: v for k_, v in (spec.get("case") or {}).items() if v not in (None, "")}
        if src_disk is not None:
            self.log(tr("コピー元: {label} / {size} bytes / セクタ {sector}", label=disk_label(src_disk), size=inp.size,
                        sector=inp.sector_size))
        else:
            self.log(tr("入力イメージ: {fmt} / {size} bytes / セクタ {sector} / {n} ファイル", fmt=inp.format_name,
                        size=inp.size, sector=inp.sector_size, n=len(inp.files)))
        for w in inp.warnings:
            self.warn(w)
        self.inputs = [inp] + self._more_inputs(inp, src_disk)
        stored = [n_ for n_ in inp.stored_hashes if n_ in HASH_FACTORIES]
        hash_names = tuple(dict.fromkeys(("md5", "sha256", *stored)))
        self._precheck_input(inp, hash_names)

        self.stage("check", tr("復元先を確認しています"))
        st, msgs, disk = env.recheck(fp)
        if st != "SAME" or disk is None:
            raise Refused(tr("復元先が選択時のディスクと一致しません。一覧を更新して選び直してください: {m}",
                             m="; ".join(msgs) or st))
        r["target"] = {"number": disk.number, "path": disk.path, "label": disk_label(disk), "model": disk.model,
                       "vendor": disk.vendor, "serial": disk.serial, "bus": disk.bus_type, "size": disk.size,
                       "logical_sector_size": disk.logical_sector_size, "partition_style": disk.partition_style,
                       "partitions_before": list(disk.partitions)}
        vols = env.volumes()
        res = env.resolver()
        rep = preflight(inp, disk, vols, env.system_disks(), spec, res, env.is_admin(), res.runtime_paths(), src_disk)
        r["safety"] = rep.to_dict()
        if not rep.can_start:
            raise Refused("; ".join(f"{i.label}: {i.message}" for i in rep.items
                                    if i.status not in (checks.SAFE, checks.NOTICE)))
        for line in rep.notice_lines():
            self.log(line)
        if self.cancel.is_set():
            raise Cancelled()

        mine = [v for v in vols if disk.number in v.disk_numbers]
        self.stage("lock", tr("復元先のボリュームをロックしています"))
        try:
            self.locks = env.lock([v.device_path for v in mine])
        except OSError as e:
            raise Refused(tr("復元先のボリュームをロックできません（開いているファイルやエクスプローラーの窓を閉じてください）: {e}", e=e))
        r["locked_volumes"] = [volume_label(v) for v in mine]
        if mine:
            self.log(tr("ロックしてマウントを解除しました: {v}", v=", ".join(r["locked_volumes"])))
        try:
            self.target = env.open_target(fp, disk.logical_sector_size)
        except TargetChanged as e:
            raise Refused(tr("書き込み用に開いたディスクが選択したディスクと一致しません: {e}", e=e))
        except OSError as e:
            raise Refused(tr("復元先を書き込み用に開けません: {e}", e=e))

        res_hash = self._write(inp, disk, hash_names)
        r["source_evidence_stream_hashes"] = res_hash
        self._check_input(inp, res_hash)
        if self.spec.get("verify", True):
            self._verify(inp, hash_names, res_hash)
        else:
            r["verification"] = {"messages": [tr("読み戻し照合は指定により省略されました")]}
        try:
            self.target.update_properties()
            self.log(tr("Windows にパーティション表を読み直させました"))
        except OSError as e:
            self.warn(tr("パーティション表の再読み込みを要求できませんでした（抜き差しすると認識されます）: {e}", e=e))
        if env.file_state(inp.files) != before:
            self.warn(tr("復元中に入力イメージのファイルID・サイズ・更新日時のいずれかが変わりました"))
        r["status"] = "COMPLETE"

    def _buf(self, size: int):
        b = self.env.buffer(size)
        self.bufs.append(b)
        return b

    def _more_inputs(self, inp, src_disk) -> list:
        """先読み用に同じ入力をもう何本か開く（E01 などの展開を並列にする）。開けなければ 1 本で続ける。"""
        want = min(READERS.get(inp.format_name, 1), os.cpu_count() or 1)
        out = []
        for _ in range(want - 1):
            try:
                out.append(self.env.open_source_disk(src_disk) if src_disk is not None else
                           self.env.open_input(self.input_path, self.spec.get("sector_size"), self.spec.get("input_extra") or ()))
            except Exception as e:
                self.log(tr("先読み用に入力を追加で開けないため、{n} 本で読みます: {e}", n=len(out) + 1, e=e))
                break
        return out

    def _precheck_input(self, inp, hash_names) -> None:
        """Before the target is touched: the input must be readable at its start and end (and, when asked,
        all the way through, matching the hashes recorded in it)."""
        r = self.r
        size = inp.size
        if size <= 0:
            raise Refused(tr("入力の大きさが 0 です"))
        self.stage("precheck", tr("入力を確認しています（復元先にはまだ書き込みません）"))
        head = min(BLOCK, size)
        tail = max(0, size - BLOCK)
        try:
            for off, n_ in ((0, head), (tail, size - tail)):
                got = inp.read(off, n_)
                if len(got) != n_:
                    raise OSError(tr("{n} バイトのはずが {got} バイトでした（offset={off}）", n=n_, got=len(got), off=off))
        except Exception as e:
            raise Refused(tr("入力を読めないため、復元先には書き込みません: {e}", e=e))
        r["input_precheck"] = {"head_bytes": head, "tail_offset": tail}
        if not self.spec.get("pre_verify"):
            return
        from .pipeline import Hashers, OrderedReader
        self.stage("preverify", tr("書き込む前に入力全体を読んで確かめています"))
        hashers = Hashers(hash_names)
        reader = OrderedReader(self.inputs, size, BLOCK)
        t0 = last = time.perf_counter()
        done = 0
        try:
            for off, data in reader:
                if self.cancel.is_set():
                    raise Cancelled()
                hashers.update(data)
                done = off + len(data)
                now = time.perf_counter()
                if now - last >= 0.5:
                    last = now
                    self.emit({"type": "preverify_progress", "bytes": done, "total": size, "elapsed": now - t0})
            if done != size:
                raise OSError(tr("読み取り量が一致しません: {done} != {size}", done=done, size=size))
            pre = hashers.finish()
            hashers = None
        except Cancelled:
            raise
        except Exception as e:
            raise Refused(tr("入力全体を読めないため、復元先には書き込みません: {e}", e=e))
        finally:
            reader.close()
            if hashers is not None:
                hashers.abort()
        comps = self._stored_comparisons(inp, pre)
        r["input_pre_hashes"] = pre
        r["input_pre_check"] = comps
        bad = [c["algorithm"] for c in comps if not c["match"]]
        if bad:
            r["input_check_result"] = "FAIL"
            raise Refused(tr("入力に記録された {algo} と、読んだデータの値が一致しないため、復元先には書き込みません",
                             algo=", ".join(bad)))
        self.log(tr("書き込む前に入力全体を読みました（{sec:.0f} 秒）", sec=time.perf_counter() - t0))

    def _io_queue(self):
        from .pipeline import IoQueue
        return IoQueue(self.target, [self._buf(BLOCK) for _ in range(DEPTH)])

    def _write(self, inp, disk, hash_names) -> dict:
        from .pipeline import Hashers, OrderedReader
        from .target import copy_into, zero
        r, t = self.r, self.target
        ss = disk.logical_sector_size
        size = inp.size
        end = align_up(size, ss)
        tsize = disk.size // ss * ss
        head = min(BLOCK, end)
        tail = max(end, tsize - TAIL_WIPE)
        zbuf = self._buf(BLOCK)
        zero(zbuf, BLOCK)
        r["write_plan"] = {"image_bytes": size, "written_bytes": end, "padding": end - size, "head_last": head,
                           "tail_wipe": [tail, tsize - tail] if tail < tsize else None,
                           "zero_fill": [end, tail - end] if self.spec.get("zero_fill") and tail > end else None,
                           "readers": len(self.inputs), "io_depth": DEPTH, "block_size": BLOCK}
        if end > size:
            self.log(tr("イメージがセクタの倍数でないため、最後のセクタの残り {n} バイトをゼロで書きます", n=end - size))

        self.stage("write", tr("復元先へ書き込んでいます"))
        r["target_written"] = True
        ioq = self._io_queue()
        reader = hashers = None
        t0 = time.perf_counter()
        try:
            self._zero_range(ioq, zbuf, 0, head)
            if tail < tsize:
                self._zero_range(ioq, zbuf, tail, tsize - tail)
            ioq.drain()
            t.flush()
            if tail < tsize:
                self.log(tr("復元先の末尾 {n} を消去しました（古い GPT の予備ヘッダーが残らないようにするため）",
                            n=report.human(tsize - tail)))
            hashers = Hashers(hash_names)
            reader = OrderedReader(self.inputs, size, BLOCK)
            last = 0.0
            first = None
            done = 0
            for off, data in reader:
                if self.cancel.is_set():
                    raise Cancelled()
                hashers.update(data)
                if off == 0:
                    first = data
                else:
                    ioq.write(off, lambda b, d=data: copy_into(b, d, align_up(len(d), ss)), align_up(len(data), ss))
                done = off + len(data)
                now = time.perf_counter()
                if now - last >= 0.5:
                    last = now
                    self.emit({"type": "restore_progress", "bytes": done, "total": size, "elapsed": now - t0})
            if self.cancel.is_set():
                raise Cancelled()
            if done != size or first is None:
                raise OSError(tr("書き込み量が一致しません: {done} != {size}", done=done, size=size))
            hashes = hashers.finish()
            hashers = None
            if self.spec.get("zero_fill") and tail > end:
                ioq.drain()
                self.stage("zero", tr("イメージより後ろの領域をゼロで埋めています"))
                self._zero_range(ioq, zbuf, end, tail - end, progress=True)
            ioq.drain()
            t.flush()
            n0 = align_up(len(first), ss)
            ioq.write(0, lambda b: copy_into(b, first, n0), n0)
            ioq.drain()
            t.flush()
            r["write_complete"] = True
        except BaseException:
            ioq.abandon()
            raise
        finally:
            if reader is not None:
                reader.close()
            if hashers is not None:
                hashers.abort()
        el = time.perf_counter() - t0
        r["write_elapsed"] = el
        self.emit({"type": "restore_progress", "bytes": size, "total": size, "elapsed": el})
        self.log(tr("書き込みが終わりました（{size}、{sec:.0f} 秒、{mbps:,.0f} MB/s）", size=report.human(size), sec=el,
                    mbps=size / el / 1e6 if el else 0))
        return hashes

    def _zero_range(self, ioq, zbuf, start: int, length: int, progress: bool = False) -> None:
        off, end = start, start + length
        t0 = last = time.perf_counter()
        while off < end:
            if self.cancel.is_set():
                raise Cancelled()
            n_ = min(BLOCK, end - off)
            ioq.write_shared(off, zbuf, n_)
            off += n_
            now = time.perf_counter()
            if progress and now - last >= 0.5:
                last = now
                self.emit({"type": "zero_progress", "bytes": off - start, "total": length, "elapsed": now - t0})

    def _verify(self, inp, hash_names, expected: dict) -> None:
        from .pipeline import Hashers
        r = self.r
        ss = r["target"]["logical_sector_size"]
        size = inp.size
        self.stage("verify", tr("書き込んだ内容を読み戻して照合しています"))
        started = time.strftime("%Y-%m-%d %H:%M:%S")
        hashers = Hashers(hash_names)
        ioq = self._io_queue()
        t0 = time.perf_counter()
        state = {"last": 0.0, "done": 0}

        def got(buf, n_):
            hashers.update(bytes(buf.view(n_)))
            state["done"] += n_
            now = time.perf_counter()
            if now - state["last"] >= 0.5:
                state["last"] = now
                self.emit({"type": "verify_progress", "bytes": state["done"], "total": size, "elapsed": now - t0})
        try:
            off = 0
            while off < size:
                if self.cancel.is_set():
                    r["verification"] = {"started": started, "messages": [tr("読み戻し照合を中止しました")]}
                    raise Cancelled()
                n_ = min(BLOCK, size - off)
                ioq.read(off, align_up(n_, ss), lambda b, n_=n_: got(b, n_))
                off += n_
            ioq.drain()
            res = hashers.finish()
            hashers = None
        except BaseException:
            ioq.abandon()
            raise
        finally:
            if hashers is not None:
                hashers.abort()
        comps = [{"item": n_.upper(), "expected": expected[n_], "actual": res[n_], "match": expected[n_] == res[n_]}
                 for n_ in hash_names]
        ok = all(c["match"] for c in comps)
        el = time.perf_counter() - t0
        r["readback_hashes"] = res
        r["verification"] = {"started": started, "finished": time.strftime("%Y-%m-%d %H:%M:%S"), "comparisons": comps,
                             "elapsed": el}
        r["verification_result"] = "PASS" if ok else "FAIL"
        if not ok:
            self.warn(tr("読み戻したデータのハッシュが入力イメージと一致しません。復元先の不良、または書き込み中の外部からの変更が考えられます"))
        self.log(tr("照合結果: {v}（{mbps:,.0f} MB/s）", v=r["verification_result"], mbps=size / el / 1e6 if el else 0))

    @staticmethod
    def _stored_comparisons(inp, computed: dict) -> list[dict]:
        return [{"algorithm": n_.upper(), "stored_in_source": v, "computed": computed[n_], "match": computed[n_] == v}
                for n_, v in inp.stored_hashes.items() if n_ in computed and v.strip("0")]

    def _check_input(self, inp, computed: dict) -> None:
        """The input check is kept apart from the read-back check: a target that reads back what was written
        can still hold data that does not match the input's own record."""
        r = self.r
        out = self._stored_comparisons(inp, computed)
        for c in out:
            if not c["match"]:
                self.warn(tr("入力イメージ内に記録された {algo} が、読み出したデータの {algo} と一致しません（元イメージの破損の可能性）",
                             algo=c["algorithm"]))
        for e in getattr(inp, "stored_hash_errors", []):
            self.warn(e)
        pre = r.get("input_pre_hashes") or {}
        changed = [n_.upper() for n_, v in pre.items() if computed.get(n_) and computed[n_] != v]
        if changed:
            self.warn(tr("書き込む前に読んだ入力と、書き込み時に読んだ入力の {algo} が一致しません", algo=", ".join(changed)))
        r["source_stored_hash_check"] = out
        r["source_stored_hash_mismatch"] = any(not c["match"] for c in out)
        if r["source_stored_hash_mismatch"] or changed:
            r["input_check_result"] = "FAIL"
        elif out or pre:
            r["input_check_result"] = "PASS"

    def _write_logs(self) -> None:
        r, spec = self.r, self.spec
        if not spec.get("log_dir"):
            return
        if not checks.safe_to_write_logs(spec):
            self.log(tr("ログ保存先が復元先と同じディスク、または確認できないため、ログファイルを書き込みません"))
            return
        r["libraries"] = report.library_versions()
        os.makedirs(L(spec["log_dir"]), exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        num = ((spec.get("target") or {}).get("fingerprint") or {}).get("number", "x")
        kind = "d2d" if r.get("kind") == "d2d" else "restore"
        base = report.unique_base(os.path.join(spec["log_dir"], f"{kind}_PhysicalDrive{num}_{stamp}"))
        files = [base + ".log.json", base + ".log.txt"]
        r["log_files"] = files
        data = report._scrub(report.jsonable(r))
        report._write(files[0], json.dumps(data, ensure_ascii=False, indent=2), "utf-8", False)
        report._write(files[1], text_report(data), "utf-8-sig", False)


def text_report(r: dict) -> str:
    out: list[str] = []
    add = out.append
    add(tr("{app} 複製ログ（ディスク → ディスク）   バージョン {version}", app=r.get("app"), version=r.get("version"))
        if r.get("kind") == "d2d" else tr("{app} 復元ログ   バージョン {version}", app=r.get("app"), version=r.get("version")))
    add("=" * 72)
    add(tr("復元開始日時     : {v}", v=r.get("restore_started", "-")))
    add(tr("復元終了日時     : {v}", v=r.get("restore_finished", "-")))
    add(tr("結果             : {status}  {text}", status=r.get("status"), text=outcome_text(r)))
    if r.get("input_check_result"):
        add(tr("入力の照合       : {v}", v=report.VERIFY_JA.get(r["input_check_result"], r["input_check_result"])))
    add(tr("照合結果         : {v}", v=report.VERIFY_JA.get(r.get("verification_result"), r.get("verification_result"))))
    add(tr("復元先の状態     : {v}", v=r.get("target_state", "-")))
    add("")
    out.extend(report.case_lines(r.get("case")))
    sd = r.get("source_disk")
    if sd:
        add(tr("[コピー元ディスク]"))
        add(tr("  ディスク       : {v}", v=sd.get("label", "-")))
        add(tr("  接続           : {v}", v=sd.get("bus") or "-"))
    else:
        add(tr("[入力イメージ]"))
        add(tr("  形式           : {v}", v=r.get("source_format", "-")))
    for p in r.get("source_image", []):
        add(tr("  ファイル       : {file}", file=p))
    add(tr("  媒体サイズ     : {size} ({bytes} bytes)", size=report.human(r.get("source_size")), bytes=r.get("source_size")))
    add(tr("  セクタサイズ   : {v}", v=r.get("sector_size")))
    for n_, v in (r.get("source_evidence_stream_hashes") or {}).items():
        add(tr("  証拠データストリーム {algo:<7}: {value}", algo=n_.upper(), value=v))
    if r.get("input_pre_hashes"):
        add(tr("  書き込み前の確認: 入力全体を読みました"))
    for c in r.get("input_pre_check", []):
        add(tr("  書き込み前 {algo}: {computed}  {mark}", algo=c["algorithm"], computed=c["computed"],
               mark=tr("一致") if c["match"] else tr("不一致")))
    for c in r.get("source_stored_hash_check", []):
        add(tr("  元イメージ内格納 {algo}: {stored}  {mark}", algo=c["algorithm"], stored=c["stored_in_source"],
               mark=tr("一致") if c["match"] else tr("不一致")))
    add(tr("  不良範囲       : {n} 件（ゼロ埋めされたデータをそのまま書き込み）", n=len(r.get("known_bad_ranges", []))))
    for o_, n_ in r.get("known_bad_ranges", []):
        add(f"    offset={o_} length={n_}")
    add("")
    t = r.get("target") or {}
    add(tr("[復元先]"))
    add(tr("  ディスク       : {v}", v=t.get("label", "-")))
    add(tr("  接続           : {v}", v=t.get("bus") or "-"))
    if t.get("size"):
        add(tr("  容量           : {size} ({bytes} bytes)", size=report.human(t.get("size")), bytes=t.get("size")))
    add(tr("  セクタサイズ   : {v}", v=t.get("logical_sector_size") or "-"))
    add(tr("  書き込み前の形式: {v}", v=t.get("partition_style") or "-"))
    for p in t.get("partitions_before", []):
        add(tr("    書き込み前のパーティション: offset={o} length={n}", o=p.get("offset"), n=p.get("length")))
    for v in r.get("locked_volumes", []):
        add(tr("  ロックしたボリューム: {v}", v=v))
    w = r.get("write_plan") or {}
    if w:
        add(tr("  書き込んだ範囲 : 0 ～ {end} バイト（端数のゼロ {pad} バイトを含む）", end=w.get("written_bytes"), pad=w.get("padding")))
        add(tr("  先頭 {n} バイトは最後に書き込み", n=w.get("head_last")))
        if w.get("tail_wipe"):
            add(tr("  末尾の消去     : offset={o} length={n}", o=w["tail_wipe"][0], n=w["tail_wipe"][1]))
        if w.get("zero_fill"):
            add(tr("  残り領域のゼロ埋め: offset={o} length={n}（読み戻し照合の対象外）", o=w["zero_fill"][0], n=w["zero_fill"][1]))
        else:
            add(tr("  残り領域       : 書き込んでいません（以前のデータが残っています）"))
    add("")
    add(tr("[読み戻し照合]"))
    ver = r.get("verification") or {}
    for c in ver.get("comparisons", []):
        add(tr("  {mark}  {item:<6} イメージ={exp}  読み戻し={act}", mark=tr("一致") if c["match"] else tr("不一致"),
               item=c["item"], exp=c["expected"], act=c["actual"]))
    for m in ver.get("messages", []):
        add(tr("  メッセージ     : {msg}", msg=m))
    s = r.get("safety") or {}
    if s.get("items"):
        add("")
        add(tr("[事前確認]"))
        for i in s["items"]:
            add(f"  [{i['status']}] {i['category']} / {i['label']}: {i['message']}")
            out.extend(f"      - {x}" for x in i.get("notes", []))
    if r.get("warnings"):
        add("")
        add(tr("[警告]"))
        out.extend(f"  - {x}" for x in r["warnings"])
    add("")
    add(tr("[ライブラリ]"))
    for k_, v in (r.get("libraries") or {}).items():
        add(f"  {k_}: {v}")
    if r.get("messages"):
        add("")
        add(tr("[メッセージ]"))
        out.extend(f"  {m}" for m in r["messages"])
    return "\n".join(out) + "\n"


def restore(spec: dict, emit=None, cancel: threading.Event | None = None, env=None) -> dict:
    """復元を実行して結果 dict を返す（例外は結果の status に反映し、送出しない）。"""
    return _Restore(spec, emit or (lambda ev: None), cancel or threading.Event(), env).run()


def run_restore_job(spec: dict, emit, cancel: threading.Event) -> dict:
    return restore(spec, emit, cancel)
