"""ctypes definitions matching WCH USBCAN.h V1.1."""

import ctypes as C
import os
import threading
from enum import IntEnum, IntFlag
from functools import cache
from pathlib import Path
from typing import Any

ULONG = C.c_uint32
BOOL = C.c_int32
UCHAR = C.c_uint8
DEVICE_ID = b"VID_1A86&PID_5610"
INVALID_HANDLE = C.c_void_p(-1).value


class WorkMode(IntEnum):
    NORMAL = 0
    LOOPBACK = 1
    SILENT = 2
    SILENT_LOOPBACK = 3


class StatusFlag(IntFlag):
    TX_MAILBOX_0_FINISH = 0x01
    TX_MAILBOX_1_FINISH = 0x02
    TX_MAILBOX_2_FINISH = 0x04
    RX_MAILBOX_0_FULL = 0x08
    RX_MAILBOX_0_OVERFLOW = 0x10
    RX_MAILBOX_1_FULL = 0x20
    RX_MAILBOX_1_OVERFLOW = 0x40
    ERROR_SUMMARY = 0x80
    READ_FAILED = 0xF1


class ErrorCode(IntEnum):
    NO_ERROR = 0
    BUS_OFF = 1
    TX_PASSIVE = 2
    RX_PASSIVE = 3
    TX_WARNING = 4
    RX_WARNING = 5


class CanCfg(C.Structure):
    _fields_ = [("nWorkMode", ULONG), ("bOneShot", BOOL), ("nBaudRate", ULONG)]


class Frame(C.Structure):
    _fields_ = [
        ("nSize", UCHAR),
        ("FrameId", ULONG),
        ("Buf", UCHAR * 8),
        ("bExtend", BOOL),
        ("bRemote", BOOL),
    ]


class DataUnion(C.Union):
    _fields_ = [("nStateFlag", UCHAR), ("Frame", Frame)]


class DataItem(C.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("nType", UCHAR), ("u", DataUnion)]


class CanRecvData(C.Structure):
    _fields_ = [("nNum", ULONG), ("Data", DataItem * 4)]


_callback = getattr(C, "WINFUNCTYPE", C.CFUNCTYPE)
CanDevNotification = _callback(None, ULONG)
CanRecvCallback = _callback(None, ULONG, C.POINTER(CanRecvData))

SIGNATURES = {
    "DLLInit": (None, []),
    "CanGetDevName": (C.c_char_p, [ULONG]),
    "CanOpenDev": (C.c_void_p, [ULONG, ULONG, C.POINTER(CanCfg)]),
    "CanCloseDev": (None, [ULONG]),
    "CanRegisterDevNotification": (BOOL, [ULONG, C.c_char_p, CanDevNotification]),
    "CanSendFrame": (C.c_int, [ULONG, C.POINTER(UCHAR), UCHAR, ULONG, BOOL, BOOL]),
    "CanRecvFrame": (C.c_int, [ULONG, C.POINTER(CanRecvData)]),
    "CanSetRecvCallback": (BOOL, [ULONG, CanRecvCallback]),
    "CanRecovery": (BOOL, [ULONG, UCHAR, BOOL, C.POINTER(ULONG)]),
    "CanReset": (BOOL, [ULONG]),
}


_init_lock = threading.Lock()


@cache
def _load_dll(path: Path) -> Any:
    if os.name != "nt":
        raise OSError("CH9433 USBCAN requires Windows. On Linux use SocketCAN.")
    with os.add_dll_directory(str(path.parent)):
        dll = C.WinDLL(str(path), use_last_error=True)
    for name, (restype, argtypes) in SIGNATURES.items():
        fn = getattr(dll, name)
        fn.restype = restype
        fn.argtypes = argtypes
    dll.DLLInit()
    return dll


class USBCAN:
    """Low-level SDK. Methods use the original C names and return values.

    Keep callback objects alive until successful unregistration or device close.
    """

    def __init__(self, dll_path: str | Path | None = None) -> None:
        name = "USBCANx64.dll" if C.sizeof(C.c_void_p) == 8 else "USBCAN.dll"
        path = Path(dll_path or Path(__file__).parent / "vendor" / name).resolve()
        # WCH forbids repeated DLLInit calls, even when detection races with open.
        with _init_lock:
            self.dll = _load_dll(path)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.dll, name)
