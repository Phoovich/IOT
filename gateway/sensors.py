"""HC-SR04 (H6) and KY-001 DS18B20 (H7) readers."""

from dataclasses import dataclass
from glob import glob

from config import CONFIG


@dataclass
class DeskEnv:
    dist_cm: float | None
    seated_int: int
    too_close_int: int
    temp_c: float | None


class DistanceReader:
    """gpiozero DistanceSensor; max_distance bounds the echo wait (H6)."""

    def __init__(self) -> None:
        self._sensor = None  # TODO(H6): gpiozero.DistanceSensor(echo=24, trigger=23, max_distance=2)

    def read_cm(self) -> float | None:
        raise NotImplementedError("H6")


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
