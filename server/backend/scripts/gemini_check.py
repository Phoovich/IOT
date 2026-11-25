"""C5 check (plan §4): 10 sample crops → 10/10 parse against schema, p95 latency < 5 s; coach fixture → non-empty Thai summary.

Live (needs GEMINI_API_KEY in ../.env), from server/:
    docker compose --env-file ../.env run --rm --no-deps -v "$PWD/backend:/app" backend python scripts/gemini_check.py
(Git Bash on Windows: prefix MSYS_NO_PATHCONV=1 and use "$(cd backend && pwd -W)" for the mount source.)
Offline, no key (fake client, proves the plumbing only):
    ... backend python scripts/gemini_check.py --mock
Other crops (e.g. real RPi privacy crops): --crops DIR
Free tier allows 5 requests/min per model, so live calls are spaced by --pace (13 s); latency is per call.
"""

import argparse
import asyncio
import json
import math
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import gemini  # noqa: E402
from tests.fakes import FakeGemini  # noqa: E402

THAI = re.compile(r"[฀-๿]")
P95_LIMIT_MS = 5000


def p95(values: list[int]) -> int:
    """Nearest-rank p95 (for 10 samples this is the max)."""
    s = sorted(values)
    return s[math.ceil(0.95 * len(s)) - 1]


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--crops", type=Path, default=ROOT / "tests/fixtures/crops")
    ap.add_argument("--fixture", type=Path, default=ROOT / "tests/fixtures/coach_session.json")
    ap.add_argument("--mock", action="store_true", help="use the offline fake client instead of Gemini")
    ap.add_argument("--pace", type=float, default=None, help="seconds between live calls (default 13, mock 0)")
    args = ap.parse_args()

    crops = sorted(args.crops.glob("*.jpg"))
    pace = args.pace if args.pace is not None else (0.0 if args.mock else 13.0)
    client = FakeGemini(labels={p.read_bytes(): p.stem for p in crops}) if args.mock else None
    print(f"mode={'MOCK (no network)' if args.mock else 'LIVE'} model={gemini.SETTINGS.gemini_model} "
          f"timeout={gemini.SETTINGS.gemini_timeout_s}s crops={len(crops)} pace={pace}s")

    ok, latencies = 0, []
    for i, path in enumerate(crops):
        if i:
            await asyncio.sleep(pace)
        t0 = time.perf_counter()
        try:
            payload = await gemini.ai_verify(path.read_bytes(), client)
        except Exception as exc:  # report every failure, keep going
            latencies.append(round((time.perf_counter() - t0) * 1000))
            print(f"  FAIL {path.name:<16} {type(exc).__name__}: {str(exc)[:160]}")
            continue
        ok += 1
        latencies.append(payload.latency_ms)
        print(f"  ok   {path.name:<16} desk/ai/verify {payload.model_dump_json()}")

    lat_p95 = p95(latencies) if latencies else 0
    verify_pass = bool(crops) and ok == len(crops) and lat_p95 < P95_LIMIT_MS
    print(f"verify: {ok}/{len(crops)} parsed, latency ms min={min(latencies, default=0)} "
          f"p95={lat_p95} (limit {P95_LIMIT_MS}) -> {'PASS' if verify_pass else 'FAIL'}")

    stats = json.loads(args.fixture.read_text(encoding="utf-8"))
    print(f"coach input: {json.dumps(stats)}")
    await asyncio.sleep(pace)
    try:
        t0 = time.perf_counter()
        summary = (await gemini.coach(stats, client)).coaching_summary
        coach_ms = round((time.perf_counter() - t0) * 1000)
        coach_pass = bool(summary.strip()) and bool(THAI.search(summary))
        print(f"coach ({coach_ms} ms): {summary}")
    except Exception as exc:
        coach_pass = False
        print(f"coach FAIL {type(exc).__name__}: {str(exc)[:160]}")
    print(f"coach: non-empty Thai coaching_summary -> {'PASS' if coach_pass else 'FAIL'}")

    passed = verify_pass and coach_pass
    print(f"C5 check: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main()))
