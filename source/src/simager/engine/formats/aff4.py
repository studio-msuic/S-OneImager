"""AFF4 Standard v1.0 writer (aff4:ImageStream + aff4:Map in ZIP64 volumes).

Layout follows the AFF4 reference images (Evimetry 2.2, github.com/aff4/ReferenceImages):
  container.description, version.txt,
  <stream>/00000000, <stream>/00000000.index, ...   (bevies; index = uint64 offset + uint32 length)
  <map>/map (28-byte entries), <map>/idx (target URNs), information.turtle
  ZIP comment = volume URN

Distributed (striped) mode: N volumes on N destinations.  Bevy k is stored in
volume k % N, every volume holds its own ImageStream, and every volume carries
a Map describing the whole image across all streams.  Each volume is written by
its own thread so the destinations are written concurrently.

Compression per chunk: deflate (zlib, RFC1950), snappy (raw), lz4 (raw block,
no size prefix), or stored.  A chunk whose compressed size is not smaller than
the chunk size is stored raw (length == chunk size signals "not compressed").
"""
from __future__ import annotations

import datetime
import os
import queue
import struct
import threading
import time
import uuid
import zipfile
import zlib

from ...i18n import tr
from ...winapi.fileinfo import long_path
from .base import ImageWriter, OutputSet, write_all

AFF4 = "http://aff4.org/Schema#"
COMPRESSION_URI = {
    "deflate": "https://www.ietf.org/rfc/rfc1950.txt",
    "snappy": "http://code.google.com/p/snappy/",
    "lz4": "https://code.google.com/p/lz4/",
    "none": AFF4 + "NullCompressor",
}
URI_TO_METHOD = {v: k for k, v in COMPRESSION_URI.items()}
URI_TO_METHOD["http://code.google.com/p/lz4/"] = "lz4"
URI_TO_METHOD[AFF4 + "compression/stored"] = "none"
MAP_ENTRY = struct.Struct("<QQQI")
INDEX_ENTRY = struct.Struct("<QI")


def _compressor(method: str, level: int):
    if method == "deflate":
        return lambda c: zlib.compress(c, level)
    if method == "snappy":
        import cramjam
        return lambda c: bytes(cramjam.snappy.compress_raw(c))
    if method == "lz4":
        import lz4.block
        return lambda c: lz4.block.compress(c, store_size=False)
    if method == "none":
        return None
    raise ValueError(f"unknown AFF4 compression {method}")


def _decompressor(method: str, chunk_size: int):
    if method == "deflate":
        return zlib.decompress
    if method == "snappy":
        import cramjam
        return lambda c: bytes(cramjam.snappy.decompress_raw(c))
    if method == "lz4":
        import lz4.block
        return lambda c: lz4.block.decompress(c, uncompressed_size=chunk_size)
    return lambda c: c


def member_name(urn: str, suffix: str) -> str:
    return urn.replace(":", "%3A").replace("/", "%2F", 2) + "/" + suffix


def _lit(v) -> str:
    s = str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    return f'"{s}"'


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# ---------------------------------------------------------------------------- ZIP64
class ZipVolume:
    """Minimal streaming ZIP64 writer (stored entries only)."""

    def __init__(self, f):
        self.f = f
        self.pos = 0
        self.entries = []
        self._cur = None

    def _w(self, b) -> int:
        n = write_all(self.f, b)
        self.pos += n
        return n

    @staticmethod
    def _dos_time(now: float | None = None) -> tuple[int, int]:
        """ZIP (MS-DOS) time and date; a clock outside 1980-2107 gives the nearest value the format can hold."""
        t = time.localtime(now)
        if t.tm_year < 1980:
            return 0, (1 << 5) | 1
        if t.tm_year > 2107:
            return (23 << 11) | (59 << 5) | 29, (127 << 9) | (12 << 5) | 31
        return (t.tm_hour << 11) | (t.tm_min << 5) | (t.tm_sec // 2), ((t.tm_year - 1980) << 9) | (t.tm_mon << 5) | t.tm_mday

    def begin(self, name: str) -> None:
        nb = name.encode("utf-8")
        tm, dt = self._dos_time()
        self._cur = {"name": nb, "offset": self.pos, "crc": 0, "size": 0, "time": tm, "date": dt}
        extra = struct.pack("<HHQQ", 1, 16, 0, 0)
        hdr = struct.pack("<IHHHHHIIIHH", 0x04034B50, 45, 0x0800, 0, tm, dt, 0, 0xFFFFFFFF, 0xFFFFFFFF,
                          len(nb), len(extra))
        self._w(hdr + nb + extra)
        self._cur["data_offset"] = self.pos

    def write(self, data) -> int:
        c = self._cur
        c["crc"] = zlib.crc32(data, c["crc"])
        c["size"] += len(data)
        return self._w(data)

    def end(self) -> None:
        c = self._cur
        end = self.pos
        # patch crc (offset 14) and the zip64 extra sizes
        self.f.seek(c["offset"] + 14)
        write_all(self.f, struct.pack("<I", c["crc"] & 0xFFFFFFFF))
        self.f.seek(c["offset"] + 30 + len(c["name"]) + 4)
        write_all(self.f, struct.pack("<QQ", c["size"], c["size"]))
        self.f.seek(end)
        self.entries.append(c)
        self._cur = None

    def add(self, name: str, data: bytes) -> None:
        self.begin(name)
        self.write(data)
        self.end()

    def add_prepared(self, name: str, payload, method: int, crc: int, usize: int) -> int:
        """One member whose (possibly deflated) payload, CRC and size were computed elsewhere."""
        nb = name.encode("utf-8")
        tm, dt = self._dos_time()
        c = {"name": nb, "offset": self.pos, "crc": crc, "size": usize, "csize": len(payload), "method": method,
             "time": tm, "date": dt}
        extra = struct.pack("<HHQQ", 1, 16, usize, len(payload))
        hdr = struct.pack("<IHHHHHIIIHH", 0x04034B50, 45, 0x0800, method, tm, dt, crc & 0xFFFFFFFF, 0xFFFFFFFF,
                          0xFFFFFFFF, len(nb), len(extra))
        n = self._w(hdr + nb + extra)
        n += self._w(payload)
        self.entries.append(c)
        return n

    def close(self, comment: bytes) -> None:
        cd_start = self.pos
        for c in self.entries:
            extra = struct.pack("<HHQQQ", 1, 24, c["size"], c.get("csize", c["size"]), c["offset"])
            hdr = struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 45, 45, 0x0800, c.get("method", 0), c["time"], c["date"],
                              c["crc"] & 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, len(c["name"]), len(extra), 0, 0, 0, 0,
                              0xFFFFFFFF)
            self._w(hdr + c["name"] + extra)
        cd_size = self.pos - cd_start
        z64_off = self.pos
        n = len(self.entries)
        self._w(struct.pack("<IQHHIIQQQQ", 0x06064B50, 44, 45, 45, 0, 0, n, n, cd_size, cd_start))
        self._w(struct.pack("<IIQI", 0x07064B50, 0, z64_off, 1))
        self._w(struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, 0xFFFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF, len(comment))
                + comment)


# ---------------------------------------------------------------------------- volume thread
class _VolumeWorker:
    """Executes zip operations for one volume, optionally on its own thread."""

    def __init__(self, zv: ZipVolume, threaded: bool, max_bytes: int = 256 << 20):
        self.zv = zv
        self.threaded = threaded
        self.error: BaseException | None = None
        self.busy = 0.0
        if threaded:
            self.q: queue.Queue = queue.Queue()
            self.sem = threading.BoundedSemaphore(max(1, max_bytes >> 20))
            self.t = threading.Thread(target=self._run, daemon=True)
            self.t.start()

    def _run(self):
        while True:
            item = self.q.get()
            if item is None:
                return
            fn, args, cost = item
            try:
                if self.error is None:
                    t = time.perf_counter()
                    fn(*args)
                    self.busy += time.perf_counter() - t
            except BaseException as e:
                self.error = e
            finally:
                for _ in range(cost):
                    self.sem.release()

    def do(self, fn, *args, nbytes: int = 0) -> None:
        if self.error is not None:
            raise self.error
        if not self.threaded:
            t = time.perf_counter()
            fn(*args)
            self.busy += time.perf_counter() - t
            return
        cost = min(max(1, nbytes >> 20), self.sem._initial_value) if nbytes else 0
        for _ in range(cost):
            self.sem.acquire()
        self.q.put((fn, args, cost))

    def join(self) -> None:
        if self.threaded:
            self.q.put(None)
            self.t.join()
        if self.error is not None:
            raise self.error


# ---------------------------------------------------------------------------- writer
class Aff4Writer(ImageWriter):
    format_name = "AFF4"

    def __init__(self, bases: list[str], media_size: int, sector_size: int = 512, compression: str = "deflate",
                 level: int = 1, chunk_size: int = 32768, chunks_per_segment: int = 2048, meta: dict | None = None):
        self.n = len(bases)
        self.paths = [f"{b}.aff4" if self.n == 1 else f"{b}_{i + 1}.aff4" for i, b in enumerate(bases)]
        self.size = media_size
        self.sector_size = sector_size
        self.method = compression
        self.level = level
        self.chunk_size = chunk_size
        self.cps = chunks_per_segment if self.n == 1 else min(chunks_per_segment, 256)
        self.meta = meta or {}
        self.block_alignment = chunk_size
        self._compress = _compressor(compression, level)
        self.outputs = OutputSet()
        self.image_urn = f"aff4://{uuid.uuid4()}"
        self.vol_urns = [f"aff4://{uuid.uuid4()}" for _ in range(self.n)]
        self.stream_urns = [f"aff4://{uuid.uuid4()}" for _ in range(self.n)]
        self.map_urns = [f"aff4://{uuid.uuid4()}" for _ in range(self.n)]
        self.stream_sizes = [0] * self.n
        self.bevy_counts = [0] * self.n
        self.map_entries: list[tuple[int, int, int, int]] = []
        self._chunk_index = 0
        self._bevy = None  # dict(volume, number, index list, media_offset, media_len, stream_offset, bytes)
        self.workers: list[_VolumeWorker] = []
        self.created = _now()
        self.start_time = self.created

    # -- compression (thread pool) ----------------------------------------
    def prepare(self, block):
        data = block.data
        cs = self.chunk_size
        out, lens = [], []
        for off in range(0, len(data), cs):
            c = data[off:off + cs]
            if len(c) < cs:
                c = bytes(c) + bytes(cs - len(c))  # last chunk of the medium, padded
            if self._compress is not None:
                z = self._compress(c)
                if len(z) < cs:
                    out.append(z)
                    lens.append((len(z), min(cs, len(data) - off)))
                    continue
            out.append(bytes(c))
            lens.append((cs, min(cs, len(data) - off)))
        return b"".join(out), lens

    # -- layout ------------------------------------------------------------
    def open(self) -> None:
        for i, p in enumerate(self.paths):
            f = self.outputs.create(p)
            zv = ZipVolume(f)
            zv.add("container.description", self.vol_urns[i].encode())
            zv.add("version.txt", f"major=1\nminor=0\ntool={self.meta.get('tool', 'S-Imager')}\n".encode())
            self.workers.append(_VolumeWorker(zv, threaded=self.n > 1))

    def _close_bevy(self) -> None:
        b = self._bevy
        if b is None:
            return
        v = b["volume"]
        zv = self.workers[v].zv
        idx = b"".join(INDEX_ENTRY.pack(o, n) for o, n in b["index"])
        name = member_name(self.stream_urns[v], f"{b['number']:08d}.index")
        self.workers[v].do(zv.end)
        self.workers[v].do(zv.add, name, idx)
        self.map_entries.append((b["media_offset"], b["media_len"], b["stream_offset"], v))
        self._bevy = None

    def _open_bevy(self, media_offset: int) -> None:
        bevy_global = self._chunk_index // self.cps
        v = bevy_global % self.n
        num = self.bevy_counts[v]
        self.bevy_counts[v] += 1
        self._bevy = {"volume": v, "number": num, "index": [], "media_offset": media_offset, "media_len": 0,
                      "stream_offset": self.stream_sizes[v], "pos": 0}
        zv = self.workers[v].zv
        self.workers[v].do(zv.begin, member_name(self.stream_urns[v], f"{num:08d}"))

    def write(self, block, payload) -> int:
        blob, lens = payload
        mv = memoryview(blob)
        media_off = block.offset
        pos = 0
        written = 0
        run_start = 0
        for stored_len, media_len in lens:
            if self._bevy is None:
                self._open_bevy(media_off)
                run_start = pos
            b = self._bevy
            b["index"].append((b["pos"], stored_len))
            b["pos"] += stored_len
            b["media_len"] += media_len
            self.stream_sizes[b["volume"]] += self.chunk_size
            pos += stored_len
            media_off += media_len
            self._chunk_index += 1
            if self._chunk_index % self.cps == 0:
                v = b["volume"]
                self.workers[v].do(self.workers[v].zv.write, mv[run_start:pos], nbytes=pos - run_start)
                written += pos - run_start
                self._close_bevy()
        if self._bevy is not None and pos > run_start:
            v = self._bevy["volume"]
            self.workers[v].do(self.workers[v].zv.write, mv[run_start:pos], nbytes=pos - run_start)
            written += pos - run_start
        return written

    # -- metadata ------------------------------------------------------------
    def _map_bytes(self) -> bytes:
        ents = sorted(self.map_entries)
        merged: list[list[int]] = []
        for mo, ln, to, tid in ents:
            if merged and merged[-1][3] == tid and merged[-1][0] + merged[-1][1] == mo and \
                    merged[-1][2] + merged[-1][1] == to:
                merged[-1][1] += ln
            else:
                merged.append([mo, ln, to, tid])
        return b"".join(MAP_ENTRY.pack(*m) for m in merged)

    def _turtle(self, v: int, hashes: dict, errors: list) -> str:
        m = self.meta
        L = ["@prefix rdf:   <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
             "@prefix xsd:   <http://www.w3.org/2001/XMLSchema#> .",
             "@prefix aff4:  <http://aff4.org/Schema#> .", ""]
        case_urn, ts_urn = f"aff4://{uuid.uuid4()}", f"aff4://{uuid.uuid4()}"
        contains = [self.image_urn, self.map_urns[v], self.stream_urns[v], case_urn, ts_urn]
        L += [f"<{self.vol_urns[v]}>", "        a aff4:ZipVolume ;",
              "        aff4:contains " + " , ".join(f"<{u}>" for u in contains) + " ;",
              f'        aff4:creationTime "{self.created}"^^xsd:dateTime ;',
              "        aff4:interface aff4:Volume ;",
              f"        aff4:stored {_lit(os.path.basename(self.paths[v]))} .", ""]
        hash_types = {"md5": "MD5", "sha1": "SHA1", "sha256": "SHA256"}
        hs = [f'"{hv}"^^aff4:{hash_types[hn]}' for hn, hv in hashes.items() if hn in hash_types]
        state = "Completed Normally" if not errors else "Completed Errors"
        img = [f"<{self.image_urn}>", "        a aff4:ContiguousImage , aff4:DiskImage , aff4:Image ;",
               f"        aff4:acquisitionCompletionState {_lit(state)} ;",
               f'        aff4:blockSize "{self.sector_size}"^^xsd:int ;',
               f"        aff4:dataStream <{self.map_urns[v]}> ;",
               f'        aff4:sectorCount "{self.size // self.sector_size}"^^xsd:long ;',
               f'        aff4:size "{self.size}"^^xsd:long ;']
        for key, pred in (("model", "diskModel"), ("serial", "diskSerial"), ("device", "diskDeviceName")):
            if m.get(key):
                img.append(f"        aff4:{pred} {_lit(m[key])} ;")
        if hs:
            img.append("        aff4:hash " + " , ".join(hs) + " ;")
        img.append(f"        aff4:stored <{self.vol_urns[v]}> .")
        L += img + [""]
        L += [f"<{self.map_urns[v]}>", "        a aff4:Map ;",
              "        aff4:dependentStream " + " , ".join(f"<{u}>" for u in self.stream_urns) + " ;",
              "        aff4:mapGapDefaultStream aff4:Zero ;",
              f'        aff4:size "{self.size}"^^xsd:long ;',
              f"        aff4:stored <{self.vol_urns[v]}> ;",
              f"        aff4:target <{self.image_urn}> .", ""]
        for j, su in enumerate(self.stream_urns):
            L += [f"<{su}>", "        a aff4:ImageStream ;",
                  f'        aff4:chunkSize "{self.chunk_size}"^^xsd:int ;',
                  f'        aff4:chunksInSegment "{self.cps}"^^xsd:int ;',
                  f"        aff4:compressionMethod <{COMPRESSION_URI[self.method]}> ;",
                  f'        aff4:size "{self.stream_sizes[j]}"^^xsd:long ;',
                  f"        aff4:stored <{self.vol_urns[j]}> ;",
                  f"        aff4:target <{self.map_urns[v]}> ;",
                  '        aff4:version "1"^^xsd:int .', ""]
        L += [f"<{case_urn}>", "        a aff4:CaseNotes ;"]
        for key, pred in (("case_number", "caseNumber"), ("evidence_number", "evidenceNumber"),
                          ("examiner", "examiner"), ("description", "caseDescription"), ("notes", "notes")):
            if m.get(key):
                L.append(f"        aff4:{pred} {_lit(m[key])} ;")
        L += [f"        aff4:stored <{self.vol_urns[v]}> ;", f"        aff4:target <{self.image_urn}> ;",
              f'        aff4:timestamp "{_now()}"^^xsd:dateTime .', ""]
        L += [f"<{ts_urn}>", "        a aff4:TimeStamps ;", f'        aff4:startTime "{self.start_time}"^^xsd:dateTime ;',
              f'        aff4:endTime "{_now()}"^^xsd:dateTime ;', '        aff4:operation "CAPTURE" ;',
              f"        aff4:stored <{self.vol_urns[v]}> ;", f"        aff4:target <{self.image_urn}> ;",
              '        aff4:timeSource "SINK" .', ""]
        return "\n".join(L)

    def finalize(self, hashes: dict, errors: list) -> None:
        if self._bevy is not None:
            self._close_bevy()
        for w in self.workers:
            w.join()
        mp = self._map_bytes()
        idx = ("\n".join(self.stream_urns) + "\n").encode()
        for v, w in enumerate(self.workers):
            zv = w.zv
            zv.add(member_name(self.map_urns[v], "map"), mp)
            zv.add(member_name(self.map_urns[v], "idx"), idx)
            zv.add("information.turtle", self._turtle(v, hashes, errors).encode("utf-8"))
            zv.close(self.vol_urns[v].encode())
            os.fsync(zv.f.fileno())
            zv.f.close()

    def abort(self) -> None:
        for w in self.workers:
            try:
                w.join()
            except BaseException:
                pass
        super().abort()

    def describe(self) -> dict:
        return {"format": "AFF4 (AFF4 Standard v1.0, aff4:ImageStream + aff4:Map, ZIP64)" +
                          (tr(" 分散 {n} ボリューム", n=self.n) if self.n > 1 else ""),
                "compression": self.method, "compression_uri": COMPRESSION_URI[self.method],
                "level": self.level if self.method == "deflate" else None, "chunk_size": self.chunk_size,
                "chunks_per_segment": self.cps, "image_urn": self.image_urn, "volumes": self.paths,
                "volume_urns": self.vol_urns,
                "volume_write_busy_s": [round(w.busy, 3) for w in self.workers]}


# ---------------------------------------------------------------------------- internal reader
def _zeros(n: int, byte: int = 0):
    step = 8 << 20
    while n > 0:
        k = min(step, n)
        yield bytes([byte]) * k if byte else bytes(k)
        n -= k


class Aff4Reader:
    """Reads the image settled by :func:`aff4_set.inspect` (not an independent implementation)."""

    def __init__(self, files: list[str], image_urn: str | None = None, aset=None):
        from .aff4_set import Aff4SetError, inspect
        self.zips: dict[str, zipfile.ZipFile] = {}
        self.set = aset or inspect(files, image_urn)
        s = self.set
        for kind in s.symbolic.values():
            if kind != "Zero" and not kind.startswith("SymbolicStream"):
                raise Aff4SetError(tr("S-Imager 内蔵リーダーは {kind} を含む AFF4 を読めません（対応外）", kind=kind))
        for st in s.streams.values():
            if st["compression"] not in URI_TO_METHOD:
                raise Aff4SetError(tr("S-Imager 内蔵リーダーはこの圧縮方式に対応していません: {uri}", uri=st["compression"]))
        self.size, self.stored, self.map, self.targets = s.size, dict(s.stored), s.entries, s.targets
        try:
            for st in s.streams.values():
                for path in st["paths"]:
                    if path not in self.zips:
                        self.zips[path] = zipfile.ZipFile(long_path(path))
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        for z in self.zips.values():
            try:
                z.close()
            except Exception:
                pass
        self.zips = {}

    def _read_stream(self, urn: str, offset: int, length: int):
        st = self.set.streams[urn]
        cs, cps = st["chunk"], st["cps"]
        dec = _decompressor(URI_TO_METHOD[st["compression"]], cs)
        cache = {}
        while length > 0:
            ci, within = divmod(offset, cs)
            bevy, ib = divmod(ci, cps)
            if bevy not in cache:
                cache.clear()
                try:
                    path, data_name, index_name = st["bevy_at"][bevy]
                    z = self.zips[path]
                    cache[bevy] = (z.read(data_name), z.read(index_name))
                except (IndexError, KeyError):
                    raise IOError(tr("AFF4 のデータがありません（{urn} の {n} 番目）", urn=urn, n=bevy))
            data, idx = cache[bevy]
            if (ib + 1) * INDEX_ENTRY.size > len(idx):
                raise IOError(tr("AFF4 の索引が短すぎます（{urn} の {n} 番目）", urn=urn, n=bevy))
            o, n = INDEX_ENTRY.unpack_from(idx, ib * INDEX_ENTRY.size)
            raw = data[o:o + n]
            if len(raw) != n:
                raise IOError(tr("AFF4 のデータが途中で切れています（{urn} の {n} 番目）", urn=urn, n=bevy))
            chunk = raw if n == cs else dec(raw)
            take = min(cs - within, length)
            if within + take > len(chunk):
                raise IOError(tr("AFF4 のデータを展開した長さが足りません（{urn} の {n} 番目）", urn=urn, n=bevy))
            yield chunk[within:within + take]
            offset += take
            length -= take

    def iter_media(self):
        pos = 0
        for mo, ln, to, tid in self.map:
            if mo > pos:
                yield from _zeros(mo - pos)
            kind = self.set.symbolic.get(tid)
            if kind is None:
                yield from self._read_stream(self.targets[tid], to, ln)
            else:
                yield from _zeros(ln, 0 if kind == "Zero" else int(kind[-2:], 16))
            pos = mo + ln
        if pos < self.size:
            yield from _zeros(self.size - pos)
