"""InfluxDB writer and Flux reader (M4). Field types per docs/plan.md §1.5; casts happen here only."""

import logging
import math
import threading
import time
from typing import Any

from influxdb_client import InfluxDBClient, Point, WriteOptions

from .config import SETTINGS

log = logging.getLogger(__name__)

MEASUREMENTS = {
    "posture_light": {"chair_tilt_deg": float, "motion_rms": float, "ldr_raw": int, "light_ok_int": int},
    "desk_env": {"dist_cm": float, "seated_int": int, "too_close_int": int, "phone_docked_int": int, "temp_c": float},
    "vision_state": {
        "ear": float, "head_pitch_deg": float, "perclos": float, "drowsy_int": int,
        "phone_conf": float, "yolo_active_int": int, "fps": float,
    },
    "posture_state": {"slouch_int": int, "dist_delta_cm": float, "chair_lean_deg": float},
    "actuator_events": {"fan_on_int": int, "phone_distraction_int": int},
}

# Tags besides session_id (which every point carries). §1.5: actuator_events has trigger_source.
TAGS: dict[str, set[str]] = {"actuator_events": {"trigger_source"}}


def _cast(measurement: str, field: str, kind: type, value: Any) -> int | float | None:
    if value is None:
        return None
    if isinstance(value, str):
        raise ValueError(f"{measurement}.{field}: expected a number, got {value!r}")
    if kind is int:
        if isinstance(value, float) and not value.is_integer():
            raise ValueError(f"{measurement}.{field}: expected an integer, got {value!r}")
        return int(value)
    out = float(value)
    if not math.isfinite(out):
        log.warning("dropping non-finite %s.%s=%r", measurement, field, value)
        return None
    return out


def to_point(
    measurement: str, fields: dict[str, Any], session_id: str, tags: dict[str, str] | None = None,
    time_ns: int | None = None,
) -> Point:
    """Build a Point with §1.5 field types. None and non-finite values are left out (sensor missing)."""
    schema = MEASUREMENTS.get(measurement)
    if schema is None:
        raise ValueError(f"unknown measurement {measurement!r}")
    if not session_id:
        raise ValueError("session_id is required on every point")
    unknown = set(fields) - set(schema)
    if unknown:
        raise ValueError(f"{measurement}: unknown fields {sorted(unknown)}")
    bad_tags = set(tags or {}) - TAGS.get(measurement, set())
    if bad_tags:
        raise ValueError(f"{measurement}: unknown tags {sorted(bad_tags)}")

    point = Point(measurement).tag("session_id", session_id)
    for key, value in sorted((tags or {}).items()):
        point = point.tag(key, value)
    written = 0
    for name, value in fields.items():
        cast = _cast(measurement, name, schema[name], value)
        if cast is not None:
            point = point.field(name, cast)
            written += 1
    if not written:
        raise ValueError(f"{measurement}: no fields left to write")
    return point.time(time_ns if time_ns is not None else time.time_ns())


class InfluxWriter:
    """Batching writer: points flush in a background thread, so a slow or down InfluxDB never blocks MQTT."""

    def __init__(self, url: str = "", token: str = "", org: str = "", bucket: str = "") -> None:
        self.bucket = bucket or SETTINGS.influx_bucket
        self._client = InfluxDBClient(
            url=url or SETTINGS.influx_url, token=token or SETTINGS.influx_token, org=org or SETTINGS.influx_org
        )
        self._write_api = self._client.write_api(
            write_options=WriteOptions(batch_size=200, flush_interval=1_000, retry_interval=2_000, max_retries=3),
            error_callback=lambda conf, data, exc: log.error("influx write failed: %s", exc),
        )

    def write_point(
        self, measurement: str, fields: dict[str, Any], session_id: str, tags: dict[str, str] | None = None
    ) -> None:
        self._write_api.write(bucket=self.bucket, record=to_point(measurement, fields, session_id, tags))

    def close(self) -> None:
        self._write_api.close()  # flushes pending points
        self._client.close()


_default: InfluxWriter | None = None
_default_lock = threading.Lock()


def default_writer() -> InfluxWriter:
    global _default
    with _default_lock:
        if _default is None:
            _default = InfluxWriter()
        return _default


def write_point(measurement: str, fields: dict, session_id: str, tags: dict | None = None) -> None:
    """Write one point through the shared writer (M5 posture_state / actuator_events use this too)."""
    default_writer().write_point(measurement, fields, session_id, tags)


def close_default_writer() -> None:
    global _default
    with _default_lock:
        if _default is not None:
            _default.close()
            _default = None


def query_history(session_id: str, window: str) -> list[dict]:
    raise NotImplementedError("M7")
