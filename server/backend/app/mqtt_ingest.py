"""MQTT subscriber (M4): parse with app.models, write to InfluxDB, keep the latest reading per topic.

Topics are the ones §1.3 lists with the backend as subscriber (topics.SUBSCRIBE). Mapping to §1.5:
  desk/node/posture_light → posture_light (all 4 fields)
  desk/gw/desk_env        → desk_env (+ last known phone_docked_int)
  desk/node/dock          → desk_env {phone_docked_int} at the moment it changes
  desk/vision/state       → vision_state (all 7 fields)
  desk/node/status, desk/gw/status → latest only (no measurement in §1.5)
app.fusion (M5) reads `Ingest.latest` and publishes the fan command on this same client.
"""

import json
import logging
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import paho.mqtt.client as mqtt
from pydantic import BaseModel, TypeAdapter, ValidationError

from . import topics
from .config import SETTINGS
from .models import DeskEnv, Dock, LinkStatus, PostureLight, VisionState

log = logging.getLogger(__name__)

PAYLOAD_MODELS: dict[str, type[BaseModel]] = {
    topics.POSTURE_LIGHT: PostureLight,
    topics.DOCK: Dock,
    topics.DESK_ENV: DeskEnv,
    topics.VISION_STATE: VisionState,
}
STATUS_TOPICS = {topics.NODE_STATUS, topics.GW_STATUS}
_link_status: TypeAdapter[str] = TypeAdapter(LinkStatus)
STATS_EVERY_S = 60.0


class Writer(Protocol):
    def write_point(
        self, measurement: str, fields: dict[str, Any], session_id: str, tags: dict[str, str] | None = None
    ) -> None: ...


@dataclass(frozen=True)
class Reading:
    received_at: float  # Ingest clock, seconds
    value: BaseModel | str  # parsed payload model, or "online"/"offline" for status topics


def new_session_id() -> str:
    """Session id for the current backend run (UTC). M6 replaces this with the id stored in SQLite."""
    return datetime.now(UTC).strftime("sess_%Y%m%d_%H%M%S")


def parse(topic: str, payload: bytes) -> BaseModel | str:
    """Parse one message. Raises ValueError (incl. pydantic ValidationError) on unknown topics or bad payloads."""
    if topic in STATUS_TOPICS:
        text = payload.decode("utf-8").strip()
        if text.startswith('"'):  # tolerate a JSON string as well as the raw LWT text
            text = json.loads(text)
        return _link_status.validate_python(text)
    model = PAYLOAD_MODELS.get(topic)
    if model is None:
        raise ValueError(f"unknown topic {topic!r}")
    return model.model_validate_json(payload)


def _short(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(map(str, e['loc'])) or 'payload'}: {e['msg']}" for e in exc.errors())[:300]
    return str(exc)[:300]


class Ingest:
    def __init__(self, writer: Writer, session_id: Callable[[], str], clock: Callable[[], float] = time.time):
        self.writer, self.session_id, self.clock = writer, session_id, clock
        self.latest: dict[str, Reading] = {}
        self.counts: Counter[str] = Counter()
        self._stats_at = clock()

    def handle(self, topic: str, payload: bytes) -> bool:
        """Parse, remember and write one message. Never raises: bad input is logged and skipped."""
        try:
            value = parse(topic, payload)
        except ValueError as exc:
            self.counts["skipped"] += 1
            log.warning("skip %s: %s (payload=%r)", topic, _short(exc), payload[:120])
            return False
        except Exception:  # noqa: BLE001 - a callback exception would stop paho's network loop
            self.counts["skipped"] += 1
            log.exception("skip %s: unexpected parse error (payload=%r)", topic, payload[:120])
            return False

        self.latest[topic] = Reading(self.clock(), value)
        try:
            self._write(topic, value)
        except Exception:  # noqa: BLE001
            self.counts["write_failed"] += 1
            log.exception("write failed for %s", topic)
            return False
        self.counts["ok"] += 1
        self._maybe_log_stats()
        return True

    def _write(self, topic: str, value: BaseModel | str) -> None:
        sid = self.session_id()
        if topic == topics.POSTURE_LIGHT:
            self.writer.write_point("posture_light", value.model_dump(), sid)
        elif topic == topics.VISION_STATE:
            self.writer.write_point("vision_state", value.model_dump(), sid)
        elif topic == topics.DESK_ENV:
            fields = value.model_dump()
            dock = self.latest.get(topics.DOCK)
            if dock is not None:
                fields["phone_docked_int"] = dock.value.phone_docked_int
            self.writer.write_point("desk_env", fields, sid)
        elif topic == topics.DOCK:
            self.writer.write_point("desk_env", {"phone_docked_int": value.phone_docked_int}, sid)
        elif topic in STATUS_TOPICS:
            log.info("%s = %s", topic, value)

    def _maybe_log_stats(self) -> None:
        now = self.clock()
        if now - self._stats_at >= STATS_EVERY_S:
            self._stats_at = now
            log.info("ingest session=%s counts=%s", self.session_id(), dict(self.counts))


def build_client(ingest: Ingest, client_id: str = "focusdesk-backend") -> mqtt.Client:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    def on_connect(client: mqtt.Client, userdata: Any, flags: Any, reason_code: Any, properties: Any) -> None:
        if reason_code.is_failure:
            log.error("MQTT connect failed: %s", reason_code)
            return
        client.subscribe([(t, 1) for t in topics.SUBSCRIBE])  # on every (re)connect
        log.info("MQTT connected to %s:%s, subscribed %s", SETTINGS.mqtt_host, SETTINGS.mqtt_port, topics.SUBSCRIBE)

    def on_disconnect(client: mqtt.Client, userdata: Any, flags: Any, reason_code: Any, properties: Any) -> None:
        log.warning("MQTT disconnected: %s (paho reconnects)", reason_code)

    def on_message(client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        ingest.handle(msg.topic, msg.payload)

    client.on_connect, client.on_disconnect, client.on_message = on_connect, on_disconnect, on_message
    return client


def start(client: mqtt.Client) -> None:
    """Connect in the background; paho retries until the broker is up. Keepalive 15 s (§1.3)."""
    client.connect_async(SETTINGS.mqtt_host, SETTINGS.mqtt_port, keepalive=15)
    client.loop_start()


def stop(client: mqtt.Client) -> None:
    client.disconnect()
    client.loop_stop()
