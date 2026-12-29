"""WCH CH9433 USB-CAN interface for Windows."""

from __future__ import annotations

import time
from collections import deque
from typing import TYPE_CHECKING

import can

from .device import CH9433Error, Device, Message, Status
from .sdk import WorkMode

if TYPE_CHECKING:
    from pathlib import Path

    from can.typechecking import AutoDetectedConfig, CanFilters


class CH9433Bus(can.BusABC):
    """Classic CAN using the WCH USBCAN SDK and software filters."""

    def __init__(
        self,
        channel: int | str = 0,
        bitrate: int = 500_000,
        *,
        mode: WorkMode | int = WorkMode.NORMAL,
        listen_only: bool | None = None,
        one_shot: bool = False,
        tx_timeout_ms: int = 100,
        dll_path: str | Path | None = None,
        can_filters: CanFilters | None = None,
        fd: bool = False,
        **kwargs: object,
    ) -> None:
        if fd:
            raise ValueError("CH9433 does not support CAN FD")
        self._mode = WorkMode(mode)
        if listen_only:
            if self._mode == WorkMode.NORMAL:
                self._mode = WorkMode.SILENT
            elif self._mode == WorkMode.LOOPBACK:
                self._mode = WorkMode.SILENT_LOOPBACK
        self._listen_only = self._mode in (WorkMode.SILENT, WorkMode.SILENT_LOOPBACK)
        if listen_only is False and self._listen_only:
            raise ValueError("Silent work mode contradicts listen_only=False")

        self._frames: deque[can.Message] = deque()
        self.status_events: deque[Status] = deque(maxlen=1024)
        self.channel = int(channel)
        self.channel_info = f"CH9433 #{self.channel}"
        try:
            self._device = Device(self.channel, dll_path=dll_path)
        except (OSError, AttributeError) as exc:
            raise can.CanInterfaceNotImplementedError(str(exc)) from exc
        try:
            self._device.open(
                bitrate, mode=self._mode, one_shot=one_shot, tx_timeout_ms=tx_timeout_ms
            )
        except (CH9433Error, OSError) as exc:
            raise can.CanInitializationError(str(exc)) from exc
        try:
            super().__init__(
                channel=self.channel,
                can_filters=can_filters,
                listen_only=self._listen_only,
                **kwargs,
            )
        except Exception:
            self._device.close()
            raise

    def send(self, msg: can.Message, timeout: float | None = None) -> None:
        """Transmit using the fixed tx_timeout_ms configured at open time."""
        if self._mode == WorkMode.SILENT:
            raise can.CanOperationError("Cannot send in listen-only mode")
        if (
            msg.is_fd
            or msg.is_error_frame
            or msg.bitrate_switch
            or msg.error_state_indicator
        ):
            raise can.CanOperationError(
                "Only classic CAN data and remote frames are supported"
            )
        try:
            frame = Message(
                msg.arbitration_id,
                bytes(msg.data),
                msg.is_extended_id,
                msg.is_remote_frame,
                msg.dlc,
            )
            sent = self._device.send(frame)
        except (CH9433Error, ValueError, OSError) as exc:
            raise can.CanOperationError(str(exc)) from exc
        if not sent:
            raise can.CanTimeoutError("CH9433 transmit timed out")

    def _recv_internal(self, timeout: float | None) -> tuple[can.Message | None, bool]:
        deadline = None if timeout is None else time.monotonic() + max(timeout, 0)
        while not self._is_shutdown:
            if self._frames:
                return self._frames.popleft(), False
            try:
                events = self._device.receive()
            except (CH9433Error, ValueError, OSError) as exc:
                raise can.CanOperationError(str(exc)) from exc
            for event in events:
                if isinstance(event, Status):
                    self.status_events.append(event)
                else:
                    self._frames.append(
                        can.Message(
                            timestamp=event.timestamp,
                            arbitration_id=event.arbitration_id,
                            data=event.data,
                            dlc=event.dlc,
                            is_extended_id=event.is_extended_id,
                            is_remote_frame=event.is_remote_frame,
                            is_rx=True,
                            channel=self._device.index,
                        )
                    )
            if self._frames:
                continue
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None, False
                time.sleep(min(0.001, remaining))
            else:
                time.sleep(0.001)
        raise can.CanOperationError("CH9433 bus is shut down")

    @staticmethod
    def _detect_available_configs() -> list[AutoDetectedConfig]:
        try:
            return [
                {"interface": "ch9433", "channel": index}
                for index, _ in Device.enumerate()
            ]
        except (OSError, AttributeError):
            return []

    @property
    def device(self) -> Device:
        """Access native reset, recovery, and other SDK-specific features."""
        return self._device

    def shutdown(self) -> None:
        super().shutdown()
        self._device.close()
