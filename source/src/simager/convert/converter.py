"""証拠イメージ形式変換エンジン（GUI なし）。

入力 → 証拠データストリームの SHA 計算 → 既存の ImageWriter（RAW/E01/AFF4）へ書き出し → 独立リーダーで再読込検証。
入力ファイルは読み取り専用で開き、変更しない。出力は既存ファイルを上書きしない。
"""
from __future__ import annotations

import copy
import json
import math
import os
import queue
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from .. import APP_NAME, __version__, i18n
from ..acqlog import report
from ..engine import job as engine_job
from ..engine.formats.base import CommitError
from ..engine.pipeline import HASH_FACTORIES, settle
from ..engine.reader import ReadError
from ..i18n import tr
from ..safety import checks
from ..verification import verify as vmod
from ..winapi import fileinfo as fi
from ..winapi.fileinfo import long_path as L
from .inputs import InputError, open_input

EVIDENCE_TYPE = tr("Derived Evidence（変換）")
OUTPUT_FORMATS = ("RAW", "E01", "AFF4")
STATUS_JA = {"COMPLETE": tr("変換完了"), "COMPLETE_WITH_ERRORS": tr("変換完了（元イメージに不良範囲の記録あり）"),
             "CANCELLED": tr("変換中止（不完全な出力は削除済み）"), "BLOCKED": tr("変換せず（事前確認で中止）"),
             "FAILED": tr("異常終了")}
DEFAULT_BLOCK = 4 << 20


class ConvertRefused(Exception):
    """変換を開始しない（出力は作らない）。"""


class Cancelled(Exception):
    pass


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S%z")


class _Block:
    __slots__ = ("index", "offset", "length", "data", "bad", "_refs", "_lock", "_sem")

    def __init__(self, index, offset, data: bytes, bad, sem, refs):
        self.index, self.offset, self.length = index, offset, len(data)
        self.data = memoryview(data)
        self.bad = bad
        self._refs = refs
        self._lock = threading.Lock()
        self._sem = sem

    def release(self) -> None:
        with self._lock:
            self._refs -= 1
            last = self._refs == 0
        if last:
            self.data = None
            self._sem.release()


def _bad_in(ranges, offset: int, length: int) -> list[tuple[int, int]]:
    out = []
    for o, n in ranges:
        lo, hi = max(o, offset), min(o + n, offset + length)
        if lo < hi:
            out.append((lo, hi - lo))
    return out


def stream_copy(inp, writer, hash_names, block_size: int, workers: int, cancel: threading.Event, on_progress=None) -> dict:
    """入力を順に読み、ハッシュ計算（アルゴリズムごとのスレッド）と writer.prepare（スレッドプール）へ渡し、順序通りに write する。"""
    size = inp.size
    sem = threading.Semaphore(max(4, workers * 2 + 2))
    stop = threading.Event()
    errors: list[BaseException] = []
    lock = threading.Lock()
    hashers = {n: HASH_FACTORIES[n]() for n in hash_names}
    hq = {n: queue.Queue() for n in hash_names}
    wq: queue.Queue = queue.Queue()
    state = {"read": 0, "done": 0}

    def fail(e: BaseException) -> None:
        with lock:
            if not errors:
                errors.append(e)
        stop.set()

    def reader(ex) -> None:
        try:
            off = idx = 0
            while off < size:
                while not sem.acquire(timeout=0.2):
                    if stop.is_set() or cancel.is_set():
                        raise Cancelled()
                if stop.is_set() or cancel.is_set():
                    raise Cancelled()
                n = min(block_size, size - off)
                data = inp.read(off, n)
                if len(data) != n:
                    raise OSError(tr("入力から {n} バイトを読み取れませんでした (offset={off})", n=n, off=off))
                blk = _Block(idx, off, data, _bad_in(inp.known_bad_ranges, off, n), sem, len(hq) + 1)
                for q in hq.values():
                    q.put(blk)
                wq.put((blk, ex.submit(writer.prepare, blk)))
                off += n
                idx += 1
                state["read"] = off
        except BaseException as e:
            fail(e)
        finally:
            for q in hq.values():
                q.put(None)
            wq.put(None)

    def hash_worker(name: str) -> None:
        h, q = hashers[name], hq[name]
        while True:
            blk = q.get()
            if blk is None:
                return
            if not stop.is_set():
                h.update(blk.data)
            blk.release()

    def write_worker() -> None:
        while True:
            item = wq.get()
            if item is None:
                return
            blk, fut = item
            try:
                if not stop.is_set():
                    writer.write(blk, fut.result())
                    state["done"] += blk.length
            except BaseException as e:
                fail(e)
            finally:
                settle(fut)
                blk.release()

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="convert") as ex:
        threads = [threading.Thread(target=reader, args=(ex,), name="conv-reader", daemon=True),
                   threading.Thread(target=write_worker, name="conv-writer", daemon=True)]
        threads += [threading.Thread(target=hash_worker, args=(n,), name=f"conv-hash-{n}", daemon=True) for n in hashers]
        for t in threads:
            t.start()
        while any(t.is_alive() for t in threads):
            threads[0].join(0.3)
            if cancel.is_set():
                fail(Cancelled())
            if on_progress:
                on_progress(state["done"], time.perf_counter() - t0)
        for t in threads:
            t.join()
    if errors:
        raise errors[0]
    if state["done"] != size:
        raise OSError(tr("書き込み量が一致しません: {done} != {size}", done=state['done'], size=size))
    if on_progress:
        on_progress(size, time.perf_counter() - t0)
    return {"hashes": {n: h.hexdigest() for n, h in hashers.items()}, "elapsed": time.perf_counter() - t0}


class _Convert:
    def __init__(self, spec: dict, emit, cancel: threading.Event):
        self.spec = copy.deepcopy(spec)
        self.emit = emit
        self.cancel = cancel
        self.inp = None
        self.hold = None
        self.writer = None
        self.committed = False
        self.derived_note = None
        self.r: dict = {"app": APP_NAME, "version": __version__, "language": i18n.LANG, "tool": f"{APP_NAME} {__version__}",
                        "evidence_type": EVIDENCE_TYPE, "status": "FAILED", "verification_result": "NOT_VERIFIED",
                        "verification": {"status": "NOT_VERIFIED"}, "messages": [], "warnings": [],
                        "carried_over": [], "not_carried": [], "log_files": []}

    # -- utilities ----------------------------------------------------------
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
        r["conversion_started"] = _now()
        t0 = time.time()
        try:
            self._run()
        except ConvertRefused as e:
            r["status"] = "BLOCKED"
            self.log(tr("変換を開始しません: {e}", e=e))
        except Cancelled:
            r["status"] = "CANCELLED"
            self.log(tr("変換を中止しました"))
        except Exception as e:
            r["status"] = "FAILED"
            self.log(tr("異常終了: {e}", e=e))
            r["traceback"] = traceback.format_exc()
        finally:
            self._cleanup()
        r["conversion_finished"] = _now()
        r["elapsed"] = time.time() - t0
        try:
            self._write_logs()
        except Exception as e:
            r["messages"].append(tr("ログ書き込み失敗: {e}", e=e))
            self.emit({"type": "log", "message": tr("ログ書き込み失敗: {e}", e=e)})
        self.emit({"type": "result", "result": report.jsonable(r)})
        return r

    def _cleanup(self) -> None:
        if self.inp is not None:
            if "input_unchanged" not in self.r and self.r.get("_before"):
                self._check_unchanged()
            try:
                self.inp.close()
            except Exception:
                pass
            self.inp = None
        if self.hold is not None:
            self.hold.close()
            self.hold = None
        self.r.pop("_before", None)
        if self.writer is not None and not self.committed:
            try:
                self.writer.abort()
            except Exception:
                pass
            removed = []
            for p in self.writer.outputs.partial_paths:
                if os.path.exists(L(p)):
                    try:
                        os.remove(L(p))
                        removed.append(p)
                    except OSError as e:
                        self.r["messages"].append(tr("不完全な出力を削除できません: {p}: {e}", p=p, e=e))
            if removed:
                self.log(tr("今回作成した不完全な出力ファイルを削除しました: {files}", files=", ".join(removed)))

    def _check_unchanged(self) -> bool:
        ok = fi.file_state(self.r["source_image"]) == self.r["_before"]
        self.r["input_unchanged"] = ok
        self.r["input_unchanged_text"] = (tr("変更なし（ファイルID・サイズ・更新日時が変換前と同一）") if ok
                                          else tr("変換中に入力ファイルのファイルID・サイズ・更新日時のいずれかが変わりました"))
        if not ok:
            self.warn(self.r["input_unchanged_text"])
        return ok

    # -- main flow ------------------------------------------------------------
    def _run(self) -> None:
        spec, r = self.spec, self.r
        o = spec.get("output") or {}
        fmt = o.get("format")
        if fmt not in OUTPUT_FORMATS:
            raise ConvertRefused(tr("未対応の出力形式です: {fmt}", fmt=fmt))
        src_path = spec.get("input")
        if not src_path:
            raise ConvertRefused(tr("変換元ファイルが指定されていません"))
        n = lambda p: os.path.normpath(os.path.abspath(p)) if p else p  # noqa: E731
        o["dest_dir"] = n(o.get("dest_dir"))
        if not o["dest_dir"] or not o.get("base_name"):
            raise ConvertRefused(tr("保存先フォルダまたはファイル名が指定されていません"))
        spec["input"] = n(src_path)
        spec["log_dir"] = n(spec.get("log_dir") or o["dest_dir"])
        r["spec"] = spec
        r["converted_format"] = fmt

        self.stage("open", tr("変換元を読み取り専用で開いています"))
        try:
            self.inp = inp = open_input(spec["input"], spec.get("sector_size"), extra=spec.get("input_extra") or ())
        except InputError as e:
            raise ConvertRefused(str(e))
        r["source_image"] = list(inp.files)
        try:
            self.hold = fi.HoldFiles(inp.files).open()
        except OSError as e:
            raise ConvertRefused(tr("変換中に入力ファイルが書き換えられないよう固定できません"
                                    "（他のプログラムが書き込み用に開いている可能性があります）: {e}", e=e))
        r["_before"] = fi.file_state(inp.files)
        r["source_format"] = inp.format_name
        r["source_size"] = inp.size
        r["sector_size"] = inp.sector_size
        r["source_info"] = inp.describe()
        r["known_bad_ranges"] = [list(x) for x in inp.known_bad_ranges]
        self.log(tr("変換元: {fmt} / {size} bytes / セクタ {sector} / {n} ファイル", fmt=inp.format_name, size=inp.size,
                    sector=inp.sector_size, n=len(inp.files))
                 + (tr(" / 判定根拠: {basis}", basis=inp.detection.basis) if inp.detection else ""))
        for w in inp.warnings:
            self.warn(w)

        meta = dict(getattr(inp, "case_meta", {}))
        meta.update({k: v for k, v in (spec.get("case") or {}).items() if v not in (None, "")})
        r["case"] = meta
        chosen = tuple(dict.fromkeys(spec.get("hashes") or ("md5", "sha256")))
        hash_names = tuple(dict.fromkeys(chosen + ("sha256",) + tuple(n for n in ("md5", "sha1", "sha256")
                                                                       if (inp.stored_hashes.get(n) or "").strip("0"))))
        jspec = {"source": {"kind": "image", "image_paths": list(inp.files), "size": inp.size,
                            "model": inp.metadata.get("model", ""), "serial": inp.metadata.get("serial_number", ""),
                            "label": os.path.basename(inp.files[0])},
                 "output": dict(o), "case": meta, "hashes": list(chosen)}
        jspec["output"].setdefault("compression", "deflate")
        self._carry_notes(inp, fmt, meta)

        if fmt == "E01" and inp.size % inp.sector_size:
            raise ConvertRefused(tr("E01 は媒体サイズがセクタサイズ（{sector}）の倍数である必要があります（入力は {size} bytes）。RAW または AFF4 を選んでください",
                                    sector=inp.sector_size, size=inp.size))
        existing = [p for p in engine_job.planned_outputs(jspec) if os.path.exists(L(p))]
        if existing:
            raise ConvertRefused(tr("出力先に同名のファイルが既にあります（上書きしません）: {files}", files=", ".join(existing)))
        bad = [i for i in engine_job.output_checks(jspec) if i.status != checks.SAFE]
        if bad:
            raise ConvertRefused("; ".join(i.message for i in bad))
        if self.cancel.is_set():
            raise Cancelled()

        try:
            self.writer = writer = engine_job.make_writer(jspec, inp.size, inp.sector_size)
        except ValueError as e:
            raise ConvertRefused(str(e))
        perf = spec.get("perf") or {}
        align = math.lcm(inp.sector_size, getattr(writer, "block_alignment", 0) or 1)
        block = max(align, -(-int(perf.get("block_size", DEFAULT_BLOCK)) // align) * align)
        workers = int(perf.get("workers") or min(4, os.cpu_count() or 2))
        writer.open()
        r["converted_info"] = writer.describe()

        cont: dict = {}

        def src_container():
            try:
                cont["value"] = vmod.container_hashes(inp.files, cancel=self.cancel)
            except Exception as e:
                cont["error"] = str(e)
        ct = threading.Thread(target=src_container, name="src-container-hash", daemon=True)
        ct.start()

        self.stage("convert", tr("変換中"))
        last = [0.0]
        total = inp.size

        def progress(done: int, elapsed: float) -> None:
            if time.perf_counter() - last[0] >= 0.5 or done >= total:
                last[0] = time.perf_counter()
                self.emit({"type": "convert_progress", "bytes": done, "total": total, "elapsed": elapsed})
        res = stream_copy(inp, writer, hash_names, block, workers, self.cancel, progress)
        ct.join()
        if "error" in cont:
            self.warn(tr("変換元コンテナのハッシュ計算に失敗: {e}", e=cont['error']))
        r["source_container_hashes"] = cont.get("value", {})
        r["source_evidence_stream_hashes"] = res["hashes"]
        r["copy_elapsed"] = res["elapsed"]
        self._check_stored_hashes(inp, res["hashes"])

        self.stage("finalize", tr("出力イメージを確定しています"))
        errs = [ReadError(time.strftime("%Y-%m-%d %H:%M:%S"), inp.files[0], o_, max(1, n_ // inp.sector_size), 0, 0,
                          tr("変換元イメージに記録された不良範囲（ゼロ埋め済みデータを引き継ぎ）")) for o_, n_ in inp.known_bad_ranges]
        writer.finalize({n: v for n, v in res["hashes"].items() if n in chosen}, errs)
        if not self._check_unchanged():
            raise OSError(tr("入力ファイルが変換中に変わったため、出力を完成させません"))
        try:
            files = writer.commit()
        except CommitError as e:
            r["unconfirmed_output_files"] = e.unconfirmed
            raise
        self.committed = True
        r["converted_image"] = files
        r["converted_info"] = writer.describe()
        r["status"] = "COMPLETE_WITH_ERRORS" if inp.known_bad_ranges else "COMPLETE"
        self.log(tr("出力イメージを確定しました: {files}", files=", ".join(files)))
        self._verify(files, fmt, res["hashes"], hash_names, workers)
        self._write_derived_note(files)

    # -- helpers -----------------------------------------------------------------
    def _check_stored_hashes(self, inp, computed: dict) -> None:
        checks_ = []
        for n_, v in inp.stored_hashes.items():
            if not v.strip("0"):
                continue
            if n_ not in computed:
                self.warn(tr("変換元イメージ内に格納された {algo} は照合していません（このハッシュは計算していません）", algo=n_.upper()))
                continue
            ok = computed[n_] == v
            checks_.append({"algorithm": n_.upper(), "stored_in_source": v, "computed": computed[n_], "match": ok})
            if not ok:
                self.warn(tr("変換元イメージ内に格納された {algo} が、読み出したデータの {algo} と一致しません（元イメージの破損、または取得時の値との差異）",
                             algo=n_.upper()))
        for e in getattr(inp, "stored_hash_errors", []):
            self.warn(e)
        self.r["source_stored_hash_check"] = checks_
        self.r["source_stored_hash_mismatch"] = any(not c["match"] for c in checks_)

    def _verify(self, files, fmt, expected: dict, hash_names, workers: int) -> None:
        r, spec = self.r, self.spec
        if not spec.get("verify", True):
            r["verification"] = {"status": "NOT_VERIFIED", "messages": [tr("検証は指定により省略されました")]}
            r["verification_result"] = "NOT_VERIFIED"
            try:
                r["converted_container_hashes"] = vmod.container_hashes(files, cancel=self.cancel)
            except Exception as e:
                self.warn(tr("変換後コンテナのハッシュ計算に失敗: {e}", e=e))
            return
        self.stage("verify", tr("変換後のイメージを独立したリーダーで再読込して検証しています"))
        t0 = time.perf_counter()
        last = [0.0]
        total = self.inp.size if self.inp else r["source_size"]

        def vprog(n):
            now = time.perf_counter()
            if now - last[0] >= 0.5 or n >= total:
                last[0] = now
                self.emit({"type": "verify_progress", "bytes": n, "total": total, "elapsed": now - t0})
        started = time.strftime("%Y-%m-%d %H:%M:%S")
        changed = self.writer.outputs.changed_since_commit()
        if not changed:
            try:
                v = vmod.verify(fmt, files, expected, r["source_size"], hash_names,
                                independent=spec.get("verify_independent", True), progress=vprog,
                                workers=spec.get("verify_workers"), cancel=self.cancel,
                                container=spec.get("verify_container_hashes", True))
            except Exception as e:
                v = {"status": vmod.FAIL, "messages": [tr("検証中に例外: {e}", e=e)], "restored_hashes": {}, "container_hashes": {}}
            changed = self.writer.outputs.changed_since_commit()
        if changed:
            v = {"status": vmod.FAIL, "restored_hashes": {}, "container_hashes": {},
                 "messages": [tr("確定したイメージファイルが検証の前後で同じファイルではありません")] + changed}
        v["started"], v["finished"] = started, time.strftime("%Y-%m-%d %H:%M:%S")
        r["verification"] = v
        r["converted_evidence_stream_hashes"] = v.get("restored_hashes", {})
        r["converted_container_hashes"] = v.get("container_hashes", {})
        src256 = r["source_evidence_stream_hashes"].get("sha256")
        got256 = (v.get("restored_hashes") or {}).get("sha256")
        if v["status"] == vmod.PASS and got256 == src256 and v.get("restored_size") == r["source_size"]:
            r["verification_result"] = "PASS"
        elif v["status"] == vmod.INCOMPLETE:
            r["verification_result"] = "NOT_VERIFIED"
            self.warn(tr("検証が完了していません（変換自体は完了しています）"))
        else:
            r["verification_result"] = "FAIL"
            self.warn(tr("変換後イメージの証拠データストリーム SHA-256 が変換元と一致しません。この出力を証拠として使用しないでください"))
        r["verification_reader"] = v.get("reader", "")
        self.log(tr("検証結果: {result}（{reader}）", result=r['verification_result'], reader=v.get('reader', '-')))

    def _carry_notes(self, inp, out_fmt: str, meta: dict) -> None:
        r = self.r
        carried, not_carried = r["carried_over"], r["not_carried"]
        labels = {"case_number": tr("案件番号"), "evidence_number": tr("証拠番号"), "description": tr("証拠名（Description）"),
                  "examiner": tr("担当者"), "notes": tr("メモ")}
        used = [labels[k] for k in labels if meta.get(k)]
        if used:
            items = tr("、").join(used)
            if out_fmt == "RAW":
                not_carried.append(tr("RAW にはメタデータを格納できないため、ケース情報（{items}）はログと .derived.txt にのみ記録されます",
                                      items=items))
            else:
                carried.append(tr("ケース情報（{items}）を出力のメタデータに記録", items=items))
        if (inp.metadata.get("model") or inp.metadata.get("serial_number")) and out_fmt != "RAW":
            carried.append(tr("媒体のモデル/シリアル（元 E01 のヘッダー値）"))
        if inp.known_bad_ranges:
            n = len(inp.known_bad_ranges)
            if out_fmt == "E01":
                carried.append(tr("元イメージの不良範囲 {n} 件を E01 の error2 セクションに記録", n=n))
            elif out_fmt == "AFF4":
                carried.append(tr("取得状態を『Completed Errors』として記録"))
                not_carried.append(tr("元イメージの不良範囲 {n} 件の位置は AFF4 に格納できません（ログに記録）", n=n))
            else:
                not_carried.append(tr("元イメージの不良範囲 {n} 件は RAW に記録できません（ログと .derived.txt に記録）", n=n))
        common = [tr("元イメージ内に格納されたハッシュは照合にのみ使用し、出力には変換時に計算した値を格納します")]
        f = inp.format_name
        if f in ("E01", "Ex01"):
            not_carried += [tr("元 E01 の取得日時・取得ソフトウェア/OS・圧縮設定・チャンク構成・セグメント分割は引き継がれません")] + common
            if f == "Ex01":
                not_carried.append(tr("Ex01 の取得時エラー情報（error2）は取得できないため引き継がれません"))
        elif f == "AFF4":
            not_carried += [tr("AFF4 のメタデータ（URN・タイムスタンプ・ケースノート・取得状態の詳細）は引き継がれません")] + common
        elif f == "VHD":
            not_carried += [tr("VHD のスパース情報（未割当ブロック・セクタビットマップ）、UUID、作成ソフト、ジオメトリ、タイムスタンプは引き継がれません。未割当領域はゼロとして出力されます")]
        elif f == "VHDX":
            not_carried += [tr("VHDX のスパース情報（ブロック状態）、各種 GUID、作成ソフト、物理セクタサイズは引き継がれません。未割当・ZERO・UNMAPPED ブロックはゼロとして出力されます")]
        else:
            if len(inp.files) > 1:
                not_carried.append(tr("RAW の分割セグメント構成は引き継がれません（出力形式の設定に従います）"))
        if f in ("VHD", "VHDX"):
            r["warnings"].append(tr("{fmt} は仮想ディスク形式です。物理媒体の取得イメージではなく、ゼロとして復元した未割当領域を含みます",
                                    fmt=f))

    def _write_derived_note(self, files) -> None:
        r, o = self.r, self.spec["output"]
        L = [tr("派生証拠（Derived Evidence）に関する注記"), "=" * 60,
             tr("このイメージは、元のイメージファイルから S-Imager が形式変換して作成したものです。"),
             tr("元の媒体から直接取得した原本（Original Evidence）ではありません。"), "",
             tr("変換日時          : {start} ～ {end}", start=r['conversion_started'], end=_now()),
             tr("元イメージ形式    : {v}", v=r['source_format'])]
        L += [tr("元イメージ        : {v}", v=p) for p in r["source_image"]]
        for n_, v in (r.get("source_container_hashes") or {}).items():
            L.append(tr("元コンテナ SHA-256: {name}  {sha256}", name=n_, sha256=v.get('sha256')))
        L.append(tr("元 証拠データストリーム SHA-256: {v}", v=r['source_evidence_stream_hashes'].get('sha256')))
        L += ["", tr("変換後形式        : {v}", v=r['converted_format'])]
        L += [tr("変換後イメージ    : {v}", v=p) for p in files]
        L.append(tr("変換後 証拠データストリーム SHA-256 (独立リーダーで再読込): {v}",
                    v=(r.get('converted_evidence_stream_hashes') or {}).get('sha256', '-')))
        L.append(tr("検証結果          : {v}", v=report.VERIFY_JA.get(r['verification_result'], r['verification_result'])))
        if r["known_bad_ranges"]:
            L.append(tr("元イメージに記録された不良範囲: {n} 件（ゼロ埋めされたデータを引き継いでいます）", n=len(r['known_bad_ranges'])))
        L += ["", tr("変換ログの詳細は変換ログ（.log.txt / .log.json）を参照してください。")]
        base = os.path.join(o["dest_dir"], f"{o['base_name']}.derived.txt")
        n = 1
        while True:
            path = base if n == 1 else f"{base[:-4]}_{n}.txt"
            try:
                report._write(path, "\n".join(L) + "\n", "utf-8-sig", False)
                break
            except FileExistsError:
                n += 1
        self.derived_note = path
        r["derived_note"] = path

    def _write_logs(self) -> None:
        r, spec = self.r, self.spec
        if not spec.get("log_dir"):
            return
        r["libraries"] = report.library_versions()
        os.makedirs(L(spec["log_dir"]), exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        base_name = (spec.get("output") or {}).get("base_name") or "convert"
        base = report.unique_base(os.path.join(spec["log_dir"], f"{base_name}_convert_{stamp}"))
        files = [base + ".log.json", base + ".log.txt"]
        r["log_files"] = files + ([self.derived_note] if self.derived_note else [])
        data = report._scrub(report.jsonable(r))
        report._write(files[0], json.dumps(data, ensure_ascii=False, indent=2), "utf-8", False)
        report._write(files[1], text_report(data), "utf-8-sig", False)


def text_report(r: dict) -> str:
    add_ = []
    add = add_.append
    add(tr("{app} 変換ログ   バージョン {version}", app=r.get('app'), version=r.get('version')))
    add("=" * 72)
    add(tr("証拠区分         : {v}", v=r.get('evidence_type')))
    add(tr("変換開始日時     : {v}", v=r.get('conversion_started', '-')))
    add(tr("変換終了日時     : {v}", v=r.get('conversion_finished', '-')))
    add(tr("結果             : {status}  {text}", status=r.get('status'), text=STATUS_JA.get(r.get('status'), '')))
    add(tr("検証結果         : {v}", v=report.VERIFY_JA.get(r.get('verification_result'), r.get('verification_result'))))
    add("")
    add_.extend(report.case_lines(r.get("case") or (r.get("spec") or {}).get("case")))
    add(tr("[変換元]"))
    add(tr("  形式           : {v}", v=r.get('source_format', '-')))
    for p in r.get("source_image", []):
        add(tr("  ファイル       : {file}", file=p))
    add(tr("  媒体サイズ     : {size} ({bytes} bytes)", size=report.human(r.get('source_size')), bytes=r.get('source_size')))
    add(tr("  セクタサイズ   : {v}", v=r.get('sector_size')))
    add(tr("  入力の変更     : {v}", v=r.get('input_unchanged_text', '-')))
    for n_, v in (r.get("source_container_hashes") or {}).items():
        add(tr("  コンテナ SHA256: {name}  {sha256}  ({size} bytes)", name=n_, sha256=v.get('sha256'), size=v.get('size')))
    for n_, v in (r.get("source_evidence_stream_hashes") or {}).items():
        add(tr("  証拠データストリーム {algo:<7}: {value}", algo=n_.upper(), value=v))
    for c in r.get("source_stored_hash_check", []):
        add(tr("  元イメージ内格納 {algo}: {stored}  {mark}", algo=c['algorithm'], stored=c['stored_in_source'],
               mark=tr("一致") if c['match'] else tr("不一致")))
    si = r.get("source_info") or {}
    if si.get("structure"):
        add(tr("  検出した構造   :"))
        for k, v in si["structure"].items():
            add(f"    {k}: {v}")
    add(tr("  不良範囲       : {n} 件", n=len(r.get('known_bad_ranges', []))))
    for o_, n_ in r.get("known_bad_ranges", []):
        add(f"    offset={o_} length={n_}")
    add("")
    add(tr("[変換後]"))
    add(tr("  形式           : {v}", v=r.get('converted_format', '-')))
    for p in r.get("converted_image", []):
        add(tr("  ファイル       : {file}", file=p))
    for k, v in (r.get("converted_info") or {}).items():
        add(f"  {k:<15}: {v}")
    for n_, v in (r.get("converted_container_hashes") or {}).items():
        add(tr("  コンテナ SHA256: {name}  {sha256}  ({size} bytes)", name=n_, sha256=v.get('sha256'), size=v.get('size')))
    for n_, v in (r.get("converted_evidence_stream_hashes") or {}).items():
        add(tr("  証拠データストリーム {algo:<7}（再読込）: {value}", algo=n_.upper(), value=v))
    if r.get("derived_note"):
        add(tr("  派生証拠の注記 : {v}", v=r['derived_note']))
    add("")
    add(tr("[検証]"))
    ver = r.get("verification") or {}
    add(tr("  リーダー       : {v}", v=ver.get('reader', '-')))
    for c in ver.get("comparisons", []):
        add(tr("  {mark}  {item:<6} 基準({ref})={exp}  再読込={act}", mark=tr("一致") if c['match'] else tr("不一致"),
               item=c['item'], ref=c['reference'], exp=c['expected'], act=c['actual']))
    for m in ver.get("messages", []):
        add(tr("  メッセージ     : {msg}", msg=m))
    add("")
    add(tr("[引き継いだ情報]"))
    for x in r.get("carried_over", []) or [tr("なし")]:
        add(f"  - {x}")
    add(tr("[引き継がない情報]"))
    for x in r.get("not_carried", []) or [tr("なし")]:
        add(f"  - {x}")
    if r.get("warnings"):
        add("")
        add(tr("[警告]"))
        for x in r["warnings"]:
            add(f"  - {x}")
    add("")
    add(tr("[ライブラリ]"))
    for k, v in (r.get("libraries") or {}).items():
        add(f"  {k}: {v}")
    if r.get("messages"):
        add("")
        add(tr("[メッセージ]"))
        for m in r["messages"]:
            add(f"  {m}")
    return "\n".join(add_) + "\n"


def convert(spec: dict, emit=None, cancel: threading.Event | None = None) -> dict:
    """変換を実行して結果 dict を返す（例外は結果の status に反映し、送出しない）。"""
    return _Convert(spec, emit or (lambda ev: None), cancel or threading.Event()).run()


def run_convert_job(spec: dict, emit, cancel: threading.Event) -> dict:
    return convert(spec, emit, cancel)
