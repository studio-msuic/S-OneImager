"""AFF4-L (AFF4 Logical, version 1.1) container writer and a small reader.

Layout follows pyaff4's WritableLogicalImageContainer (the reference
implementation of the AFF4-L paper, "Version 1.1" as listed by Intella):

  container.description   volume URN (first member)
  version.txt             major=1 / minor=1 / tool=...
  <path fragment>         content of a file up to 1 MiB (aff4:ZipSegment, deflate or stored)
  <path fragment>/00000000, /00000000.index, ...
                          content of a larger file (aff4:ImageStream bevies)
  information.turtle      RDF for every aff4:FileImage and the aff4:CaseNotes (last member)

The image URN of a file is ``<volume URN>/<escaped original path>`` and the
member name is the same fragment with ``%20`` turned back into spaces
(pyaff4.escaping).  Only properties from the AFF4 lexicon are written; Windows
owner/ACL/attributes etc. go to the external manifest.
"""
from __future__ import annotations

import datetime
import os
import re
import struct
import threading
import uuid
import zlib

from .aff4 import COMPRESSION_URI, INDEX_ENTRY, URI_TO_METHOD, ZipVolume, _compressor, _decompressor, _lit, _now
from ...winapi.fileinfo import long_path
from .base import OutputSet

SEGMENT_MAX = 1 << 20
FORBIDDEN = set("<>\\^`{|}")
RESERVED = {"information.turtle", "version.txt", "container.description"}
HASH_TYPES = {"md5": "MD5", "sha1": "SHA1", "sha256": "SHA256"}
CASE_PREDICATES = (("case_number", "caseNumber"), ("evidence_number", "evidenceNumber"), ("examiner", "examiner"),
                   ("description", "caseDescription"), ("notes", "notes"))


def path_fragment(path: str) -> str:
    """pyaff4.escaping.arnPathFragment_from_path for Windows paths."""
    out = []
    if path.startswith("\\\\.\\"):
        out.append(".")
        path = path[3:]
    for c in path:
        o = ord(c)
        if o <= 0x1F:
            out.append("%%%02x" % o)
        elif c == "\\":
            out.append("/")
        elif c == " ":
            out.append("%20")
        elif c == '"':
            out.append("%22")
        elif c == "%":
            out.append("%25")
        elif c in FORBIDDEN:
            out.append("%%%02x" % o)
        elif 0xD800 <= o <= 0xDFFF:           # unpaired surrogate (invalid UTF-16 name on NTFS)
            out.append("".join("%%%02X" % x for x in c.encode("utf-8", "surrogatepass")))
        else:
            out.append(c)
    s = "".join(out)
    if s.startswith("//"):
        return s[2:]                      # UNC: server/share/...
    if s.startswith("/") or s.startswith("."):
        return s
    return "/" + s                        # C:/... -> /C:/...


def member_for(fragment: str) -> str:
    name = fragment[1:] if fragment.startswith("/") else fragment
    return name.replace("%20", " ")


def xsd_time(iso: str | None) -> str | None:
    return f'"{iso}"^^xsd:dateTime' if iso else None


class Aff4LWriter:
    """Single-volume AFF4-L writer.  All zip operations run on the caller's (writer) thread."""

    def __init__(self, path: str, compression: str = "deflate", level: int = 1, chunk_size: int = 32768,
                 chunks_per_segment: int = 1024, tool: str = "S-Imager"):
        self.path = path
        self.method = compression
        self.level = level
        self.chunk_size = chunk_size
        self.cps = chunks_per_segment
        self.tool = tool
        self.compress = _compressor(compression, level) if compression != "none" else None
        self.outputs = OutputSet()
        self.vol_urn = f"aff4://{uuid.uuid4()}"
        self.records: list[str] = []
        self.used: set[str] = set()
        self._name_lock = threading.Lock()
        self.bytes_out = 0
        self.zv: ZipVolume | None = None
        self.created = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    # ------------------------------------------------------------------ naming
    def image_urn(self, original_path: str) -> tuple[str, str]:
        """(image URN, member base name).  A name that would collide (case variants in a
        case-sensitive folder, reserved names) gets a ``~N`` suffix; originalFileName keeps the real path."""
        base = path_fragment(original_path)
        frag, n = base, 1
        with self._name_lock:
            while member_for(frag) in RESERVED or member_for(frag).lower() in self.used:
                n += 1
                frag = f"{base}~{n}"
            member = member_for(frag)
            self.used.add(member.lower())
        return f"{self.vol_urn}{frag}" if frag.startswith("/") else f"{self.vol_urn}/{frag}", member

    # ------------------------------------------------------------------ layout
    def open(self) -> None:
        f = self.outputs.create(self.path)
        self.zv = ZipVolume(f)
        self.zv.add("container.description", self.vol_urn.encode())
        self.zv.add("version.txt", f"major=1\nminor=1\ntool={self.tool}\n".encode())

    def write_member(self, name: str, payload, method: int, crc: int, usize: int) -> int:
        n = self.zv.add_prepared(name, payload, method, crc, usize)
        self.bytes_out += n
        return n

    # segment payload (worker thread): deflate when it helps, like pyaff4 (ZIP_DEFLATE)
    def segment_payload(self, data: bytes) -> tuple[bytes, int, int]:
        crc = zlib.crc32(data)
        if self.method != "none" and data:
            co = zlib.compressobj(self.level, zlib.DEFLATED, -15)
            z = co.compress(data) + co.flush()
            if len(z) < len(data):
                return z, 8, crc
        return bytes(data), 0, crc

    # chunk compression (compression workers): list of chunk payloads
    def compress_chunks(self, data) -> list[bytes]:
        cs = self.chunk_size
        out = []
        for off in range(0, len(data), cs):
            c = bytes(data[off:off + cs])
            if len(c) < cs:
                c += bytes(cs - len(c))
            if self.compress is not None:
                z = self.compress(c)
                if len(z) < cs:
                    out.append(z)
                    continue
            out.append(c)
        return out

    def bevy_members(self, member: str, number: int, chunks: list[bytes]) -> list[tuple[str, bytes]]:
        pos, idx = 0, []
        for c in chunks:
            idx.append(INDEX_ENTRY.pack(pos, len(c)))
            pos += len(c)
        return [(f"{member}/{number:08d}", b"".join(chunks)), (f"{member}/{number:08d}.index", b"".join(idx))]

    def add_record(self, urn: str, rec: dict, stream: bool) -> None:
        types = "aff4:FileImage , aff4:Image , " + ("aff4:ImageStream" if stream else "aff4:ZipSegment")
        L = [f"<{urn}>", f"        a {types} ;"]
        for key, pred in (("created", "birthTime"), ("modified", "lastWritten"), ("accessed", "lastAccessed"),
                          ("changed", "recordChanged")):
            v = xsd_time(rec.get(key))
            if v:
                L.append(f"        aff4:{pred} {v} ;")
        hs = [f'"{v}"^^aff4:{HASH_TYPES[n]}' for n, v in (rec.get("hashes") or {}).items() if n in HASH_TYPES]
        if hs:
            L.append("        aff4:hash " + " , ".join(hs) + " ;")
        name = rec["original_path"].encode("utf-8", "replace").decode("utf-8")
        L.append(f"        aff4:originalFileName {_lit(name)}^^xsd:string ;")
        if stream:
            L += [f'        aff4:chunkSize "{self.chunk_size}"^^xsd:int ;',
                  f'        aff4:chunksInSegment "{self.cps}"^^xsd:int ;',
                  f"        aff4:compressionMethod <{COMPRESSION_URI[self.method]}> ;"]
        L += [f'        aff4:size "{rec["size"]}"^^xsd:long ;', f"        aff4:stored <{self.vol_urn}> ."]
        self.records.append("\n".join(L))

    def _case_notes(self, notes: dict | None) -> list[str]:
        L = [f"        aff4:{pred} {_lit(notes[key])} ;" for key, pred in CASE_PREDICATES if (notes or {}).get(key)]
        if not L:
            return []
        now = _now()
        return ["\n".join([f"<aff4://{uuid.uuid4()}>", "        a aff4:CaseNotes ;"] + L +
                          [f"        aff4:stored <{self.vol_urn}> ;", f"        aff4:target <{self.vol_urn}> ;",
                           f'        aff4:timestamp "{now}"^^xsd:dateTime .'])]

    def finalize(self, notes: dict | None = None) -> None:
        head = ["@prefix rdf:   <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
                "@prefix xsd:   <http://www.w3.org/2001/XMLSchema#> .",
                "@prefix aff4:  <http://aff4.org/Schema#> .", "",
                f"<{self.vol_urn}>", "        a aff4:ZipVolume ;",
                f'        aff4:creationTime "{self.created}"^^xsd:dateTime ;',
                "        aff4:interface aff4:Volume ;",
                f"        aff4:stored {_lit(os.path.basename(self.path))} .", ""]
        blocks = list(self.records) + self._case_notes(notes)
        text = "\n".join(head) + "\n" + "\n\n".join(blocks) + "\n"
        self.zv.add("information.turtle", text.encode("utf-8"))
        self.zv.close(self.vol_urn.encode())
        os.fsync(self.zv.f.fileno())
        self.zv.f.close()

    def abort(self) -> None:
        self.outputs.close_all()

    def commit(self) -> list[str]:
        return self.outputs.commit()


# ---------------------------------------------------------------------------- reader (own implementation)
CACHE_BYTES = 64 << 20


class Aff4LReader:
    """Reads what :class:`Aff4LWriter` produces.  Used for the local re-read; the
    independent check uses pyaff4 (see verification.aff4l_verify)."""

    def __init__(self, path: str):
        import zipfile
        self.path = path
        self.z = zipfile.ZipFile(long_path(path))
        self._f = None
        self._lock = threading.Lock()
        self._offsets: dict[str, int] = {}
        self._cache: dict = {}
        self._cached_bytes = 0
        self.vol_urn = self.z.read("container.description").decode().strip()
        ttl = self.z.read("information.turtle").decode("utf-8")
        self.images: dict[str, dict] = {}
        for block in ttl.split("\n\n"):
            m = re.match(r"<([^>]+)>\s+a aff4:FileImage", block)
            if not m:
                continue
            urn = m.group(1)
            rec = {"urn": urn, "stream": "aff4:ImageStream" in block.split(";", 1)[0]}
            rec["size"] = int(re.search(r'aff4:size "(\d+)"', block).group(1))
            nm = re.search(r'aff4:originalFileName "((?:[^"\\]|\\.)*)"', block)
            rec["original_path"] = re.sub(r"\\(.)", lambda x: {"n": "\n", "r": "\r"}.get(x.group(1), x.group(1)),
                                          nm.group(1))
            rec["hashes"] = {t.lower(): v for v, t in re.findall(r'"([0-9a-f]+)"\^\^aff4:(MD5|SHA1|SHA256)', block)}
            for key, pred in (("created", "birthTime"), ("modified", "lastWritten"), ("accessed", "lastAccessed")):
                t = re.search(rf'aff4:{pred} "([^"]+)"\^\^xsd:dateTime', block)
                rec[key] = t.group(1) if t else None
            if rec["stream"]:
                rec["chunk"] = int(re.search(r'chunkSize "(\d+)"', block).group(1))
                rec["cps"] = int(re.search(r'chunksInSegment "(\d+)"', block).group(1))
                rec["method"] = URI_TO_METHOD[re.search(r"compressionMethod <([^>]+)>", block).group(1)]
            self.images[rec["original_path"]] = rec

    def member(self, urn: str) -> str:
        if urn.startswith(self.vol_urn):
            return member_for(urn[len(self.vol_urn):])
        return urn.replace(":", "%3A").replace("/", "%2F", 2)

    def iter_content(self, rec: dict, block: int = 1 << 20):
        name = self.member(rec["urn"])
        if not rec["stream"]:
            with self.z.open(name) as f:
                while True:
                    b = f.read(block)
                    if not b:
                        return
                    yield b
        cs, left, bevy = rec["chunk"], rec["size"], 0
        dec = _decompressor(rec["method"], cs)
        while left > 0:
            data = self.z.read(f"{name}/{bevy:08d}")
            idx = self.z.read(f"{name}/{bevy:08d}.index")
            for i in range(len(idx) // INDEX_ENTRY.size):
                o, n = INDEX_ENTRY.unpack_from(idx, i * INDEX_ENTRY.size)
                raw = data[o:o + n]
                chunk = raw if n == cs else dec(raw)
                take = min(cs, left)
                yield chunk[:take]
                left -= take
                if left <= 0:
                    return
            bevy += 1

    def read_at(self, rec: dict, off: int, n: int) -> bytes:
        """Random access into one file of the container (the content view: text, hex, images)."""
        n = min(n, rec["size"] - off)
        if n <= 0 or off < 0:
            return b""
        name = self.member(rec["urn"])
        if not rec["stream"]:
            data = self._cached(("seg", name), lambda: self.z.read(name))
            return data[off:off + n]
        cs, out, pos = rec["chunk"], bytearray(), off
        while len(out) < n:
            i = pos // cs
            part = self._chunk(rec, name, i)[pos - i * cs:pos - i * cs + n - len(out)]
            if not part:
                break
            out += part
            pos += len(part)
        return bytes(out)

    def _chunk(self, rec: dict, name: str, i: int) -> bytes:
        def load():
            bevy, k = divmod(i, rec["cps"])
            idx = self._cached(("idx", name, bevy), lambda: self.z.read(f"{name}/{bevy:08d}.index"))
            o, ln = INDEX_ENTRY.unpack_from(idx, k * INDEX_ENTRY.size)
            raw = self._raw(f"{name}/{bevy:08d}", o, ln)
            return raw if ln == rec["chunk"] else _decompressor(rec["method"], rec["chunk"])(raw)
        return self._cached(("chunk", name, i), load)

    def _raw(self, member: str, off: int, n: int) -> bytes:
        info = self.z.getinfo(member)
        if info.compress_type != 0:
            return self._cached(("member", member), lambda: self.z.read(member))[off:off + n]
        with self._lock:
            if self._f is None:
                self._f = open(long_path(self.path), "rb")
            base = self._offsets.get(member)
            if base is None:
                self._f.seek(info.header_offset)
                fn_len, extra_len = struct.unpack("<HH", self._f.read(30)[26:30])
                base = self._offsets[member] = info.header_offset + 30 + fn_len + extra_len
            self._f.seek(base + off)
            return self._f.read(n)

    def _cached(self, key, load):
        with self._lock:
            hit = self._cache.get(key)
        if hit is not None:
            return hit
        value = load()
        with self._lock:
            while self._cache and self._cached_bytes + len(value) > CACHE_BYTES:
                self._cached_bytes -= len(self._cache.pop(next(iter(self._cache))))
            if key not in self._cache and len(value) <= CACHE_BYTES:
                self._cache[key] = value
                self._cached_bytes += len(value)
        return value

    def close(self) -> None:
        with self._lock:
            if self._f is not None:
                self._f.close()
                self._f = None
        self.z.close()
