"""Check a WCH CH9433 in silent loopback mode on Windows."""

import argparse

import can
from can.interfaces.ch9433 import WorkMode


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--channel", type=int, help="Device index (default: first detected)"
    )
    parser.add_argument("--bitrate", type=int, default=500_000)
    args = parser.parse_args()
    channel = args.channel
    if channel is None:
        configs = can.detect_available_configs("ch9433")
        if not configs:
            raise SystemExit(
                "No CH9433 found. Check the USB connection and WCH driver."
            )
        channel = configs[0]["channel"]

    with can.Bus(
        interface="ch9433",
        channel=channel,
        bitrate=args.bitrate,
        mode=WorkMode.SILENT_LOOPBACK,
        ignore_config=True,
    ) as bus:
        print(bus.channel_info)
        for frame in (
            can.Message(arbitration_id=0x123, is_extended_id=False, data=[1, 2]),
            can.Message(arbitration_id=0x12345, is_extended_id=True, data=range(8)),
            can.Message(
                arbitration_id=0x456, is_extended_id=False, is_remote_frame=True, dlc=8
            ),
        ):
            bus.send(frame)
            received = bus.recv(timeout=1.0)
            if received is None or not frame.equals(
                received,
                timestamp_delta=None,
                check_channel=False,
                check_direction=False,
            ):
                raise SystemExit(f"Loopback failed. Sent {frame}, received {received}")
            print("OK", received)


if __name__ == "__main__":
    main()
