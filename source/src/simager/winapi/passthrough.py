"""SCSI / ATA pass-through for the rescue "enhanced read" mode.

Windows only accepts IOCTL_SCSI_PASS_THROUGH_DIRECT and IOCTL_ATA_PASS_THROUGH on a
handle opened with write access, so this is the one place (besides restore/automount/pmem)
that asks for GENERIC_WRITE on a disk.  Every command goes through :func:`check_scsi` /
:func:`check_ata` first: reads, identification, and SCT Error Recovery Control
"return current" / "set current (volatile)" only.  Anything else raises before it is sent.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import struct
from ctypes import byref, sizeof
from dataclasses import dataclass

from ..i18n import tr
from . import kernel as k

GENERIC_WRITE = 0x40000000
IOCTL_SCSI_PASS_THROUGH_DIRECT = 0x4D014
IOCTL_ATA_PASS_THROUGH = 0x4D02C
IOCTL_STORAGE_QUERY_PROPERTY = 0x2D1400
ERROR_INVALID_FUNCTION = 1
ERROR_NOT_SUPPORTED = 50
ERROR_INVALID_PARAMETER = 87

DATA_OUT, DATA_IN, DATA_NONE = 0, 1, 2
CHECK_CONDITION = 0x02

ATA_FLAGS_DRDY_REQUIRED = 0x01
ATA_FLAGS_DATA_IN = 0x02
ATA_FLAGS_DATA_OUT = 0x04

OP_INQUIRY, OP_READ_CAPACITY10, OP_READ10, OP_READ16, OP_SERVICE_IN16, OP_ATA16 = 0x12, 0x25, 0x28, 0x88, 0x9E, 0x85
SA_READ_CAPACITY16 = 0x10
ATA_IDENTIFY, ATA_SMART = 0xEC, 0xB0
SMART_READ_LOG, SMART_WRITE_LOG = 0xD5, 0xD6
SCT_LOG = 0xE0
SMART_MID, SMART_HIGH = 0x4F, 0xC2
SCT_ERC, SCT_SET_CURRENT, SCT_GET_CURRENT, SCT_READ_TIMER = 3, 1, 2, 1

SENSE_BASE = 0x20000000  # Win32 "customer" bit: never used by system error codes


class NotAllowed(PermissionError):
    pass


class SPTD(ctypes.Structure):
    _fields_ = [("Length", ctypes.c_ushort), ("ScsiStatus", ctypes.c_ubyte), ("PathId", ctypes.c_ubyte),
                ("TargetId", ctypes.c_ubyte), ("Lun", ctypes.c_ubyte), ("CdbLength", ctypes.c_ubyte),
                ("SenseInfoLength", ctypes.c_ubyte), ("DataIn", ctypes.c_ubyte),
                ("DataTransferLength", ctypes.c_ulong), ("TimeOutValue", ctypes.c_ulong),
                ("DataBuffer", ctypes.c_void_p), ("SenseInfoOffset", ctypes.c_ulong), ("Cdb", ctypes.c_ubyte * 16)]


class SPTDBuf(ctypes.Structure):
    _fields_ = [("spt", SPTD), ("Filler", ctypes.c_ulong), ("Sense", ctypes.c_ubyte * 32)]


class APTEx(ctypes.Structure):
    _fields_ = [("Length", ctypes.c_ushort), ("AtaFlags", ctypes.c_ushort), ("PathId", ctypes.c_ubyte),
                ("TargetId", ctypes.c_ubyte), ("Lun", ctypes.c_ubyte), ("ReservedAsUchar", ctypes.c_ubyte),
                ("DataTransferLength", ctypes.c_ulong), ("TimeOutValue", ctypes.c_ulong),
                ("ReservedAsUlong", ctypes.c_ulong), ("DataBufferOffset", ctypes.c_size_t),
                ("PreviousTaskFile", ctypes.c_ubyte * 8), ("CurrentTaskFile", ctypes.c_ubyte * 8)]


class APTExBuf(ctypes.Structure):
    _fields_ = [("apt", APTEx), ("Filler", ctypes.c_ulong), ("Data", ctypes.c_ubyte * 512)]


# -- what may be sent -------------------------------------------------------
def sct_payload_ok(data: bytes) -> bool:
    if len(data) != 512:
        return False
    action, function, selection = struct.unpack_from("<HHH", data, 0)
    return (action == SCT_ERC and function in (SCT_SET_CURRENT, SCT_GET_CURRENT) and selection == SCT_READ_TIMER
            and not any(data[8:]))


def check_ata(command: int, features: int, lba_low: int, direction: int, data_out: bytes | None = None) -> None:
    if command == ATA_IDENTIFY and direction == DATA_IN:
        return
    if command == ATA_SMART and lba_low == SCT_LOG:
        if features == SMART_READ_LOG and direction == DATA_IN:
            return
        if features == SMART_WRITE_LOG and direction == DATA_OUT and data_out is not None and sct_payload_ok(data_out):
            return
    raise NotAllowed(tr("許可していない ATA 命令のため送りません: command=0x{c:02X} features=0x{f:02X}",
                        c=command, f=features))


def check_scsi(cdb: bytes, direction: int, data_out: bytes | None = None) -> None:
    op = cdb[0]
    if op in (OP_READ10, OP_READ16, OP_READ_CAPACITY10, OP_INQUIRY) and direction in (DATA_IN, DATA_NONE):
        return
    if op == OP_SERVICE_IN16 and (cdb[1] & 0x1F) == SA_READ_CAPACITY16 and direction == DATA_IN:
        return
    if op == OP_ATA16:
        protocol = (cdb[1] >> 1) & 0x0F
        want = {4: DATA_IN, 5: DATA_OUT}.get(protocol)
        if want is not None and want == direction:
            check_ata(cdb[14], cdb[4], cdb[8], direction, data_out)
            return
    raise NotAllowed(tr("許可していない SCSI 命令のため送りません: opcode=0x{op:02X}", op=op))


# -- sense data ---------------------------------------------------------------
def parse_sense(sense: bytes) -> tuple[int, int, int] | None:
    if len(sense) < 4:
        return None
    rc = sense[0] & 0x7F
    if rc in (0x72, 0x73):
        return sense[1] & 0x0F, sense[2], sense[3]
    if rc in (0x70, 0x71) and len(sense) >= 14:
        return sense[2] & 0x0F, sense[12], sense[13]
    return None


def sense_code(key: int, asc: int, ascq: int) -> int:
    return SENSE_BASE | (key << 16) | (asc << 8) | ascq


def is_sense_code(code) -> bool:
    return isinstance(code, int) and (code & 0xF0000000) == SENSE_BASE


SENSE_KEYS = {0x0: tr("情報なし"), 0x1: tr("回復済みエラー"), 0x2: tr("準備できていない"), 0x3: tr("媒体エラー"),
              0x4: tr("ハードウェアエラー"), 0x5: tr("不正な要求"), 0x6: tr("状態の変化（リセット等）"),
              0xB: tr("命令の中断")}
ASC_NAMES = {(0x11, 0x00): tr("読み取りの訂正不能エラー"), (0x11, 0x04): tr("訂正不能エラー（自動再割り当て失敗）"),
             (0x14, 0x01): tr("レコードが見つからない"), (0x15, 0x01): tr("機械的な位置決めエラー"),
             (0x3A, 0x00): tr("媒体なし"), (0x29, 0x00): tr("電源投入・リセット"), (0x44, 0x00): tr("内部ターゲット障害"),
             (0x04, 0x00): tr("準備中"), (0x04, 0x01): tr("準備中（回転開始中）"), (0x00, 0x00): ""}


def describe(code: int) -> str:
    key, asc, ascq = (code >> 16) & 0x0F, (code >> 8) & 0xFF, code & 0xFF
    parts = [SENSE_KEYS.get(key, "")] + [ASC_NAMES.get((asc, ascq), "")]
    text = " / ".join(p for p in parts if p)
    return f"SCSI {key:02X}/{asc:02X}/{ascq:02X}" + (f" ({text})" if text else "")


def ata_return_registers(sense: bytes) -> dict | None:
    """ATA output registers from SAT sense data (descriptor 0x09, or fixed format with ASCQ 0x1D)."""
    if len(sense) < 8:
        return None
    rc = sense[0] & 0x7F
    if rc in (0x72, 0x73):
        pos, end = 8, min(len(sense), 8 + sense[7])
        while pos + 1 < end:
            dtype, dlen = sense[pos], sense[pos + 1]
            d = sense[pos:pos + 2 + dlen]
            if dtype == 0x09 and len(d) >= 14:
                return {"error": d[3], "count": d[5], "lba_low": d[7], "lba_mid": d[9], "lba_high": d[11],
                        "device": d[12], "status": d[13]}
            pos += 2 + dlen
        return None
    if rc in (0x70, 0x71) and len(sense) >= 14 and sense[12] == 0 and sense[13] == 0x1D and sense[4]:
        return {"error": sense[3], "status": sense[4], "device": sense[5], "count": sense[6],
                "lba_low": sense[9], "lba_mid": sense[10], "lba_high": sense[11]}
    return None


# -- commands -------------------------------------------------------------------
def read16(lba: int, blocks: int) -> bytes:
    return struct.pack(">BBQIBB", OP_READ16, 0, lba, blocks, 0, 0)


def read_capacity16() -> bytes:
    return struct.pack(">BBQIBB", OP_SERVICE_IN16, SA_READ_CAPACITY16, 0, 32, 0, 0)


def read_capacity10() -> bytes:
    return bytes([OP_READ_CAPACITY10] + [0] * 9)


def sat16(command: int, features: int, count: int, lba_low: int, lba_mid: int, lba_high: int, direction: int,
          need_regs: bool) -> bytes:
    protocol = {DATA_IN: 4, DATA_OUT: 5}.get(direction, 3)
    t_dir = 1 if direction == DATA_IN else 0
    t_length = 2 if direction in (DATA_IN, DATA_OUT) else 0
    cdb = bytearray(16)
    cdb[0] = OP_ATA16
    cdb[1] = protocol << 1
    cdb[2] = ((1 if need_regs else 0) << 5) | (t_dir << 3) | (1 << 2) | t_length
    cdb[4], cdb[6], cdb[8], cdb[10], cdb[12], cdb[14] = features, count, lba_low, lba_mid, lba_high, command
    return bytes(cdb)


@dataclass
class ScsiResult:
    err: int = 0
    status: int = 0
    sense: bytes = b""
    transferred: int = 0
    data: bytes = b""


@dataclass
class AtaResult:
    err: int = 0
    regs: dict | None = None
    data: bytes = b""
    message: str = ""

    @property
    def ok(self) -> bool:
        return not self.err and not self.message


def open_rw(path: str) -> int:
    h = k.CreateFileW(path, k.GENERIC_READ | GENERIC_WRITE, k.FILE_SHARE_READ | k.FILE_SHARE_WRITE, None,
                      k.OPEN_EXISTING, k.FILE_FLAG_OVERLAPPED, None)
    if h == k.INVALID_HANDLE_VALUE or h is None:
        raise k.last_error(f"CreateFileW(pass-through) {path}")
    return h


def adapter_limits(h: int) -> dict:
    q = struct.pack("<II4x", 1, 0)
    buf = k.ioctl(h, IOCTL_STORAGE_QUERY_PROPERTY, q, 64, grow=False)
    max_bytes, pages, align = struct.unpack_from("<III", buf, 8)
    return {"max_transfer": max_bytes, "max_pages": pages, "alignment_mask": align}


class Channel:
    """One device handle.  ``ata_mode`` is decided on first use: IOCTL_ATA_PASS_THROUGH, else SAT (ATA16)."""

    def __init__(self, handle: int, cancel=None):
        self.h = handle
        self.cancel = cancel
        self.ata_mode: str | None = None
        self._event = k.CreateEventW(None, True, False, None)
        self._ov = k.OVERLAPPED()

    def close(self) -> None:
        if self.h is not None:
            k.close(self.h)
            self.h = None
        if self._event:
            k.close(self._event)
            self._event = None

    def _ioctl(self, code: int, buf, size: int) -> int:
        k.ResetEvent(self._event)
        ov = self._ov
        ov.Internal = ov.InternalHigh = ov.Offset = ov.OffsetHigh = 0
        ov.hEvent = self._event
        got = wt.DWORD(0)
        if k.DeviceIoControl(self.h, code, byref(buf), size, byref(buf), size, byref(got), byref(ov)):
            return 0
        err = ctypes.get_last_error()
        if err != k.ERROR_IO_PENDING:
            return err
        while True:
            rc = k.WaitForSingleObject(self._event, 200)
            if rc == 0:
                ok = k.GetOverlappedResult(self.h, byref(ov), byref(got), True)
                return 0 if ok else ctypes.get_last_error()
            if rc == k.WAIT_TIMEOUT:
                if self.cancel is not None and self.cancel.is_set():
                    k.CancelIoEx(self.h, byref(ov))
                    k.GetOverlappedResult(self.h, byref(ov), byref(got), True)
                    return k.ERROR_OPERATION_ABORTED
                continue
            return ctypes.get_last_error() or 1

    def scsi(self, cdb: bytes, direction: int, length: int = 0, addr: int | None = None,
             timeout: int = 60, data_out: bytes | None = None) -> ScsiResult:
        check_scsi(cdb, direction, data_out)
        keep = None                 # page aligned: SCSI_PASS_THROUGH_DIRECT needs the adapter's AlignmentMask
        if direction == DATA_OUT:
            keep = k.AlignedBuffer(len(data_out))
            ctypes.memmove(keep.addr, data_out, len(data_out))
            addr, length = keep.addr, len(data_out)
        elif addr is None and length:
            keep = k.AlignedBuffer(length)
            addr = keep.addr
        b = SPTDBuf()
        b.spt.Length = sizeof(SPTD)
        b.spt.CdbLength = len(cdb)
        b.spt.SenseInfoLength = sizeof(b.Sense)
        b.spt.SenseInfoOffset = SPTDBuf.Sense.offset
        b.spt.DataIn = direction
        b.spt.DataTransferLength = length
        b.spt.TimeOutValue = max(1, int(timeout))
        b.spt.DataBuffer = addr
        for i, c in enumerate(cdb):
            b.spt.Cdb[i] = c
        err = self._ioctl(IOCTL_SCSI_PASS_THROUGH_DIRECT, b, sizeof(b))
        res = ScsiResult(err=err, status=b.spt.ScsiStatus, transferred=b.spt.DataTransferLength)
        if not err and b.spt.ScsiStatus == CHECK_CONDITION:
            res.sense = bytes(b.Sense)
        if keep is not None:
            if direction == DATA_IN:
                res.data = bytes(keep.view(min(res.transferred, length)))
            keep.free()
        return res

    def ata(self, command: int, features: int = 0, count: int = 0, lba_low: int = 0, lba_mid: int = 0,
            lba_high: int = 0, direction: int = DATA_NONE, data_out: bytes | None = None, need_regs: bool = False,
            timeout: int = 30) -> AtaResult:
        check_ata(command, features, lba_low, direction, data_out)
        if self.ata_mode != "sat":
            res = self._ata_ioctl(command, features, count, lba_low, lba_mid, lba_high, direction, data_out, timeout)
            if self.ata_mode == "ata" or res.err not in (ERROR_INVALID_FUNCTION, ERROR_NOT_SUPPORTED,
                                                         ERROR_INVALID_PARAMETER):
                if res.ok:
                    self.ata_mode = "ata"
                return res
        res = self._ata_sat(command, features, count, lba_low, lba_mid, lba_high, direction, data_out, need_regs,
                            timeout)
        if res.ok and self.ata_mode is None:
            self.ata_mode = "sat"
        return res

    def _ata_ioctl(self, command, features, count, lba_low, lba_mid, lba_high, direction, data_out, timeout):
        b = APTExBuf()
        b.apt.Length = sizeof(APTEx)
        b.apt.AtaFlags = ATA_FLAGS_DRDY_REQUIRED | {DATA_IN: ATA_FLAGS_DATA_IN, DATA_OUT: ATA_FLAGS_DATA_OUT}.get(
            direction, 0)
        b.apt.DataTransferLength = 512 if direction in (DATA_IN, DATA_OUT) else 0
        b.apt.TimeOutValue = max(1, int(timeout))
        b.apt.DataBufferOffset = APTExBuf.Data.offset
        for i, v in enumerate((features, count, lba_low, lba_mid, lba_high, 0, command)):
            b.apt.CurrentTaskFile[i] = v
        if direction == DATA_OUT:
            ctypes.memmove(b.Data, data_out, 512)
        err = self._ioctl(IOCTL_ATA_PASS_THROUGH, b, sizeof(b))
        if err:
            return AtaResult(err=err)
        tf = bytes(b.apt.CurrentTaskFile)
        regs = {"error": tf[0], "count": tf[1], "lba_low": tf[2], "lba_mid": tf[3], "lba_high": tf[4],
                "device": tf[5], "status": tf[6]}
        res = AtaResult(regs=regs, data=bytes(b.Data) if direction == DATA_IN else b"")
        if regs["status"] & 0x01:
            res.message = tr("ATA エラー（status=0x{s:02X} error=0x{e:02X}）", s=regs["status"], e=regs["error"])
        return res

    def _ata_sat(self, command, features, count, lba_low, lba_mid, lba_high, direction, data_out, need_regs, timeout):
        cdb = sat16(command, features, count, lba_low, lba_mid, lba_high, direction, need_regs)
        r = self.scsi(cdb, direction, 512 if direction == DATA_IN else 0, None, timeout, data_out)
        if r.err:
            return AtaResult(err=r.err)
        regs = ata_return_registers(r.sense) if r.sense else None
        res = AtaResult(regs=regs, data=r.data if direction == DATA_IN else b"")
        if r.status == CHECK_CONDITION:
            key = (parse_sense(r.sense) or (0xF, 0, 0))[0]
            status_ok = regs is not None and (regs["status"] & 0xC1) == 0x40
            if key not in (0, 1) and not (need_regs and status_ok):
                res.message = describe(sense_code(*parse_sense(r.sense))) if parse_sense(r.sense) else tr(
                    "SCSI のエラー（センスデータなし）")
        elif r.status:
            res.message = tr("SCSI 状態 0x{s:02X}", s=r.status)
        if need_regs and regs is None and not res.message:
            res.message = tr("ATA の出力レジスタが返されませんでした")
        return res
