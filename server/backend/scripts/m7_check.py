"""M7 check (plan §4) against the running stack; run it while scripts/fake_publisher.py (or the devices) publish.

    docker compose --env-file ../.env run --rm --no-deps -v "$PWD/backend:/app" backend python scripts/m7_check.py

1. latest-frame: a SIMULATED Pi thread posts a JPEG to /api/upload-frame every 1.5 s (until vision.py stream runs on
   the Pi); GET /api/latest-frame.jpg must be a valid JPEG < 3 s old.
2. verify-phone: POST a crop (default tests/fixtures/crops/phone_1.jpg, a synthetic drawing with no face) while
   subscribed to desk/ai/verify; the payload must arrive. A second POST right after must be throttled (429).
   Uses one real Gemini request.
3. /ws/live for --ws-seconds (30): every 1 s bucket must hold >= 1 message.
4. /api/history?window=1h|24h|7d must each answer 200.
Exit 0 only if all four pass.
"""

import argparse
import json
import os
import sys
import threading
import time
from collections import Counter
from pathlib import Path

import httpx
import paho.mqtt.client as mqtt
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[1]
CROPS = ROOT / "tests" / "fixtures" / "crops"


def is_jpeg(data: bytes) -> bool:
    return data.startswith(b"\xff\xd8\xff") and data.rstrip(b"\x00").endswith(b"\xff\xd9")


def simulated_pi(api: httpx.Client, frame: bytes, stop: threading.Event, sent: Counter) -> None:
    while not stop.is_set():
        r = api.post("/api/upload-frame", files={"file": ("frame.jpg", frame, "image/jpeg")})
        sent[r.status_code] += 1
        stop.wait(1.5)


def check_frame(api: httpx.Client) -> bool:
    r = api.get("/api/latest-frame.jpg")
    age = float(r.headers.get("x-frame-age-s", "inf"))
    ok = r.status_code == 200 and r.headers.get("content-type") == "image/jpeg" and is_jpeg(r.content) and age < 3
    print(f"[1] GET /api/latest-frame.jpg -> {r.status_code} {r.headers.get('content-type')} {len(r.content)} bytes, "
          f"JPEG SOI/EOI {is_jpeg(r.content)}, X-Frame-Age-S {age:.2f} (< 3) -> {'PASS' if ok else 'FAIL'}")
    return ok


def check_verify(api: httpx.Client, mqtt_host: str, crop: bytes) -> bool:
    got: list[tuple[str, bytes]] = []
    arrived = threading.Event()
    sub = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"m7-check-{os.getpid()}")
    sub.on_connect = lambda c, u, f, rc, p: c.subscribe("desk/ai/verify", qos=1)
    sub.on_message = lambda c, u, m: (got.append((m.topic, m.payload)), arrived.set())
    sub.connect(mqtt_host, 1883, keepalive=15)
    sub.loop_start()
    time.sleep(1.0)
    r = api.post("/api/verify-phone", files={"file": ("crop.jpg", crop, "image/jpeg")})
    print(f"[2] POST /api/verify-phone -> {r.status_code} {r.text}")
    if r.status_code in (429, 502, 503, 504):  # Gemini slow or busy: wait as the backend says, try once more
        wait = float(r.headers.get("retry-after", "13"))
        print(f"    retrying once after Retry-After {wait:g} s")
        time.sleep(wait + 0.5)
        r = api.post("/api/verify-phone", files={"file": ("crop.jpg", crop, "image/jpeg")})
        print(f"    POST /api/verify-phone -> {r.status_code} {r.text}")
    arrived.wait(5)
    sub.loop_stop()
    sub.disconnect()
    for topic, payload in got:
        print(f"    mosquitto: {topic} {payload.decode()}")
    ok = r.status_code == 200 and bool(got)
    if ok:
        body = r.json()
        ok = json.loads(got[0][1]) == {k: body[k] for k in ("using_phone_int", "object_seen", "latency_ms")}
    r2 = api.post("/api/verify-phone", files={"file": ("crop.jpg", crop, "image/jpeg")})
    print(f"    second POST at once -> {r2.status_code} Retry-After={r2.headers.get('retry-after')} {r2.text}")
    ok = ok and r2.status_code == 429 and r2.headers.get("retry-after") is not None
    print(f"    desk/ai/verify published and equal to the response, second call throttled -> {'PASS' if ok else 'FAIL'}")
    return ok


def check_ws(url: str, seconds: float) -> bool:
    msgs: list[tuple[float, dict]] = []
    with connect(url, open_timeout=10) as ws:
        t0 = time.monotonic()
        while (now := time.monotonic()) - t0 < seconds:
            try:
                raw = ws.recv(timeout=seconds - (now - t0))
            except TimeoutError:
                break  # the run ended between two messages
            msgs.append((time.monotonic() - t0, json.loads(raw)))
    buckets = Counter(int(t) for t, _ in msgs if t < seconds)
    per_s = [buckets.get(i, 0) for i in range(int(seconds))]
    ok = min(per_s) >= 1
    print(f"[3] /ws/live {len(msgs)} messages in {seconds:g} s ({len(msgs) / seconds:.2f}/s), "
          f"per-second min {min(per_s)} max {max(per_s)} -> {'PASS' if ok else 'FAIL'}")
    last = msgs[-1][1]
    print("    last message:")
    print("    " + json.dumps(last, indent=2).replace("\n", "\n    "))
    statuses = Counter(m["session"]["status"] for _, m in msgs)
    print(f"    session.status over the run: {dict(statuses)}; readings present in last: "
          f"{[k for k, v in last['readings'].items() if v is not None]}")
    return ok


def check_history(api: httpx.Client) -> bool:
    ok = True
    for window in ("1h", "24h", "7d"):
        t0 = time.monotonic()
        r = api.get("/api/history", params={"window": window})
        ms = (time.monotonic() - t0) * 1000
        points = {k: len(v) for k, v in r.json().get("series", {}).items()} if r.status_code == 200 else r.text
        print(f"[4] GET /api/history?window={window} -> {r.status_code} in {ms:.0f} ms, points per series {points}")
        ok &= r.status_code == 200
    print(f"    all three 200 -> {'PASS' if ok else 'FAIL'}")
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://backend:8000")
    ap.add_argument("--mqtt-host", default=os.getenv("MQTT_HOST", "mosquitto"))
    ap.add_argument("--crop", type=Path, default=CROPS / "phone_1.jpg")
    ap.add_argument("--frame", type=Path, default=CROPS / "notebook.jpg", help="stand-in for the Pi's annotated frame")
    ap.add_argument("--ws-seconds", type=float, default=30.0)
    args = ap.parse_args()

    api = httpx.Client(base_url=args.base, timeout=15.0)
    stop, sent = threading.Event(), Counter()
    pi = threading.Thread(target=simulated_pi, args=(api, args.frame.read_bytes(), stop, sent), daemon=True)
    pi.start()
    print(f"M7 check against {args.base}; SIMULATED Pi uploads {args.frame.name} every 1.5 s")
    try:
        time.sleep(2.0)
        results = {"latest-frame": check_frame(api)}
        results["verify-phone"] = check_verify(api, args.mqtt_host, args.crop.read_bytes())
        results["ws-live"] = check_ws(args.base.replace("http", "ws", 1) + "/ws/live", args.ws_seconds)
        results["latest-frame (again, after 30 s of uploads)"] = check_frame(api)
        results["history"] = check_history(api)
    finally:
        stop.set()
        pi.join(timeout=5)
    print(f"simulated Pi uploads: {dict(sent)}")
    print("M7 check: " + ", ".join(f"{k} {'PASS' if v else 'FAIL'}" for k, v in results.items()))
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
