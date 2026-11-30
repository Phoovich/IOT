"""M5 check: what fusion wrote for one session, as changes over time (posture_state, actuator_events).

From server/, while the stack runs (and fake_publisher.py or the real devices publish):
    docker compose --env-file ../.env run --rm --no-deps -v "$PWD/backend:/app" backend python scripts/fusion_check.py
Options:
    --session S     default: session_id of the newest posture_state / actuator_events point
    --range=-15m    Flux range start (write it with "=", argparse reads -15m as a flag otherwise)
Prints each fan command change (fan_on_int, trigger_source) and each slouch_int change with dist_delta_cm.
Seconds are relative to the first point, so "hunch → slouch_int=1 within 6 s" can be read off directly.
Exit 0 if the session has both measurements.
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from influxdb_client import InfluxDBClient  # noqa: E402

from app.config import SETTINGS  # noqa: E402

LATEST_SESSION = """
from(bucket: "{bucket}") |> range(start: -24h)
  |> filter(fn: (r) => r._measurement == "posture_state" or r._measurement == "actuator_events")
  |> group() |> last()
"""

ROWS = """
from(bucket: "{bucket}") |> range(start: {start})
  |> filter(fn: (r) => r.session_id == "{session}")
  |> filter(fn: (r) => r._measurement == "posture_state" or r._measurement == "actuator_events")
  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")
  |> group() |> sort(columns: ["_time"])
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--session")
    ap.add_argument("--range", default="-15m")
    args = ap.parse_args()

    client = InfluxDBClient(url=SETTINGS.influx_url, token=SETTINGS.influx_token, org=SETTINGS.influx_org)
    q = client.query_api()
    fmt = {"bucket": SETTINGS.influx_bucket, "start": args.range}
    session = args.session
    if not session:
        records = [r for t in q.query(LATEST_SESSION.format(**fmt)) for r in t.records]
        if not records:
            print("no posture_state / actuator_events points in the last 24 h; is the backend running?")
            return 1
        session = records[0].values["session_id"]
    fmt["session"] = session
    rows = [r.values for t in q.query(ROWS.format(**fmt)) for r in t.records]
    client.close()
    print(f"bucket={SETTINGS.influx_bucket} session_id={session} range={args.range}")
    if not rows:
        print("no points")
        return 1
    t0 = rows[0]["_time"]

    def when(row: dict) -> str:
        return f"{row['_time']:%H:%M:%S.%f}"[:-3] + f"Z  +{(row['_time'] - t0).total_seconds():6.1f} s"

    fan = [r for r in rows if r["_measurement"] == "actuator_events"]
    print(f"\nactuator_events: {len(fan)} points, by trigger_source {dict(Counter(r['trigger_source'] for r in fan))}")
    print("  fan command changes (the 5 s refreshes in between are not listed):")
    last = None
    for r in fan:
        cmd = (r.get("fan_on_int"), r["trigger_source"])
        if cmd != last:
            print(f"    {when(r)}  fan_on_int={cmd[0]} trigger_source={cmd[1]}")
            last = cmd

    posture = [r for r in rows if r["_measurement"] == "posture_state"]
    slouched = sum(1 for r in posture if r.get("slouch_int") == 1)
    print(f"\nposture_state: {len(posture)} points, slouch_int=1 in {slouched}")
    print("  first point and every slouch_int change:")
    last = None
    for r in posture:
        if r.get("slouch_int") != last:
            print(f"    {when(r)}  slouch_int={r.get('slouch_int')} dist_delta_cm={r.get('dist_delta_cm')} "
                  f"chair_lean_deg={r.get('chair_lean_deg')}")
            last = r.get("slouch_int")
    deltas = [r["dist_delta_cm"] for r in posture if r.get("dist_delta_cm") is not None]
    if deltas:
        print(f"  dist_delta_cm min {min(deltas):.1f} max {max(deltas):.1f}")
    ok = bool(fan) and bool(posture)
    print(f"\nM5 fusion check: {'PASS' if ok else 'FAIL'} (both measurements written)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
