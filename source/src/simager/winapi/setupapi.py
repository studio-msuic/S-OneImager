"""Disk device-interface enumeration (GUID_DEVINTERFACE_DISK) via SetupAPI."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import uuid
from ctypes import POINTER, byref, sizeof

from . import kernel as k
from . import storage

setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
cfgmgr = ctypes.WinDLL("cfgmgr32", use_last_error=True)


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD), ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def from_uuid(cls, u: uuid.UUID) -> "GUID":
        g = cls()
        ctypes.memmove(byref(g), u.bytes_le, 16)
        return g


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("InterfaceClassGuid", GUID), ("Flags", wt.DWORD),
                ("Reserved", ctypes.c_size_t)]


class SP_DEVINFO_DATA(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("ClassGuid", GUID), ("DevInst", wt.DWORD), ("Reserved", ctypes.c_size_t)]


GUID_DEVINTERFACE_DISK = uuid.UUID("53f56307-b6bf-11d0-94f2-00a0c91efb8b")
DIGCF_PRESENT = 0x2
DIGCF_DEVICEINTERFACE = 0x10

SetupDiGetClassDevsW = setupapi.SetupDiGetClassDevsW
SetupDiGetClassDevsW.restype = k.HANDLE
SetupDiGetClassDevsW.argtypes = [POINTER(GUID), wt.LPCWSTR, wt.HWND, wt.DWORD]
SetupDiEnumDeviceInterfaces = setupapi.SetupDiEnumDeviceInterfaces
SetupDiEnumDeviceInterfaces.restype = wt.BOOL
SetupDiEnumDeviceInterfaces.argtypes = [k.HANDLE, wt.LPVOID, POINTER(GUID), wt.DWORD,
                                        POINTER(SP_DEVICE_INTERFACE_DATA)]
SetupDiGetDeviceInterfaceDetailW = setupapi.SetupDiGetDeviceInterfaceDetailW
SetupDiGetDeviceInterfaceDetailW.restype = wt.BOOL
SetupDiGetDeviceInterfaceDetailW.argtypes = [k.HANDLE, POINTER(SP_DEVICE_INTERFACE_DATA), wt.LPVOID, wt.DWORD,
                                             POINTER(wt.DWORD), POINTER(SP_DEVINFO_DATA)]
SetupDiDestroyDeviceInfoList = setupapi.SetupDiDestroyDeviceInfoList
SetupDiDestroyDeviceInfoList.restype = wt.BOOL
SetupDiDestroyDeviceInfoList.argtypes = [k.HANDLE]
CM_Get_Device_IDW = cfgmgr.CM_Get_Device_IDW
CM_Get_Device_IDW.restype = wt.DWORD
CM_Get_Device_IDW.argtypes = [wt.DWORD, wt.LPWSTR, wt.ULONG, wt.ULONG]
CM_Get_Parent = cfgmgr.CM_Get_Parent
CM_Get_Parent.restype = wt.DWORD
CM_Get_Parent.argtypes = [POINTER(wt.DWORD), wt.DWORD, wt.ULONG]


class DEVPROPKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wt.ULONG)]


CM_Get_DevNode_PropertyW = cfgmgr.CM_Get_DevNode_PropertyW
CM_Get_DevNode_PropertyW.restype = wt.DWORD
CM_Get_DevNode_PropertyW.argtypes = [wt.DWORD, POINTER(DEVPROPKEY), POINTER(wt.ULONG), wt.LPVOID, POINTER(wt.ULONG),
                                     wt.ULONG]
DEVPROP_TYPE_STRING = 0x12
DEVPKEY_Device_BusReportedDeviceDesc = (uuid.UUID("540b947e-8b40-45bc-a8a2-6a0b894cbda2"), 4)
DEVPKEY_Device_LocationInfo = (uuid.UUID("a45c254e-df1c-4efd-8020-67d146a850e0"), 15)
DEVPKEY_Device_Service = (uuid.UUID("a45c254e-df1c-4efd-8020-67d146a850e0"), 6)


def _device_id(devinst: int) -> str:
    buf = ctypes.create_unicode_buffer(1024)
    if CM_Get_Device_IDW(devinst, buf, 1024, 0) != 0:
        return ""
    return buf.value


def _string_property(devinst: int, key) -> str:
    pk = DEVPROPKEY(GUID.from_uuid(key[0]), key[1])
    ptype, size = wt.ULONG(0), wt.ULONG(0)
    CM_Get_DevNode_PropertyW(devinst, byref(pk), byref(ptype), None, byref(size), 0)
    if not size.value:
        return ""
    return property_text(lambda buf, sz: CM_Get_DevNode_PropertyW(devinst, byref(pk), byref(ptype), buf, sz, 0),
                         size.value, lambda: ptype.value)


def property_text(call, size: int, kind) -> str:
    """A DEVPROP_TYPE_STRING value read within the bytes the call reported (no terminating NUL is relied on)."""
    for _ in range(3):
        buf = ctypes.create_string_buffer(size + 2)
        got = wt.ULONG(size)
        rc = call(buf, byref(got))
        if rc == 0x1A and got.value > size:         # CR_BUFFER_SMALL: the value grew between the two calls
            size = got.value
            continue
        if rc != 0 or kind() != DEVPROP_TYPE_STRING:
            return ""
        n = min(got.value, size) & ~1
        return buf.raw[:n].decode("utf-16-le", "replace").split("\0", 1)[0].strip()
    return ""


def parse_usb_instance_id(instance_id: str) -> dict:
    """USB\\VID_0BDA&PID_9210\\MSFT30012938051AA3 -> vid, pid, serial (as Windows recorded it)."""
    parts = instance_id.split("\\")
    ids = dict(p.split("_", 1) for p in parts[1].split("&") if "_" in p) if len(parts) > 1 else {}
    serial = parts[2] if len(parts) > 2 else ""
    # Windows builds the last part from the port position (with '&') when the device reports no usable serial.
    return {"vid": ids.get("VID", ""), "pid": ids.get("PID", ""), "serial": serial,
            "serial_from_device": bool(serial) and "&" not in serial}


def is_usb_device_id(instance_id: str) -> bool:
    u = instance_id.upper()
    return u.startswith("USB\\VID_") and "&MI_" not in u


def usb_device_of(devinst: int, limit: int = 8) -> dict:
    """Walk up from a disk to the USB device node.  Empty when the disk is not under a USB device."""
    chain = []
    cur = devinst
    for _ in range(limit):
        parent = wt.DWORD(0)
        if CM_Get_Parent(byref(parent), cur, 0) != 0:
            break
        cur = parent.value
        did = _device_id(cur)
        chain.append(did)
        if is_usb_device_id(did):
            info = {"instance_id": did, **parse_usb_instance_id(did),
                    "description": _string_property(cur, DEVPKEY_Device_BusReportedDeviceDesc),
                    "location": _string_property(cur, DEVPKEY_Device_LocationInfo),
                    "service": _string_property(cur, DEVPKEY_Device_Service), "chain": chain}
            return info
        if did.upper().startswith(("PCI\\", "ACPI\\", "ROOT\\", "HTREE\\")):
            break
    return {}


def disk_interfaces() -> dict[int, dict]:
    """Map disk number -> {interface_path, instance_id, parent_instance_id}."""
    guid = GUID.from_uuid(GUID_DEVINTERFACE_DISK)
    hdev = SetupDiGetClassDevsW(byref(guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE)
    if hdev == k.INVALID_HANDLE_VALUE:
        raise k.last_error("SetupDiGetClassDevsW")
    out: dict[int, dict] = {}
    try:
        i = 0
        while True:
            ifd = SP_DEVICE_INTERFACE_DATA()
            ifd.cbSize = sizeof(SP_DEVICE_INTERFACE_DATA)
            if not SetupDiEnumDeviceInterfaces(hdev, None, byref(guid), i, byref(ifd)):
                break
            i += 1
            need = wt.DWORD(0)
            SetupDiGetDeviceInterfaceDetailW(hdev, byref(ifd), None, 0, byref(need), None)
            buf = ctypes.create_string_buffer(need.value + 8)
            ctypes.cast(buf, POINTER(wt.DWORD))[0] = 8  # cbSize of SP_DEVICE_INTERFACE_DETAIL_DATA_W on x64
            did = SP_DEVINFO_DATA()
            did.cbSize = sizeof(SP_DEVINFO_DATA)
            if not SetupDiGetDeviceInterfaceDetailW(hdev, byref(ifd), buf, need.value + 8, None, byref(did)):
                continue
            path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
            try:
                h = k.open_query_handle(path)
            except OSError:
                continue
            try:
                _t, number, _p = storage.device_number(h)
            except OSError:
                continue
            finally:
                k.close(h)
            parent = wt.DWORD(0)
            parent_id = _device_id(parent.value) if CM_Get_Parent(byref(parent), did.DevInst, 0) == 0 else ""
            out[number] = {"interface_path": path, "instance_id": _device_id(did.DevInst),
                           "parent_instance_id": parent_id, "usb": usb_device_of(did.DevInst)}
    finally:
        SetupDiDestroyDeviceInfoList(hdev)
    return out
