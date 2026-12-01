"""Compare the node's `ldr_raw=` readings with the LDR covered, in room light, and under a desk lamp (H3 check).

Usage: python tools/ldr_stats.py [--seconds 10] [--port /dev/cu.usbmodem101]
Reads the `ldr_raw=N` field of the node's once-a-second `mpu ... ldr_raw=N light_ok=N ...` line. Asks for each
light condition in turn, captures that many seconds of lines, and prints their stats.
Verdict: one line ending `-> PASS` / `-> FAIL` (exit 0 / 2). PASS when the lamp median beats the covered median
by more than 1000 and every covered reading is below every room reading; only then it suggests LIGHT_OK_MIN
(midpoint of the covered and room medians, so normal room light counts as light_ok=1).
Error, no verdict: exit 1 when no port is found or no `ldr_raw=` line arrives in a phase.
"""

import argparse
import glob
import re
import statistics
import sys
import time

import serial

LINE = re.compile(r"ldr_raw=(\d+)")
MIN_DIFF = 1000


def open_port(port: str) -> serial.Serial:
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, 115200, 1
    s.dtr = False  # DTR/RTS low so opening the native USB port does not hold the chip in reset
    s.rts = False
    s.open()
    return s


def capture(s: serial.Serial, seconds: float) -> list[int]:
    s.reset_input_buffer()  # drop lines queued while the operator was setting up
    raws = []
    buf = b""
    end = time.time() + seconds
    while time.time() < end:
        try:
            buf += s.read(256)
        except serial.SerialException:  # cable jostled, or another program (pio device monitor) opened the port
            s.close()
            time.sleep(1)
            try:
                s.open()
            except serial.SerialException:
                pass
            continue
        *lines, buf = buf.split(b"\n")
        raws += [int(m[1]) for m in (LINE.search(line.decode(errors="replace")) for line in lines) if m]
    if not raws:
        raise SystemExit(f"error: no `ldr_raw=` lines received from {s.port}; is the node flashed with current "
                         f"main, or is another program reading the port? check: lsof {s.port}")
    return raws


def phase(s: serial.Serial, name: str, prompt: str, seconds: float) -> list[int]:
    input(f"{prompt}, then press Enter")
    raws = capture(s, seconds)
    print(f"{name}: lines={len(raws)} median={statistics.median(raws):g} min={min(raws)} max={max(raws)}")
    return raws


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--seconds", type=float, default=10.0, help="capture time per light condition")
    p.add_argument("--port", default=None)
    args = p.parse_args()
    ports = sorted(glob.glob("/dev/cu.usbmodem*"))
    if not args.port and not ports:
        raise SystemExit("error: no /dev/cu.usbmodem* port; plug the board into its native USB port or pass --port")
    s = open_port(args.port or ports[0])

    try:
        covered = phase(s, "covered", "cover the LDR fully", args.seconds)
        room = phase(s, "room", "uncover it: desk lamp off, normal room light only", args.seconds)
        lamp = phase(s, "lamp", "desk lamp on and pointed at the LDR", args.seconds)
    finally:
        s.close()

    covered_med, room_med, lamp_med = (statistics.median(r) for r in (covered, room, lamp))
    diff = lamp_med - covered_med
    separated = max(covered) < min(room)
    if diff < 0:
        print("covered reads higher than lit: the divider runs backwards. "
              "Swap the module's + and - wires (KY-018 is an LDR + 10 kOhm divider) and rerun.")
    elif not separated:
        print(f"covered and room readings overlap (covered max {max(covered)} >= room min {min(room)}), "
              "so no LIGHT_OK_MIN separates them; check the room phase was uncovered and rerun.")
    verdict = "PASS" if diff > MIN_DIFF and separated else "FAIL"
    if verdict == "PASS":
        print(f"suggested LIGHT_OK_MIN = {round((covered_med + room_med) / 2)} "
              "(midpoint of covered and room medians)")
    print(f"H3 ldr: lamp median {lamp_med:g} - covered median {covered_med:g} = {diff:g} (want > {MIN_DIFF}), "
          f"covered max {max(covered)} {'<' if separated else '>='} room min {min(room)} -> {verdict}")
    return 0 if verdict == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
