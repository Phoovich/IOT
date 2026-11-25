"""Summarize the node's `mpu tilt=.. rms=.. n=.. err=..` serial lines over a time window (H2 checks).

Usage: python tools/mpu_stats.py [--seconds 30] [--port /dev/cu.usbmodem101]
"""

import argparse
import glob
import re
import statistics
import time

import serial

LINE = re.compile(r"mpu tilt=(-?[\d.]+) rms=([\d.]+) n=(\d+) err=(\d+)")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--seconds", type=float, default=30.0)
    p.add_argument("--port", default=None)
    args = p.parse_args()
    port = args.port or sorted(glob.glob("/dev/cu.usbmodem*"))[0]

    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, 115200, 1
    s.dtr = False
    s.rts = False
    s.open()
    s.reset_input_buffer()  # drop lines queued before this capture started
    rows = []
    buf = b""
    end = time.time() + args.seconds
    while time.time() < end:
        try:
            buf += s.read(256)
        except serial.SerialException:  # cable jostled, or another program (pio device monitor) opened the port
            s.close()
            time.sleep(1)
            s.open()
            continue
        *lines, buf = buf.split(b"\n")
        for line in lines:
            m = LINE.search(line.decode(errors="replace"))
            if m:
                rows.append((float(m[1]), float(m[2]), int(m[3]), int(m[4])))
    if not rows:
        raise SystemExit(f"no `mpu ...` lines received; is another program reading {port}? check: lsof {port}")

    tilt = [r[0] for r in rows]
    rms = [r[1] for r in rows]
    print(f"windows={len(rows)} samples/window={statistics.mean(r[2] for r in rows):.1f}")
    print(f"tilt_deg mean={statistics.mean(tilt):.2f} min={min(tilt):.2f} max={max(tilt):.2f} "
          f"drift={max(tilt) - min(tilt):.2f}")
    print(f"motion_rms mean={statistics.mean(rms):.4f} max={max(rms):.4f}")
    print(f"i2c_err start={rows[0][3]} end={rows[-1][3]} new={rows[-1][3] - rows[0][3]}")


if __name__ == "__main__":
    main()
