"""レスキュー取得エンジン（GNU ddrescue のアルゴリズムに基づく。GUI なし）。

パス構成（ddrescue との対応と相違点）:
  copy1  前方コピー。UNTRIED をブロック単位で読む。失敗したブロックは NON_TRIMMED にし、そこから
         skip 量だけ先へ飛ぶ（飛ばした範囲は UNTRIED のまま）。skip は連続失敗で 2 倍（上限 skip_max）、
         成功で skip_min に戻る。再試行しない。
  copy2  逆方向コピー（options.reverse）。残った UNTRIED を後ろから同様に読む。範囲外へは飛ばさない。
  copy3  前方コピー（スキップなし）。残った UNTRIED を読み、失敗ブロックは NON_TRIMMED。
  trim   NON_TRIMMED を先頭から最初のエラーまで、末尾から最初のエラーまでセクタ単位で読む。
         読めたセクタは FINISHED、各側の最初の失敗セクタは BAD、中間は NON_SCRAPED。
  scrape NON_SCRAPED の各セクタを読む。成功は FINISHED、失敗は BAD（attempts=1）。
  retry  options.retries 回、BAD セクタを再読込する（1 回目は scrape と逆の後ろから、以後交互）。キュー中は RETRY_PENDING。

ddrescue との相違点:
  * ddrescue は copy 段階で「クラスタ」単位の可変サイズを使い、試行失敗位置から二分探索的に進むが、
    本実装は固定ブロック + 倍々スキップの単純な方式（要求仕様どおり）。
  * ddrescue の既定は copy → trim → scrape → retry の各段で逆方向へも進むが、本実装は copy2 だけが逆方向で、
    retry は 1 回ごとに方向を交互に変える。
  * trim/scrape/retry はセクタ（options.sector_size または取得元の論理セクタ）単位で読む。
  * 読み取りは 1 スレッドのみ（劣化した媒体へ並列に負荷をかけない）。
  * 切断（DISCONNECT_ERRORS、またはエラー後の存在確認の失敗）は即停止し、BAD を付けない。
    切断した読み取りの位置は RescueResult.disconnect に返す（自動再開で同じ位置の切断を数えるため）。
  * 取得できたデータは保存先の一時 RAW へ書き、fsync した後でマップ（ジャーナル）に FINISHED を記録する。
    取得できた連続領域ごと（最大 fp_chunk）の sha256 をマップの fingerprints に記録する。
"""
from __future__ import annotations

import collections
import hashlib
import threading
import time
import traceback
from dataclasses import dataclass, field

from ..engine.reader import DISCONNECT_ERRORS, SourceDisconnected, _Slot, error_name
from ..i18n import tr
from ..winapi import kernel as k
from . import rescue_map as rm
from .rescue_map import (BAD, FINISHED, NON_SCRAPED, NON_TRIMMED, RETRY_PENDING, UNTRIED, ATT, ERR)
from .resume import refresh_media_fingerprints

KIB = 1024
MIB = 1 << 20

DISK_FULL_WINERRORS = {112, 39}
DEST_GONE_CODES = {2, 3, 6, 21, 53, 55, 59, 64, 67, 121, 1167, 1231, 1232}

PASS_LABELS = {"copy1": tr("コピー1（前方・エラー後スキップ）"), "copy2": tr("コピー2（逆方向）"),
               "copy3": tr("コピー3（前方・スキップなし）"), "trim": tr("トリム"), "scrape": tr("スクレイプ")}


def pass_label(name: str) -> str:
    if name.startswith("retry"):
        return tr("再試行{num}（{direction}）", num=name[5:],
                  direction=tr("逆方向") if int(name[5:]) % 2 == 0 else tr("前方"))
    return PASS_LABELS.get(name, name)


@dataclass
class RescueOptions:
    block_size: int = MIB
    skip_min: int | None = None
    skip_max: int = 1 << 30
    reverse: bool = True
    retries: int = 1
    sector_size: int | None = None
    fp_chunk: int = 4 * MIB
    sync_bytes: int = 16 * MIB
    sync_seconds: float = 2.0
    progress_interval: float = 0.5
    slow_read_seconds: float = 30.0
    passes: tuple = ("copy1", "copy2", "copy3", "trim", "scrape", "retry")


class DestinationError(Exception):
    def __init__(self, cause: OSError):
        self.cause = cause
        code = getattr(cause, "winerror", None) or cause.errno
        if cause.errno == 28 or getattr(cause, "winerror", None) in DISK_FULL_WINERRORS:
            self.status = "DISK_FULL"
            msg = tr("保存先の容量が不足しました")
        elif code in DEST_GONE_CODES:
            self.status = "DEST_DISCONNECTED"
            msg = tr("保存先に接続できなくなりました")
        else:
            self.status = "DEST_ERROR"
            msg = tr("保存先への書き込みに失敗しました")
        self.message = f"{msg}: {cause}"
        super().__init__(self.message)


class _Cancelled(Exception):
    pass


@dataclass
class RescueResult:
    status: str
    message: str = ""
    completed: bool = False
    passes: list = field(default_factory=list)
    reads: int = 0
    errors: int = 0
    bytes_recovered: int = 0
    elapsed: float = 0.0
    stats: dict = field(default_factory=dict)
    bad_ranges: list = field(default_factory=list)
    journal_discarded: int = 0
    disconnect: dict | None = None


def quarantine(rmap: rm.RescueMap, off: int, length: int, err: int, pass_name: str) -> str | None:
    """切断を繰り返す読み取り範囲を、読めない範囲として後回しにする（取得元は読まない）。

    UNTRIED は NON_TRIMMED（後のトリムでセクタ単位に読む）、それ以外は BAD にして
    meta["unstable_spots"] に記録する（再試行パスで読み直さない）。付けた状態を返す。
    トリム中なら、その NON_TRIMMED ブロックの残りは NON_SCRAPED へ進める（隣のセクタから切断を繰り返さない）。
    """
    end = min(off + length, rmap.size)
    if not 0 <= off < end:
        return None
    st = rmap.state_at(off)
    if st == FINISHED:
        return None
    if st == UNTRIED:
        rmap.set_range(off, end, NON_TRIMMED, attempts=1, error=err, pass_name=pass_name)
        return NON_TRIMMED
    hit = next((x for x in rmap.ranges_of(st) if x[0] <= off < x[1]), None)
    ent = hit[2] if hit else None
    rmap.set_range(off, end, BAD, attempts=(ent[ATT] if ent else 0) + 1, error=err, pass_name=pass_name)
    if st == NON_TRIMMED and hit:
        for a, b in ((hit[0], off), (end, hit[1])):
            if b > a:
                rmap.set_range(a, b, NON_SCRAPED, attempts=1, pass_name=pass_name)
    spots = list(rmap.meta.get("unstable_spots", []))
    if [off, end - off] not in spots:
        rmap.set_meta("unstable_spots", spots + [[off, end - off]])
    return BAD


class RescueEngine:
    def __init__(self, source, store, rmap: rm.RescueMap, options: RescueOptions | None = None,
                 progress=None, log=None, cancel: threading.Event | None = None, clock=time.monotonic):
        self.source, self.store, self.rmap = source, store, rmap
        self.opt = options or RescueOptions()
        self.progress_cb, self.log_cb = progress, log
        self.cancel = cancel or threading.Event()
        self.clock = clock
        self.ss = self.opt.sector_size or source.sector_size
        self.block = max(self.ss, self.opt.block_size - self.opt.block_size % self.ss)
        want = self.opt.skip_min if self.opt.skip_min else max(self.block, 64 * KIB)
        self.skip_min = max(self.ss, want - want % self.ss)
        self.skip_max = max(self.skip_min, self.opt.skip_max)
        self.size = source.size
        self.buf = None
        self.slot = None
        self.reads = 0
        self.errors = 0
        self.bytes_ok = 0
        self._run = None
        self._since_sync = 0
        self._last_sync = clock()
        self._last_prog = 0.0
        self._samples = collections.deque()
        self._pos: dict | None = None
        self._pass = ""
        self._cur_off = 0
        self._cur_len = 0
        self._t0 = clock()
        self._pass_reads = collections.deque(maxlen=10)
        self._pass_records: list[dict] = []

    # -- helpers ----------------------------------------------------------
    def log(self, msg: str) -> None:
        if self.log_cb:
            self.log_cb(msg)

    def _check_cancel(self) -> None:
        if self.cancel.is_set():
            raise _Cancelled()

    def _read(self, off: int, length: int) -> int:
        self._check_cancel()
        self._cur_off, self._cur_len = off, length
        t = self.clock()
        err = self.source.read_sync(off, self.buf.addr, length, self.slot)
        took = self.clock() - t
        self._pass_reads.append((length, took))
        # read_sync is interruptible: a read aborted by cancel returns
        # ERROR_OPERATION_ABORTED, which must become a clean cancel here rather than
        # being counted as a read error or marked as a bad sector.
        self._check_cancel()
        self.reads += 1
        if err:
            self.errors += 1
        if took >= self.opt.slow_read_seconds:
            self.log(tr("応答の遅い読み取り: 位置 {off:,} / {n:,} B / {sec:,.0f} 秒 / {res}", off=off, n=length, sec=took,
                        res=tr("成功") if not err else error_name(err)))
        return err

    def _check_disconnect(self, err: int) -> None:
        if err in DISCONNECT_ERRORS:
            raise SourceDisconnected(err, tr("取得元が切断されました: {err}", err=error_name(err)))
        pc = getattr(self.source, "presence_check", None)
        if pc is not None:
            try:
                pc()
            except OSError as e:
                raise SourceDisconnected(err, tr("取得元の存在を確認できません（切断の可能性。不良扱いにしません）: {err}", err=e))

    def _ok(self, off: int, length: int, pass_name: str) -> None:
        view = self.buf.view(length)
        try:
            self.store.write_at(off, view)
        except OSError as e:
            raise DestinationError(e)
        r = self._run
        if r is not None and r[1] == off and r[1] - r[0] + length <= self.opt.fp_chunk:
            r[2].update(view)
            r[1] = off + length
        else:
            self._close_run()
            h = hashlib.sha256()
            h.update(view)
            self._run = [off, off + length, h]
        self.rmap.set_range(off, off + length, FINISHED, pass_name=pass_name)
        self.bytes_ok += length
        self._since_sync += length
        if self._since_sync >= self.opt.sync_bytes:
            self._checkpoint()

    def _close_run(self) -> None:
        r = self._run
        if r is not None:
            self._run = None
            self.rmap.add_fingerprint(r[0], r[1] - r[0], r[2].hexdigest())

    def _checkpoint(self) -> None:
        """データを fsync してからマップへ記録する（順序厳守）。"""
        self._close_run()
        if self._since_sync:
            try:
                self.store.sync()
            except OSError as e:
                raise DestinationError(e)
            self._since_sync = 0
        self.rmap.set_meta("pos", dict(self._pos) if self._pos else None)
        try:
            self.rmap.commit()
        except OSError as e:
            raise DestinationError(e)
        self._last_sync = self.clock()

    def _note_pos(self, name: str, pos: int, skip: int = 0) -> None:
        self._pos = {"pass": name, "pos": pos, "skip": skip}

    def _resume_pos(self, name: str, pos: int, skip: int) -> tuple[int, int]:
        p = self.rmap.meta.get("pos")
        if p and p.get("pass") == name:
            return int(p["pos"]), int(p["skip"])
        return pos, skip

    def _tick(self) -> None:
        now = self.clock()
        if now - self._last_sync >= self.opt.sync_seconds and (self._since_sync or self.rmap.has_pending):
            self._checkpoint()
        if now - self._last_prog >= self.opt.progress_interval:
            self._last_prog = now
            self._emit_progress(now)

    def snapshot(self, now: float | None = None) -> dict:
        now = self.clock() if now is None else now
        rmp = self.rmap
        self._samples.append((now, self.bytes_ok))
        while len(self._samples) > 2 and now - self._samples[0][0] > 8.0:
            self._samples.popleft()
        t0, b0 = self._samples[0]
        speed = (self.bytes_ok - b0) / (now - t0) if now > t0 else 0.0
        untried = rmp.bytes_in(UNTRIED)
        st = rmp.stats()
        eta = (untried / speed) if speed > 0 and untried > 0 else None
        rem = self._pass_remaining()
        if rem is not None:
            n = sum(b for b, _ in self._pass_reads)
            eta = rem * sum(t for _, t in self._pass_reads) / n if n and rem else None
        return {"pass": self._pass, "pass_label": pass_label(self._pass) if self._pass else "", "offset": self._cur_off,
                "size": self.size, "finished": rmp.bytes_in(FINISHED), "untried": untried,
                "non_trimmed": rmp.bytes_in(NON_TRIMMED), "non_scraped": rmp.bytes_in(NON_SCRAPED),
                "bad": rmp.bytes_in(BAD), "retry_pending": rmp.bytes_in(RETRY_PENDING),
                "speed_mbps": speed / 1e6, "good_pct": st["good_pct"], "bad_pct": st["bad_pct"],
                "eta_seconds": eta, "eta_rough": rem is not None,
                "errors": self.errors, "reads": self.reads, "elapsed": now - self._t0}

    def _pass_remaining(self) -> int | None:
        if self._pass == "scrape":
            return self.rmap.bytes_in(NON_SCRAPED)
        if self._pass.startswith("retry"):
            return self.rmap.bytes_in(RETRY_PENDING)
        return None

    def _emit_progress(self, now: float) -> None:
        if self.progress_cb:
            try:
                self.progress_cb(self.snapshot(now))
            except Exception:
                pass

    # -- passes -----------------------------------------------------------
    def _done(self) -> list:
        return self.rmap.meta.get("done", [])

    def _mark_done(self, name: str) -> None:
        self.rmap.set_meta("done", list(self._done()) + [name])
        self._pos = None

    def _run_pass(self, name: str, fn, has_work) -> None:
        if name in self._done():
            return
        if not has_work():
            self.log(tr("{label}: 対象がないためスキップ", label=pass_label(name)))
            self._mark_done(name)
            return
        self._pass = name
        self._pass_reads.clear()
        self.log(tr("パス開始: {label}", label=pass_label(name)))
        self._emit_progress(self.clock())
        rec = {"name": name, "label": pass_label(name), "started": rm.now_iso(), "bytes_ok_before": self.bytes_ok,
               "errors_before": self.errors}
        fn(name)
        rec.update(finished=rm.now_iso(), bytes_recovered=self.bytes_ok - rec.pop("bytes_ok_before"),
                   errors=self.errors - rec.pop("errors_before"))
        self._pass_records.append(rec)
        hist = list(self.rmap.meta.get("pass_history", [])) + [rec]
        self.rmap.set_meta("pass_history", hist[-200:])
        self._mark_done(name)
        self.log(tr("パス完了: {label} / 回収 {size:,} B / 読み取りエラー {n} 回", label=pass_label(name),
                    size=rec['bytes_recovered'], n=rec['errors']))
        self._checkpoint()

    def _copy_forward(self, name: str, skipping: bool) -> None:
        pos, skip = self._resume_pos(name, 0, self.skip_min)
        rmp = self.rmap
        while True:
            r = rmp.next_range(UNTRIED, pos)
            if r is None:
                break
            pos = r[0]
            length = min(self.block, r[1] - pos)
            err = self._read(pos, length)
            if err == 0:
                self._ok(pos, length, name)
                pos += length
                skip = self.skip_min
            else:
                self._check_disconnect(err)
                rmp.set_range(pos, pos + length, NON_TRIMMED, attempts=1, error=err, pass_name=name)
                pos += length
                if skipping:
                    pos += skip
                    skip = min(skip * 2, self.skip_max)
            self._note_pos(name, pos, skip)
            self._tick()

    def _copy_reverse(self, name: str) -> None:
        pos, skip = self._resume_pos(name, self.size, self.skip_min)
        rmp = self.rmap
        while pos > 0:
            r = rmp.prev_range(UNTRIED, pos)
            if r is None:
                break
            end = r[1]
            length = min(self.block, end - r[0])
            start = end - length
            err = self._read(start, length)
            if err == 0:
                self._ok(start, length, name)
                pos = start
                skip = self.skip_min
            else:
                self._check_disconnect(err)
                rmp.set_range(start, end, NON_TRIMMED, attempts=1, error=err, pass_name=name)
                pos = max(0, start - skip)
                skip = min(skip * 2, self.skip_max)
            self._note_pos(name, pos, skip)
            self._tick()

    def _sector_ok_or_bad(self, off: int, n: int, name: str, attempts: int) -> bool:
        err = self._read(off, n)
        if err == 0:
            self._ok(off, n, name)
            return True
        self._check_disconnect(err)
        self.rmap.set_range(off, off + n, BAD, attempts=attempts, error=err, pass_name=name)
        return False

    def _trim(self, name: str) -> None:
        ss, rmp, pos = self.ss, self.rmap, 0
        while True:
            r = rmp.next_range(NON_TRIMMED, pos)
            if r is None:
                break
            lo, hi = r[0], r[1]
            pos = hi
            while lo < hi:
                n = min(ss, hi - lo)
                ok = self._sector_ok_or_bad(lo, n, name, 1)
                lo += n
                self._tick()
                if not ok:
                    break
            while hi > lo:
                start = max(lo, ((hi - 1) // ss) * ss)
                ok = self._sector_ok_or_bad(start, hi - start, name, 1)
                hi = start
                self._tick()
                if not ok:
                    break
            if hi > lo:
                rmp.set_range(lo, hi, NON_SCRAPED, attempts=1, pass_name=name)

    def _scrape(self, name: str) -> None:
        ss, rmp, pos = self.ss, self.rmap, 0
        while True:
            r = rmp.next_range(NON_SCRAPED, pos)
            if r is None:
                break
            off, end = r[0], r[1]
            pos = end
            while off < end:
                n = min(ss, end - off)
                self._sector_ok_or_bad(off, n, name, 1)
                off += n
                self._tick()

    def _retry(self, name: str) -> None:
        ss, rmp = self.ss, self.rmap
        num = int(name[5:])
        reverse = num % 2 == 1
        if rmp.meta.get("retry_queued") != num and rmp.bytes_in(RETRY_PENDING) == 0:
            for s, e, ent in rmp.ranges_of(BAD):
                rmp.set_range(s, e, RETRY_PENDING, attempts=ent[ATT], error=ent[ERR], pass_name=name)
            for so, sl in rmp.meta.get("unstable_spots", []):
                for s, e, ent in rmp.ranges_of(RETRY_PENDING):
                    if s < so + sl and so < e:
                        rmp.set_range(max(s, so), min(e, so + sl), BAD, attempts=ent[ATT], error=ent[ERR],
                                      pass_name=ent[6])
            rmp.set_meta("retry_queued", num)
            self._checkpoint()
        pos = self.size if reverse else 0
        while True:
            r = rmp.prev_range(RETRY_PENDING, pos) if reverse else rmp.next_range(RETRY_PENDING, pos)
            if r is None:
                break
            s, e, ent = r
            att = ent[ATT]
            if reverse:
                pos = s
                offs = range(((e - 1) // ss) * ss, s - 1, -ss)
            else:
                pos = e
                offs = range(s, e, ss)
            for off in offs:
                self._sector_ok_or_bad(off, min(ss, e - off), name, att + 1)
                self._tick()

    def _retry_passes(self) -> None:
        done = int(self.rmap.meta.get("retry_done", 0))
        for num in range(done + 1, self.opt.retries + 1):
            name = f"retry{num}"
            if self.rmap.bytes_in(BAD) == 0 and self.rmap.bytes_in(RETRY_PENDING) == 0:
                break
            self._run_pass_retry(name, num)

    def _run_pass_retry(self, name: str, num: int) -> None:
        self._pass = name
        self._pass_reads.clear()
        self.log(tr("パス開始: {label}", label=pass_label(name)))
        self._emit_progress(self.clock())
        rec = {"name": name, "label": pass_label(name), "started": rm.now_iso(), "bytes_ok_before": self.bytes_ok,
               "errors_before": self.errors}
        self._retry(name)
        rec.update(finished=rm.now_iso(), bytes_recovered=self.bytes_ok - rec.pop("bytes_ok_before"),
                   errors=self.errors - rec.pop("errors_before"))
        self._pass_records.append(rec)
        self.rmap.set_meta("pass_history", (list(self.rmap.meta.get("pass_history", [])) + [rec])[-200:])
        self.rmap.set_meta("retry_done", num)
        self._pos = None
        self.log(tr("パス完了: {label} / 回収 {size:,} B", label=pass_label(name), size=rec['bytes_recovered']))
        self._checkpoint()

    def _settle(self) -> None:
        for s, e, ent in self.rmap.ranges_of(RETRY_PENDING):
            self.rmap.set_range(s, e, BAD, attempts=ent[ATT], error=ent[ERR], pass_name=ent[6])

    def _passes(self) -> None:
        rmp, want = self.rmap, self.opt.passes
        if "copy1" in want:
            self._run_pass("copy1", lambda n: self._copy_forward(n, True), lambda: rmp.bytes_in(UNTRIED) > 0)
        if "copy2" in want and self.opt.reverse:
            self._run_pass("copy2", self._copy_reverse, lambda: rmp.bytes_in(UNTRIED) > 0)
        if "copy3" in want:
            self._run_pass("copy3", lambda n: self._copy_forward(n, False), lambda: rmp.bytes_in(UNTRIED) > 0)
        if "trim" in want:
            self._run_pass("trim", self._trim, lambda: rmp.bytes_in(NON_TRIMMED) > 0)
        if "scrape" in want:
            self._run_pass("scrape", self._scrape, lambda: rmp.bytes_in(NON_SCRAPED) > 0)
        if "retry" in want:
            self._retry_passes()
        self._settle()

    # -- main -------------------------------------------------------------
    def run(self) -> RescueResult:
        t0 = self.clock()
        status, msg = "FAILED", ""
        disconnect = None
        self.buf = k.AlignedBuffer(self.block)
        self.slot = _Slot()
        self.source.cancel = self.cancel  # make in-flight reads interruptible on abort
        self.rmap.on_snapshot = lambda: refresh_media_fingerprints(self.rmap, self.store)
        try:
            self._passes()
            bad = self.rmap.bad_ranges()
            status = "COMPLETE_WITH_BAD_SECTORS" if bad else "COMPLETE"
        except _Cancelled:
            status, msg = "CANCELLED", tr("ユーザーにより中止されました")
        except SourceDisconnected as e:
            status, msg = "SOURCE_DISCONNECTED", str(e)
            disconnect = {"pass": self._pass, "offset": self._cur_off, "length": self._cur_len, "error": e.errno or 0}
        except DestinationError as e:
            status, msg = e.status, e.message
        except Exception as e:
            status, msg = "FAILED", f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
        persisted = True
        try:
            self._checkpoint()
            self.rmap.compact()
        except DestinationError as e:
            persisted = False
            if status in ("COMPLETE", "COMPLETE_WITH_BAD_SECTORS", "CANCELLED", "SOURCE_DISCONNECTED"):
                status, msg = e.status, e.message
        except OSError as e:
            persisted = False
            status, msg = "DEST_ERROR", tr("マップの保存に失敗しました: {err}", err=e)
        if not persisted:
            try:
                self.rmap.reload()
            except Exception:
                pass
        k.close(self.slot.event)
        self.buf.free()
        self._emit_progress(self.clock())
        done = status in ("COMPLETE", "COMPLETE_WITH_BAD_SECTORS")
        return RescueResult(status=status, message=msg, completed=done, passes=list(self.rmap.meta.get("pass_history", [])),
                            reads=self.reads, errors=self.errors, bytes_recovered=self.bytes_ok,
                            elapsed=self.clock() - t0, stats=self.rmap.stats(),
                            bad_ranges=self.rmap.bad_ranges(), journal_discarded=self.rmap.journal_discarded,
                            disconnect=disconnect)
