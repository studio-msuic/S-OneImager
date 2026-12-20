"""BitLocker FVE metadata, key derivation (clear key / recovery password / password / startup key) and
sector decryption, used to obtain the full volume encryption key (FVEK) and to check it against the volume.

``read(offset, size)`` always reads the raw (encrypted) volume: offset 0 is the first byte of the partition.
Key bytes are returned to the caller only; nothing here writes logs.
"""
from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass, field

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESCCM

SIGNATURE = b"-FVE-FS-"
TOGO_OEM = b"MSWIN4.1"
TOGO_GUID = bytes.fromhex("3BD66749292ED84A8399F6A339E3D001")   # 4967D63B-2E29-4AD8-8399-F6A339E3D001 (LE)
REFS_SIGNATURE = b"ReFS\x00\x00\x00\x00"
METHOD_NAMES = {0x8000: "AES-128-CBC + Diffuser", 0x8001: "AES-256-CBC + Diffuser", 0x8002: "AES-128-CBC",
                0x8003: "AES-256-CBC", 0x8004: "XTS-AES-128", 0x8005: "XTS-AES-256"}
SUPPORTED = (0x8002, 0x8003, 0x8004, 0x8005)
KEY_BYTES = {0x8002: 16, 0x8003: 32, 0x8004: 32, 0x8005: 64}
PROTECTION = {0x0000: "ClearKey", 0x0100: "TPM", 0x0200: "StartupKey", 0x0500: "TPMAndPIN",
              0x0800: "RecoveryPassword", 0x2000: "Password"}
ENTRY_VMK, ENTRY_FVEK = 0x0002, 0x0003
V_KEY, V_STRETCH, V_AESCCM, V_VMK, V_EXTERNAL = 0x0001, 0x0003, 0x0005, 0x0008, 0x0009
STRETCH_ROUNDS = 0x100000
FS_SIGNATURES = (b"NTFS    ", b"EXFAT   ", b"MSDOS5.0", b"FAT32   ", b"MSWIN4.1", b"ReFS\x00\x00\x00\x00")


class FveError(Exception):
    pass


@dataclass
class Entry:
    etype: int
    vtype: int
    data: bytes
    props: list = field(default_factory=list)


@dataclass
class Vmk:
    guid: str
    protection: int
    props: list

    @property
    def protection_text(self) -> str:
        return PROTECTION.get(self.protection, f"0x{self.protection:04x}")

    def find(self, vtype: int):
        return next((p for p in self.props if p.vtype == vtype), None)


@dataclass
class Metadata:
    offset: int
    version: int
    volume_size: int
    header_sectors: int
    header_offset: int
    block_offsets: tuple
    volume_guid: str
    method: int
    entries: list
    vmks: list
    fvek_entry: Entry | None
    sector_size: int = 512

    @property
    def method_text(self) -> str:
        return METHOD_NAMES.get(self.method, f"0x{self.method:04x}")


def guid_text(b: bytes) -> str:
    a, b2, c = struct.unpack_from("<IHH", b)
    return f"{{{a:08X}-{b2:04X}-{c:04X}-{b[8:10].hex().upper()}-{b[10:16].hex().upper()}}}"


def parse_entries(buf: bytes, start: int, end: int) -> list:
    out, pos = [], start
    while pos + 8 <= end:
        size, etype, vtype, _ver = struct.unpack_from("<HHHH", buf, pos)
        if size < 8 or pos + size > end:
            break
        data = bytes(buf[pos + 8:pos + size])
        e = Entry(etype, vtype, data)
        if vtype == V_VMK and len(data) >= 28:
            e.props = parse_entries(data, 28, len(data))
        elif vtype == V_STRETCH and len(data) >= 20:
            e.props = parse_entries(data, 20, len(data))
        elif vtype == V_EXTERNAL and len(data) >= 24:
            e.props = parse_entries(data, 24, len(data))
        out.append(e)
        pos += size
    return out


def _metadata_block(read, offset: int) -> Metadata:
    head = read(offset, 112)
    if len(head) < 112 or head[:8] != SIGNATURE:
        raise FveError("no FVE metadata block")
    version = struct.unpack_from("<H", head, 10)[0]
    if version != 2:
        raise FveError(f"unsupported FVE metadata version {version}")
    volume_size, = struct.unpack_from("<Q", head, 16)
    header_sectors, = struct.unpack_from("<I", head, 28)
    blocks = struct.unpack_from("<QQQ", head, 32)
    header_offset, = struct.unpack_from("<Q", head, 56)
    size, = struct.unpack_from("<I", head, 64)
    if size < 48 or size > 1 << 20:
        raise FveError("bad FVE metadata size")
    buf = read(offset + 64, size)
    method, = struct.unpack_from("<H", buf, 36)
    entries = parse_entries(buf, 48, len(buf))
    vmks = [Vmk(guid_text(e.data[:16]), struct.unpack_from("<H", e.data, 26)[0], e.props)
            for e in entries if e.etype == ENTRY_VMK and e.vtype == V_VMK]
    fvek = next((e for e in entries if e.etype == ENTRY_FVEK and e.vtype == V_AESCCM), None)
    return Metadata(offset, version, volume_size, header_sectors, header_offset, blocks, guid_text(buf[16:32]),
                    method, entries, vmks, fvek)


def is_header(vh: bytes) -> bool:
    """A BitLocker volume header: -FVE-FS- (Windows 7 and later), or BitLocker To Go (a FAT32-looking boot sector
    named MSWIN4.1 that carries the BitLocker GUID)."""
    return vh[3:11] == SIGNATURE or (vh[3:11] == TOGO_OEM and TOGO_GUID in vh[:512])


def metadata_offsets(vh: bytes) -> tuple[int, int, int]:
    """The three FVE metadata block offsets.  They follow the BitLocker GUID: at 0xB0 on a -FVE-FS- header, and after
    the GUID inside the boot code area on a BitLocker To Go header."""
    if vh[3:11] == SIGNATURE:
        return struct.unpack_from("<QQQ", vh, 0xB0)
    if vh[3:11] == TOGO_OEM:
        i = vh.find(TOGO_GUID, 0x40, 512)
        if i >= 0 and i + 16 + 24 <= len(vh):
            return struct.unpack_from("<QQQ", vh, i + 16)
    raise FveError("no BitLocker volume header (-FVE-FS- / BitLocker To Go)")


def read_metadata(read) -> Metadata:
    vh = read(0, 512)
    offsets = metadata_offsets(vh)
    sector_size = struct.unpack_from("<H", vh, 11)[0] or 512
    errors = []
    for off in offsets:
        if not off:
            continue
        try:
            md = _metadata_block(read, off)
            md.sector_size = sector_size
            return md
        except (FveError, struct.error, ValueError) as e:
            errors.append(f"0x{off:x}: {e}")
    raise FveError("no readable FVE metadata block (" + "; ".join(errors) + ")")


# ---------------------------------------------------------------- key derivation
def ccm_decrypt(key: bytes, entry: Entry) -> bytes:
    d = entry.data
    if len(d) < 12 + 16:
        raise FveError("AES-CCM entry too short")
    nonce, tag, ct = d[:12], d[12:28], d[28:]
    try:
        return AESCCM(key, tag_length=16).decrypt(nonce, ct + tag, None)
    except Exception as e:
        raise FveError(f"AES-CCM: {type(e).__name__}") from None


def _key_from_plain(plain: bytes) -> tuple[int, bytes]:
    size, _etype, vtype, _ver = struct.unpack_from("<HHHH", plain)
    if vtype != V_KEY or size > len(plain) or size < 12:
        raise FveError("decrypted data is not a key")
    method, = struct.unpack_from("<I", plain, 8)
    return method & 0xFFFF, bytes(plain[12:size])


def stretch(initial: bytes, salt: bytes) -> bytes:
    last = b"\0" * 32
    sha = hashlib.sha256
    pack = struct.Struct("<Q").pack
    mid = initial + salt
    for i in range(STRETCH_ROUNDS):
        last = sha(last + mid + pack(i)).digest()
    return last


def recovery_password_key(password: str, salt: bytes) -> bytes:
    groups = password.strip().split("-")
    if len(groups) != 8 or not all(len(g) == 6 and g.isdigit() and int(g) % 11 == 0 and int(g) // 11 < 65536
                                   for g in groups):
        raise FveError("not a valid recovery password")
    raw = b"".join(struct.pack("<H", int(g) // 11) for g in groups)
    return stretch(hashlib.sha256(raw).digest(), salt)


def user_password_key(password: str, salt: bytes) -> bytes:
    return stretch(hashlib.sha256(hashlib.sha256(password.encode("utf-16-le")).digest()).digest(), salt)


def _stretched_vmk(vmk: Vmk, derive) -> bytes:
    st = vmk.find(V_STRETCH)
    ccm = vmk.find(V_AESCCM)
    if st is None or ccm is None:
        raise FveError("protector has no stretch key")
    return _key_from_plain(ccm_decrypt(derive(st.data[4:20]), ccm))[1]


def vmk_from_clear_key(md: Metadata) -> bytes:
    for vmk in md.vmks:
        if vmk.protection == 0x0000:
            key, ccm = vmk.find(V_KEY), vmk.find(V_AESCCM)
            if key is None or ccm is None:
                continue
            return _key_from_plain(ccm_decrypt(key.data[4:], ccm))[1]
    raise FveError("no clear key protector")


def vmk_from_recovery_password(md: Metadata, password: str) -> bytes:
    last = None
    for vmk in md.vmks:
        if vmk.protection == 0x0800:
            try:
                return _stretched_vmk(vmk, lambda salt: recovery_password_key(password, salt))
            except FveError as e:
                last = e
    raise last or FveError("no recovery password protector")


def vmk_from_password(md: Metadata, password: str) -> bytes:
    last = None
    for vmk in md.vmks:
        if vmk.protection == 0x2000:
            try:
                return _stretched_vmk(vmk, lambda salt: user_password_key(password, salt))
            except FveError as e:
                last = e
    raise last or FveError("no password protector")


def bek_key(bek: bytes) -> tuple[str, bytes]:
    """(key protector GUID, 32-byte external key) from a .BEK startup key file."""
    if len(bek) < 48:
        raise FveError("BEK file too short")
    size, = struct.unpack_from("<I", bek, 0)
    for e in parse_entries(bek, 48, min(len(bek), size or len(bek))):
        if e.vtype == V_EXTERNAL:
            key = next((p for p in e.props if p.vtype == V_KEY), None)
            if key is not None:
                return guid_text(e.data[:16]), key.data[4:]
    raise FveError("no external key in BEK file")


def vmk_from_bek(md: Metadata, bek: bytes) -> bytes:
    guid, key = bek_key(bek)
    for vmk in md.vmks:
        if vmk.protection == 0x0200 and vmk.guid == guid:
            ccm = vmk.find(V_AESCCM)
            if ccm is not None:
                return _key_from_plain(ccm_decrypt(key, ccm))[1]
    raise FveError("no startup key protector for this BEK file")


def fvek_from_vmk(md: Metadata, vmk: bytes) -> tuple[int, bytes]:
    if md.fvek_entry is None:
        raise FveError("no FVEK entry")
    method, key = _key_from_plain(ccm_decrypt(vmk, md.fvek_entry))
    return method, key


# ---------------------------------------------------------------- sectors
def _xts_key(method: int, fvek: bytes) -> bytes:
    n = KEY_BYTES[method]
    if len(fvek) < n:
        raise FveError("FVEK too short for the method")
    return fvek[:n]


def decrypt(method: int, fvek: bytes, offset: int, data: bytes, sector_size: int = 512) -> bytes:
    """Decrypt whole sectors that start at volume byte ``offset``."""
    if method not in SUPPORTED:
        raise FveError(f"unsupported encryption method {METHOD_NAMES.get(method, hex(method))}")
    out = bytearray()
    if method in (0x8004, 0x8005):
        key = _xts_key(method, fvek)
        for i in range(0, len(data), sector_size):
            tweak = ((offset + i) // sector_size).to_bytes(16, "little")
            d = Cipher(algorithms.AES(key), modes.XTS(tweak)).decryptor()
            out += d.update(data[i:i + sector_size]) + d.finalize()
        return bytes(out)
    key = fvek[:KEY_BYTES[method]]
    ecb = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    for i in range(0, len(data), sector_size):
        iv = ecb.update((offset + i).to_bytes(16, "little"))
        d = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        out += d.update(data[i:i + sector_size]) + d.finalize()
    return bytes(out)


def boot_sector(read, md: Metadata, method: int, fvek: bytes) -> bytes:
    raw = read(md.header_offset, md.sector_size)
    return decrypt(method, fvek, md.header_offset, raw, md.sector_size)


def boot_sector_ok(sector: bytes) -> bool:
    """The decrypted first sector is a file system boot sector.  ReFS has no 0x55AA end marker."""
    if sector[3:11] not in FS_SIGNATURES:
        return False
    return sector[3:11] == REFS_SIGNATURE or sector[510:512] == b"\x55\xaa"


def fvek_file_bytes(method: int, fvek: bytes) -> bytes:
    """dislocker's FVEK file: 2-byte encryption method then the key padded to 64 bytes."""
    return struct.pack("<H", method) + fvek[:64].ljust(64, b"\0")


def unlock(read, *, recovery_passwords=(), passwords=(), bek_files=()) -> dict:
    """Try every available key source.  Result: metadata, per-source outcome, and the first FVEK that decrypts
    the relocated boot sector to a file system header."""
    md = read_metadata(read)
    tried, found = [], None
    sources = [("ClearKey", lambda: vmk_from_clear_key(md))]
    sources += [("RecoveryPassword", (lambda p: lambda: vmk_from_recovery_password(md, p))(p)) for p in recovery_passwords]
    sources += [("Password", (lambda p: lambda: vmk_from_password(md, p))(p)) for p in passwords]
    sources += [("StartupKey", (lambda b: lambda: vmk_from_bek(md, b))(b)) for b in bek_files]
    for name, fn in sources:
        if name == "ClearKey" and not any(v.protection == 0 for v in md.vmks):
            continue
        try:
            method, fvek = fvek_from_vmk(md, fn())
            ok = boot_sector_ok(boot_sector(read, md, method, fvek))
            tried.append({"source": name, "ok": ok, "error": "" if ok else "boot sector check failed"})
            if ok and found is None:
                found = {"source": name, "method": method, "fvek": fvek}
        except FveError as e:
            tried.append({"source": name, "ok": False, "error": str(e)})
    return {"metadata": md, "tried": tried, "found": found}
