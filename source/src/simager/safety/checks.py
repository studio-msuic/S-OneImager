"""Pre-acquisition safety checks (chapters 5, 6, 8, 9).

Every item is SAFE, UNSAFE or UNKNOWN.  Acquisition may start only when every
item is SAFE.  This module has no GUI dependency; the engine re-runs it right
before opening the source.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from ..i18n import tr
from ..winapi import kernel as k
from ..winapi.fileinfo import long_path as L
from ..winapi.storage import INDIRECT_BUSES
from . import network, paths, runtime

SAFE, UNSAFE, UNKNOWN = "SAFE", "UNSAFE", "UNKNOWN"
NOTICE = "NOTICE"          # informational: shown to the user, never blocks and never changes the overall result
STATUS_JA = {SAFE: tr("安全"), UNSAFE: tr("禁止"), UNKNOWN: tr("判定不能"), NOTICE: tr("注意")}


@dataclass
class CheckItem:
    category: str
    label: str
    status: str
    message: str
    path: str = ""
    disks: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class SafetyReport:
    items: list[CheckItem] = field(default_factory=list)

    @property
    def overall(self) -> str:
        st = {i.status for i in self.items if i.status != NOTICE}
        if UNSAFE in st:
            return UNSAFE
        if UNKNOWN in st or not st:
            return UNKNOWN
        return SAFE

    @property
    def can_start(self) -> bool:
        return self.overall == SAFE

    def add(self, *a, **kw) -> CheckItem:
        it = CheckItem(*a, **kw)
        self.items.append(it)
        return it

    def to_dict(self) -> dict:
        return {"overall": self.overall, "can_start": self.can_start,
                "items": [i.to_dict() for i in self.items]}

    def notice_lines(self) -> list[str]:
        return [tr("注意: {cat} / {label}: {msg}", cat=i.category, label=i.label, msg=i.message)
                for i in self.items if i.status == NOTICE]

    def text(self) -> str:
        lines = [tr("総合判定: {ov} ({ja})", ov=self.overall, ja=STATUS_JA[self.overall])]
        for i in self.items:
            lines.append(f"[{i.status}] {i.category} / {i.label}: {i.message}"
                         + (f"  path={i.path}" if i.path else "")
                         + (f"  disks={i.disks}" if i.disks else ""))
            lines += [f"      - {n}" for n in i.notes]
        return "\n".join(lines)


@dataclass
class SourceSpec:
    kind: str                         # disk | volume | image | logical | memory
    label: str
    disk_numbers: list[int]           # physical disks that make up the source
    buses: list[str] = field(default_factory=list)
    image_paths: list[str] = field(default_factory=list)
    identity_status: str = UNKNOWN    # result of identity re-check
    identity_messages: list[str] = field(default_factory=list)
    network_shares: list[tuple[str, str]] = field(default_factory=list)   # logical: (server, share) of UNC sources


class Resolver:
    """Environment access; replaced by a fake topology in tests."""

    def resolve(self, path: str) -> paths.Location:
        return paths.resolve_location(path)

    def classify_server(self, server: str) -> tuple[str, str]:
        return network.classify_server(server)

    def share_local_path(self, share: str) -> tuple[str | None, str]:
        return network.loopback_share_local_path(share)

    def runtime_paths(self) -> list[runtime.RuntimePath]:
        return runtime.runtime_paths()

    def is_admin(self) -> bool:
        return k.is_admin()

    def vhd_hosts(self, disk_numbers) -> list[dict]:
        out = []
        for n in disk_numbers:
            for e in paths.virtual_disk_hosts(n):
                e["buses"] = [paths.disk_bus(d) for d in e["disk_numbers"]]
                out.append(e)
        return out


def location_disks(loc) -> list[int]:
    """Disks a location reaches: its own and, inside a VHD, those holding the VHD file."""
    return paths.write_disks(loc) if hasattr(loc, "vhd_hosts") else sorted(loc.disk_numbers or [])


def app_disk_numbers(res: Resolver | None = None) -> set[int]:
    """Physical disks this program (EXE, bundled libraries, interpreter) is loaded from."""
    res = res or Resolver()
    out: set[int] = set()
    for rp in res.runtime_paths():
        if rp.group == "app":
            loc = res.resolve(rp.path)
            if loc.kind == "local":
                out.update(location_disks(loc))
    return out


def _fmt_disks(nums) -> str:
    return ", ".join(f"PhysicalDrive{n}" for n in sorted(nums)) or tr("なし")


def _unc(server: str, share: str) -> str:
    return "\\\\" + server + "\\" + share


def _vhd_on_local_disks(res: Resolver, src: SourceSpec, indirect: list[str], notes: list[str]) -> bool:
    if not set(indirect) <= {"FileBackedVirtual"}:
        return False
    try:
        hosts = res.vhd_hosts(src.disk_numbers)
    except OSError as e:
        notes.append(tr("仮想ディスク（VHD）の実体ファイルの場所を確認できません: {e}", e=e))
        return False
    for e in hosts:
        notes.append(tr("取得元の仮想ディスク（VHD）の実体ファイル: {path}（{disks}）", path=e["path"], disks=_fmt_disks(e["disk_numbers"])))
    if not hosts or any(not e["disk_numbers"] for e in hosts):
        return False
    real = [e for e in hosts if not set(e["buses"]) & {"FileBackedVirtual", "Virtual"}]
    return bool(real) and not any(set(e["buses"]) & INDIRECT_BUSES for e in real)


def classify_path(res: Resolver, path: str, src: SourceSpec) -> tuple[str, str, list[int], list[str]]:
    """Return (status, message, disks, notes) for a path that will be written."""
    notes: list[str] = []
    loc = res.resolve(path)
    notes += loc.errors
    if loc.kind == "network" and src.network_shares:
        same = [(s, sh) for s, sh in src.network_shares if s.lower() == (loc.unc_server or "").lower()]
        if any(sh.lower() == (loc.unc_share or "").lower() for _s, sh in same):
            return UNSAFE, tr("取得元と同じ共有（{unc}）への書き込みになります", unc=_unc(loc.unc_server, loc.unc_share)), [], notes
        if same:
            return UNKNOWN, tr("取得元と同じサーバー（{server}）の別共有です。同一ボリュームでないことを確認できません", server=loc.unc_server), [], notes
    if loc.kind == "network":
        kind, reason = res.classify_server(loc.unc_server)
        notes.append(tr("UNC: {unc}  ({reason})", unc=loc.unc_path, reason=reason))
        if kind == "loopback":
            local, how = res.share_local_path(loc.unc_share)
            if not local:
                return UNKNOWN, tr("このPC自身の共有（ループバック）で、実体の場所を特定できません: {how}", how=how), [], notes
            rest = loc.unc_path.split("\\", 4)[4] if loc.unc_path.count("\\") >= 4 else ""
            real = os.path.join(local, rest)
            notes.append(tr("ループバック共有の実体: {real} ({how})", real=real, how=how))
            loc = res.resolve(real)
            notes += loc.errors
            if loc.kind != "local":
                return UNKNOWN, tr("ループバック共有の実体ディスクを特定できません"), [], notes
        elif kind == "remote":
            indirect = sorted(set(src.buses) & INDIRECT_BUSES)
            if indirect and src.kind != "image":
                if not _vhd_on_local_disks(res, src, indirect, notes):
                    return (UNKNOWN, tr("取得元が {buses} 接続のため、保存先サーバーと同一物理媒体である可能性を排除できません",
                                 buses='/'.join(indirect)), [], notes)
                notes.append(tr("NAS/ファイルサーバー内部の物理ディスク構成は Windows から確認できません"))
                return SAFE, tr("独立したリモートサーバー（取得元の仮想ディスクの実体ファイルはこの PC のディスク上）"), [], notes
            notes.append(tr("NAS/ファイルサーバー内部の物理ディスク構成は Windows から確認できません"))
            return SAFE, tr("独立したリモートサーバー（取得元はローカル接続媒体）"), [], notes
        else:
            return UNKNOWN, reason, [], notes
    if loc.kind != "local" or not loc.disk_numbers:
        return UNKNOWN, tr("所属する物理ディスクを特定できません"), [], notes
    if getattr(loc, "vhd_error", ""):
        notes.append(loc.vhd_error)
        return UNKNOWN, tr("仮想ディスク（VHD）上の場所で、実体ファイルのある物理ディスクを特定できません"), loc.disk_numbers, notes
    for e in getattr(loc, "vhd_hosts", []):
        notes.append(tr("仮想ディスク（VHD）の実体ファイル: {path}（{disks}）", path=e["path"], disks=_fmt_disks(e["disk_numbers"])))
    disks = location_disks(loc)
    overlap = set(disks) & set(src.disk_numbers)
    if not overlap and "FileBackedVirtual" in src.buses and src.kind != "image":
        try:
            hosts = res.vhd_hosts(src.disk_numbers)
        except OSError:
            hosts = []
        same = set(disks) & {n for e in hosts for n in e["disk_numbers"]}
        if same:
            for e in hosts:
                notes.append(tr("取得元の仮想ディスク（VHD）の実体ファイル: {path}（{disks}）", path=e["path"], disks=_fmt_disks(e["disk_numbers"])))
            notes.append(tr("実体ファイルは書き込み先にならないため変更されません（同じディスクのため速度は低下します）"))
            return SAFE, tr("取得元の仮想ディスク（VHD）の実体ファイルと同じ物理ディスク（{disks}）", disks=_fmt_disks(same)), disks, notes
    if overlap:
        if src.kind == "image":
            notes.append(tr("取得元はイメージファイルで読み取り専用で開くため、同一ディスクでも元ファイルは変更されません（速度は低下します）"))
            return SAFE, tr("取得元イメージと同一ディスク（{disks}）", disks=_fmt_disks(overlap)), disks, notes
        if src.kind == "memory":
            return UNSAFE, tr("Windows が入っている物理ディスク（{disks}）への書き込みになります", disks=_fmt_disks(overlap)), disks, notes
        return UNSAFE, tr("取得元と同一物理ディスク（{disks}）", disks=_fmt_disks(overlap)), disks, notes
    return SAFE, tr("取得元と別の物理ディスク（{disks}）", disks=_fmt_disks(disks)), disks, notes


MAX_NAME = 255
RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {f"{p}{i}" for p in ("COM", "LPT") for i in range(10)}


def _units(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def log_name_samples(base: str) -> list[str]:
    """The longest names the logs of ``base`` can get."""
    sep = "" if not base or base.endswith(("_", "-")) else "_"
    return [f"{base}{sep}20261231_235959_99.log.json", f"{base}.INCOMPLETE.txt"]


def name_items(base: str, names: list[str]) -> list[CheckItem]:
    """Names past the Windows limit of one name, and reserved device names (CON, NUL, COM1 ...)."""
    names = [os.path.basename(n) for n in names]
    if not names:
        return []
    longest = max(names, key=_units)
    bad = sorted({n for n in names if n.split(".")[0].rstrip(" .").upper() in RESERVED_NAMES})
    label = tr("ファイル名の長さ・予約名")
    if _units(longest) > MAX_NAME:
        room = MAX_NAME - (_units(longest) - _units(base))
        return [CheckItem(tr("保存先"), label, UNSAFE,
                          tr("この取得で作るファイルの名前が {n} 文字になり、Windows の上限 {max} 文字を超えます。"
                             "ファイル名は {room} 文字以内にしてください: {name}",
                             n=_units(longest), max=MAX_NAME, room=max(room, 0), name=longest))]
    if bad:
        return [CheckItem(tr("保存先"), label, UNSAFE,
                          tr("Windows の予約名（CON・PRN・AUX・NUL・COM0〜9・LPT0〜9）はファイル名に使えません: {names}",
                             names=", ".join(bad[:3])))]
    return []


def run_checks(src: SourceSpec, destinations: list[str], work_paths: dict[str, str],
               res: Resolver | None = None, output_files: list[str] | None = None,
               base_name: str | None = None) -> SafetyReport:
    """work_paths: label -> directory that the program (or its subprocesses) may write to."""
    res = res or Resolver()
    rep = SafetyReport()

    # --- source identity -------------------------------------------------
    if src.kind == "logical":
        missing = [p for p in src.image_paths if not os.path.exists(L(p))]
        if missing:
            rep.add(tr("取得元"), tr("ファイル・フォルダ"), UNSAFE, tr("見つかりません: {missing}", missing=missing[:5]))
        elif not src.disk_numbers and not src.network_shares:
            rep.add(tr("取得元"), tr("ファイル・フォルダ"), UNKNOWN, tr("取得元の物理ディスク・共有を特定できません"))
        else:
            rep.add(tr("取得元"), tr("ファイル・フォルダ"), SAFE, tr("読み取り専用で開きます（リンク先はたどりません）"),
                    disks=src.disk_numbers,
                    notes=[tr("共有: {unc}", unc=_unc(s, sh)) for s, sh in src.network_shares])
        if res.is_admin():
            rep.add(tr("実行環境"), tr("管理者権限"), SAFE, tr("管理者として実行中（バックアップ特権でアクセス権のないファイルも読めます）"))
        else:
            rep.add(tr("実行環境"), tr("管理者権限"), SAFE, tr("管理者権限なし"),
                    notes=[tr("アクセス権のないファイル・所有者・ACL は取得不能として記録されます")])
    elif src.kind == "memory":
        if src.disk_numbers:
            rep.add(tr("取得元"), src.label, SAFE, tr("稼働中のシステムの物理メモリを取得します（Windows のあるディスク: {disks}）",
                                                  disks=_fmt_disks(src.disk_numbers)), disks=src.disk_numbers)
        else:
            rep.add(tr("取得元"), src.label, UNKNOWN, "; ".join(src.identity_messages) or tr("Windows が入っているディスクを特定できません"))
        if res.is_admin():
            rep.add(tr("実行環境"), tr("管理者権限"), SAFE, tr("管理者として実行中"))
        else:
            rep.add(tr("実行環境"), tr("管理者権限"), UNSAFE, tr("管理者権限がないためメモリを取得できません"))
    elif src.kind == "image":
        missing = [p for p in src.image_paths if not os.path.isfile(L(p))]
        if missing:
            rep.add(tr("取得元"), tr("イメージファイル"), UNSAFE, tr("ファイルがありません: {missing}", missing=missing))
        else:
            rep.add(tr("取得元"), tr("イメージファイル"), SAFE, tr("読み取り専用で開きます"), disks=src.disk_numbers)
    else:
        if not src.disk_numbers:
            rep.add(tr("取得元"), tr("物理ディスク特定"), UNKNOWN, tr("取得元の物理ディスクを特定できません"))
        rep.add(tr("取得元"), tr("媒体の同一性"), src.identity_status,
                tr("選択時の識別情報と一致") if src.identity_status == SAFE else "; ".join(src.identity_messages)
                or tr("識別情報を確認できません"), disks=src.disk_numbers)
        if not res.is_admin():
            rep.add(tr("実行環境"), tr("管理者権限"), UNSAFE, tr("管理者権限がないためデバイスを読み取り専用で開けません"))
        else:
            rep.add(tr("実行環境"), tr("管理者権限"), SAFE, tr("管理者として実行中"))

    # --- executable location --------------------------------------------
    rps = res.runtime_paths()
    app_disks: set[int] = set()
    unknown_app: list[str] = []
    os_on_source: list[str] = []
    for rp in rps:
        loc = res.resolve(rp.path)
        if rp.group == "app":
            if loc.kind == "local" and loc.disk_numbers:
                app_disks.update(location_disks(loc))
            elif loc.kind == "network":
                kind, _ = res.classify_server(loc.unc_server)
                if kind != "remote":
                    unknown_app.append(rp.path)
            else:
                unknown_app.append(rp.path)
        elif loc.kind == "local" and set(loc.disk_numbers) & set(src.disk_numbers):
            os_on_source.append(rp.path)
    exe = next((r.path for r in rps if r.group == "app"), "")
    if src.kind in ("image", "memory"):
        why = tr("イメージ変換のため照合対象外") if src.kind == "image" else tr("メモリ保全のため照合対象外（出力先のみ照合）")
        rep.add(tr("実行ファイル"), tr("実行元ディスク"), SAFE, tr("{why}（実行元: {disks}）", why=why, disks=_fmt_disks(app_disks)), path=exe,
                disks=sorted(app_disks))
    else:
        overlap = app_disks & set(src.disk_numbers)
        if overlap:
            rep.add(tr("実行ファイル"), tr("実行元ディスク"), UNSAFE,
                    tr("本ツール（EXE/同梱ライブラリ/インタープリター）が取得元と同一物理ディスク上にあります（{disks}）。別パーティションでも取得できません。",
                       disks=_fmt_disks(overlap)), path=exe, disks=sorted(app_disks))
        elif unknown_app:
            rep.add(tr("実行ファイル"), tr("実行元ディスク"), UNKNOWN, tr("実行ファイルの所在ディスクを特定できません"),
                    path=exe, notes=unknown_app[:10])
        else:
            rep.add(tr("実行ファイル"), tr("実行元ディスク"), SAFE, tr("取得元と別の物理ディスク（{disks}）", disks=_fmt_disks(app_disks)),
                    path=exe, disks=sorted(app_disks))
        if os_on_source:
            it = rep.items[-1]
            it.notes.append(tr("OS/外部モジュール {n} 件が取得元ディスクから読み込まれています"
                               "（保全対象PC自身での実行）。OSによる取得元への書き込みは本ツールでは防止できません。",
                               n=len(os_on_source)))

    # --- destinations ------------------------------------------------------
    if not destinations:
        rep.add(tr("保存先"), tr("保存先"), UNKNOWN, tr("保存先が指定されていません"))
    for i, d in enumerate(destinations):
        st, msg, disks, notes = classify_path(res, d, src)
        rep.add(tr("保存先"), tr("保存先{n}", n=i + 1) if len(destinations) > 1 else tr("保存先"), st, msg, path=d,
                disks=disks, notes=notes)

    # --- work areas ---------------------------------------------------------
    for label, p in work_paths.items():
        if not p:
            rep.add(tr("作業領域"), label, UNKNOWN, tr("パスが設定されていません"))
            continue
        st, msg, disks, notes = classify_path(res, p, src)
        rep.add(tr("作業領域"), label, st, msg, path=p, disks=disks, notes=notes)

    # --- output collisions --------------------------------------------------
    if output_files:
        exist = [f for f in output_files if os.path.exists(L(f))]
        srcset = {os.path.normcase(os.path.abspath(p)) for p in src.image_paths}
        clash = [f for f in output_files if os.path.normcase(os.path.abspath(f)) in srcset]
        if clash:
            rep.add(tr("保存先"), tr("出力ファイル名"), UNSAFE, tr("出力が取得元ファイルと同じです: {clash}", clash=clash))
        elif exist:
            rep.add(tr("保存先"), tr("出力ファイル名"), UNSAFE, tr("同名ファイルが既に存在します（上書きしません）: {exist}", exist=exist[:3]))
        else:
            rep.add(tr("保存先"), tr("出力ファイル名"), SAFE, tr("既存ファイルと重複しません"))
    if base_name is not None:
        rep.items += name_items(base_name, list(output_files or []) + log_name_samples(base_name))
    return rep


class UnsafeLogDestination(Exception):
    """Raised when logs/crash dumps would be written to an unverified or source-disk location."""

    def __init__(self, report: "SafetyReport"):
        self.report = report
        bad = [f"{i.label}: {i.message}" for i in report.items if i.status != SAFE]
        super().__init__("; ".join(bad) or tr("ログの書き込み先の安全性を確認できません"))


def source_spec_from_spec(spec: dict, res: Resolver) -> SourceSpec:
    """A minimal SourceSpec (source physical disks / shares) derived from a job spec.

    Device-free where possible: disk / volume sources read the numbers already stored
    in the spec, image / logical sources resolve their paths, and a memory source maps
    to the physical disk(s) of the Windows system drive.  Used to decide whether a write
    location collides with the acquisition source before anything is written.
    """
    s = spec.get("source", {}) or {}
    kind = s.get("kind", "")
    disks: set[int] = set()
    shares: list[tuple[str, str]] = []
    image_paths: list[str] = []
    if kind == "image":
        image_paths = list(s.get("image_paths", []))
        for p in image_paths:
            disks.update(res.resolve(p).disk_numbers or [])
    elif kind == "disk":
        n = (s.get("fingerprint") or {}).get("number")
        if n is not None:
            disks.add(int(n))
        disks.update(int(x) for x in s.get("extra_disk_numbers", []))
    elif kind == "volume":
        vf = s.get("volume_fingerprint") or {}
        for e in vf.get("extents", []):
            disks.add(int(e[0]))
        for d in s.get("member_fingerprints", []):
            if d.get("number") is not None:
                disks.add(int(d["number"]))
    elif kind == "memory" or spec.get("mode") == "memory":
        kind = "memory"
        root = os.environ.get("SystemRoot") or k.windows_directory()
        disks.update(res.resolve(root).disk_numbers or [])
    elif kind == "logical" or spec.get("mode") == "logical":
        kind = "logical"
        image_paths = list(spec.get("sources") or s.get("image_paths") or [])
        for p in image_paths:
            loc = res.resolve(p)
            if loc.kind == "network" and loc.unc_server:
                shares.append((loc.unc_server, loc.unc_share or ""))
            else:
                disks.update(loc.disk_numbers or [])
    return SourceSpec(kind or "disk", s.get("label", ""), sorted(disks), buses=s.get("buses", []),
                      image_paths=image_paths, network_shares=shares,
                      identity_status=SAFE if kind == "image" else UNKNOWN)


def write_safety(spec: dict, res: Resolver | None = None, source: SourceSpec | None = None) -> SafetyReport:
    """Classify the log folder and the crash-dump folder against the acquisition source.
    Used by the engine before it creates a crash log and by every job before it writes a
    log, also when the job itself was BLOCKED.  The work folder is not part of this: an
    unsafe work folder blocks the job (run_checks) and the GUI does not create it, but a
    safe log folder still receives the log of that blocked job."""
    res = res or Resolver()
    src = source or source_spec_from_spec(spec, res)
    rep = SafetyReport()
    checked = {
        tr("ログ保存先"): spec.get("log_dir"),
        tr("クラッシュダンプ出力先"): os.path.join(spec["log_dir"], "crash") if spec.get("log_dir") else "",
    }
    for label, p in checked.items():
        if not p:
            continue
        st, msg, disks, notes = classify_path(res, p, src)
        rep.add(tr("作業領域"), label, st, msg, path=p, disks=disks, notes=notes)
    return rep


def log_destination_safe(spec: dict, res: Resolver | None = None, source: SourceSpec | None = None) -> bool:
    """True only when every write location is confirmed SAFE (never UNSAFE or UNKNOWN)."""
    return write_safety(spec, res, source).can_start


LOG_WITHHELD = tr("ログの書き込み先が安全でない（取得元と同一物理ディスク、または確認不能）ため、"
                  "ログ・一時ファイルを書き込みません。結果は画面に表示されます。")


def safe_to_write_logs(spec: dict, res: Resolver | None = None, source: SourceSpec | None = None) -> bool:
    """:func:`log_destination_safe` that never raises: a location that cannot be checked is not written to.

    Jobs call it with their own resolver and source right after their safety check; when the job
    ended before that point (an exception), they call it without ``source`` before writing a log.
    """
    try:
        return log_destination_safe(spec, res, source)
    except Exception:
        return False


def standard_work_paths(work_dir: str, log_dir: str) -> dict[str, str]:
    """All locations the program and its subprocesses may write to."""
    out = {
        tr("作業フォルダ"): work_dir,
        tr("ログ保存先"): log_dir,
        tr("一時ファイル (本ツール)"): os.path.join(work_dir, "tmp"),
        tr("設定ファイル"): os.path.join(work_dir, "settings"),
        tr("キャッシュ／ハッシュ作業領域"): os.path.join(work_dir, "cache"),
        tr("エンジンプロセス作業領域"): os.path.join(work_dir, "engine"),
        tr("クラッシュダンプ出力先"): os.path.join(log_dir, "crash"),
    }
    for var in ("TEMP", "TMP"):
        out[tr("環境変数 {var}", var=var)] = os.environ.get(var, "")
    try:
        out["GetTempPath"] = k.temp_path()
    except OSError:
        out["GetTempPath"] = ""
    dumps = _wer_local_dumps()
    if dumps:
        out[tr("Windows エラー報告 LocalDumps")] = dumps
    return out


def _wer_local_dumps() -> str:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Windows\Windows Error Reporting\LocalDumps") as key:
            val, _ = winreg.QueryValueEx(key, "DumpFolder")
            return os.path.expandvars(val)
    except OSError:
        return ""
