"""Compare the node's `ldr_raw=` readings with the LDR covered, in room light, and under a desk lamp (H3 check).

Usage: python tools/ldr_stats.py [--seconds 10] [--port /dev/cu.usbmodem101]
Reads the `ldr_raw=N` field of the node's once-a-second `mpu ... ldr_raw=N light_ok=N ...` line. Asks for each
light condition in turn, captures that many seconds of lines, and prints their stats.
Verdict: one line ending `-> PASS` / `-> FAIL` (exit 0 / 2). PASS when the lamp median beats the covered median
by more than 1000 and the lowest room reading beats the highest covered reading by at least 50; only then it
suggests LIGHT_OK_MIN = (covered max + room min) // 2 + 1, so every covered reading is light_ok=0 and every room
reading is light_ok=1.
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
MIN_GAP = 50  # room min - covered max, in ADC counts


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

    diff = statistics.median(lamp) - statistics.median(covered)
    gap = min(room) - max(covered)
    if diff < 0:
        print("covered reads higher than lit: the divider runs backwards. "
              "Swap the module's + and - wires (KY-018 is an LDR + 10 kOhm divider) and rerun.")
    elif gap < MIN_GAP:
        print(f"room min {min(room)} - covered max {max(covered)} = {gap} is under {MIN_GAP}, "
              "so no LIGHT_OK_MIN separates them safely; check the room phase was uncovered and rerun.")
    verdict = "PASS" if diff > MIN_DIFF and gap >= MIN_GAP else "FAIL"
    if verdict == "PASS":
        print(f"suggested LIGHT_OK_MIN = {(max(covered) + min(room)) // 2 + 1} "
              "(midpoint of covered max and room min, plus 1)")
    print(f"H3 ldr: lamp median - covered median = {diff:g} (want > {MIN_DIFF}), "
          f"room min - covered max = {gap} (want >= {MIN_GAP}) -> {verdict}")
    return 0 if verdict == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
