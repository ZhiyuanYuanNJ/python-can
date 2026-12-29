"""Convenient device API for classic CAN."""

from __future__ import annotations

import ctypes as C
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Self

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

from .sdk import (
    DEVICE_ID,
    INVALID_HANDLE,
    UCHAR,
    ULONG,
    USBCAN,
    CanCfg,
    CanDevNotification,
    CanRecvCallback,
    CanRecvData,
    ErrorCode,
    StatusFlag,
    WorkMode,
)


class CH9433Error(RuntimeError):
    pass


@dataclass(frozen=True)
class Message:
    arbitration_id: int
    data: bytes = b""
    is_extended_id: bool = False
    is_remote_frame: bool = False
    dlc: int | None = None
    timestamp: float = 0.0

    def __post_init__(self) -> None:
        data = bytes(self.data)
        size = len(data) if self.dlc is None else self.dlc
        limit = 0x1FFFFFFF if self.is_extended_id else 0x7FF
        if not 0 <= self.arbitration_id <= limit:
            raise ValueError("Invalid CAN identifier")
        if not 0 <= size <= 8 or len(data) > 8:
            raise ValueError("Classic CAN DLC must be 0..8")
        if self.is_remote_frame:
            if data:
                raise ValueError("Remote frames cannot contain data")
        elif size != len(data):
            raise ValueError("DLC must equal data length")
        object.__setattr__(self, "data", data)
        object.__setattr__(self, "dlc", size)


@dataclass(frozen=True)
class Status:
    flag: StatusFlag
    timestamp: float


def decode(data: CanRecvData) -> list[Message | Status]:
    """Copy SDK receive batch into independent Python objects."""
    now = time.time()
    events: list[Message | Status] = []
    for item in data.Data[: min(data.nNum, 4)]:
        if item.nType == 0:
            f = item.Frame
            events.append(
                Message(
                    f.FrameId,
                    b"" if f.bRemote else bytes(f.Buf[: f.nSize]),
                    bool(f.bExtend),
                    bool(f.bRemote),
                    f.nSize,
                    now,
                )
            )
        elif item.nType == 1:
            events.append(Status(StatusFlag(item.nStateFlag), now))
    return events


class Device:
    """One device, with polling or callback reception.

    Use one Device per open index. Serialize lifecycle operations in your code.
    """

    def __init__(
        self,
        index: int = 0,
        *,
        sdk: USBCAN | None = None,
        dll_path: str | Path | None = None,
    ) -> None:
        if not 0 <= index <= 15:
            raise ValueError("Device index must be 0..15")
        self.index = index
        self.sdk = sdk if sdk is not None else USBCAN(dll_path)
        self.handle: int | None = None
        self._rx_callback: Any = None
        self._hotplug_callback: Any = None

    @staticmethod
    def enumerate(
        *, sdk: USBCAN | None = None, dll_path: str | Path | None = None
    ) -> list[tuple[int, bytes]]:
        sdk = sdk if sdk is not None else USBCAN(dll_path)
        return [(i, name) for i in range(16) if (name := sdk.CanGetDevName(i))]

    @property
    def is_open(self) -> bool:
        return self.handle is not None

    def _require_open(self) -> None:
        if not self.is_open:
            raise CH9433Error("Device is closed")

    def open(
        self,
        bitrate: int = 500_000,
        *,
        mode: WorkMode = WorkMode.NORMAL,
        one_shot: bool = False,
        tx_timeout_ms: int = 100,
    ) -> Self:
        if self.is_open:
            raise CH9433Error("Device is already open")
        if not 0 < bitrate <= 0xFFFFFFFF or not 0 <= tx_timeout_ms <= 0xFFFFFFFF:
            raise ValueError("Invalid bitrate or timeout")
        cfg = CanCfg(WorkMode(mode), bool(one_shot), bitrate)
        handle = self.sdk.CanOpenDev(self.index, tx_timeout_ms, C.byref(cfg))
        if handle in (None, 0, INVALID_HANDLE):
            raise CH9433Error(f"CanOpenDev failed for index {self.index}")
        self.handle = handle
        return self

    def close(self) -> None:
        if self.is_open:
            self.sdk.CanCloseDev(self.index)
            self.handle = None
            self._rx_callback = None
        if self._hotplug_callback is not None:
            self.set_hotplug_callback(None)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def send(self, message: Message) -> bool:
        self._require_open()
        buf = (UCHAR * 8)(*message.data)
        result: int = self.sdk.CanSendFrame(
            self.index,
            buf,
            message.dlc,
            message.arbitration_id,
            message.is_extended_id,
            message.is_remote_frame,
        )
        if result < 0:
            raise CH9433Error("CanSendFrame failed")
        return result == 1

    def receive(self) -> list[Message | Status]:
        """Poll once, returning all frames and status events in the SDK batch."""
        self._require_open()
        if self._rx_callback is not None:
            raise CH9433Error("Disable receive callback before polling")
        data = CanRecvData()
        result = self.sdk.CanRecvFrame(self.index, C.byref(data))
        if result < 0:
            raise CH9433Error("CanRecvFrame failed")
        return decode(data) if result else []

    def set_receive_callback(
        self, callback: Callable[[int, list[Message | Status]], None] | None
    ) -> None:
        """Callback receives (index, events). Pass None to unregister."""
        self._require_open()
        if callback is None:
            ref = CanRecvCallback()
        else:

            def on_receive(index: int, data: Any) -> None:
                if data:
                    callback(index, decode(data.contents))

            ref = CanRecvCallback(on_receive)
        if not self.sdk.CanSetRecvCallback(self.index, ref):
            raise CH9433Error("CanSetRecvCallback failed")
        self._rx_callback = ref if callback is not None else None

    def set_hotplug_callback(
        self, callback: Callable[[int], None] | None, device_id: bytes = DEVICE_ID
    ) -> None:
        """Callback receives the SDK action (0=removed, 3=attached)."""
        ref = (
            CanDevNotification(callback)
            if callback is not None
            else CanDevNotification()
        )
        if not self.sdk.CanRegisterDevNotification(self.index, device_id, ref):
            raise CH9433Error("CanRegisterDevNotification failed")
        self._hotplug_callback = ref if callback is not None else None

    def recover(self, status_flag: int, restart: bool = False) -> ErrorCode:
        self._require_open()
        code = ULONG(0xFFFFFFFF)
        ok = self.sdk.CanRecovery(
            self.index, int(status_flag), bool(restart), C.byref(code)
        )
        if not ok:
            raise CH9433Error("CanRecovery failed")
        if code.value not in range(6):
            raise CH9433Error("CanRecovery returned unknown error code")
        return ErrorCode(code.value)

    def reset(self) -> None:
        self._require_open()
        if not self.sdk.CanReset(self.index):
            raise CH9433Error("CanReset failed")
