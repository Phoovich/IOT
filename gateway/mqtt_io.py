"""paho-mqtt client for the gateway (M3): LWT, publishers, subscriptions to dock and light gate."""

import json
from collections.abc import Callable
from typing import Any

import paho.mqtt.client as mqtt

import topics
from config import CONFIG


class GatewayMqtt:
    def __init__(self, on_dock: Callable[[bool], None], on_light_gate: Callable[[bool], None]) -> None:
        self._on_dock = on_dock
        self._on_light_gate = on_light_gate
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="focusdesk-gw")
        self.client.will_set(topics.GW_STATUS, "offline", qos=1, retain=True)

    def start(self) -> None:
        raise NotImplementedError("M3")

    def publish_json(self, topic: str, payload: dict[str, Any], qos: int = 0) -> None:
        self.client.publish(topic, json.dumps(payload), qos=qos)
