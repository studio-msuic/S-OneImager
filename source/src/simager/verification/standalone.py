"""Stand-alone verification of an existing image (E01 / AFF4 / RAW).

Reference hashes come from (in this order, all that are available are compared):
  * an S-Imager acquisition log (.log.json) or hashes typed in by the user
  * hashes stored inside the image (E01 hash/digest sections, AFF4 aff4:hash)
Without any reference the result is NOT_VERIFIED (hashes are only computed).
While verifying, the image files are held open so no process can write, rename or
delete them; file ID, size and modification time are also compared before and after,
and any change makes the result FAIL.
"""
from __future__ import annotations

import json
import os
import re
import time

from .. import APP_NAME, __version__, i18n
from ..acqlog.report import VERIFY_JA, human, jsonable, library_versions, unique_base
from ..engine.reader import SegmentError, image_segments
from ..i18n import tr
from ..winapi import fileinfo as fi
from . import aff4l_verify as lv
from .verify import FAIL, INCOMPLETE, verify

HASH_RE = {"md5": re.compile(r"^[0-9a-fA-F]{32}$"), "sha1": re.compile(r"^[0-9a-fA-F]{40}$"),
           "sha256": re.compile(r"^[0-9a-fA-F]{64}$")}


def aff4_files(path: str, extra=()) -> tuple[list[str], list[str]]:
    """Every volume of the image in the AFF4 file ``path`` (matched by volume/image URN; the same folder
    and ``extra`` files/folders are searched).  Raises SegmentError when they do not form one image."""
    from ..engine.formats.aff4_set import resolve
    if lv.is_logical(path):
        return [os.path.normpath(os.path.abspath(path))], []
    aset = resolve(path, extra)
    notes = list(aset.notes)
    if len(aset.files) > 1:
        notes.insert(0, tr("{n} 個のボリュームでできたイメージとして読み込みます", n=len(aset.files)))
    return aset.files, notes


def detect_with_notes(path: str, extra=()) -> tuple[str, list[str], list[str]]:
    """Format, every file of the image ``path`` belongs to (from the first, whichever was chosen) and notes to show.
    A missing first or middle file raises SegmentError.  ``extra``: more files/folders to look in for AFF4 volumes."""
    from ..engine.formats import ewf_set
    path = os.path.normpath(os.path.abspath(path))
    low = path.lower()
    try:
        with open(fi.long_path(path), "rb") as f:
            head = f.read(8)
    except OSError as e:
        raise SegmentError(tr("{name} を読めません: {e}", name=os.path.basename(path), e=e))
    if head == ewf_set.EWF1_SIG:
        files, notes = ewf_set.resolve(path)
        return "E01", files, notes
    if re.search(r"\.e[0-9]{2}$", low):
        raise SegmentError(tr("{name} には E01 の署名（EVF）がありません。壊れているか、E01 ではないファイルです",
                              name=os.path.basename(path)))
    if low.endswith(".aff4"):
        if lv.is_logical(path):
            return "AFF4-L", [path], []
        files, notes = aff4_files(path, extra)
        return "AFF4", files, notes
    files, notes = image_segments(path)
    return "RAW", files, notes


def detect(path: str, extra=()) -> tuple[str, list[str]]:
    """Format and the full list of files that make up the image containing ``path`` (raises SegmentError)."""
    fmt, files, _notes = detect_with_notes(path, extra)
    return fmt, files


def validate_hashes(h: dict) -> dict:
    out = {}
    if h and not isinstance(h, dict):
        raise ValueError(tr("ハッシュの記録の形が正しくありません"))
    for k, v in (h or {}).items():
        if v is not None and not isinstance(v, str):
            raise ValueError(tr("{algo} の形式が正しくありません: {v}", algo=str(k).upper(), v=v))
        v = (v or "").strip().lower()
        if not v:
            continue
        if k not in HASH_RE or not HASH_RE[k].match(v):
            raise ValueError(tr("{algo} の形式が正しくありません: {v}", algo=k.upper(), v=v))
        out[k] = v
    return out


def reference_from_log(log_path: str) -> dict:
    """Reference hashes, size and files from an S-Imager acquisition log (.log.json)."""
    with open(fi.long_path(log_path), encoding="utf-8") as f:
        data = json.load(f)
    if data.get("mode") == "logical":
        # logs written before the container hash was recorded still verify against the manifest
        ch = data.get("container_hashes") or {}
        return {"hashes": validate_hashes({k: v for k, v in ch.items() if k in HASH_RE}), "size": None,
                "files": [f for f in data.get("output_files") or [] if f.lower().endswith(".aff4")],
                "format": "AFF4-L", "status": data.get("status"), "log": os.path.abspath(log_path)}
    hashes = data.get("acquisition_hashes") or {}
    parts = (data.get("volume_parts") or []) + (data.get("range_parts") or [])
    if not hashes and parts:
        raise ValueError(tr("このログのイメージは、ディスク全体ではなく複数の部分（復号済みボリューム・ディスクの残りの部分）に"
                            "分かれています。「一括検証」でこのログのフォルダを選ぶと、部分ごとに検証します"))
    if not hashes:
        raise ValueError(tr("このログには取得時ハッシュがありません（取得が完了していない可能性があります）"))
    others = {os.path.normcase(f) for d in parts + [data.get("memory") or {}] for f in d.get("output_files") or []}
    return {"hashes": validate_hashes(hashes), "size": data.get("source_size"),
            "files": [f for f in data.get("output_files") or [] if os.path.normcase(f) not in others],
            "format": (data.get("spec") or {}).get("output", {}).get("format"),
            "status": data.get("status"), "log": os.path.abspath(log_path)}


def media_size(fmt: str, files: list[str]) -> int | None:
    """Size of the restored medium as recorded in the image (for progress display)."""
    try:
        if fmt == "E01":
            from .ewf_reader import open_ewf
            return open_ewf(files).media_size or None
        if fmt == "AFF4":
            from ..engine.formats.aff4 import Aff4Reader
            r = Aff4Reader(files)
            r.close()
            return r.size
        return sum(os.path.getsize(fi.long_path(f)) for f in files)
    except Exception:
        return None


def verify_logical(path: str, ref_hashes: dict, hash_names, independent=True, progress=None, cancel=None) -> dict:
    """AFF4-L: hash of the container file, then every file inside against the manifest (or stored hashes)."""
    t0 = time.perf_counter()
    size = os.path.getsize(fi.long_path(path))
    out = {"status": "FAIL", "kind": "AFF4-L", "reader": "", "restored_hashes": {}, "container_hashes": {},
           "restored_size": 0, "messages": [], "comparisons": [], "workers": 1}
    try:
        entries, mpath = lv.reference_entries(path)
    except Exception as e:
        out["messages"].append(tr("AFF4-L の中身の一覧を読み込めません: {e}", e=e))
        return out
    content = sum(e.get("size") or 0 for e in lv.expected_entries(entries).values())
    total = size + content * (2 if independent else 1)
    step = lambda base: (lambda n: progress(base + n, total)) if progress else None
    algs = tuple(dict.fromkeys([n for n in hash_names if n in lv.HASHES] + list(ref_hashes)))
    got = lv.container_hashes(path, algs, step(0), cancel)
    if got is None:
        out.update(status="INCOMPLETE", messages=[tr("検証を中断しました")])
        return out
    out.update(container_file_hashes=got, container_size=size, restored_size=content)
    for n, v in ref_hashes.items():
        out["comparisons"].append({"item": n.upper(), "reference": tr("コンテナ"), "expected": v, "actual": got.get(n),
                                   "match": got.get(n) == v})
    names = lv.entry_hash_names(entries)
    readers = [lv.verify_own(path, entries, names, step(size), cancel)]
    if independent:
        try:
            readers.append(lv.verify_pyaff4(path, entries, names, step(size + content), cancel))
        except Exception as e:
            readers.append({"reader": "pyaff4", "status": "FAIL", "problems": [tr("pyaff4 で開けません: {e}", e=e)]})
    out["logical"] = {"reference": mpath or tr("コンテナ内に格納されたハッシュ（manifest が見つかりません）"),
                      "hashes": list(names), "readers": readers}
    out["reader"] = " / ".join(r["reader"] for r in readers)
    states = [r["status"] for r in readers] + ["FAIL" for c in out["comparisons"] if not c["match"]]
    out["status"] = "FAIL" if "FAIL" in states else "INCOMPLETE" if "INCOMPLETE" in states else "PASS"
    if not ref_hashes:
        out["messages"].append(tr("コンテナのハッシュの基準がないため、コンテナ全体は計算のみです（中のファイルは照合済み）"))
    out["elapsed"] = time.perf_counter() - t0
    return out


def text_report(r: dict) -> str:
    L = [tr("{app} 検証ログ（単独検証）   バージョン {version}", app=APP_NAME, version=r.get('version')), "=" * 72]
    add = L.append
    ver = r.get("verification", {})
    add(tr("検証開始日時     : {v}", v=r.get('started')))
    add(tr("検証終了日時     : {v}", v=r.get('finished')))
    el = ver.get("elapsed") or 0
    size = ver.get("restored_size") or 0
    add(tr("検証所要時間     : {sec:.1f} 秒", sec=el)
        + (tr("（{mbps:.1f} MB/s、並列 {workers}）", mbps=size / el / 1e6, workers=ver.get('workers')) if el and size else ""))
    add(tr("検証結果         : {result}", result=VERIFY_JA.get(ver.get('status'), ver.get('status'))))
    if ver.get("container_error"):
        add(tr("注意             : コンテナ（ファイルごと）のハッシュを計算できませんでした: {err}", err=ver["container_error"]))
    add("")
    add(tr("[イメージ]"))
    add(tr("  形式           : {v}", v=r.get('format')))
    for f in r.get("files", []):
        add(tr("  ファイル       : {file}", file=f))
    add(tr("  復元サイズ     : {size} ({bytes} bytes)", size=human(size), bytes=size))
    add(tr("  検証リーダー   : {v}", v=ver.get('reader', '-')))
    add(tr("  イメージの変更 : {v}", v=r.get('unchanged_text', '-')))
    for n in r.get("image_notes") or []:
        add(tr("  注意           : {note}", note=n))
    add("")
    add(tr("[基準]"))
    ref = r.get("reference", {})
    add(tr("  基準の出所     : {v}", v=ref.get('source', '-')))
    if ref.get("log"):
        add(tr("  取得ログ       : {v}", v=ref['log']))
    for n, v in (ref.get("hashes") or {}).items():
        add(tr("  基準 {algo:<9}: {value}", algo=n.upper(), value=v))
    for n, v in (ref.get("log_hashes") or {}).items():
        add(tr("  取得ログの値 {algo:<6}: {value}（照合には使っていません）", algo=n.upper(), value=v))
    if ref.get("size") is not None:
        add(tr("  基準サイズ     : {size} bytes", size=ref['size']))
    for n in ref.get("notes") or []:
        add(tr("  注意           : {note}", note=n))
    add("")
    add(tr("[照合]"))
    for c in ver.get("comparisons", []):
        add(tr("  {mark}  {item:<6} 基準({ref})={exp}  検証時={act}", mark=tr("一致") if c['match'] else tr("不一致"),
               item=c['item'], ref=c['reference'], exp=c['expected'], act=c['actual']))
    if not ver.get("comparisons"):
        add(tr("  照合なし"))
    add("")
    lg = ver.get("logical")
    if lg:
        add(tr("[AFF4-L の中のファイル]"))
        add(tr("  照合の基準     : {v}", v=lg.get("reference")))
        add(tr("  照合したハッシュ: {v}", v=", ".join(n.upper() for n in lg.get("hashes", []))))
        for rd in lg.get("readers", []):
            add(tr("  - {reader}: {status}  件数 {found}/{expected}", reader=rd.get("reader"), status=rd.get("status"),
                   found=rd.get("files_found", "-"), expected=rd.get("files_expected", "-")))
            for pr in rd.get("problems", [])[:50]:
                add(f"      {pr}")
        add("")
    add(tr("[検証時ハッシュ]"))
    for n, v in (ver.get("restored_hashes") or {}).items():
        add(f"  {n.upper():<7}: {v}")
    if ver.get("container_file_hashes"):
        add(tr("  コンテナ（AFF4-L ファイル全体、{n:,} bytes）", n=ver.get("container_size") or 0))
        for n, v in ver["container_file_hashes"].items():
            add(f"    {n.upper():<7}: {v}")
    for n, v in (ver.get("container_hashes") or {}).items():
        add(tr("  コンテナ SHA256: {name}  {sha256}  ({size} bytes)", name=n, sha256=v.get('sha256'), size=v.get('size')))
    for m in ver.get("messages", []):
        add(tr("  メッセージ: {msg}", msg=m))
    add("")
    add(tr("[ライブラリ]"))
    for k, v in (r.get("libraries") or {}).items():
        add(f"  {k}: {v}")
    return "\n".join(L) + "\n"


def run_verify_job(spec: dict, emit, cancel) -> dict:
    files = [os.path.normpath(os.path.abspath(f)) for f in spec["files"]]
    fmt = spec["format"]
    ref = {"source": spec.get("reference_source", tr("指定なし")), "hashes": validate_hashes(spec.get("expected")),
           "size": spec.get("expected_size"), "log": spec.get("reference_log")}
    if spec.get("reference_log_hashes"):
        ref["log_hashes"] = dict(spec["reference_log_hashes"])
    if spec.get("reference_notes"):
        ref["notes"] = list(spec["reference_notes"])
    hash_names = tuple(spec.get("hashes") or ("md5", "sha256"))
    if fmt in ("E01", "AFF4"):
        # an image made elsewhere may store any of these: all are computed so no stored value is left uncompared
        hash_names += ("md5", "sha1", "sha256")
    hash_names = tuple(dict.fromkeys(list(hash_names) + [n for n in ref["hashes"] if n not in hash_names]))
    r = {"app": APP_NAME, "version": __version__, "language": i18n.LANG, "type": "verify_only", "format": fmt, "files": files,
         "reference": ref, "started": time.strftime("%Y-%m-%d %H:%M:%S")}
    if spec.get("image_notes"):
        r["image_notes"] = list(spec["image_notes"])
    emit({"type": "stage", "stage": "verify", "text": tr("イメージを読み込んで検証しています")})
    hold = fi.HoldFiles([f for f in files if os.path.isfile(fi.long_path(f))])
    try:
        hold.open()
    except OSError as e:
        r["verification"] = {"status": INCOMPLETE, "comparisons": [], "restored_size": 0, "messages": [
            tr("検証中にイメージが書き換えられないよう固定できないため、検証しませんでした"
               "（他のプログラムが書き込み用に開いている可能性があります）: {e}", e=e)]}
        r["unchanged"] = None
        r["unchanged_text"] = tr("確認できません（イメージを固定できませんでした）")
    else:
        try:
            _verify_held(spec, fmt, files, ref, hash_names, r, emit, cancel)
        finally:
            hold.close()
    r["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    r["libraries"] = library_versions()
    if not spec.get("keep_log_if_cancelled", True) and cancel.is_set() \
            and (r.get("verification") or {}).get("status") not in ("PASS", "FAIL"):
        r["log_files"] = []
        emit({"type": "verify_result", "result": jsonable(r)})
        return r
    log_dir = spec["log_dir"]
    r["log_files"] = []
    try:
        os.makedirs(fi.long_path(log_dir), exist_ok=True)
        base = unique_base(os.path.join(
            log_dir, f"{os.path.splitext(os.path.basename(files[0]))[0]}_verify_{time.strftime('%Y%m%d_%H%M%S')}"))
        data = jsonable(r)
        with open(fi.long_path(base + ".log.json"), "x", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        r["log_files"].append(base + ".log.json")
        with open(fi.long_path(base + ".log.txt"), "x", encoding="utf-8-sig") as f:
            f.write(text_report(data))
        r["log_files"].append(base + ".log.txt")
    except OSError as e:
        # a write-protected image folder must not cost the result: it is still returned and shown
        r["log_error"] = tr("検証ログを {dir} に書き込めませんでした（{err}）。結果は画面にだけ表示しています",
                            dir=log_dir, err=f"{type(e).__name__}: {e}")
        emit({"type": "log", "message": r["log_error"]})
    emit({"type": "verify_result", "result": jsonable(r)})
    return r


def _verify_held(spec, fmt, files, ref, hash_names, r, emit, cancel) -> None:
    before = fi.file_state(files)
    total = spec.get("expected_size") or media_size(fmt, files) or sum(os.path.getsize(fi.long_path(f)) for f in files)
    t0 = time.perf_counter()
    last = [0.0]

    def prog(n):
        now = time.perf_counter()
        if now - last[0] >= 0.5:
            last[0] = now
            emit({"type": "verify_progress", "bytes": n, "total": total, "elapsed": now - t0})

    if fmt == "AFF4-L":
        def lprog(n, tot):
            now = time.perf_counter()
            if now - last[0] >= 0.5:
                last[0] = now
                emit({"type": "verify_progress", "bytes": n, "total": tot, "elapsed": now - t0})
        r["verification"] = verify_logical(files[0], ref["hashes"], hash_names, independent=spec.get("independent", True),
                                           progress=lprog, cancel=cancel)
    else:
        r["verification"] = verify(fmt, files, ref["hashes"], ref["size"], hash_names,
                                   independent=spec.get("independent", True), progress=prog,
                                   workers=spec.get("workers"), cancel=cancel,
                                   container=spec.get("verify_container_hashes", True))
    r["unchanged"] = fi.file_state(files) == before
    if r["unchanged"]:
        r["unchanged_text"] = tr("変更なし（ファイルID・サイズ・更新日時が検証前と同一）")
    else:
        r["unchanged_text"] = tr("検証の前後でイメージのファイルID・サイズ・更新日時のいずれかが変わりました")
        r["verification"]["status"] = FAIL
        r["verification"].setdefault("messages", []).append(
            tr("検証中にイメージが変わったため、検証結果は不合格です: {detail}", detail=r["unchanged_text"]))
