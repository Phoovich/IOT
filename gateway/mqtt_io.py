"""paho-mqtt client for the gateway (M3): LWT, publishers, subscriptions to dock, light gate and calibrate."""

import json
import logging
from collections.abc import Callable
from typing import Any

import paho.mqtt.client as mqtt

import topics
from config import CONFIG

log = logging.getLogger(__name__)


def parse_flag(payload: bytes, key: str) -> bool:
    """`{"<key>":0|1}` → bool. Raises ValueError, KeyError or TypeError on anything else."""
    value = json.loads(payload)[key]
    if type(value) is not int or value not in (0, 1):
        raise ValueError(f"{key} must be 0 or 1, got {value!r}")
    return bool(value)


class GatewayMqtt:
    def __init__(self, on_dock: Callable[[bool], None], on_light_gate: Callable[[bool], None],
                 on_calibrate: Callable[[], None]) -> None:
        self._on_dock = on_dock
        self._on_light_gate = on_light_gate
        self._on_calibrate = on_calibrate
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="focusdesk-gw")
        self.client.will_set(topics.GW_STATUS, "offline", qos=1, retain=True)
        self.client.on_connect = self._handle_connect
        self.client.on_message = self._handle_message

    def start(self) -> None:
        """Returns at once. The network thread connects, and reconnects on its own, so a broker that is down at
        boot only delays the first publish."""
        self.client.reconnect_delay_set(min_delay=1, max_delay=10)
        self.client.connect_async(CONFIG.mqtt_host, CONFIG.mqtt_port, keepalive=CONFIG.keepalive_s)
        self.client.loop_start()

    def stop(self) -> None:
        """Clean shutdown. A clean disconnect does not fire the LWT, so say "offline" ourselves."""
        info = self.client.publish(topics.GW_STATUS, "offline", qos=1, retain=True)
        if info.rc == mqtt.MQTT_ERR_SUCCESS:
            try:
                info.wait_for_publish(timeout=2)
            except (RuntimeError, ValueError):
                pass
        self.client.disconnect()
        self.client.loop_stop()

    def publish_json(self, topic: str, payload: dict[str, Any], qos: int = 0) -> None:
        self.client.publish(topic, json.dumps(payload), qos=qos)

    def _handle_connect(self, client: mqtt.Client, userdata: Any, flags: Any, reason_code: Any,
                        properties: Any = None) -> None:
        if reason_code.is_failure:
            log.warning("MQTT connect refused: %s", reason_code)
            return
        log.info("MQTT connected to %s:%d", CONFIG.mqtt_host, CONFIG.mqtt_port)
        client.publish(topics.GW_STATUS, "online", qos=1, retain=True)
        client.subscribe([(topics.DOCK, 1), (topics.LIGHT_GATE, 1), (topics.CALIBRATE, 1)])

    def _handle_message(self, client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        """A bad payload is logged and dropped: this runs on paho's thread, where an exception would end the loop."""
        try:
            if msg.topic == topics.DOCK:
                docked = parse_flag(msg.payload, "phone_docked_int")
                log.info("dock: %s", "docked" if docked else "lifted")
                self._on_dock(docked)
            elif msg.topic == topics.LIGHT_GATE:
                self._on_light_gate(parse_flag(msg.payload, "light_ok_int"))
            elif msg.topic == topics.CALIBRATE:
                log.info("recalibrate requested")
                self._on_calibrate()
        except Exception as exc:
            parse_error = isinstance(exc, (ValueError, KeyError, TypeError))
            log.warning("ignored %s payload %r: %r", msg.topic, bytes(msg.payload[:80]), exc, exc_info=not parse_error)
