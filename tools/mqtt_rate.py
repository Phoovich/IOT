"""Measure a topic's message rate: python tools/mqtt_rate.py <topic> <seconds> [--host H]. Used by M2/M3 checks."""

import argparse


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("topic")
    p.add_argument("seconds", type=float)
    p.add_argument("--host", default="localhost")
    p.parse_args()
    raise NotImplementedError("M2")


if __name__ == "__main__":
    main()
