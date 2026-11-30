"""Measure a topic's message rate: python tools/mqtt_rate.py <topic> <seconds> [--host H]. Used by M2/M3 checks.

Counts live messages for <seconds> after the broker acknowledges the subscription, then prints the count, the
mean rate and the min/max gap between arrivals. A retained message replayed on subscribe is not counted.
Exits 1 when no live message arrives (or the broker is unreachable).
"""

import argparse
import sys
import threading
import time

import paho.mqtt.client as mqtt


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("topic")
    p.add_argument("seconds", type=float)
    p.add_argument("--host", default="localhost")
    args = p.parse_args()

    arrivals: list[float] = []
    retained = 0
    refused = ""
    subscribed = threading.Event()

    def on_connect(client, _userdata, _flags, reason, _props) -> None:
        nonlocal refused
        if reason.is_failure:
            refused = f": broker refused the connection ({reason})"
        else:
            client.subscribe(args.topic)

    def on_subscribe(_client, _userdata, _mid, _reasons, _props) -> None:
        subscribed.set()

    def on_message(_client, _userdata, msg) -> None:
        nonlocal retained
        if msg.retain:
            retained += 1
        else:
            arrivals.append(time.monotonic())

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect, client.on_subscribe, client.on_message = on_connect, on_subscribe, on_message
    try:
        client.connect(args.host, 1883, keepalive=15)
    except OSError as e:
        sys.exit(f"cannot reach broker {args.host}:1883: {e}")
    client.loop_start()
    if not subscribed.wait(5):
        client.loop_stop()
        sys.exit(f"no SUBACK from {args.host} within 5 s{refused}")
    start = time.monotonic()
    time.sleep(args.seconds)
    client.loop_stop()  # can take up to 1 s, so drop arrivals after the window below
    client.disconnect()

    arrivals = [t for t in arrivals if t - start <= args.seconds]
    n = len(arrivals)
    print(f"topic {args.topic}: {n} messages in {args.seconds:g} s (retained replay skipped: {retained})")
    if n == 0:
        sys.exit(1)
    if n == 1:
        print(f"rate {n / args.seconds:.2f} Hz (one message, no gap)")
        return
    gaps = [b - a for a, b in zip(arrivals, arrivals[1:])]
    print(f"rate {(n - 1) / (arrivals[-1] - arrivals[0]):.2f} Hz (from first to last arrival)")
    print(f"gap min {min(gaps):.3f} s, max {max(gaps):.3f} s; first arrival {arrivals[0] - start:.3f} s after SUBACK")


if __name__ == "__main__":
    main()
