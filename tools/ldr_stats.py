"""Compare the node's `ldr_raw=` readings with the LDR covered, in room light, and under a desk lamp (H3 check).

Usage: python tools/ldr_stats.py [--seconds 10] [--port /dev/cu.usbmodem101]
Reads the `ldr_raw=N` field of the node's once-a-second `mpu ... ldr_raw=N light_ok=N ...` line. Asks for each
light condition in turn, waits 1.5 s after Enter, keeps only the lines that arrive in the next `--seconds`, and
prints their stats (about one line per second, so `lines=` far above `--seconds` means stale lines got in).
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
import threading
import time

import serial

LINE = re.compile(r"ldr_raw=(\d+)")
MIN_DIFF = 1000
MIN_GAP = 50  # room min - covered max, in ADC counts
SETTLE_S = 1.5  # skip lines this long after Enter: the node's 1 s window that straddles Enter mixes both lights


class LineReader:
    """Drains the port on a background thread from open, so lines never queue up while a prompt waits.

    reset_input_buffer() is not enough: on the bench (macOS), a 10 s phase after a long prompt got 32 lines.
    Lines the node wrote while the host was not reading still arrived after the reset, most likely from the
    ESP32-side USB CDC queue, so a phase would mix in readings from before Enter.
    """

    def __init__(self, port: str) -> None:
        self.s = serial.Serial()
        self.s.port, self.s.baudrate, self.s.timeout = port, 115200, 1
        self.s.dtr = False  # DTR/RTS low so opening the native USB port does not hold the chip in reset
        self.s.rts = False
        self.s.open()
        self.readings: list[tuple[float, int]] = []  # (host monotonic arrival time, ldr_raw)
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        buf = b""
        while not self.stop.is_set():
            try:
                buf += self.s.readline()  # returns at each newline, so the arrival stamp is not held back
            except serial.SerialException:  # cable jostled, or another program (pio device monitor) opened the port
                if self.stop.is_set():
                    return
                buf = b""  # a fragment from before the drop must not splice into the next line
                self.s.close()
                time.sleep(1)
                try:
                    self.s.open()
                except serial.SerialException:
                    pass
                continue
            if not buf.endswith(b"\n"):
                continue
            m = LINE.search(buf.decode(errors="replace"))
            buf = b""
            if m:
                self.readings.append((time.monotonic(), int(m[1])))

    def capture(self, seconds: float) -> list[int]:
        start = time.monotonic() + SETTLE_S
        end = start + seconds
        time.sleep(end - time.monotonic())
        raws = [raw for t, raw in self.readings if start <= t < end]
        if not raws:
            raise SystemExit(f"error: no `ldr_raw=` lines received from {self.s.port}; is the node flashed with "
                             f"current main, or is another program reading the port? check: lsof {self.s.port}")
        return raws

    def close(self) -> None:
        self.stop.set()
        self.s.close()
        self.thread.join(timeout=2)


def phase(reader: LineReader, name: str, prompt: str, seconds: float) -> list[int]:
    input(f"{prompt}, then press Enter")
    raws = reader.capture(seconds)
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
    reader = LineReader(args.port or ports[0])

    try:
        covered = phase(reader, "covered", "cover the LDR fully", args.seconds)
        room = phase(reader, "room", "uncover it: desk lamp off, normal room light only", args.seconds)
        lamp = phase(reader, "lamp", "desk lamp on and pointed at the LDR", args.seconds)
    finally:
        reader.close()

    diff = statistics.median(lamp) - statistics.median(covered)
    gap = min(room) - max(covered)
    if diff < 0:
        print("covered reads higher than lit: the divider runs backwards. The LDR must go to 3V3 and the "
              "10 kOhm resistor to GND (docs/plan.md 1.2); a KY-018 wired by its printed labels is backwards.")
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
