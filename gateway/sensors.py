"""HC-SR04 (H6) and KY-001 DS18B20 (H7) readers.

H6 checks, run on the Pi from gateway/: `python sensors.py distance 30 60 100`, `python sensors.py empty`.
"""

import argparse
import platform
import statistics
import sys
import threading
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from glob import glob

from config import CONFIG

TRIGGER_PULSE_S = 10e-6  # HC-SR04 datasheet: trigger high for at least 10 us
MEDIAN_READS = 5
DISTANCE_TOLERANCE_CM = 3.0
EMPTY_MAX_CALL_S = 0.035


@dataclass
class DeskEnv:
    dist_cm: float | None
    seated_int: int
    too_close_int: int
    temp_c: float | None


class DistanceReader:
    """HC-SR04 on gpiozero pins, one ping per read_cm(). One caller thread only (M3's desk_env thread)."""

    def __init__(self, pin_factory=None) -> None:
        from gpiozero import InputDevice, OutputDevice  # here, so `import sensors` works without gpiozero

        self._trigger = OutputDevice(CONFIG.pins.trig, initial_value=False, pin_factory=pin_factory)
        self._echo = InputDevice(CONFIG.pins.echo, pull_up=False, pin_factory=pin_factory)
        self._rise: float | None = None
        self._fall: float | None = None
        self._fell = threading.Event()
        self.pings_sent = 0
        self._echo.pin.edges = "both"
        self._echo.pin.bounce = None
        self._echo.pin.when_changed = self._on_edge

    def _on_edge(self, ticks: float, state: bool) -> None:
        if state:
            self._rise = ticks
        else:
            self._fall = ticks
            self._fell.set()

    def read_cm(self) -> float | None:
        if self._echo.is_active:
            return None  # the last ping's no-target pulse has not ended yet
        self._rise = self._fall = None
        self._fell.clear()
        self.pings_sent += 1
        self._trigger.on()
        time.sleep(TRIGGER_PULSE_S)
        self._trigger.off()
        if not self._fell.wait(CONFIG.hc_sr04_echo_timeout_s):
            return None
        rise, fall = self._rise, self._fall
        if rise is None:
            return None
        cm = self._echo.pin_factory.ticks_diff(fall, rise) * CONFIG.speed_of_sound_m_s / 2 * 100
        return cm if 0 < cm < CONFIG.hc_sr04_max_distance_m * 100 else None

    def pings(self, n: int) -> list[float | None]:
        return [self.read_cm() for _ in _ping_slots(n)]

    def median_cm(self, n: int = MEDIAN_READS) -> float | None:
        return majority_median(self.pings(n))

    def close(self) -> None:
        self._echo.close()
        self._trigger.close()


def _ping_slots(n: int) -> Iterator[None]:
    """Yields n times, each at least CONFIG.hc_sr04_ping_gap_s after the one before."""
    next_at = time.perf_counter()
    for _ in range(n):
        time.sleep(max(0.0, next_at - time.perf_counter()))
        next_at = time.perf_counter() + CONFIG.hc_sr04_ping_gap_s
        yield


def majority_median(reads: Sequence[float | None]) -> float | None:
    """Median of the valid reads, or None unless they are a strict majority of all reads."""
    valid = [r for r in reads if r is not None]
    return statistics.median(valid) if 2 * len(valid) > len(reads) else None


class TemperatureReader:
    """Reads /sys/bus/w1/devices/28-*/temperature (millidegrees C) via kernel w1-gpio (H7)."""

    def __init__(self) -> None:
        paths = glob("/sys/bus/w1/devices/28-*/temperature")
        self._path = paths[0] if paths else None

    def read_c(self) -> float | None:
        raise NotImplementedError("H7")


def classify(dist_cm: float | None, temp_c: float | None) -> DeskEnv:
    seated = dist_cm is not None and dist_cm < CONFIG.seated_max_cm
    too_close = dist_cm is not None and dist_cm < CONFIG.too_close_cm
    return DeskEnv(dist_cm, int(seated), int(too_close), temp_c)


def _fmt(cm: float | None) -> str:
    return "none" if cm is None else f"{cm:.1f}"


def cmd_distance(args: argparse.Namespace) -> int:
    reader = DistanceReader()
    hits = 0
    try:
        for target in args.targets:
            input(f"place a flat target at {target:g} cm, then press Enter")
            reads = reader.pings(MEDIAN_READS)
            median = majority_median(reads)
            hits += median is not None and abs(median - target) <= DISTANCE_TOLERANCE_CM
            print(f"target {target:g} cm: reads {' '.join(_fmt(r) for r in reads)} -> median {_fmt(median)}")
    finally:
        reader.close()
    verdict = "PASS" if hits == len(args.targets) else "FAIL"
    print(f"H6 distance: host={platform.node()} median of {MEDIAN_READS} within +-{DISTANCE_TOLERANCE_CM:g} cm "
          f"for {hits}/{len(args.targets)} targets -> {verdict}")
    return 0 if verdict == "PASS" else 2


def cmd_empty(args: argparse.Namespace) -> int:
    reader = DistanceReader()
    print(f"H6 empty: {args.reads} reads with nothing within {CONFIG.hc_sr04_max_distance_m:g} m of the sensor")
    values: list[float] = []
    slowest = 0.0
    start = time.perf_counter()
    try:
        for _ in _ping_slots(args.reads):
            t0 = time.perf_counter()
            cm = reader.read_cm()
            slowest = max(slowest, time.perf_counter() - t0)
            if cm is not None:
                values.append(cm)
    finally:
        reader.close()
    wall = time.perf_counter() - start
    # A read that finds the echo still high returns None without pinging, so None alone does not prove the timeout ran.
    pinged = reader.pings_sent
    verdict = "PASS" if not values and pinged == args.reads and slowest <= EMPTY_MAX_CALL_S else "FAIL"
    shown = f" ({' '.join(_fmt(v) for v in values[:10])})" if values else ""
    print(f"H6 empty: host={platform.node()} reads={args.reads} pinged={pinged} none={args.reads - len(values)} "
          f"values={len(values)}{shown} slowest_call_ms={slowest * 1000:.1f} wall_s={wall:.1f} -> {verdict} "
          f"(want every read pinged and None, each call <= {EMPTY_MAX_CALL_S * 1000:g} ms)")
    return 0 if verdict == "PASS" else 2


def _positive_int(text: str) -> int:
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, got {n}")
    return n


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="H6 checks for the HC-SR04 on the Pi. The multimeter check stays manual.")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("distance", help=f"median of {MEDIAN_READS} reads within +-{DISTANCE_TOLERANCE_CM:g} cm "
                                        "of each target")
    d.add_argument("targets", type=float, nargs="+", help="target distances in cm, e.g. 30 60 100")
    e = sub.add_parser("empty", help=f"no target: every read None, each call <= {EMPTY_MAX_CALL_S * 1000:g} ms")
    e.add_argument("--reads", type=_positive_int, default=1000)
    args = p.parse_args(argv)
    return {"distance": cmd_distance, "empty": cmd_empty}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
