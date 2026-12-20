"""AFF4: which files and which image to read, settled before any data is read.

Volumes are matched by their volume URN (ZIP comment / container.description) and the
image by its URN, never by file names.  Detection, verification, conversion, restore and
the image view all read through the result of :func:`resolve` / :func:`inspect`.
"""
from __future__ import annotations

import glob
import os
import re
import struct
import urllib.parse
import zipfile
from dataclasses import dataclass, field

from ...i18n import tr
from ...winapi.fileinfo import display_path, long_path
from ..reader import SegmentError

MAP_ENTRY = struct.Struct("<QQQI")
INDEX_ENTRY_SIZE = 12
STD = "http://aff4.org/Schema#"
IMAGE_TYPES = {"Image", "DiskImage", "ContiguousImage", "DiscontiguousImage", "VolumeImage", "MemoryImage"}
BAD_DATA = ("UnknownData", "UnreadableData")


class Aff4SetError(SegmentError):
    """The files do not form one readable AFF4 image (the message is for the user)."""


class MissingVolumes(Aff4SetError):
    def __init__(self, msg: str, missing: set[str], unknown: list[str], found: int):
        super().__init__(msg)
        self.missing, self.unknown, self.found = missing, unknown, found


@dataclass
class Volume:
    path: str
    urn: str
    props: dict
    members: dict          # member URN -> (name in the ZIP, uncompressed size, CRC-32)
    blobs: dict            # member URN -> bytes, for <map>/map and <map>/idx
    version_txt: str
    tool: str


@dataclass
class Aff4Set:
    image_urn: str
    files: list[str]
    size: int
    sector_size: int
    stored: dict
    entries: list
    targets: list
    streams: dict
    symbolic: dict
    bad_ranges: list
    gap_bytes: int
    covered: int
    tool: str
    acquisition_state: str | None
    version_txt: str
    used: set = field(default_factory=set)
    notes: list = field(default_factory=list)
    declared: set = field(default_factory=set)


def _local(term) -> str:
    s = str(term)
    return re.split(r"[#/]", s)[-1]


def _name(path: str) -> str:
    return os.path.basename(path)


def _natural(p: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", os.path.normcase(p))]


def _parse(ttl: str, name: str) -> dict:
    try:
        import rdflib
    except ImportError:
        raise Aff4SetError(tr("AFF4 の情報を読む部品（rdflib）が見つかりません"))
    g = rdflib.Graph()
    try:
        g.parse(data=ttl, format="turtle")
    except Exception as e:
        raise Aff4SetError(tr("AFF4 のボリューム情報を解釈できません: {name}（{e}）", name=name, e=e))
    out: dict = {}
    for s, p, o in g:
        out.setdefault(str(s), {}).setdefault(_local(p), []).append(o)
    return out


def _types(props: dict) -> set[str]:
    return {_local(o) for o in props.get("type", [])}


def _decode(member: str, vol_urn: str) -> str:
    n = urllib.parse.unquote(member)
    return n if n.startswith("aff4:") else vol_urn.rstrip("/") + "/" + n


_CACHE: dict = {}


def scan(path: str) -> Volume:
    """One volume: its URN, metadata and member list (the data itself is not read)."""
    path = display_path(os.path.normpath(os.path.abspath(path)))
    try:
        st = os.stat(long_path(path))
    except OSError as e:
        raise Aff4SetError(tr("AFF4 のボリュームを開けません: {name}（{e}）", name=_name(path), e=e))
    key = (os.path.normcase(path), st.st_size, st.st_mtime_ns)
    if key in _CACHE:
        return _CACHE[key]
    try:
        z = zipfile.ZipFile(long_path(path))
    except (OSError, zipfile.BadZipFile, ValueError) as e:
        raise Aff4SetError(tr("AFF4 のボリュームとして読めません: {name}（{e}）", name=_name(path), e=e))
    with z:
        infos = z.infolist()
        names = {i.filename for i in infos}
        if "information.turtle" not in names:
            raise Aff4SetError(tr("AFF4 のボリューム情報（information.turtle）がありません: {name}", name=_name(path)))
        ttl = z.read("information.turtle").decode("utf-8", "replace")
        comment = z.comment.rstrip(b"\0").decode("utf-8", "replace").strip()
        desc = z.read("container.description").decode("utf-8", "replace").strip() \
            if "container.description" in names else ""
        version = z.read("version.txt").decode("utf-8", "replace").strip() if "version.txt" in names else ""
        props = _parse(ttl, _name(path))
        urns = {u for u in (comment, desc) if u.startswith("aff4:")}
        if len(urns) > 1:
            raise Aff4SetError(tr("ボリュームの識別子が ZIP コメントと container.description で食い違います: {name}",
                                  name=_name(path)))
        if not urns:
            urns = {s for s, p in props.items() if "ZipVolume" in _types(p)}
            if len(urns) != 1:
                raise Aff4SetError(tr("ボリュームの識別子が見つかりません: {name}", name=_name(path)))
        urn = urns.pop()
        members, blobs = {}, {}
        for i in infos:
            m = _decode(i.filename, urn)
            members[m] = (i.filename, i.file_size, i.CRC)
            if (m.endswith("/map") or m.endswith("/idx")) and i.file_size < (64 << 20):
                blobs[m] = z.read(i.filename)
    t = re.search(r"tool=([^\n]*)", version)
    vol = Volume(path, urn, props, members, blobs, version, t.group(1).strip() if t else "")
    if len(_CACHE) > 64:
        _CACHE.clear()
    _CACHE[key] = vol
    return vol


def images_in(vol: Volume) -> list[str]:
    return sorted(s for s, p in vol.props.items() if _types(p) & IMAGE_TYPES and "dataStream" in p)


def _one(props: dict, key: str):
    vals = sorted({str(v) for v in props.get(key, [])})
    if len(vals) > 1:
        raise Aff4SetError(tr("AFF4 の情報 {key} に値が {n} 個あります（対応外）", key=key, n=len(vals)))
    return vals[0] if vals else None


def _int(props: dict, key: str) -> int | None:
    v = _one(props, key)
    if v is None:
        return None
    try:
        return int(v)
    except ValueError:
        raise Aff4SetError(tr("AFF4 の情報 {key} が数値ではありません: {v}", key=key, v=v))


def symbolic(target: str) -> str | None:
    if not target.startswith("http"):
        return None
    name = _local(target)
    if name in ("Zero",) + BAD_DATA:
        return name
    if re.fullmatch(r"SymbolicStream[0-9A-Fa-f]{2}", name):
        return "SymbolicStream" + name[-2:].upper()
    if "afflib.org" in target and re.fullmatch(r"[0-9A-Fa-f]{2}", name):
        return "SymbolicStream" + name.upper()
    return None


def _canonical(entries: list, targets: list) -> tuple:
    """What a map reads, independent of how its runs are split: sorted runs with adjacent continuations merged
    (a constant symbolic stream continues whatever its offset)."""
    out: list = []
    for mo, ln, to, tid in sorted(e for e in entries if e[1] > 0):
        if tid >= len(targets):
            return ("invalid", tuple(entries), tuple(targets))
        t = targets[tid]
        k = symbolic(t)
        const = k is not None and k not in BAD_DATA
        if out:
            pmo, pln, pt, pto = out[-1]
            if pmo + pln == mo and pt == t and (const or pto + pln == to):
                out[-1] = (pmo, pln + ln, pt, pto)
                continue
        out.append((mo, ln, t, 0 if const else to))
    return tuple(out)


def _merge(vols: dict) -> dict:
    out: dict = {}
    for v in vols.values():
        for s, props in v.props.items():
            d = out.setdefault(s, {})
            for k, vals in props.items():
                have = d.setdefault(k, [])
                seen = {(str(x), str(getattr(x, "datatype", ""))) for x in have}
                have.extend(x for x in vals if (str(x), str(getattr(x, "datatype", ""))) not in seen)
    return out


def _image_sig(props: dict) -> tuple:
    hashes = sorted(f"{_local(getattr(h, 'datatype', '') or '')}:{str(h).strip().lower()}" for h in props.get("hash", []))
    return tuple(tuple(sorted(str(x) for x in props.get(k, []))) for k in ("size", "blockSize")) + (tuple(hashes),)


def _build(vols: dict, image_urn: str) -> Aff4Set:
    decl = [(v, v.props[image_urn]) for v in vols.values()
            if image_urn in v.props and "dataStream" in v.props[image_urn]]
    if not decl:
        raise Aff4SetError(tr("イメージ {urn} の情報が見つかりません", urn=image_urn))
    for v, p in decl[1:]:
        if _image_sig(p) != _image_sig(decl[0][1]):
            raise Aff4SetError(tr("ボリュームごとにイメージの情報（大きさ・ハッシュなど）が食い違います: {a} と {b}",
                                  a=_name(decl[0][0].path), b=_name(v.path)))
    p0 = decl[0][1]
    ds_all = sorted({_one(p, "dataStream") for _, p in decl} - {None})
    merged = _merge(vols)
    ds_types = {d: _types(merged.get(d, {})) for d in ds_all}
    stored = {}
    for h in p0.get("hash", []):
        algo = _local(getattr(h, "datatype", "") or "").lower()
        if algo in ("md5", "sha1", "sha256"):
            stored[algo] = str(h).strip().lower()
    size = _int(p0, "size")
    sector = _int(p0, "blockSize") or 512
    state = _one(p0, "acquisitionCompletionState")
    notes: list[str] = []
    missing: set[str] = set()
    unknown: list[str] = []
    used: set[str] = set()

    if ds_all and all("Map" in t for t in ds_types.values()):
        # Every volume of a striped image may carry its own Map; all of them must describe the same image.
        map_sizes = {_int(merged[d], "size") for d in ds_all}
        gaps = {_one(merged[d], "mapGapDefaultStream") for d in ds_all}
        if len(map_sizes) > 1 or len(gaps) > 1:
            raise Aff4SetError(tr("ボリュームごとにマップの大きさ・隙間の扱いが食い違います"))
        map_size, gap = map_sizes.pop(), gaps.pop()
        gap_kind = symbolic(gap) if gap else "Zero"
        if gap and gap_kind is None:
            raise Aff4SetError(tr("マップの隙間の埋め方（{g}）に対応していません", g=gap))
        contents: dict = {}
        for d in ds_all:
            for v in vols.values():
                if d + "/map" in v.blobs and d + "/idx" in v.blobs:
                    mblob = v.blobs[d + "/map"]
                    if len(mblob) % MAP_ENTRY.size:
                        raise Aff4SetError(tr("マップの長さが正しくありません: {urn}", urn=d))
                    ents = [MAP_ENTRY.unpack_from(mblob, o) for o in range(0, len(mblob), MAP_ENTRY.size)]
                    tg = [t.strip() for t in v.blobs[d + "/idx"].decode("utf-8", "replace").splitlines() if t.strip()]
                    contents.setdefault(_canonical(ents, tg), []).append((v, ents, tg))
        if not contents:
            missing |= {str(u) for d in ds_all for u in merged[d].get("stored", []) if str(u) not in vols}
            if not missing:
                raise Aff4SetError(tr("マップ {urn} のデータがどのボリュームにもありません", urn=ds_all[0]))
            raise _missing(missing, [], len(vols))
        if len(contents) > 1:
            raise Aff4SetError(tr("ボリュームごとにマップの中身が食い違います: {urn}", urn=ds_all[0]))
        _key, holders = contents.popitem()
        first, entries, targets = sorted(holders, key=lambda h: _natural(h[0].path))[0]
        used.add(first.urn)
    elif len(ds_all) == 1 and "ImageStream" in ds_types[ds_all[0]]:
        map_size, gap_kind = None, "Zero"
        entries, targets = [(0, _int(merged[ds_all[0]], "size") or 0, 0, 0)], [ds_all[0]]
    else:
        raise Aff4SetError(tr("イメージの実データ（{urn}）の種類が分かりません（対応外）", urn=", ".join(ds_all) or "-"))

    if size is None:
        size = map_size
    if size is None:
        raise Aff4SetError(tr("イメージの大きさ（aff4:size）が記録されていません: {urn}", urn=image_urn))
    if map_size is not None and map_size != size:
        raise Aff4SetError(tr("イメージとマップの大きさが食い違います（{a} バイトと {b} バイト）", a=size, b=map_size))

    entries = sorted(e for e in entries if e[1] > 0)
    pos = gap_bytes = covered = 0
    for mo, ln, to, tid in entries:
        if mo < pos:
            raise Aff4SetError(tr("マップの範囲が重なっています（offset={off}）", off=mo))
        if tid >= len(targets):
            raise Aff4SetError(tr("マップが存在しない対象（{n} 番）を指しています", n=tid))
        gap_bytes += mo - pos
        covered += ln
        pos = mo + ln
    if pos > size:
        raise Aff4SetError(tr("マップが媒体サイズを超えています（マップの終わり {end} バイト、媒体 {size} バイト）", end=pos, size=size))
    gap_bytes += size - pos

    streams, kinds = {}, {}
    referenced = {tid for _mo, _ln, _to, tid in entries}
    declared = set()
    for i, t in enumerate(targets):
        k = symbolic(t)
        if k:
            kinds[i] = k
            continue
        sp = merged.get(t)
        where = {str(u) for u in (sp or {}).get("stored", [])}
        declared |= where
        if i not in referenced:
            continue        # declared but not used by the map (e.g. a striped volume that received no data)
        if not any(f"{t}/00000000" in v.members for v in vols.values()):
            gone = {u for u in where if u not in vols}
            if gone:
                missing |= gone
            elif sp is None:
                unknown.append(t)
            else:
                raise Aff4SetError(tr("ストリーム {urn} のデータがどのボリュームにもありません", urn=t))
            continue
        if sp is None:
            raise Aff4SetError(tr("ストリーム {urn} の情報（chunkSize など）がありません", urn=t))
        chunk, cps, ssize = _int(sp, "chunkSize"), _int(sp, "chunksInSegment"), _int(sp, "size")
        if not chunk or not cps or ssize is None:
            raise Aff4SetError(tr("ストリーム {urn} の chunkSize・chunksInSegment・size のいずれかがありません", urn=t))
        standard = any(str(x) == STD + "ImageStream" for x in sp.get("type", []))
        n_chunks = -(-ssize // chunk)
        bevy_at, gone, lost = [], set(), False
        for b in range(-(-n_chunks // cps)):
            holders = [v for v in vols.values() if f"{t}/{b:08d}" in v.members]
            if not holders:
                gone = {u for u in where if u not in vols}
                own_stream = any(v.tool.startswith("S-Imager") for v in vols.values() if f"{t}/00000000" in v.members)
                if not gone and own_stream:
                    raise Aff4SetError(tr("ストリーム {urn} の {n} 番目のデータ（bevy）がどのボリュームにもありません", urn=t, n=b))
                lost = not gone     # another tool may continue a stream in a volume it does not name
                break
            v = holders[0]
            for o in holders[1:]:
                if o.members[f"{t}/{b:08d}"][1:] != v.members[f"{t}/{b:08d}"][1:] or \
                        o.members.get(f"{t}/{b:08d}.index", (None,))[1:] != v.members.get(f"{t}/{b:08d}.index", (None,))[1:]:
                    raise Aff4SetError(tr("ストリーム {urn} の {n} 番目のデータ（bevy）が、{a} と {b} で食い違います",
                                          urn=t, n=b, a=_name(v.path), b=_name(o.path)))
            if where and v.urn not in where:
                raise Aff4SetError(tr("ストリーム {urn} の格納先の記録と、実際のボリューム {name} が食い違います", urn=t, name=_name(v.path)))
            data, idx = v.members[f"{t}/{b:08d}"], v.members.get(f"{t}/{b:08d}.index")
            if idx is None:
                raise Aff4SetError(tr("ストリーム {urn} の {n} 番目のデータ（bevy）が {name} にありません", urn=t, n=b, name=_name(v.path)))
            want = min(cps, n_chunks - b * cps) * INDEX_ENTRY_SIZE
            if standard and idx[1] != want:
                raise Aff4SetError(tr("ストリーム {urn} の {n} 番目の索引の長さが合いません（{got} バイト、本来は {want} バイト）",
                                      urn=t, n=b, got=idx[1], want=want))
            bevy_at.append((v.path, data[0], idx[0]))
        if gone or lost:
            missing |= gone
            if lost:
                unknown.append(t)
            continue
        streams[t] = {"paths": sorted({x[0] for x in bevy_at}), "bevy_at": bevy_at, "size": ssize, "chunk": chunk,
                      "cps": cps, "compression": _one(sp, "compressionMethod") or ""}
        used |= {v.urn for v in vols.values() if v.path in streams[t]["paths"]}
    if missing or unknown:
        raise _missing(missing, unknown, len(used))
    used |= {v.urn for v, _p in decl}
    tools = {vols[u].tool for u in used if vols[u].tool}
    tool = sorted(tools)[0] if tools else ""
    own = tool.startswith("S-Imager")

    bad = []
    for mo, ln, to, tid in entries:
        if tid in kinds:
            if kinds[tid] in BAD_DATA:
                bad.append((mo, ln))
            continue
        s = streams[targets[tid]]
        if to + ln > s["size"]:
            raise Aff4SetError(tr("マップがストリームの範囲を超えています（{urn}: {end} バイト目まで、ストリームは {size} バイト）",
                                  urn=targets[tid], end=to + ln, size=s["size"]))
    if gap_bytes:
        if own:
            raise Aff4SetError(tr("S-Imager が書いた AFF4 なのに、マップに記録のない範囲が {n} バイトあります（データの欠落）", n=gap_bytes))
        if gap_kind != "Zero":
            raise Aff4SetError(tr("マップの隙間を {g} で埋める AFF4 には対応していません", g=gap_kind))
        notes.append(tr("マップに記録のない範囲 {n} バイトを、仕様どおりゼロとして読みます", n=gap_bytes))
    if bad:
        notes.append(tr("取得時に読めなかった・読まなかった範囲として記録されている部分があります（{n} か所、{b} バイト）",
                        n=len(bad), b=sum(ln for _, ln in bad)))
    files = sorted((vols[u].path for u in used), key=_natural)
    return Aff4Set(image_urn, files, size, sector, stored, entries, targets, streams, kinds, bad, gap_bytes, covered,
                   tool, state, next((vols[u].version_txt for u in sorted(used) if vols[u].version_txt), ""), used, notes,
                   declared)


def _missing(missing: set[str], unknown: list[str], found: int) -> MissingVolumes:
    if missing:
        msg = tr("このイメージのボリュームが {n} 個足りません（見つかったのは {found} 個）。足りないボリュームを追加してください（識別子: {urns}）",
                 n=len(missing), found=found, urns=", ".join(sorted(missing)[:3]) + (" …" if len(missing) > 3 else ""))
    else:
        msg = tr("このイメージのデータ（ストリーム {n} 個）の格納先が分かりません。ほかのボリュームを追加してください",
                 n=len(unknown))
    return MissingVolumes(msg, missing, unknown, found)


def _quick_urn(path: str) -> str | None:
    """Volume URN from the ZIP comment (only the end of the file is read), else from the full ZIP."""
    try:
        with open(long_path(path), "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            n = min(size, 65535 + 22)
            f.seek(size - n)
            tail = f.read(n)
        i = tail.rfind(b"PK\x05\x06")
        if i >= 0 and i + 22 <= len(tail):
            clen = struct.unpack_from("<H", tail, i + 20)[0]
            c = tail[i + 22:i + 22 + clen].rstrip(b"\0").decode("utf-8", "replace").strip()
            if c.startswith("aff4:"):
                return c
        return scan(path).urn
    except (OSError, Aff4SetError):
        return None


def _pool(selected: str, extra) -> dict[str, list[str]]:
    paths = []
    folders = [os.path.dirname(selected)]
    for e in extra or ():
        e = display_path(os.path.normpath(os.path.abspath(e)))
        if os.path.isdir(long_path(e)):
            folders.append(e)
        else:
            paths.append(e)
    for d in folders:
        paths += [display_path(p) for p in glob.glob(glob.escape(long_path(d)) + os.sep + "*.aff4")]
    out: dict[str, list[str]] = {}
    seen = {os.path.normcase(selected)}
    for p in paths:
        if os.path.normcase(p) in seen or not os.path.isfile(long_path(p)):
            continue
        seen.add(os.path.normcase(p))
        u = _quick_urn(p)
        if u:
            out.setdefault(u, []).append(p)
    return out


def resolve(selected: str, extra=(), image_urn: str | None = None) -> Aff4Set:
    """The image of the file the user chose, and every volume it needs (searched in the same
    folder and in ``extra`` files/folders, matched by volume URN)."""
    selected = display_path(os.path.normpath(os.path.abspath(selected)))
    sel = scan(selected)
    imgs = images_in(sel)
    if image_urn is None:
        if not imgs:
            raise Aff4SetError(tr("{name} には物理イメージの情報（aff4:Image）がありません", name=_name(selected)))
        if len(imgs) > 1:
            raise Aff4SetError(tr("{name} には {n} 個のイメージが入っています。1 つのボリュームに複数のイメージがある AFF4 には対応していません",
                                  name=_name(selected), n=len(imgs)))
        image_urn = imgs[0]
    elif image_urn not in imgs:
        raise Aff4SetError(tr("{name} にはイメージ {urn} の情報がありません", name=_name(selected), urn=image_urn))
    vols = {sel.urn: sel}
    pool = None
    while True:
        try:
            aset = _build(vols, image_urn)
            break
        except MissingVolumes as e:
            if pool is None:
                pool = _pool(selected, extra)
            added = False
            for u in sorted(e.missing):
                cands = pool.get(u, [])
                if len(cands) > 1:
                    raise Aff4SetError(tr("同じボリュームの識別子を持つファイルが複数あります: {names}",
                                          names=", ".join(_name(c) for c in cands)))
                if cands and u not in vols:
                    vols[u] = scan(cands[0])
                    added = True
            if e.unknown and not added:
                for u, cands in pool.items():
                    if u not in vols and len(cands) == 1:
                        vols[u] = scan(cands[0])
                        added = True
            if not added:
                raise
    empty = aset.declared - set(vols)
    if empty:
        if pool is None:
            pool = _pool(selected, extra)
        found = {u: pool[u][0] for u in empty if len(pool.get(u, [])) == 1}
        if found:
            for u, f in found.items():
                vols[u] = scan(f)
            aset = _build(vols, image_urn)
    if sel.urn not in aset.used:
        raise Aff4SetError(tr("{name} は、このイメージのデータを持っていません", name=_name(selected)))
    for v in vols.values():
        if v.urn in aset.used and len(images_in(v)) > 1:
            raise Aff4SetError(tr("{name} には複数のイメージが入っています。1 つのボリュームに複数のイメージがある AFF4 には対応していません",
                                  name=_name(v.path)))
    return aset


def inspect(files, image_urn: str | None = None) -> Aff4Set:
    """Check that ``files`` are exactly the volumes of one image (no more, no fewer)."""
    vols: dict[str, Volume] = {}
    for f in files:
        v = scan(f)
        if v.urn in vols:
            raise Aff4SetError(tr("同じボリュームのファイルが 2 つあります: {a} と {b}", a=_name(vols[v.urn].path), b=_name(v.path)))
        vols[v.urn] = v
    if not vols:
        raise Aff4SetError(tr("AFF4 のファイルが指定されていません"))
    found = sorted({u for v in vols.values() for u in images_in(v)})
    if image_urn is None:
        if len(found) != 1:
            raise Aff4SetError(tr("指定したファイルに {n} 個のイメージが含まれています。1 つのイメージのファイルだけを指定してください", n=len(found)))
        image_urn = found[0]
    for v in vols.values():
        if len(images_in(v)) > 1:
            raise Aff4SetError(tr("{name} には複数のイメージが入っています。1 つのボリュームに複数のイメージがある AFF4 には対応していません",
                                  name=_name(v.path)))
    aset = _build(vols, image_urn)
    extra = [_name(v.path) for u, v in vols.items() if u not in aset.used]
    if extra:
        raise Aff4SetError(tr("このイメージに属さないファイルが含まれています: {names}", names=", ".join(extra)))
    return aset
