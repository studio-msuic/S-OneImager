"""レスキュー取得のマップ（GNU ddrescue の mapfile 相当）。

媒体の [0, size) を状態付きの連続範囲で表す。永続化はクラッシュ耐性を持たせる:
  * <base>.rescue.map.json     : スナップショット（tmp -> flush -> fsync -> os.replace）
  * <base>.rescue.map.journal  : 追記専用ジャーナル。1 行 = JSON + TAB + CRC32(JSON の 16 進)

読み込み時はスナップショットにジャーナルを順に再生し、CRC 不一致または途中切れの行で止める
（それ以降の行は捨てて件数を journal_discarded に残す）。

重要: ジャーナルへの追記・スナップショットは commit()/compact() だけが行う。呼び出し側は
先に保存先データを fsync してから commit() を呼ぶこと（データ fsync -> ジャーナル追記の順序）。
set_range() はメモリ上の状態を即時に更新し、ジャーナル行は commit() まで保留する。
"""
from __future__ import annotations

import bisect
import json
import os
import time
import zlib

from .. import __version__
from ..i18n import tr
from ..winapi.fileinfo import long_path as L

UNTRIED = "UNTRIED"
NON_TRIMMED = "NON_TRIMMED"
NON_SCRAPED = "NON_SCRAPED"
BAD = "BAD"
RETRY_PENDING = "RETRY_PENDING"
FINISHED = "FINISHED"
STATES = (UNTRIED, NON_TRIMMED, NON_SCRAPED, BAD, RETRY_PENDING, FINISHED)
STATE_JA = {UNTRIED: tr("未試行"), NON_TRIMMED: tr("未トリム"), NON_SCRAPED: tr("未スクレイプ"), BAD: tr("不良"),
            RETRY_PENDING: tr("再試行待ち"), FINISHED: tr("取得済み")}

MAP_VERSION = 1
S, E, ST, ATT, ERR, UPD, PASS, SHA = range(8)

MAP_SUFFIX = ".rescue.map.json"
JOURNAL_SUFFIX = ".rescue.map.journal"


class RescueMapError(Exception):
    pass


_now_cache = [0, ""]


def now_iso() -> str:
    t = int(time.time())
    if _now_cache[0] != t:
        _now_cache[0], _now_cache[1] = t, time.strftime("%Y-%m-%dT%H:%M:%S%z")
    return _now_cache[1]


def _replace_retry(tmp: str, dst: str) -> None:
    last = None
    for _ in range(20):
        try:
            os.replace(L(tmp), L(dst))
            return
        except PermissionError as e:
            last = e
            time.sleep(0.05)
    raise last


def _key_start(r):
    return r[0]


class RescueMap:
    def __init__(self, base: str, size: int, header: dict | None = None,
                 snapshot_interval: float = 30.0, snapshot_lines: int = 1000):
        self.base = base
        self.map_path = base + MAP_SUFFIX
        self.journal_path = base + JOURNAL_SUFFIX
        self.size = size
        self.header = header or {}
        self.header.setdefault("meta", {})
        self.snapshot_interval = snapshot_interval
        self.snapshot_lines = snapshot_lines
        self.ranges: list[list] = [[0, size, UNTRIED, 0, 0, now_iso(), "", None]] if size > 0 else []
        self._bytes = {s: 0 for s in STATES}
        self._bytes[UNTRIED] = size
        self.fingerprints: dict[int, tuple[int, str]] = {}
        self._fp_keys: list[int] = []
        self.seq = 0
        self._pending: list[dict] = []
        self._journal_f = None
        self._last_snapshot = time.monotonic()
        self._lines_since_snapshot = 0
        self.journal_discarded = 0
        self.journal_replayed = 0
        self.on_snapshot = None

    # -- construction / persistence ---------------------------------------
    @classmethod
    def create(cls, base: str, size: int, logical_sector_size: int, physical_sector_size: int | None,
               media: dict, image_path: str, image_file_id: dict | None,
               snapshot_interval: float = 30.0, snapshot_lines: int = 1000) -> "RescueMap":
        for p in (base + MAP_SUFFIX, base + JOURNAL_SUFFIX):
            if os.path.exists(L(p)):
                raise FileExistsError(tr("レスキューマップが既に存在します: {path}", path=p))
        header = {"version": MAP_VERSION, "media": dict(media), "size": size,
                  "logical_sector_size": logical_sector_size, "physical_sector_size": physical_sector_size,
                  "created": now_iso(), "image_path": image_path, "image_file_id": image_file_id,
                  "tool_version": __version__, "meta": {}}
        m = cls(base, size, header, snapshot_interval, snapshot_lines)
        m._journal_f = open(L(m.journal_path), "xb", buffering=0)
        m._write_snapshot()
        return m

    @classmethod
    def load(cls, base: str, snapshot_interval: float = 30.0, snapshot_lines: int = 1000,
             readonly: bool = False) -> "RescueMap":
        m = cls(base, 0, None, snapshot_interval, snapshot_lines)
        m._read_disk()
        if not readonly:
            if os.path.exists(L(m.journal_path)) and os.path.getsize(L(m.journal_path)) > 0:
                m.compact()
            elif m._journal_f is None:
                m._journal_f = open(L(m.journal_path), "ab", buffering=0)
        return m

    def _read_disk(self) -> None:
        if not os.path.isfile(L(self.map_path)):
            raise RescueMapError(tr("マップファイルがありません: {path}", path=self.map_path))
        try:
            with open(L(self.map_path), "rb") as f:
                snap = json.loads(f.read().decode("utf-8"))
            header = snap["header"]
            if header.get("version") != MAP_VERSION:
                raise RescueMapError(tr("未対応のマップ版数: {v}", v=header.get('version')))
            size = int(header["size"])
            ranges = snap["ranges"]
        except RescueMapError:
            raise
        except Exception as e:
            raise RescueMapError(tr("マップファイルを読めません（破損の可能性）: {err}", err=e))
        pos = 0
        for r in ranges:
            if len(r) != 8 or r[S] != pos or r[E] <= r[S] or r[ST] not in STATES:
                raise RescueMapError(tr("マップの範囲が不連続または不正です"))
            pos = r[E]
        if pos != size:
            raise RescueMapError(tr("マップが媒体全体を覆っていません"))
        self.header = header
        self.header.setdefault("meta", {})
        self.size = size
        self.ranges = [list(r) for r in ranges]
        self._bytes = {s: 0 for s in STATES}
        for r in self.ranges:
            self._bytes[r[ST]] += r[E] - r[S]
        self.fingerprints = {}
        for s, ln, sha in snap.get("fingerprints", []):
            self.fingerprints[s] = (ln, sha)
        self._fp_keys = sorted(self.fingerprints)
        self.seq = int(snap.get("seq", 0))
        snap_seq = self.seq
        self._pending = []
        self.journal_discarded = 0
        self.journal_replayed = 0
        if os.path.isfile(L(self.journal_path)):
            with open(L(self.journal_path), "rb") as f:
                raw = f.read()
            lines = raw.split(b"\n")
            if lines and lines[-1] == b"":
                lines.pop()
            for i, line in enumerate(lines):
                op = self._parse_line(line)
                if op is None or not self._replay(op, snap_seq):
                    self.journal_discarded = len(lines) - i
                    break
                self.journal_replayed += 1

    @staticmethod
    def _parse_line(line: bytes):
        body, sep, crc = line.rpartition(b"\t")
        if not sep or len(crc) != 8:
            return None
        try:
            if int(crc, 16) != (zlib.crc32(body) & 0xFFFFFFFF):
                return None
            return json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

    def _replay(self, op: dict, snap_seq: int) -> bool:
        try:
            n = int(op["n"])
            if n > self.seq:
                self.seq = n
            if n <= snap_seq:
                return True
            kind = op["op"]
            if kind == "set":
                self._apply(op["s"], op["e"], op["st"], op["a"], op["err"], op["t"], op["p"], op.get("sha"))
            elif kind == "fp":
                self._add_fp(op["s"], op["l"], op["sha"])
            elif kind == "meta":
                self.header["meta"][op["k"]] = op["v"]
            else:
                return False
            return True
        except (KeyError, ValueError, TypeError):
            return False

    def reload(self) -> None:
        """メモリ上の状態を捨てて、ディスク上の（永続化済みの）状態に戻す。"""
        self.close_journal()
        self._read_disk()

    def _write_snapshot(self) -> None:
        snap = {"header": self.header, "seq": self.seq, "ranges": self.ranges,
                "fingerprints": [[s, ln, sha] for s, (ln, sha) in sorted(self.fingerprints.items())]}
        tmp = self.map_path + ".tmp"
        with open(L(tmp), "wb") as f:
            f.write(json.dumps(snap, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        _replace_retry(tmp, self.map_path)
        self._last_snapshot = time.monotonic()

    def close_journal(self) -> None:
        if self._journal_f is not None:
            try:
                self._journal_f.close()
            finally:
                self._journal_f = None

    def compact(self) -> None:
        """スナップショットを書いてからジャーナルを空にする（保留中の変更はスナップショットに含まれる）。"""
        if self.on_snapshot:
            try:
                self.on_snapshot()
            except Exception:
                pass
        self._pending = []
        self._write_snapshot()
        self.close_journal()
        with open(L(self.journal_path), "wb") as f:
            f.flush()
            os.fsync(f.fileno())
        self._journal_f = open(L(self.journal_path), "ab", buffering=0)
        self._lines_since_snapshot = 0

    def commit(self, force_snapshot: bool = False) -> int:
        """保留中のジャーナル行を追記して fsync する。必要ならスナップショットも取る。"""
        n = len(self._pending)
        if n:
            if self._journal_f is None:
                self._journal_f = open(L(self.journal_path), "ab", buffering=0)
            out = bytearray()
            for op in self._pending:
                self.seq += 1
                op["n"] = self.seq
                body = json.dumps(op, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                out += body + b"\t" + b"%08x" % (zlib.crc32(body) & 0xFFFFFFFF) + b"\n"
            self._journal_f.write(bytes(out))
            self._journal_f.flush()
            os.fsync(self._journal_f.fileno())
            self._pending = []
            self._lines_since_snapshot += n
        if force_snapshot or self._lines_since_snapshot >= self.snapshot_lines or \
                (self._lines_since_snapshot and time.monotonic() - self._last_snapshot >= self.snapshot_interval):
            self.compact()
        return n

    @property
    def has_pending(self) -> bool:
        return bool(self._pending)

    def close(self) -> None:
        self.close_journal()

    # -- meta -------------------------------------------------------------
    @property
    def meta(self) -> dict:
        return self.header["meta"]

    @property
    def media(self) -> dict:
        return self.header.setdefault("media", {})

    def set_meta(self, key: str, value) -> None:
        if self.header["meta"].get(key) == value:
            return
        self.header["meta"][key] = value
        self._queue({"op": "meta", "k": key, "v": value})

    # -- range updates ----------------------------------------------------
    def _queue(self, op: dict) -> None:
        p = self._pending
        if op["op"] == "meta":
            for i in range(len(p) - 1, -1, -1):
                if p[i]["op"] == "meta" and p[i]["k"] == op["k"]:
                    del p[i]
                    break
        elif op["op"] == "set" and p and op.get("sha") is None:
            last = p[-1]
            if (last["op"] == "set" and last.get("sha") is None and last["e"] == op["s"]
                    and last["st"] == op["st"] and last["a"] == op["a"] and last["err"] == op["err"]
                    and last["p"] == op["p"]):
                last["e"] = op["e"]
                last["t"] = op["t"]
                return
        p.append(op)

    def set_range(self, start: int, end: int, state: str, attempts: int = 0, error: int = 0,
                  pass_name: str = "", sha: str | None = None) -> None:
        if state not in STATES:
            raise ValueError(state)
        if start >= end:
            return
        now = now_iso()
        self._apply(start, end, state, attempts, error, now, pass_name, sha)
        self._queue({"op": "set", "s": start, "e": end, "st": state, "a": attempts, "err": error,
                     "t": now, "p": pass_name, "sha": sha})

    def _apply(self, start, end, state, attempts, error, upd, pass_name, sha) -> None:
        if not (0 <= start < end <= self.size):
            raise ValueError(tr("範囲が媒体外です: {start}-{end} / {size}", start=start, end=end, size=self.size))
        rs = self.ranges
        i = bisect.bisect_right(rs, start, key=_key_start) - 1
        j = bisect.bisect_left(rs, end, key=_key_start)
        first, last = rs[i], rs[j - 1]
        new = []
        if first[S] < start:
            left = list(first)
            left[E] = start
            new.append(left)
        for r in rs[i:j]:
            self._bytes[r[ST]] -= min(r[E], end) - max(r[S], start)
        new.append([start, end, state, attempts, error, upd, pass_name, sha])
        if last[E] > end:
            right = list(last)
            right[S] = end
            new.append(right)
        self._bytes[state] += end - start
        rs[i:j] = new
        self._drop_fp(start, end)
        lo, hi = max(i - 1, 0), min(i + len(new) + 1, len(rs))
        seg = rs[lo:hi]
        merged = [seg[0]]
        for r in seg[1:]:
            m = merged[-1]
            if self._mergeable(m, r):
                m[E] = r[E]
                m[UPD] = max(m[UPD], r[UPD])
                if m[SHA] != r[SHA]:
                    m[SHA] = None
            else:
                merged.append(r)
        rs[lo:hi] = merged

    @staticmethod
    def _mergeable(a, b) -> bool:
        if a[ST] != b[ST]:
            return False
        if a[ST] == FINISHED:
            return not (a[SHA] and b[SHA] and a[SHA] != b[SHA])
        return a[ATT] == b[ATT] and a[ERR] == b[ERR] and a[PASS] == b[PASS]

    # -- fingerprints (FINISHED chunk -> sha256) -------------------------
    def _drop_fp(self, start: int, end: int) -> None:
        keys = self._fp_keys
        if not keys:
            return
        i = bisect.bisect_left(keys, start)
        if i > 0 and keys[i - 1] + self.fingerprints[keys[i - 1]][0] > start:
            i -= 1
        j = i
        while j < len(keys) and keys[j] < end:
            j += 1
        if j > i:
            for k in keys[i:j]:
                del self.fingerprints[k]
            del keys[i:j]

    def _add_fp(self, start: int, length: int, sha: str) -> None:
        if start not in self.fingerprints:
            bisect.insort(self._fp_keys, start)
        self.fingerprints[start] = (length, sha)

    def add_fingerprint(self, start: int, length: int, sha: str) -> None:
        self._add_fp(start, length, sha)
        self._queue({"op": "fp", "s": start, "l": length, "sha": sha})

    def sorted_fingerprints(self) -> list[tuple[int, int, str]]:
        return [(k, *self.fingerprints[k]) for k in self._fp_keys]

    # -- queries ----------------------------------------------------------
    def state_at(self, offset: int) -> str:
        i = bisect.bisect_right(self.ranges, offset, key=_key_start) - 1
        return self.ranges[i][ST]

    def next_range(self, state: str, pos: int):
        """pos 以降で最初の state の範囲を (start, end, entry) で返す（start は pos で切り詰め）。"""
        if pos >= self.size:
            return None
        rs = self.ranges
        i = bisect.bisect_right(rs, pos, key=_key_start) - 1
        while i < len(rs):
            r = rs[i]
            if r[ST] == state:
                return max(r[S], pos), r[E], list(r)
            i += 1
        return None

    def prev_range(self, state: str, pos: int):
        """pos（排他的上限）より前で最後の state の範囲を (start, end, entry) で返す（end は pos で切り詰め）。"""
        if pos <= 0:
            return None
        rs = self.ranges
        i = bisect.bisect_right(rs, pos - 1, key=_key_start) - 1
        while i >= 0:
            r = rs[i]
            if r[ST] == state:
                return r[S], min(r[E], pos), list(r)
            i -= 1
        return None

    def ranges_of(self, *states: str) -> list[tuple[int, int, list]]:
        return [(r[S], r[E], list(r)) for r in self.ranges if r[ST] in states]

    def bytes_in(self, state: str) -> int:
        return self._bytes[state]

    def stats(self) -> dict:
        b = dict(self._bytes)
        size = self.size or 1
        return {"size": self.size, "bytes": b, "good_pct": 100.0 * b[FINISHED] / size,
                "bad_pct": 100.0 * (b[BAD] + b[RETRY_PENDING]) / size, "ranges": len(self.ranges)}

    def bad_ranges(self, include_unfinished: bool = True) -> list[dict]:
        ss = self.header.get("logical_sector_size") or 512
        states = (BAD, RETRY_PENDING) + ((UNTRIED, NON_TRIMMED, NON_SCRAPED) if include_unfinished else ())
        out = []
        for s, e, r in self.ranges_of(*states):
            out.append({"offset": s, "length": e - s, "sector": s // ss, "sectors": -(-(e - s) // ss),
                        "error_code": r[ERR], "retries": max(0, r[ATT] - 1), "attempts": r[ATT],
                        "pass": r[PASS], "timestamp": r[UPD], "state": r[ST]})
        return out
