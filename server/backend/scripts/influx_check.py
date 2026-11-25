"""M4 check (plan §4): the md Flux query returns rows, and every §1.5 field has rows of the right type.

From server/, while the stack runs (and fake_publisher.py or the real devices publish):
    docker compose --env-file ../.env run --rm --no-deps -v "$PWD/backend:/app" backend python scripts/influx_check.py
Options:
    --session S               default: session_id of the newest posture_light point
    --range=-10m              Flux range start (write it with "=", argparse reads -10m as a flag otherwise)
    --write-backend-samples   first write one posture_state and one actuator_events point (trigger_source=m4_check)
                              through app.influx_io: stand-in until M5/M7 produce these measurements
Exit 0 only if every §1.5 field has rows and its stored type matches §1.5.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from influxdb_client import InfluxDBClient  # noqa: E402

from app.config import SETTINGS  # noqa: E402
from app.influx_io import MEASUREMENTS, TAGS, InfluxWriter  # noqa: E402

# docs/idea_b_v2_focusdesk.md Flux query, with posture_light.pitch_deg → chair_tilt_deg and slouch_int read
# from posture_state (plan §4 M4).
MD_QUERY = """
metrics = from(bucket: "{bucket}")
  |> range(start: {start})
  |> filter(fn: (r) => r.session_id == "{session}")
  |> filter(fn: (r) =>
      (r._measurement == "vision_state" and (r._field == "ear" or r._field == "perclos" or r._field == "head_pitch_deg")) or
      (r._measurement == "desk_env" and r._field == "temp_c") or
      (r._measurement == "posture_light" and r._field == "chair_tilt_deg")
  )
  |> group(columns: ["_measurement", "_field"])
  |> aggregateWindow(every: 1m, fn: mean, createEmpty: false)

events = from(bucket: "{bucket}")
  |> range(start: {start})
  |> filter(fn: (r) => r.session_id == "{session}")
  |> filter(fn: (r) =>
      (r._measurement == "actuator_events" and (r._field == "fan_on_int" or r._field == "phone_distraction_int")) or
      (r._measurement == "posture_state" and r._field == "slouch_int")
  )
  |> group(columns: ["_measurement", "_field"])
  |> aggregateWindow(every: 1m, fn: max, createEmpty: false)
  |> toFloat()

union(tables: [metrics, events])
  |> sort(columns: ["_time"])
  |> yield(name: "focusdesk_session_history")
"""

FIELDS_QUERY = """
data = from(bucket: "{bucket}") |> range(start: {start}) |> filter(fn: (r) => r.session_id == "{session}")
  |> group(columns: ["_measurement", "_field"])
data |> count() |> yield(name: "count")
data |> last() |> yield(name: "last")
"""

LATEST_SESSION = """
from(bucket: "{bucket}") |> range(start: -24h)
  |> filter(fn: (r) => r._measurement == "posture_light" and r._field == "ldr_raw")
  |> group() |> last()
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--session")
    ap.add_argument("--range", default="-10m")
    ap.add_argument("--write-backend-samples", action="store_true")
    args = ap.parse_args()

    client = InfluxDBClient(url=SETTINGS.influx_url, token=SETTINGS.influx_token, org=SETTINGS.influx_org)
    q = client.query_api()
    fmt = {"bucket": SETTINGS.influx_bucket, "start": args.range}

    session = args.session
    if not session:
        tables = q.query(LATEST_SESSION.format(**fmt))
        records = [r for t in tables for r in t.records]
        if not records:
            print("no posture_light points in the last 24 h; is the publisher running?")
            return 1
        session = records[0].values["session_id"]
    fmt["session"] = session
    print(f"bucket={SETTINGS.influx_bucket} session_id={session} range={args.range}")

    if args.write_backend_samples:
        writer = InfluxWriter()
        writer.write_point("posture_state", {"slouch_int": 0, "dist_delta_cm": 1.5, "chair_lean_deg": 0.8}, session)
        writer.write_point("actuator_events", {"fan_on_int": 1, "phone_distraction_int": 0}, session,
                           {"trigger_source": "m4_check"})
        writer.close()
        print("wrote stand-in posture_state + actuator_events points (trigger_source=m4_check)")

    rows: dict[tuple[str, str], int] = {}
    for table in q.query(MD_QUERY.format(**fmt)):
        for rec in table.records:
            key = (rec.get_measurement(), rec.get_field())
            rows[key] = rows.get(key, 0) + 1
    print("\nmd Flux query (1 m windows) rows per series:")
    for (m, f), n in sorted(rows.items()):
        print(f"  {m:<16} {f:<22} {n}")

    counts: dict[tuple[str, str], int] = {}
    last: dict[tuple[str, str], dict] = {}
    for table in q.query(FIELDS_QUERY.format(**fmt)):
        for rec in table.records:
            key = (rec.get_measurement(), rec.get_field())
            if rec.values["result"] == "count":
                counts[key] = rec.get_value()
            else:
                last[key] = rec.values

    print("\n§1.5 field coverage (raw points this session):")
    print(f"  {'measurement':<16} {'field':<22} {'points':>6}  {'type':<5} {'want':<5} last value / tags")
    ok = True
    for measurement, fields in MEASUREMENTS.items():
        for field, want in fields.items():
            key = (measurement, field)
            n = counts.get(key, 0)
            rec = last.get(key, {})
            value = rec.get("_value")
            got = type(value).__name__ if key in last else "-"
            tags = {k: rec[k] for k in ("session_id", *sorted(TAGS.get(measurement, ()))) if k in rec}
            good = n > 0 and isinstance(value, want) and not isinstance(value, bool)
            ok &= good
            print(f"  {measurement:<16} {field:<22} {n:>6}  {got:<5} {want.__name__:<5} {value!r} {tags}"
                  + ("" if good else "   <-- MISSING/WRONG TYPE"))
    extra = sorted(set(counts) - {(m, f) for m, fs in MEASUREMENTS.items() for f in fs})
    if extra:
        ok = False
        print(f"  fields not in §1.5: {extra}")
    print(f"\nM4 field check: {'PASS' if ok else 'FAIL'}")
    client.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
