"""Capture ESP32-S3 native-USB serial output for N seconds.

Usage: python tools/serial_capture.py [--port /dev/cu.usbmodem1101] [--seconds 15]
DTR/RTS stay low so opening the port does not hold the chip in reset.
"""

import argparse
import glob
import time

import serial


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", default=None)
    p.add_argument("--seconds", type=float, default=15.0)
    args = p.parse_args()
    port = args.port or sorted(glob.glob("/dev/cu.usbmodem*"))[0]

    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, 115200, 1
    s.dtr = False
    s.rts = False
    s.open()
    end = time.time() + args.seconds
    while time.time() < end:
        line = s.readline().decode(errors="replace").rstrip()
        if line:
            print(line, flush=True)


if __name__ == "__main__":
    main()
