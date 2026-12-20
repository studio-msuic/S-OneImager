"""AFF4 verification readers.

independent=True : pyaff4 (AFF4 reference implementation by the standard's authors)
independent=False: S-Imager internal reader (engine/formats/aff4.py reader part)

Which files and which image are read is settled first by engine/formats/aff4_set.py;
both readers are given that image URN explicitly.  pyaff4's map reader is replaced by
:func:`_strict_map_read`, which fails instead of substituting zeros for data it cannot read.
"""
from __future__ import annotations

import contextlib
import os
import sys
import warnings

from ..i18n import tr
from ..winapi.fileinfo import long_path


def _shim_path() -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "aff4_shim")


def _strict_map_read(self, length):
    """aff4:Map read: gaps (allowed by the standard, filled with aff4:Zero) are zeros; a target that
    cannot be opened or returns less than asked raises instead of being replaced by zeros."""
    end = getattr(self, "simager_size", None)
    if end is None:
        end = self.tree.end() if self.tree else 0
    length = max(0, min(int(length), end - self.readptr))
    out = []
    while length > 0:
        hits = sorted(self.tree[self.readptr:self.readptr + length])
        if not hits:
            out.append(bytes(length))
            self.readptr += length
            break
        rng = hits[0].data
        if rng.map_offset > self.readptr:
            pad = min(length, rng.map_offset - self.readptr)
            out.append(bytes(pad))
            self.readptr += pad
            length -= pad
            continue
        n = min(length, rng.map_end - self.readptr)
        target = self.targets[rng.target_id]
        with self.resolver.AFF4FactoryOpen(target, version=getattr(self, "version", None)) as s:
            s.SeekRead(rng.target_offset_at_map_offset(self.readptr))
            buf = s.Read(n)
        if not isinstance(buf, (bytes, bytearray)) or len(buf) != n:
            raise IOError(tr("pyaff4: {urn} から {n} バイトを読めませんでした（{got} バイト）", urn=target, n=n,
                             got=len(buf) if isinstance(buf, (bytes, bytearray)) else 0))
        out.append(bytes(buf))
        self.readptr += n
        length -= n
    return b"".join(out)


def _import_pyaff4():
    shim = _shim_path()
    if os.path.isdir(shim) and shim not in sys.path:
        sys.path.append(shim)
    warnings.filterwarnings("ignore")
    import logging
    logging.getLogger("pyaff4").setLevel(logging.ERROR)
    from pyaff4 import aff4_map, container, data_store, lexicon, rdfvalue, symbolic_streams, zip as aff4zip  # noqa
    if aff4_map.AFF4Map.Read is not _strict_map_read:
        aff4_map.AFF4Map.Read = _strict_map_read
    for cls in (symbolic_streams.RepeatedStream, getattr(symbolic_streams, "RepeatedStringStream", None)):
        if cls is not None and not hasattr(cls, "Close"):
            cls.Close = _no_close   # pyaff4 0.34 closes every cached stream; symbolic ones have no Close
    return container, data_store, lexicon, rdfvalue, aff4zip


def _no_close(self) -> None:
    return None


def _resolver(lex, urns, files):
    """pyaff4 opens each volume by the file name set here (an extended-length path, so long paths work)."""
    container, data_store, lexicon, rdfvalue, aff4zip = _import_pyaff4()
    resolver = data_store.MemoryDataStore(lex)
    for u, f in zip(urns, files):
        resolver.Set(lexicon.transient_graph, u, lexicon.AFF4_FILE_NAME, rdfvalue.XSDString(long_path(f)))
    return resolver


def _identify(urns, files):
    container, data_store, lexicon, rdfvalue, aff4zip = _import_pyaff4()
    return container.Container.identifyURN(urns[0], resolver=_resolver(lexicon.standard, urns[:1], files[:1]))


def read_exact(m, offset: int, n: int) -> bytes:
    """Exactly ``n`` bytes at ``offset``: more, none, or a read position that did not move by the
    bytes returned is an error (never trimmed, never padded)."""
    m.SeekRead(offset, 0)
    parts, got = [], 0
    while got < n:
        b = m.Read(min(n - got, 4 << 20))
        if not b:
            raise IOError(tr("pyaff4: 予期しない終端 offset={off}", off=offset + got))
        if len(b) > n - got:
            raise IOError(tr("pyaff4: 要求より多いデータが返りました（offset={off}、要求 {want} バイト、返却 {got} バイト）",
                             off=offset + got, want=n - got, got=len(b)))
        got += len(b)
        parts.append(b)
        pos = m.TellRead()
        if pos != offset + got:
            raise IOError(tr("pyaff4: 読み取り位置が合いません（期待 {want}、実際 {pos}）", want=offset + got, pos=pos))
    return b"".join(parts)


def _open_map(files, image_urn: str, size: int, covered: int | None = None):
    container, data_store, lexicon, rdfvalue, aff4zip = _import_pyaff4()
    urns = [rdfvalue.URN.FromFileName(f) for f in files]
    version, lex = _identify(urns, files)
    resolver = _resolver(lex, urns, files)
    st = contextlib.ExitStack()
    try:
        st.enter_context(resolver)
        zips = [st.enter_context(aff4zip.ZipFile.NewZipFile(resolver, version, u)) for u in urns]
        img = rdfvalue.URN(image_urn)
        vol = next((z.urn for z in zips if list(resolver.QuerySubjectPredicate(z.urn, img, lex.dataStream))), None)
        if vol is None:
            raise ValueError(tr("pyaff4: 選んだイメージ {urn} が見つかりません", urn=image_urn))
        # A striped image carries one Map per volume; aff4_set has checked that they are identical.
        streams = sorted(resolver.QuerySubjectPredicate(vol, img, lex.dataStream), key=str)
        m = st.enter_context(resolver.AFF4FactoryOpen(streams[0]))
        m.simager_size = size
        if m.Size() > size:
            raise IOError(tr("pyaff4: マップが媒体サイズを超えています（{end} > {size}）", end=m.Size(), size=size))
        tree = getattr(m, "tree", None)
        if covered is not None and tree is not None and sum(i.end - i.begin for i in tree) != covered:
            raise IOError(tr("pyaff4 が読んだマップと、構成確認で読んだマップが一致しません"))
        stored = {str(h.datatype).split("#")[-1].lower(): str(h.value).strip().lower()
                  for h in resolver.QuerySubjectPredicate(vol, img, lex.hash)}
    except BaseException:
        st.close()
        raise
    return st, m, img, streams[0], stored


def _same_stored(stored: dict, aset) -> None:
    for k in ("md5", "sha1", "sha256"):
        if stored.get(k, "") != aset.stored.get(k, ""):
            raise ValueError(tr("pyaff4 が読んだ格納ハッシュ（{algo}）と、構成確認で読んだ値が一致しません", algo=k.upper()))


def _info(aset, stored, extra: dict) -> dict:
    return dict({"media_size": aset.size, "image_urn": aset.image_urn, "stored_md5": stored.get("md5", ""),
                 "stored_sha1": stored.get("sha1", ""), "stored_sha256": stored.get("sha256", ""),
                 "stored_hashes": dict(stored), "volumes": len(aset.files)}, **extra)


def _settle(files, image_urn=None, aset=None):
    if aset is not None:
        return aset
    from ..engine.formats.aff4_set import inspect
    return inspect(files, image_urn)


def read_pyaff4(files: list[str], hs, progress=None, image_urn: str | None = None, aset=None):
    aset = _settle(files, image_urn, aset)
    st, m, img, map_urn, stored = _open_map(aset.files, aset.image_urn, aset.size, aset.covered)
    total = 0
    try:
        while total < aset.size:
            n = min(4 << 20, aset.size - total)
            hs.update(read_exact(m, total, n))
            total += n
            if progress:
                progress(hs.size)
    finally:
        st.close()
    _same_stored(stored, aset)
    from importlib.metadata import version as v
    return f"pyaff4 {v('pyaff4')}", _info(aset, stored, {"map_urn": str(map_urn)})


def read(files, hs, progress, independent, aset=None):
    aset = _settle(files, None, aset)
    if independent:
        return read_pyaff4(aset.files, hs, progress, aset=aset)
    from ..engine.formats.aff4 import Aff4Reader
    r = Aff4Reader(aset.files, aset=aset)
    total = 0
    try:
        for b in r.iter_media():
            hs.update(b)
            total += len(b)
            if progress:
                progress(hs.size)
    finally:
        r.close()
    if total != aset.size:
        raise IOError(tr("AFF4 の読み取り量が媒体サイズと一致しません（{got} != {size}）", got=total, size=aset.size))
    return tr("S-Imager 内蔵 AFF4 リーダー（非独立）"), _info(aset, aset.stored, {})


# ---------------------------------------------------------------------------- parallel (processes)
# pyaff4 is pure Python and holds the GIL, so threads do not help; each worker
# process opens its own pyaff4 instance (same image URN) and restores different ranges of the Map.
_W: dict = {}


def _worker_init(files, image_urn, size, covered):
    _W["st"], _W["m"], *_ = _open_map(files, image_urn, size, covered)


def _worker_read(off, n):
    return read_exact(_W["m"], off, n)


def _bevy_bytes(aset) -> int:
    """Bytes of media covered by one bevy (chunkSize * chunksInSegment)."""
    return max((s["chunk"] * s["cps"] for s in aset.streams.values()), default=0) or (64 << 20)


def read_pyaff4_parallel(files, hs, progress, workers, aset=None):
    import multiprocessing
    from .verify import ordered_parallel
    aset = _settle(files, None, aset)
    args = (list(aset.files), aset.image_urn, aset.size, aset.covered)
    st, m, img, map_urn, stored = _open_map(*args)
    st.close()
    _same_stored(stored, aset)
    size = aset.size
    block = min(_bevy_bytes(aset), 64 << 20)
    ctx = multiprocessing.get_context("spawn")
    total = 0
    with ctx.Pool(workers, initializer=_worker_init, initargs=args) as pool:
        submit = lambda off: pool.apply_async(_worker_read, (off, min(block, size - off)))  # noqa: E731
        for b in ordered_parallel(None, range(0, size, block), workers, submit=submit, depth=1):
            hs.update(b)
            total += len(b)
            if progress:
                progress(hs.size)
    if total != size:
        raise IOError(tr("AFF4 の読み取り量が媒体サイズと一致しません（{got} != {size}）", got=total, size=size))
    from importlib.metadata import version as v
    return tr("pyaff4 {ver} (並列 {workers} プロセス)", ver=v('pyaff4'), workers=workers), \
        _info(aset, stored, {"map_urn": str(map_urn), "readers": workers})
