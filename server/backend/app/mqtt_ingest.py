"""MQTT subscriber (M4): parse with app.models, write to InfluxDB, update fusion state, publish commands."""

import paho.mqtt.client as mqtt

from . import topics
from .config import SETTINGS


def build_client() -> mqtt.Client:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="focusdesk-backend")
    return client


def start(client: mqtt.Client) -> None:
    raise NotImplementedError("M4")
