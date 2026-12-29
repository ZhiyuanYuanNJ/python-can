"""Exercise the built-in CH9433 backend without hardware or a Windows DLL."""

import ctypes
from functools import cache
from unittest.mock import MagicMock, Mock, patch

import pytest

import can
from can.interfaces.ch9433 import CH9433Bus, StatusFlag, WorkMode, sdk


@pytest.fixture
def driver():
    dll = Mock(spec=list(sdk.SIGNATURES))
    dll.CanGetDevName.side_effect = lambda i: b"CH9433" if i == 2 else None
    dll.CanOpenDev.return_value = 123
    dll.CanSendFrame.return_value = 1
    dll.CanRecvFrame.return_value = 0
    with patch.object(sdk, "_load_dll", return_value=dll):
        yield dll


def test_sdk_initialized_once():
    dll = Mock(spec=list(sdk.SIGNATURES))
    dll.CanGetDevName.return_value = None
    dll.CanOpenDev.return_value = 123
    with (
        patch.object(sdk, "os", MagicMock(name="os")) as platform,
        patch.object(ctypes, "WinDLL", create=True, return_value=dll),
        patch.object(sdk, "_load_dll", cache(sdk._load_dll.__wrapped__)),
    ):
        platform.name = "nt"
        assert can.detect_available_configs("ch9433") == []
        with can.Bus(interface="ch9433"):
            dll.DLLInit.assert_called_once_with()


def test_detection_and_open(driver):
    configs = can.detect_available_configs("ch9433")
    assert configs == [{"interface": "ch9433", "channel": 2}]
    with can.Bus(**configs[0], bitrate=250_000, one_shot=True, tx_timeout_ms=40) as bus:
        assert isinstance(bus, CH9433Bus)
        assert bus.protocol == can.CanProtocol.CAN_20
        index, timeout, ptr = driver.CanOpenDev.call_args.args
        cfg = ctypes.cast(ptr, ctypes.POINTER(sdk.CanCfg)).contents
        assert (index, timeout) == (2, 40)
        assert (cfg.nWorkMode, cfg.bOneShot, cfg.nBaudRate) == (0, 1, 250_000)
    bus.shutdown()
    driver.CanCloseDev.assert_called_once_with(2)
    with pytest.raises(can.CanOperationError):
        bus.recv(0)
    with pytest.raises(can.CanOperationError):
        bus.send(can.Message())


def test_missing_sdk():
    with patch.object(sdk, "_load_dll", side_effect=OSError("missing SDK")):
        assert can.detect_available_configs("ch9433") == []
        with pytest.raises(can.CanInterfaceNotImplementedError, match="missing SDK"):
            can.Bus(interface="ch9433")


def test_open_failed(driver):
    driver.CanOpenDev.return_value = sdk.INVALID_HANDLE
    with pytest.raises(can.CanInitializationError):
        can.Bus(interface="ch9433")
    driver.CanCloseDev.assert_not_called()


@pytest.mark.parametrize(
    "options",
    [
        {"channel": 16},
        {"bitrate": 0},
        {"tx_timeout_ms": -1},
        {"fd": True},
        {"mode": WorkMode.SILENT, "listen_only": False},
    ],
)
def test_invalid_config(driver, options):
    with pytest.raises(ValueError):
        can.Bus(interface="ch9433", **options)
    driver.CanOpenDev.assert_not_called()


def test_silent_and_loopback(driver):
    with can.Bus(interface="ch9433", listen_only=True) as bus:
        assert bus.listen_only
        assert driver.CanOpenDev.call_args.args[2]._obj.nWorkMode == WorkMode.SILENT
        with pytest.raises(can.CanOperationError):
            bus.send(can.Message())
        driver.CanSendFrame.assert_not_called()
    with can.Bus(interface="ch9433", mode=WorkMode.LOOPBACK, listen_only=True) as bus:
        assert bus.listen_only
        assert (
            driver.CanOpenDev.call_args.args[2]._obj.nWorkMode
            == WorkMode.SILENT_LOOPBACK
        )
        bus.send(can.Message())
        driver.CanSendFrame.assert_called_once()


def test_send(driver):
    with can.Bus(interface="ch9433", channel="2") as bus:
        bus.send(can.Message(arbitration_id=0x123, is_extended_id=False, data=[1, 2]))
        index, buf, dlc, frame_id, extended, remote = driver.CanSendFrame.call_args.args
        assert (index, bytes(buf[:dlc]), frame_id, extended, remote) == (
            2,
            b"\x01\x02",
            0x123,
            False,
            False,
        )
        bus.send(can.Message(arbitration_id=0x12345, is_remote_frame=True, dlc=8))
        assert driver.CanSendFrame.call_args.args[2:] == (8, 0x12345, True, True)
        driver.CanSendFrame.return_value = 0
        with pytest.raises(can.CanTimeoutError):
            bus.send(can.Message())
        driver.CanSendFrame.return_value = -1
        with pytest.raises(can.CanOperationError):
            bus.send(can.Message())


@pytest.mark.parametrize(
    "msg",
    [
        can.Message(is_fd=True),
        can.Message(is_error_frame=True),
        can.Message(is_extended_id=False, arbitration_id=0x800),
        can.Message(dlc=9),
        can.Message(dlc=2, data=[1]),
    ],
)
def test_unsupported_frame(driver, msg):
    with can.Bus(interface="ch9433") as bus, pytest.raises(can.CanOperationError):
        bus.send(msg)
    driver.CanSendFrame.assert_not_called()


def test_receive_batch_and_filter(driver):
    def receive(index, ptr):
        assert index == 2
        batch = ctypes.cast(ptr, ctypes.POINTER(sdk.CanRecvData)).contents
        batch.nNum = 4
        batch.Data[0].Frame.FrameId = 0x456
        batch.Data[1].nType = 1
        batch.Data[1].nStateFlag = StatusFlag.RX_MAILBOX_0_OVERFLOW
        frame = batch.Data[2].Frame
        frame.FrameId, frame.nSize = 0x123, 2
        frame.Buf[:2] = [1, 2]
        remote = batch.Data[3].Frame
        remote.FrameId, remote.nSize = 0x10123, 8
        remote.bExtend = remote.bRemote = 1
        return 1

    driver.CanRecvFrame.side_effect = receive
    filters = [{"can_id": 0x123, "can_mask": 0x7FF}]
    with can.Bus(interface="ch9433", channel=2, can_filters=filters) as bus:
        first = bus.recv(0.5)
        assert first.channel == 2 and first.timestamp > 0 and first.is_rx
        assert first.arbitration_id == 0x123 and not first.is_extended_id
        assert first.data == b"\x01\x02"
        assert bus.status_events[0].flag == StatusFlag.RX_MAILBOX_0_OVERFLOW
        second = bus.recv(0)
        assert second.is_remote_frame and second.is_extended_id
        assert second.arbitration_id == 0x10123 and second.dlc == 8 and not second.data
        driver.CanRecvFrame.assert_called_once()


def test_receive_timeout_and_failure(driver):
    with can.Bus(interface="ch9433") as bus:
        assert bus.recv(0) is None
        driver.CanRecvFrame.assert_called_once()
        assert bus.recv(0.005) is None
        driver.CanRecvFrame.return_value = -1
        with pytest.raises(can.CanOperationError):
            bus.recv()
