"""Prints ArtDMX packets received on UDP 6454 (checks Unity's ArtNetUplight without a lighting desk).

    python artnet_monitor.py --channels 5 --seconds 10
"""

import argparse
import socket
import struct
import time


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=6454)
    p.add_argument("--channels", type=int, default=5, help="channels to print (1..N)")
    p.add_argument("--seconds", type=float, default=0.0, help="stop after this long (0 = until Ctrl+C)")
    p.add_argument("--every", type=int, default=15, help="print every Nth packet")
    args = p.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((args.host, args.port))
    sock.settimeout(0.5)
    print(f"listening artnet://{args.host}:{args.port}")
    t0 = time.perf_counter()
    count = bad = 0
    try:
        while args.seconds <= 0 or time.perf_counter() - t0 < args.seconds:
            try:
                data, _ = sock.recvfrom(1024)
            except socket.timeout:
                continue
            if len(data) < 18 or data[:8] != b"Art-Net\0" or struct.unpack("<H", data[8:10])[0] != 0x5000:
                bad += 1
                continue
            seq, universe, length = data[12], struct.unpack("<H", data[14:16])[0], struct.unpack(">H", data[16:18])[0]
            dmx = data[18:18 + length]
            count += 1
            if count % args.every == 1:
                ch = " ".join(f"{v:3d}" for v in dmx[: args.channels])
                print(f"#{count:5d} seq {seq:3d} uni {universe} len {length}  ch1..{args.channels}: {ch}")
    except KeyboardInterrupt:
        pass
    dt = time.perf_counter() - t0
    print(f"{count} ArtDMX packets in {dt:.1f} s ({count / max(dt, 1e-6):.1f}/s), {bad} invalid")


if __name__ == "__main__":
    main()
