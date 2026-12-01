"""InfluxDB writer and Flux reader (M4). Field types per docs/plan.md §1.5; casts happen here only."""

import logging
import math
import re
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


# /api/history (M7, for D2): window → aggregateWindow period, about 60-170 points per series.
HISTORY_WINDOWS = {"1h": "1m", "24h": "10m", "7d": "1h"}
# Chart A: perclos + temp_c with fan/phone bands. Chart B: dist_delta_cm + head_pitch_deg with the slouch band.
HISTORY_MEAN = {"vision_state": ("perclos", "head_pitch_deg"), "desk_env": ("temp_c",),
                "posture_state": ("dist_delta_cm",)}
HISTORY_MAX = {"actuator_events": ("fan_on_int", "phone_distraction_int"), "posture_state": ("slouch_int",)}
HISTORY_FIELDS = [f for group in (HISTORY_MEAN, HISTORY_MAX) for fields in group.values() for f in fields]
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def _field_filter(spec: dict[str, tuple[str, ...]]) -> str:
    parts = []
    for measurement, fields in spec.items():
        any_field = " or ".join(f'r._field == "{f}"' for f in fields)
        parts.append(f'(r._measurement == "{measurement}" and ({any_field}))')
    return " or\n      ".join(parts)


def history_flux(window: str, session_id: str | None = None, bucket: str = "") -> str:
    """The md Flux query shape: mean for values, max + toFloat() for the _int events, then union (§1.5)."""
    if window not in HISTORY_WINDOWS:
        raise ValueError(f"window must be one of {sorted(HISTORY_WINDOWS)}")
    if session_id is not None and not SESSION_ID_RE.match(session_id):
        raise ValueError("session_id may only hold letters, digits, '_', '.', '-'")
    every = HISTORY_WINDOWS[window]
    session = f'\n  |> filter(fn: (r) => r.session_id == "{session_id}")' if session_id else ""
    return f"""base = from(bucket: "{bucket or SETTINGS.influx_bucket}")
  |> range(start: -{window}){session}

metrics = base
  |> filter(fn: (r) =>
      {_field_filter(HISTORY_MEAN)})
  |> group(columns: ["_measurement", "_field"])
  |> aggregateWindow(every: {every}, fn: mean, createEmpty: false)

events = base
  |> filter(fn: (r) =>
      {_field_filter(HISTORY_MAX)})
  |> group(columns: ["_measurement", "_field"])
  |> aggregateWindow(every: {every}, fn: max, createEmpty: false)
  |> toFloat()

union(tables: [metrics, events])
  |> sort(columns: ["_time"])
  |> yield(name: "history")
"""


def parse_history(records: Any) -> dict[str, list[dict[str, Any]]]:
    """Flux records → {field: [{"t": ISO-8601 UTC, "v": float}, ...]} with every HISTORY_FIELDS key present."""
    series: dict[str, list[dict[str, Any]]] = {f: [] for f in HISTORY_FIELDS}
    for rec in records:
        field, value = rec.get_field(), rec.get_value()
        if field in series and value is not None:
            series[field].append({"t": rec.get_time().strftime("%Y-%m-%dT%H:%M:%SZ"), "v": float(value)})
    for points in series.values():
        points.sort(key=lambda p: p["t"])
    return series


def query_history(session_id: str | None, window: str) -> dict[str, Any]:
    """/api/history body. Raises ValueError on a bad window/session_id; InfluxDB errors propagate."""
    flux = history_flux(window, session_id)
    with InfluxDBClient(url=SETTINGS.influx_url, token=SETTINGS.influx_token, org=SETTINGS.influx_org,
                        timeout=10_000) as client:
        tables = client.query_api().query(flux)
    return {
        "window": window,
        "every": HISTORY_WINDOWS[window],
        "session_id": session_id,
        "series": parse_history(rec for table in tables for rec in table.records),
    }


# End Session (D3): the C5 SessionStats of one session, aggregated in InfluxDB.
SESSION_STATS_FLUX = """base = from(bucket: "{bucket}")
  |> range(start: -30d)
  |> filter(fn: (r) => r.session_id == "{session}")
pick = (m, f) => base |> filter(fn: (r) => r._measurement == m and r._field == f)

pick(m: "posture_state", f: "slouch_int") |> toFloat() |> mean() |> yield(name: "slouch")
pick(m: "posture_light", f: "motion_rms") |> mean() |> yield(name: "motion")
pick(m: "desk_env", f: "temp_c") |> mean() |> yield(name: "temp")
pick(m: "vision_state", f: "drowsy_int") |> difference() |> filter(fn: (r) => r._value == 1) |> count()
  |> yield(name: "drowsy_rises")
pick(m: "vision_state", f: "drowsy_int") |> first() |> yield(name: "drowsy_first")
readings = base |> filter(fn: (r) =>
  r._measurement == "desk_env" or r._measurement == "vision_state" or r._measurement == "posture_light")
readings |> first() |> keep(columns: ["_time"]) |> yield(name: "first")
readings |> last() |> keep(columns: ["_time"]) |> yield(name: "last")
"""


def session_stats_from(records: Any) -> dict[str, Any]:
    """Flux records (with values["result"] = the yield name) → the C5 SessionStats dict.

    duration_min spans the first to the last device reading; drowsy_count counts drowsy_int 0 → 1 edges (plus one
    if the session starts drowsy); slouch_pct is the share of posture_state ticks with slouch_int 1.
    """
    values: dict[str, Any] = {}
    firsts, lasts = [], []
    for rec in records:
        name = rec.values.get("result")
        if name == "first":
            firsts.append(rec.values["_time"])
        elif name == "last":
            lasts.append(rec.values["_time"])
        elif name not in values:
            values[name] = rec.values.get("_value")
    duration = (max(lasts) - min(firsts)).total_seconds() / 60 if firsts and lasts else 0.0
    slouch, motion, temp = values.get("slouch"), values.get("motion"), values.get("temp")
    return {
        "duration_min": round(max(0.0, duration), 1),
        "drowsy_count": int(values.get("drowsy_rises") or 0) + int(values.get("drowsy_first") == 1),
        "slouch_pct": round(slouch * 100, 1) if slouch is not None else 0.0,
        "mean_motion_rms": round(motion, 4) if motion is not None else 0.0,
        "mean_temp_c": round(temp, 2) if temp is not None else None,
    }


def session_stats(session_id: str) -> dict[str, Any]:
    if not SESSION_ID_RE.match(session_id):
        raise ValueError("bad session_id")
    flux = SESSION_STATS_FLUX.format(bucket=SETTINGS.influx_bucket, session=session_id)
    with InfluxDBClient(url=SETTINGS.influx_url, token=SETTINGS.influx_token, org=SETTINGS.influx_org,
                        timeout=10_000) as client:
        tables = client.query_api().query(flux)
    return session_stats_from(rec for table in tables for rec in table.records)
