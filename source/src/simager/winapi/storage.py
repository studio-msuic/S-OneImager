"""Storage IOCTL helpers (all FILE_ANY_ACCESS unless noted)."""
from __future__ import annotations

import hashlib
import struct
import uuid

from . import kernel as k

IOCTL_STORAGE_QUERY_PROPERTY = 0x2D1400
IOCTL_STORAGE_GET_DEVICE_NUMBER = 0x2D1080
IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS = 0x560000
IOCTL_DISK_GET_DRIVE_GEOMETRY_EX = 0x700A0
IOCTL_DISK_GET_DRIVE_LAYOUT_EX = 0x70050
IOCTL_DISK_GET_LENGTH_INFO = 0x7405C  # FILE_READ_ACCESS
IOCTL_DISK_IS_WRITABLE = 0x70024
IOCTL_DISK_GET_DISK_ATTRIBUTES = 0x700F0
IOCTL_DISK_GET_PARTITION_INFO_EX = 0x70048
FSCTL_ALLOW_EXTENDED_DASD_IO = 0x90083

StorageDeviceProperty = 0
StorageAdapterProperty = 1
StorageDeviceIdProperty = 2
StorageDeviceUniqueIdProperty = 3
StorageAccessAlignmentProperty = 6
StorageDeviceSeekPenaltyProperty = 7
PropertyStandardQuery = 0

BUS_TYPES = {
    0: "Unknown", 1: "SCSI", 2: "ATAPI", 3: "ATA", 4: "IEEE1394", 5: "SSA", 6: "FibreChannel",
    7: "USB", 8: "RAID", 9: "iSCSI", 10: "SAS", 11: "SATA", 12: "SD", 13: "MMC", 14: "Virtual",
    15: "FileBackedVirtual", 16: "Spaces", 17: "NVMe", 18: "SCM", 19: "UFS", 20: "NVMeoF",
}
# Buses whose backing medium may be remote or a file somewhere else.
INDIRECT_BUSES = {"iSCSI", "FibreChannel", "Virtual", "FileBackedVirtual", "Spaces", "NVMeoF", "Unknown"}


def _query(h: int, prop: int, out_size: int = 4096) -> bytes:
    q = struct.pack("<II4s", prop, PropertyStandardQuery, b"\0" * 4)
    return k.ioctl(h, IOCTL_STORAGE_QUERY_PROPERTY, q, out_size)


def _cstr(buf: bytes, off: int) -> str:
    if off == 0 or off >= len(buf):
        return ""
    end = buf.find(b"\0", off)
    raw = buf[off:end if end >= 0 else len(buf)]
    return raw.decode("ascii", "replace").strip()


def device_descriptor(h: int) -> dict:
    # STORAGE_DESCRIPTOR_HEADER first to learn the full size.
    hdr = _query(h, StorageDeviceProperty, 8)
    _, size = struct.unpack_from("<II", hdr)
    buf = _query(h, StorageDeviceProperty, max(size, 64))
    (_ver, _size, dev_type, dev_mod, removable, cmdq, vend_off, prod_off, rev_off, ser_off,
     bus, _raw_len) = struct.unpack_from("<IIBBBBIIIIII", buf)
    serial = _cstr(buf, ser_off) if ser_off not in (0, 0xFFFFFFFF) else ""
    return {
        "vendor": _cstr(buf, vend_off),
        "product": _cstr(buf, prod_off),
        "revision": _cstr(buf, rev_off),
        "serial": serial,
        "bus_type": BUS_TYPES.get(bus, f"Other({bus})"),
        "removable": bool(removable),
        "device_type": dev_type,
    }


def adapter_descriptor(h: int) -> dict:
    buf = _query(h, StorageAdapterProperty, 64)
    ver, size, max_xfer, max_pages, align_mask = struct.unpack_from("<IIIII", buf)
    return {"max_transfer_length": max_xfer, "max_physical_pages": max_pages,
            "alignment_mask": align_mask}


def access_alignment(h: int) -> dict:
    buf = _query(h, StorageAccessAlignmentProperty, 64)
    (_v, _s, bpcl, bpco, bpl, bpp, bpo) = struct.unpack_from("<IIIIIII", buf)
    return {"bytes_per_cache_line": bpcl, "logical_sector_size": bpl,
            "bytes_offset_for_cache_alignment": bpco, "physical_sector_size": bpp,
            "bytes_offset_for_sector_alignment": bpo}


def seek_penalty(h: int) -> bool | None:
    try:
        buf = _query(h, StorageDeviceSeekPenaltyProperty, 16)
    except OSError:
        return None
    return bool(buf[8])


def unique_id_digest(h: int) -> str:
    """SHA-256 of the STORAGE_DEVICE_UNIQUE_IDENTIFIER blob (vendor-stable identifiers)."""
    for prop in (StorageDeviceUniqueIdProperty, StorageDeviceIdProperty):
        try:
            buf = _query(h, prop, 4096)
        except OSError:
            continue
        if len(buf) >= 8:
            # Ignore header fields; hash the identifier payload only.
            return hashlib.sha256(buf[8:] if prop == StorageDeviceIdProperty else buf).hexdigest()
    return ""


def device_number(h: int) -> tuple[int, int, int]:
    buf = k.ioctl(h, IOCTL_STORAGE_GET_DEVICE_NUMBER, None, 12, grow=False)
    dev_type, number, part = struct.unpack_from("<IIi", buf)
    return dev_type, number, part


def geometry_ex(h: int) -> dict:
    buf = k.ioctl(h, IOCTL_DISK_GET_DRIVE_GEOMETRY_EX, None, 256)
    cyl, media, tpc, spt, bps, size = struct.unpack_from("<qIIIIq", buf)
    return {"cylinders": cyl, "media_type": media, "tracks_per_cylinder": tpc,
            "sectors_per_track": spt, "bytes_per_sector": bps, "disk_size": size}


def length_info(h: int) -> int:
    buf = k.ioctl(h, IOCTL_DISK_GET_LENGTH_INFO, None, 8, grow=False)
    return struct.unpack_from("<q", buf)[0]


def is_writable(h: int) -> bool | None:
    try:
        k.ioctl(h, IOCTL_DISK_IS_WRITABLE, None, 0, grow=False)
        return True
    except OSError as e:
        if getattr(e, "winerror", None) == 19:  # ERROR_WRITE_PROTECT
            return False
        return None


def disk_attributes(h: int) -> dict | None:
    try:
        buf = k.ioctl(h, IOCTL_DISK_GET_DISK_ATTRIBUTES, None, 24, grow=False)
    except OSError:
        return None
    _ver, _res, attrs = struct.unpack_from("<IIQ", buf)
    return {"offline": bool(attrs & 1), "read_only": bool(attrs & 2)}


PARTITION_STYLE = {0: "MBR", 1: "GPT", 2: "RAW"}


def _partition_entry(buf: bytes, off: int) -> dict:
    style, start, length, number, rewrite, is_service = struct.unpack_from("<I4xqqIBB", buf, off)
    e = {"style": PARTITION_STYLE.get(style, str(style)), "offset": start, "length": length,
         "number": number}
    u = off + 32
    if style == 0:
        mbr_type, boot_ind = buf[u], buf[u + 1]
        e.update({"mbr_type": f"0x{mbr_type:02X}", "bootable": bool(boot_ind)})
    elif style == 1:
        ptype = uuid.UUID(bytes_le=buf[u:u + 16])
        pid = uuid.UUID(bytes_le=buf[u + 16:u + 32])
        attrs = struct.unpack_from("<Q", buf, u + 32)[0]
        name = buf[u + 40:u + 40 + 72].decode("utf-16-le", "replace").split("\0")[0]
        e.update({"gpt_type": str(ptype), "gpt_id": str(pid), "gpt_attributes": attrs, "name": name})
    return e


def drive_layout(h: int) -> dict:
    buf = k.ioctl(h, IOCTL_DISK_GET_DRIVE_LAYOUT_EX, None, 8192)
    style, count = struct.unpack_from("<II", buf)
    info: dict = {"style": PARTITION_STYLE.get(style, str(style)), "partitions": []}
    if style == 0:
        info["mbr_signature"] = f"{struct.unpack_from('<I', buf, 8)[0]:08X}"
    elif style == 1:
        info["gpt_disk_id"] = str(uuid.UUID(bytes_le=buf[8:24]))
        info["gpt_usable_start"], info["gpt_usable_length"], info["gpt_max_partitions"] = \
            struct.unpack_from("<qqI", buf, 24)
    base = 48  # PartitionStyle(4)+Count(4)+union(40)
    entry_size = 144
    for i in range(count):
        e = _partition_entry(buf, base + i * entry_size)
        if e["length"] == 0 and e["style"] == "MBR" and e.get("mbr_type") == "0x00":
            continue
        info["partitions"].append(e)
    return info


def volume_disk_extents(h: int) -> list[dict]:
    buf = k.ioctl(h, IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS, None, 256)
    (n,) = struct.unpack_from("<I", buf)
    out = []
    for i in range(n):
        disk, start, length = struct.unpack_from("<I4xqq", buf, 8 + i * 24)
        out.append({"disk_number": disk, "offset": start, "length": length})
    return out


def partition_info(h: int) -> dict:
    buf = k.ioctl(h, IOCTL_DISK_GET_PARTITION_INFO_EX, None, 256)
    return _partition_entry(buf, 0)
