"""Fake ESP32 node + RPi gateway: the docs/plan.md §1.3 sample payloads on the real topics, at the real rates.

Stand-in for M2 (#17) and M3 (#18) until the devices publish; M4 ingest, M5 fusion and M7 API checks reuse it.
Two MQTT clients like the real devices, each with its LWT (`desk/node/status`, `desk/gw/status` = "offline").

    python scripts/fake_publisher.py                               # forever, exact §1.3 payloads
    python scripts/fake_publisher.py --duration 300 --jitter       # 5 min, floats wander ±5 % around the samples
    python scripts/fake_publisher.py --set desk_env.seated_int=0   # override fields (M5: AWAY, DROWSY, HEAT ...)
    python scripts/fake_publisher.py --set vision_state.drowsy_int=1 --set posture_light.light_ok_int=0
    python scripts/fake_publisher.py --set gw_status=offline       # status topics take a plain value
    python scripts/fake_publisher.py --once                        # one message per topic, leave status online
    python scripts/fake_publisher.py --malformed                   # also send bad payloads first (ingest must skip)

Host: --host (default $MQTT_HOST or localhost). In the compose network: --host mosquitto.
On exit (Ctrl-C or --duration) it publishes "offline" on both status topics, like the LWT would.
"""

import argparse
import json
import os
import random
import sys
import time
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import topics  # noqa: E402

# docs/plan.md §1.3 sample payloads, verbatim.
SAMPLES: dict[str, dict[str, Any]] = {
    topics.POSTURE_LIGHT: {"chair_tilt_deg": 4.2, "motion_rms": 0.031, "ldr_raw": 3120, "light_ok_int": 1},
    topics.DOCK: {"phone_docked_int": 0},
    topics.DESK_ENV: {"dist_cm": 54.2, "seated_int": 1, "too_close_int": 0, "temp_c": 31.1},
    topics.VISION_STATE: {
        "ear": 0.18, "head_pitch_deg": 11.5, "perclos": 0.36, "drowsy_int": 1,
        "phone_conf": 0.47, "yolo_active_int": 1, "fps": 7.4,
    },
}
STATUS_SAMPLES = {topics.NODE_STATUS: "online", topics.GW_STATUS: "online"}

# Short names for --set, e.g. desk_env.seated_int=0 or gw_status=offline.
SHORT = {name.lower(): getattr(topics, name) for name in
         ("POSTURE_LIGHT", "DOCK", "DESK_ENV", "VISION_STATE", "NODE_STATUS", "GW_STATUS")}

# (topic, period s or None for on-change, qos, retain) per §1.3, grouped by the device that publishes it.
NODE = [(topics.POSTURE_LIGHT, 1.0, 0, False), (topics.DOCK, None, 1, True)]
GATEWAY = [(topics.DESK_ENV, 2.0, 0, False), (topics.VISION_STATE, 1.0, 0, False)]

# Bad messages the ingest must log and skip without dying.
MALFORMED: list[tuple[str, bytes]] = [
    (topics.POSTURE_LIGHT, b"not json"),
    (topics.POSTURE_LIGHT, b"\xff\xfe\x00"),
    (topics.DESK_ENV, b'{"dist_cm":"far","seated_int":1,"too_close_int":0,"temp_c":31.1}'),
    (topics.VISION_STATE, b'{"ear":0.18}'),
    (topics.DOCK, b'{"phone_docked_int":2}'),
    (topics.NODE_STATUS, b"maybe"),
]


def parse_overrides(items: list[str]) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """`desk_env.seated_int=0` → field override; `gw_status=offline` → status override. Values are JSON if they parse."""
    fields: dict[str, dict[str, Any]] = {}
    status: dict[str, str] = {}
    for item in items:
        key, sep, raw = item.partition("=")
        if not sep:
            raise ValueError(f"--set {item!r}: expected name=value")
        name, _, field = key.partition(".")
        topic = SHORT.get(name)
        if topic is None:
            raise ValueError(f"--set {item!r}: unknown name {name!r}, use one of {sorted(SHORT)}")
        if topic in STATUS_SAMPLES:
            if field or raw not in ("online", "offline"):
                raise ValueError(f"--set {item!r}: status takes online|offline")
            status[topic] = raw
            continue
        if field not in SAMPLES[topic]:
            raise ValueError(f"--set {item!r}: {name} has fields {sorted(SAMPLES[topic])}")
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        fields.setdefault(topic, {})[field] = value
    return fields, status


def payload_for(topic: str, overrides: dict[str, dict[str, Any]], jitter: float = 0.0,
                rng: random.Random | None = None) -> dict[str, Any]:
    """Sample payload for `topic` with overrides applied; floats (not overridden) scaled by 1 ± N(0, jitter)."""
    out = dict(SAMPLES[topic])
    if jitter:
        rng = rng or random.Random()
        for key, value in out.items():
            if isinstance(value, float):
                out[key] = round(value * (1 + rng.gauss(0, jitter)), 4)
    out.update(overrides.get(topic, {}))
    return out


class FakeDevice:
    def __init__(self, name: str, status_topic: str, host: str, port: int) -> None:
        self.status_topic = status_topic
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{name}-{os.getpid()}")
        self.client.will_set(status_topic, "offline", qos=1, retain=True)
        self.client.connect(host, port, keepalive=15)
        self.client.loop_start()

    def publish(self, topic: str, payload: dict[str, Any] | str | bytes, qos: int = 0, retain: bool = False) -> None:
        data = payload if isinstance(payload, (str, bytes)) else json.dumps(payload, separators=(",", ":"))
        self.client.publish(topic, data, qos=qos, retain=retain).wait_for_publish(timeout=5)

    def close(self, offline: bool) -> None:
        if offline:
            self.publish(self.status_topic, "offline", qos=1, retain=True)
        self.client.disconnect()
        self.client.loop_stop()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=os.getenv("MQTT_HOST", "localhost"))
    ap.add_argument("--port", type=int, default=int(os.getenv("MQTT_PORT", "1883")))
    ap.add_argument("--duration", type=float, default=0, help="seconds to run; 0 = until Ctrl-C")
    ap.add_argument("--once", action="store_true", help="publish one message per topic and exit, status left as is")
    ap.add_argument("--set", action="append", default=[], metavar="NAME[.FIELD]=VALUE", help="override a value")
    ap.add_argument("--jitter", type=float, nargs="?", const=0.05, default=0.0, help="relative noise on floats")
    ap.add_argument("--malformed", action="store_true", help="first send bad payloads the ingest must skip")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("-v", "--verbose", action="store_true", help="print every message")
    args = ap.parse_args()

    try:
        overrides, status = parse_overrides(args.set)
    except ValueError as exc:
        ap.error(str(exc))
    rng = random.Random(args.seed)
    node = FakeDevice("fake-esp32", topics.NODE_STATUS, args.host, args.port)
    gateway = FakeDevice("fake-rpi", topics.GW_STATUS, args.host, args.port)
    devices = {**{t: node for t, *_ in NODE}, **{t: gateway for t, *_ in GATEWAY}}
    counts: dict[str, int] = {}

    def send(topic: str, payload: Any, qos: int, retain: bool, device: FakeDevice) -> None:
        device.publish(topic, payload, qos, retain)
        counts[topic] = counts.get(topic, 0) + 1
        if args.verbose or counts[topic] == 1:
            print(f"pub {topic} qos={qos} retain={int(retain)} {payload if isinstance(payload, str) else json.dumps(payload)}",
                  flush=True)

    print(f"fake publisher → {args.host}:{args.port} overrides={overrides or '{}'} status={status or '{}'} "
          f"jitter={args.jitter}", flush=True)
    for device in (node, gateway):
        send(device.status_topic, status.get(device.status_topic, "online"), 1, True, device)
    if args.malformed:
        for topic, bad in MALFORMED:
            devices.get(topic, node).publish(topic, bad, qos=1)
            print(f"pub {topic} MALFORMED {bad!r}", flush=True)
    send(topics.DOCK, payload_for(topics.DOCK, overrides), 1, True, node)

    periodic = [(t, period, qos, retain) for t, period, qos, retain in NODE + GATEWAY if period]
    start = time.monotonic()
    due = {t: start for t, *_ in periodic}
    next_report = start + 30
    offline_on_exit = not args.once
    try:
        while True:
            now = time.monotonic()
            for topic, period, qos, retain in periodic:
                if now >= due[topic]:
                    send(topic, payload_for(topic, overrides, args.jitter, rng), qos, retain, devices[topic])
                    due[topic] += period
            if args.once:
                break
            if args.duration and now - start >= args.duration:
                break
            if now >= next_report:
                print(f"t={now - start:.0f}s sent {counts}", flush=True)
                next_report += 30
            time.sleep(max(0.0, min(due.values()) - time.monotonic()))
    except KeyboardInterrupt:
        pass
    finally:
        for device in (node, gateway):
            device.close(offline=offline_on_exit)
    print(f"done after {time.monotonic() - start:.1f}s, sent {counts}"
          + (", status → offline" if offline_on_exit else ""), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
