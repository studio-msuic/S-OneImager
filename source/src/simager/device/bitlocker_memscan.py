"""Find AES key schedules in a memory image and pick the ones that decrypt a BitLocker volume.

The search does not depend on Windows pool tags: an expanded AES-128/256 key schedule has round keys whose last
three words are the XOR of the previous round key and the word before them, which is checked for a run of round
keys at once over whole buffers, then confirmed by a full key expansion.  Candidates are only accepted after they
decrypt the volume's relocated boot sector (``bitlocker_fve.boot_sector_ok``).
"""
from __future__ import annotations

import os
import re

from . import bitlocker_fve as F

_SBOX = bytes.fromhex(
    "637c777bf26b6fc53001672bfed7ab76ca82c97dfa5947f0add4a2af9ca472c0b7fd9326363ff7cc34a5e5f171d8311504c723c31896059a"
    "071280e2eb27b27509832c1a1b6e5aa0523bd6b329e32f8453d100ed20fcb15b6acbbe394a4c58cfd0efaafb434d338545f9027f503c9fa8"
    "51a3408f929d38f5bcb6da2110fff3d2cd0c13ec5f974417c4a77e3d645d197360814fdc222a908846eeb814de5e0bdbe0323a0a4906245c"
    "c2d3ac629195e479e7c8376d8dd54ea96c56f4ea657aae08ba78252e1ca6b4c6e8dd741f4bbd8b8a703eb5664803f60e613557b986c11d9e"
    "e1f8981169d98e949b1e87e9ce5528df8ca1890dbfe6426841992d0fb054bb16")
_RCON = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)
CHUNK = 16 << 20
OVERLAP = 256
_Z12, _Z4 = bytes(12), bytes(4)
_NONZERO = re.compile(rb"[^\x00]")


def expand(key: bytes) -> bytes:
    nk = len(key) // 4
    rounds = {4: 10, 8: 14}[nk]
    w = [key[i:i + 4] for i in range(0, len(key), 4)]
    for i in range(nk, 4 * (rounds + 1)):
        t = w[i - 1]
        if i % nk == 0:
            t = bytes((_SBOX[t[1]] ^ _RCON[i // nk - 1], _SBOX[t[2]], _SBOX[t[3]], _SBOX[t[0]]))
        elif nk == 8 and i % nk == 4:
            t = bytes(_SBOX[b] for b in t)
        w.append(bytes(a ^ b for a, b in zip(w[i - nk], t)))
    return b"".join(w)


def _chain(w, o: int, blocks: int) -> bool:
    for r in range(blocks):
        q = o + 16 * r
        if w[q:q + 12] != _Z12 or (r < blocks - 1 and w[q + 12:q + 16] == _Z4):
            return False
    return True


def keys_in(buf: bytes) -> set[bytes]:
    """AES-128 and AES-256 keys whose full encryption key schedule is in ``buf``."""
    found: set[bytes] = set()
    a = int.from_bytes(buf, "little")
    for dist, size, total, blocks in ((16, 16, 176, 10), (32, 32, 240, 13)):
        if len(buf) < total:
            continue
        n = len(buf) - dist - 4
        w = ((a >> 32) ^ (a >> (8 * dist)) ^ (a >> (8 * (dist + 4)))).to_bytes(len(buf) - 4, "little")[:n]
        end, pos = len(w) - 16 * blocks, 0
        while True:
            i = w.find(_Z12, pos)
            if i < 0 or i > end:
                break
            m = _NONZERO.search(w, i + 12)
            j = m.start() if m else len(w)
            for o in range(max(i, j - 15), min(j - 11, end + 1)):
                if _chain(w, o, blocks):
                    key = buf[o:o + size]
                    if key.count(0) < size and buf[o:o + total] == expand(key):
                        found.add(bytes(key))
            pos = j
    return found


def scan_ranges(read, runs, progress=None, cancelled=lambda: False) -> list[bytes]:
    """Keys in the ranges ``runs`` (start, length), read with ``read(offset, n)``, in the order they were first found."""
    order: dict[bytes, None] = {}
    total = sum(n for _s, n in runs)
    done = 0
    for start, length in runs:
        pos = 0
        while pos < length and not cancelled():
            back = min(pos, OVERLAP)
            n = min(CHUNK, length - pos)
            buf = read(start + pos - back, n + back)
            if not buf:
                break
            for k_ in sorted(keys_in(buf)):
                order.setdefault(k_, None)
            pos += n
            done += n
            if progress:
                progress(done, total, len(order))
    return list(order)


def scan_file(path: str, progress=None, cancelled=lambda: False) -> list[bytes]:
    """Keys in the order they were first found."""
    with open(path, "rb", buffering=0) as f:
        def read(off, n):
            f.seek(off)
            return f.read(n)
        return scan_ranges(read, [(0, os.path.getsize(path))], progress, cancelled)


def fvek_candidates(method: int, keys: list[bytes]):
    """(method, fvek) pairs to try for the volume's encryption method."""
    if method == 0x8004:
        k16 = [k_ for k_ in keys if len(k_) == 16]
        for a in k16:
            for b in k16:
                if a != b:
                    yield a + b
    elif method == 0x8005:
        k32 = [k_ for k_ in keys if len(k_) == 32]
        for a in k32:
            for b in k32:
                if a != b:
                    yield a + b
    elif method == 0x8002:
        yield from (k_ for k_ in keys if len(k_) == 16)
    elif method == 0x8003:
        yield from (k_ for k_ in keys if len(k_) == 32)


def find_fvek(read, md: F.Metadata, keys: list[bytes], limit: int = 2_000_000, cancelled=lambda: False):
    """The FVEK among ``keys`` that decrypts the relocated boot sector, or None.  ``limit`` bounds the pairs tried."""
    if md.method not in F.SUPPORTED:
        return None
    raw = read(md.header_offset, md.sector_size)
    for i, fvek in enumerate(fvek_candidates(md.method, keys)):
        if i >= limit or (i % 4096 == 0 and cancelled()):
            return None
        if F.boot_sector_ok(F.decrypt(md.method, fvek, md.header_offset, raw, md.sector_size)):
            return fvek
    return None
