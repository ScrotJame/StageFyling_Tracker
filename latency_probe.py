"""OSC -> Unity -> Spout latency probe (Phase 5).

Run StageFlying.exe with -sfLatencyProbe (it paints 3 patches into the bottom-left corner of the
LED stream, see LatencyProbe.cs), then:

    python latency_probe.py                  # 60 steps, 60 Hz OSC, prints median / p90 / max
    python latency_probe.py --steps 120 --rate 120 --csv latency.csv
    python latency_probe.py --mode sine --freq 0.1 --jitter 0.004   # filter lag while moving

The script streams /stage/performer/pos like a tracker. --mode step (default): every 0.5-0.9 s x
jumps between -0.6 and +0.6 (the One-Euro beta term opens the filter fully on such a jump, so
both patches flip together). --mode sine: x = 0.6 sin(2 pi f t) plus optional jitter; at each zero
crossing the filtered patch flips later than the raw one by the filter lag at full speed. A Spout receiver (pip install SpoutGL) reads the "StageFlying_LED" stream and
times when each patch flips:
    raw      : newest OSC sample seen by Unity, unfiltered  -> network + frame + render + Spout
    filtered : One-Euro filtered performer crosses centre    -> the above + filter response
It also reports the Spout frame rate from the per-frame toggle patch.

Not measured here (needs a high-speed camera, plan Day 5): webcam exposure/readout, the
tracker's own processing, OBS/LED processor and panel latency.
"""

import argparse
import array
import math
import random
import statistics
import threading
import time

import SpoutGL

from stage_osc import ADDR_POS, ADDR_TRACKED, DEFAULT_HOST, DEFAULT_PORT
from pythonosc.udp_client import SimpleUDPClient

GL_RGBA = 0x1908
PATCH = 64


class Stepper(threading.Thread):
    """Sends a tracker-like stream; x jumps between two values at random intervals."""

    def __init__(self, host, port, rate, amplitude, mode="step", freq=0.1, jitter=0.0):
        super().__init__(daemon=True)
        self.mode = mode
        self.freq = freq
        self.jitter = jitter
        self.client = SimpleUDPClient(host, port)
        self.rate = rate
        self.amplitude = amplitude
        self.sign = -1
        self.steps = []          # (perf_counter time of the first packet with the new value, sign)
        self.next_step = time.perf_counter() + 2.0
        self.running = True

    def run(self):
        period = 1.0 / self.rate
        t_next = time.perf_counter()
        last_tracked = 0.0
        t0 = time.perf_counter() + 2.0
        while self.running:
            now = time.perf_counter()
            if self.mode == "sine":
                # zero crossings at t0 + k / (2 f); the sign after crossing k is (-1)^k
                k = int((now - t0) * 2.0 * self.freq) if now >= t0 else -1
                if k >= len(self.steps):
                    self.steps.append((t0 + k / (2.0 * self.freq), 1 if k % 2 == 0 else -1))
                x = self.amplitude * math.sin(2.0 * math.pi * self.freq * (now - t0)) if now >= t0 else -0.01
                x += random.gauss(0.0, self.jitter) if self.jitter > 0 else 0.0
            else:
                if now >= self.next_step:
                    self.sign = -self.sign
                    self.steps.append((now, self.sign))
                    self.next_step = now + random.uniform(0.5, 0.9)
                x = self.sign * self.amplitude
            self.client.send_message(ADDR_POS, [x, 0.0, 0.0])
            if now - last_tracked > 0.25:
                self.client.send_message(ADDR_TRACKED, 1)
                last_tracked = now
            t_next += period
            delay = t_next - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            else:
                t_next = time.perf_counter()


def patch_state(buf, width, height, index, bottom_row):
    """Mean of a few pixels in the centre of patch `index` (0..255)."""
    y = bottom_row
    x = index * PATCH + PATCH // 2
    off = (y * width + x) * 4
    return (buf[off] + buf[off + 1] + buf[off + 2]) / 3.0


def stats(name, values):
    if not values:
        print(f"{name:9s}: no data")
        return
    v = sorted(values)
    p90 = v[min(len(v) - 1, int(len(v) * 0.9))]
    print(f"{name:9s}: n={len(v):3d}  median {statistics.median(v):6.1f} ms   p90 {p90:6.1f} ms   "
          f"min {v[0]:6.1f}   max {v[-1]:6.1f} ms")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=DEFAULT_HOST)
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--sender", default="StageFlying_LED")
    ap.add_argument("--rate", type=float, default=60.0, help="OSC packets per second")
    ap.add_argument("--steps", type=int, default=60)
    ap.add_argument("--amplitude", type=float, default=0.6)
    ap.add_argument("--mode", choices=["step", "sine"], default="step")
    ap.add_argument("--freq", type=float, default=0.1, help="sine frequency, Hz")
    ap.add_argument("--jitter", type=float, default=0.0, help="Gaussian position noise, normalised units")
    ap.add_argument("--csv", default="")
    args = ap.parse_args()

    stepper = Stepper(args.host, args.port, args.rate, args.amplitude, args.mode, args.freq, args.jitter)
    receiver = SpoutGL.SpoutReceiver()
    receiver.createOpenGL()
    receiver.setReceiverName(args.sender)
    deadline = time.perf_counter() + 5.0

    buf = None
    width = height = 0
    row = None                       # pixel row inside the patches (detected)
    last = [None, None, None]
    flips = {0: [], 1: []}           # perf_counter times of flips to white(+1)/black(-1)
    toggles = 0
    t_first_toggle = None
    stepper.start()
    print(f"Probing '{args.sender}' ({args.steps} steps, OSC {args.rate:.0f} Hz)...")
    try:
        while len(stepper.steps) < args.steps + 1:
            ok = receiver.receiveImage(buf, GL_RGBA, False, 0)
            now = time.perf_counter()
            if receiver.isUpdated():
                width, height = receiver.getSenderWidth(), receiver.getSenderHeight()
                buf = array.array("B", bytes(width * height * 4))
                row = None
                continue
            if not (buf and ok):
                if buf is None and now > deadline:
                    print("No image from the Spout sender. On a laptop with two GPUs this Python must run on "
                          "the same GPU as Unity: use tools/gpu_python/python_nv.exe (see USER_GUIDE) or set "
                          "python.exe to 'High performance' in Windows Graphics settings.")
                    break
                time.sleep(0.0005)
                continue
            if row is None:
                # Unity's bottom-left patches arrive as the LAST rows of the receiver buffer
                # (checked with D3D11 + SpoutGL 0.1.2: the toggle patch flips at row height-33).
                row = height - 1 - PATCH // 2
                print(f"Stream {width}x{height}, patch row {row}")
            for i in range(3):
                v = patch_state(buf, width, height, i, row)
                state = 1 if v > 127 else -1
                if last[i] is not None and state != last[i]:
                    if i < 2:
                        flips[i].append((now, state))
                    else:
                        toggles += 1
                        if t_first_toggle is None:
                            t_first_toggle = now
                last[i] = state
            time.sleep(0.0005)
            if t_first_toggle is None and len(stepper.steps) > 3:
                print("No probe patches seen: is StageFlying.exe running with -sfLatencyProbe?")
                break
    except KeyboardInterrupt:
        pass
    finally:
        stepper.running = False
        receiver.releaseReceiver()

    t_end = time.perf_counter()
    results = {0: [], 1: []}
    for k in (0, 1):
        for t_step, sign in stepper.steps[1:]:
            match = next((t for t, s in flips[k] if s == sign and t >= t_step), None)
            if match is not None and match - t_step < (0.45 if args.mode == "step" else 0.25 / args.freq):
                results[k].append((match - t_step) * 1000.0)
    print()
    stats("raw", results[0])
    stats("filtered", results[1])
    if args.mode == "sine" and results[0] and results[1]:
        lag = statistics.median(results[1]) - statistics.median(results[0])
        speed = args.amplitude * 2 * math.pi * args.freq
        print(f"filter lag at zero crossing (speed {speed:.2f} normalised/s): {lag:+.1f} ms (median filtered - median raw)")
    if t_first_toggle and toggles > 1:
        print(f"Spout frames seen: {toggles / (t_end - t_first_toggle):.1f} fps (toggle patch; "
              f"capped by this receiver's polling)")
    if args.csv:
        with open(args.csv, "w", encoding="utf-8") as f:
            f.write("step,raw_ms,filtered_ms\n")
            for i in range(max(len(results[0]), len(results[1]))):
                a = results[0][i] if i < len(results[0]) else ""
                b = results[1][i] if i < len(results[1]) else ""
                f.write(f"{i},{a},{b}\n")
        print("CSV ->", args.csv)


if __name__ == "__main__":
    main()
