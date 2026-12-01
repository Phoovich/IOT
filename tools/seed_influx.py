"""Write 7 days of synthetic points under session_id=seed for D2 (docs/plan.md §4), so the 1h / 24h / 7d charts
have something to draw before the devices have run for a week. Synthetic: never mix it into evaluation numbers.

Run in the backend image (influxdb-client, INFLUX_* from .env), from server/:
    docker compose --env-file ../.env run --rm --no-deps -v "$(cd .. && pwd):/repo" -w /repo backend \
        python tools/seed_influx.py --clear
Options: --days 7, --step 60 (seconds between points), --session seed, --clear (delete earlier seed points first),
--seed 1 (random seed). The dashboard shows it with the session filter "seed", or mixed in with "all".

Shape: study blocks every day (09:00-11:00, 13:30-16:00, 19:30-22:30 Bangkok time, start/end jittered) plus a block
running up to now, so the 1h window has data. Inside a block, once per --step: afternoon and late-night drowsiness
(perclos above 0.30 → drowsy_int, fan DROWSY), a midday heat cycle (fan HEAT above 30 °C), 10-20 min slouch
stretches (dist_delta_cm ~14, head +12°, slouch_int 1) and 2-5 min phone breaks (phone_distraction_int 1). All five
§1.5 measurements are written through app.influx_io.to_point, so the field types are the production ones.
"""

from __future__ import annotations

import argparse
import math
import random
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server" / "backend"))

from influxdb_client import InfluxDBClient  # noqa: E402
from influxdb_client.client.write_api import SYNCHRONOUS  # noqa: E402

from app.config import SETTINGS  # noqa: E402
from app.influx_io import to_point  # noqa: E402

BKK = timedelta(hours=7)
BLOCKS = [(9.0, 11.0), (13.5, 16.0), (19.5, 22.5)]  # local hours
DIST_BASELINE_CM, PITCH_NEUTRAL, CHAIR_TILT_NEUTRAL = 55.0, 10.0, 4.0


def blocks(now: datetime, days: int, rng: random.Random) -> list[tuple[datetime, datetime]]:
    """Study blocks in UTC over the last `days`, ending with one that runs up to `now`."""
    out = []
    first_day = (now + BKK).date() - timedelta(days=days)
    for d in range(days + 1):
        day = datetime.combine(first_day + timedelta(days=d), datetime.min.time(), tzinfo=UTC) - BKK
        for start_h, end_h in BLOCKS:
            start = day + timedelta(hours=start_h, minutes=rng.uniform(-20, 20))
            end = day + timedelta(hours=end_h, minutes=rng.uniform(-20, 20))
            if start < now - timedelta(days=days) or start >= now:
                continue
            out.append((start, min(end, now - timedelta(minutes=70))))
    out = [(s, e) for s, e in out if e > s]
    out.append((now - timedelta(minutes=65), now))  # the current block: the 1h window always has data
    return out


def episodes(start: datetime, end: datetime, rng: random.Random, every_min: float, length: tuple[float, float]):
    """Random [a, b) stretches inside a block, about one per `every_min` minutes."""
    out, t = [], start
    while True:
        t += timedelta(minutes=rng.expovariate(1 / every_min))
        if t >= end:
            return out
        out.append((t, t + timedelta(minutes=rng.uniform(*length))))
        t = out[-1][1]


def inside(t: datetime, spans: list[tuple[datetime, datetime]]) -> bool:
    return any(a <= t < b for a, b in spans)


def points_for_block(start: datetime, end: datetime, step_s: int, session: str, rng: random.Random):
    slouches = episodes(start, end, rng, every_min=45, length=(10, 20))
    phones = episodes(start, end, rng, every_min=50, length=(2, 5))
    t = start
    while t < end:
        local_h = ((t + BKK).hour + (t + BKK).minute / 60)
        # drowsiness: post-lunch dip around 14:30 and late night after 21:30
        dip = math.exp(-((local_h - 14.6) ** 2) / 0.35) + max(0.0, local_h - 21.5) * 0.35
        perclos = min(0.9, max(0.0, 0.07 + 0.32 * dip + rng.gauss(0, 0.03)))
        drowsy = int(perclos > 0.30)
        temp = 28.0 + 3.6 * math.exp(-((local_h - 14.0) ** 2) / 6.0) + rng.gauss(0, 0.25)
        slouch = inside(t, slouches)
        phone = inside(t, phones)
        dist = DIST_BASELINE_CM - (14.0 if slouch else 0.0) + rng.gauss(0, 1.5)
        pitch = PITCH_NEUTRAL + (12.0 if slouch else 0.0) + (8.0 if phone else 0.0) + rng.gauss(0, 1.5)
        ear = max(0.05, 0.28 - 0.35 * max(0.0, perclos - 0.1) + rng.gauss(0, 0.01))
        phone_conf = min(0.99, max(0.0, rng.gauss(0.78, 0.08))) if phone else 0.0
        tilt = CHAIR_TILT_NEUTRAL + rng.gauss(0, 0.6)
        motion = max(0.005, rng.gauss(0.05 if phone else 0.028, 0.008))
        fan_reason = "DROWSY" if drowsy else "HEAT" if temp > 30.0 else "OFF"
        ns = int(t.timestamp() * 1e9)
        yield to_point("vision_state", {"ear": ear, "head_pitch_deg": pitch, "perclos": perclos, "drowsy_int": drowsy,
                                        "phone_conf": phone_conf, "yolo_active_int": int(phone), "fps": 14.5 if not phone else 9.8},
                       session, time_ns=ns)
        yield to_point("desk_env", {"dist_cm": dist, "seated_int": 1, "too_close_int": int(dist < 40),
                                    "phone_docked_int": int(not phone), "temp_c": temp}, session, time_ns=ns)
        yield to_point("posture_light", {"chair_tilt_deg": tilt, "motion_rms": motion, "ldr_raw": 2100 + int(rng.gauss(0, 40)),
                                         "light_ok_int": 1}, session, time_ns=ns)
        yield to_point("posture_state", {"slouch_int": int(slouch), "dist_delta_cm": DIST_BASELINE_CM - dist,
                                         "chair_lean_deg": abs(CHAIR_TILT_NEUTRAL) - abs(tilt)}, session, time_ns=ns)
        yield to_point("actuator_events", {"fan_on_int": int(fan_reason != "OFF")}, session,
                       {"trigger_source": fan_reason}, time_ns=ns)
        yield to_point("actuator_events", {"phone_distraction_int": int(phone)}, session,
                       {"trigger_source": "yolo" if phone else "none"}, time_ns=ns)
        t += timedelta(seconds=step_s)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--step", type=int, default=60, help="seconds between points")
    ap.add_argument("--session", default="seed")
    ap.add_argument("--clear", action="store_true", help="delete earlier points of this session first")
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()

    rng = random.Random(args.seed)
    now = datetime.now(UTC).replace(microsecond=0)
    with InfluxDBClient(url=SETTINGS.influx_url, token=SETTINGS.influx_token, org=SETTINGS.influx_org,
                        timeout=60_000) as client:
        if args.clear:
            client.delete_api().delete(now - timedelta(days=args.days + 2), now + timedelta(minutes=1),
                                       f'session_id="{args.session}"', bucket=SETTINGS.influx_bucket,
                                       org=SETTINGS.influx_org)
            print(f"deleted earlier session_id={args.session} points")
        write = client.write_api(write_options=SYNCHRONOUS)
        spans = blocks(now, args.days, rng)
        total, batch = 0, []
        for start, end in spans:
            for p in points_for_block(start, end, args.step, args.session, rng):
                batch.append(p)
                if len(batch) >= 5000:
                    write.write(bucket=SETTINGS.influx_bucket, record=batch)
                    total += len(batch)
                    batch = []
        if batch:
            write.write(bucket=SETTINGS.influx_bucket, record=batch)
            total += len(batch)
    minutes = sum((e - s).total_seconds() for s, e in spans) / 60
    print(f"wrote {total} points, {len(spans)} study blocks ({minutes / 60:.1f} h) over {args.days} days, "
          f"session_id={args.session}, step {args.step} s, last point {now:%Y-%m-%d %H:%M}Z")
    return 0


if __name__ == "__main__":
    sys.exit(main())
