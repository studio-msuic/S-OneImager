"""Benchmark (chapter 15): the same source range acquired with several formats/settings.

Every number comes from an actual run: wall time, bytes, process CPU time and the
busy time of each pipeline stage.  Stages overlap, so their busy times are not
summed into the total.
"""
from __future__ import annotations

import csv
import json
import os
import platform
import shutil
import time

from ..i18n import tr
from ..safety import checks
from ..winapi import kernel as k
from ..engine import job as jobmod
from ..engine import reader
from ..engine.pipeline import Pipeline, PipelineConfig

DEFAULT_MATRIX = [
    {"format": "RAW", "compression": "none", "level": 0},
    {"format": "E01", "compression": "none", "level": 0},
    {"format": "E01", "compression": "deflate", "level": 1},
    {"format": "E01", "compression": "deflate", "level": 6},
    {"format": "AFF4", "compression": "none", "level": 0},
    {"format": "AFF4", "compression": "deflate", "level": 1},
    {"format": "AFF4", "compression": "snappy", "level": 0},
    {"format": "AFF4", "compression": "lz4", "level": 0},
]


def limit_source(src: reader.Source, nbytes: int) -> None:
    if not nbytes or nbytes >= src.size:
        return
    nbytes -= nbytes % src.sector_size
    left, keep = nbytes, []
    for e in src.info.extents:
        if left <= 0:
            break
        n = min(e.length, left)
        keep.append(reader.Extent(e.handle, e.file_offset, n, e.name))
        left -= n
    src.info.extents = keep
    src.info.size = nbytes


CSV_STAGES = ("read", "compress", "write", "hash_md5", "hash_sha1", "hash_sha256")
CSV_HEADER = ([tr("実行番号"), tr("形式"), tr("圧縮"), tr("レベル"), tr("ワーカー数"), tr("キュー深度"), tr("測定容量(bytes)"),
               tr("秒"), "MB/s", tr("CPUコア"), tr("出力サイズ(bytes)"), tr("圧縮率(出力/入力)"), tr("状態"), tr("取得時MD5")]
              + [tr("稼働率_{s}", s=s) for s in CSV_STAGES]
              + [tr("取得元"), tr("取得元種別"), tr("接続方式"), tr("保存先"), tr("保存先FS"), tr("キャッシュ条件"), "OS", "CPU",
                 tr("論理CPU数"), tr("エラー")])


def write_csv(result: dict, path: str, mode: str = "x") -> str:
    """Benchmark result as CSV (UTF-8 with BOM so Excel opens it with Japanese intact)."""
    env = result.get("env", {})
    from ..winapi.fileinfo import long_path
    with open(long_path(path), mode, encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(CSV_HEADER)
        for r in result.get("rows", []):
            st = r.get("stages") or {}
            w.writerow([r.get("run", ""), r.get("format"), r.get("compression"),
                        r.get("level") if r.get("compression") == "deflate" else "", r.get("workers"),
                        r.get("queue_depth", ""), r.get("bytes", ""), r.get("seconds", ""), r.get("MBps", ""),
                        r.get("cpu_cores", ""), r.get("output_bytes", ""), r.get("ratio", ""), r.get("status", ""),
                        r.get("md5", "")] + [st.get(s, "") for s in CSV_STAGES] +
                       [env.get("source"), env.get("source_kind"), env.get("source_bus"), env.get("dest"),
                        env.get("dest_filesystem"), env.get("cache"), env.get("os"), env.get("cpu"),
                        env.get("logical_cpus"), r.get("error", "")])
    return path


def bench_output_checks(spec: dict) -> list:
    """Each benchmark run writes one uncompressed-size file of up to ``limit_bytes``."""
    size = jobmod.source_size(spec) or 0
    limit = spec.get("limit_bytes") or size
    sub = dict(spec, source=dict(spec["source"], size=min(size, limit) if size else limit),
               output=dict(spec["output"], format="RAW", compression="none", segment_size=0, destinations=None))
    return jobmod.output_checks(sub)


def environment(spec: dict) -> dict:
    o = spec["output"]
    env = {"os": platform.platform(), "cpu": platform.processor(), "logical_cpus": os.cpu_count(),
           "source": spec["source"].get("label"), "source_kind": spec["source"]["kind"],
           "source_bus": ", ".join(spec["source"].get("buses", [])) or "-", "dest": o["dest_dir"]}
    try:
        root = k.volume_path_name(o["dest_dir"])
        env["dest_filesystem"] = k.volume_information(root)["filesystem"]
    except OSError:
        env["dest_filesystem"] = tr("不明")
    env["cache"] = (tr("キャッシュ無効 (FILE_FLAG_NO_BUFFERING)") if spec["perf"].get("no_buffering")
                    else tr("OS ファイルキャッシュ有効（2 回目以降はキャッシュから読まれる可能性あり）"))
    return env


def run_benchmark(spec: dict, emit, cancel) -> list[dict]:
    spec = jobmod.normalize_paths(spec)
    o = spec["output"]
    s = spec["source"]
    src_spec, _ = jobmod.build_source_spec(spec)
    rep = checks.run_checks(src_spec, [o["dest_dir"]], jobmod.work_paths(spec))
    rep.items += bench_output_checks(spec)
    if not rep.can_start:
        emit({"type": "bench_done", "error": tr("安全確認で開始条件を満たしません:") + "\n" + rep.text()})
        return []
    try:
        import psutil
        proc = psutil.Process()
    except Exception:
        proc = None
    rows = []
    bench_dir = os.path.join(o["dest_dir"], f"_bench_{time.strftime('%Y%m%d_%H%M%S')}")
    os.makedirs(bench_dir)
    env = environment(spec)
    emit({"type": "bench_env", "env": env})
    matrix = spec.get("matrix") or DEFAULT_MATRIX
    workers_list = spec.get("workers_list") or [spec["perf"].get("workers", 4)]
    limit = spec.get("limit_bytes", 0)
    runs = [(i, m, w_) for i, m in enumerate(matrix)
            for w_ in (workers_list if m["compression"] != "none" else workers_list[:1])]
    try:
        for run_no, (i, m, workers) in enumerate(runs):
            if cancel.is_set():
                raise KeyboardInterrupt
            if s["kind"] == "image":
                src = reader.open_image_files(s["image_paths"])
            else:
                src = reader.open_device(s["device_path"], s["kind"], no_buffering=spec["perf"].get("no_buffering", False))
            try:
                limit_source(src, limit)
                emit({"type": "bench_start", "run": run_no, "runs": len(runs), "format": m["format"],
                      "compression": m["compression"], "level": m["level"], "workers": workers,
                      "bytes": src.size})
                sub = dict(spec, output=dict(o, format=m["format"], compression=m["compression"], level=m["level"] or 1,
                                             dest_dir=bench_dir, base_name=f"b{i}_{workers}", segment_size=0))
                try:
                    w = jobmod.make_writer(sub, src.size, src.sector_size)
                except Exception as e:
                    row = dict(m, workers=workers, error=f"{e}", run=run_no)
                    rows.append(row)
                    emit({"type": "bench_row", "row": row})
                    continue
                closed = False
                try:
                    w.open()
                    p = spec["perf"]
                    cfg = PipelineConfig(block_size=p.get("block_size", 4 << 20), queue_depth=p.get("queue_depth", 8),
                                         workers=workers, buffer_mb=p.get("buffer_mb", 512),
                                         hashes=tuple(spec.get("hashes", ("md5", "sha256"))))
                    c0 = proc.cpu_times() if proc else None
                    def prog(snap, run_no=run_no):
                        emit({"type": "bench_progress", "run": run_no, "runs": len(runs),
                              "bytes_done": snap["bytes_done"], "total": snap["total"], "elapsed": snap["elapsed"]})
                    res = Pipeline(src, w, cfg, progress=prog, cancel=cancel).run()
                    if res.completed:
                        t = time.perf_counter()
                        w.finalize(res.hashes, src.errors)
                        files = w.commit()
                        fin = time.perf_counter() - t
                    else:
                        w.abort()
                        files = w.outputs.partial_paths
                        fin = 0
                    closed = True
                except Exception as e:
                    row = dict(m, workers=workers, error=f"{type(e).__name__}: {e}", run=run_no)
                    rows.append(row)
                    emit({"type": "bench_row", "row": row})
                    continue
                finally:
                    if not closed:          # the handles go before the folder is removed
                        try:
                            w.abort()
                        except Exception:
                            pass
                c1 = proc.cpu_times() if proc else None
                el = res.elapsed + fin
                out = sum(os.path.getsize(f) for f in files if os.path.exists(f))
                row = dict(m, workers=workers, queue_depth=cfg.queue_depth, bytes=src.size, seconds=round(el, 3),
                           MBps=round(src.size / el / 1e6, 1) if el else None,
                           cpu_cores=round(((c1.user - c0.user) + (c1.system - c0.system)) / el, 2) if proc and el else None,
                           output_bytes=out, ratio=round(out / src.size, 4) if src.size else None,
                           status=res.status, md5=res.hashes.get("md5", ""),
                           stages={n: v["utilization"] for n, v in res.stages.items()})
                row["run"] = run_no
                rows.append(row)
                emit({"type": "bench_row", "row": row})
                for f in files:
                    if os.path.exists(f):
                        os.remove(f)
            finally:
                src.close()
    except KeyboardInterrupt:
        pass
    finally:
        shutil.rmtree(bench_dir, ignore_errors=True)
    md5s = {r.get("md5") for r in rows if r.get("md5")}
    result = {"env": env, "rows": rows, "consistent_md5": len(md5s) <= 1, "limit_bytes": limit}
    from ..winapi.fileinfo import long_path
    os.makedirs(long_path(spec["log_dir"]), exist_ok=True)
    base = cand = os.path.join(spec["log_dir"], f"benchmark_{time.strftime('%Y%m%d_%H%M%S')}")
    n = 1
    while os.path.exists(long_path(cand + ".json")) or os.path.exists(long_path(cand + ".csv")):
        n += 1
        cand = f"{base}_{n}"
    path = cand + ".json"
    with open(long_path(path), "x", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    csv_path = write_csv(result, cand + ".csv")
    emit({"type": "bench_done", "result": result, "file": path, "csv": csv_path})
    return rows
