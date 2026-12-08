"""Fake show clock: sends /show/timecode (seconds + "HH:MM:SS:FF") at a fixed rate,
looping over the 60 s PoC sequence.

    python mock_timecode_sender.py --length 60 --rate 30
"""

import argparse
import time

from stage_osc import DEFAULT_HOST, DEFAULT_PORT, StageOscSender


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--length", type=float, default=60.0, help="loop length in seconds (0 = no loop)")
    p.add_argument("--rate", type=float, default=30.0, help="messages per second")
    p.add_argument("--fps", type=int, default=30, help="frame rate used for the SMPTE string")
    p.add_argument("--start", type=float, default=0.0)
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = p.parse_args()

    osc = StageOscSender(args.host, args.port)
    t0 = time.perf_counter() - args.start
    period = 1.0 / args.rate
    print(f"timecode -> osc://{args.host}:{args.port}  ({args.rate:.0f} Hz, loop {args.length:.0f} s)")
    try:
        nxt = time.perf_counter()
        while True:
            t = time.perf_counter() - t0
            if args.length > 0:
                t %= args.length
            osc.timecode(t, args.fps)
            nxt += period
            time.sleep(max(0.0, nxt - time.perf_counter()))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
