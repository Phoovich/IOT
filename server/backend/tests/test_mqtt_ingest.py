"""M4: MQTT payload → §1.5 points, offline (FakeWriter, no broker, no InfluxDB)."""

import json
import logging
from types import SimpleNamespace

import pytest

from app import mqtt_ingest, topics
from app.models import Dock, PostureLight
from scripts.fake_publisher import MALFORMED, SAMPLES

from .fakes import FakeWriter


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def _ingest(writer: FakeWriter | None = None) -> tuple[mqtt_ingest.Ingest, FakeWriter]:
    w = writer or FakeWriter()
    return mqtt_ingest.Ingest(w, session_id=lambda: "sess_test", clock=Clock()), w


def _msg(payload: dict) -> bytes:
    return json.dumps(payload).encode()


def test_subscribes_to_backend_topics_from_plan() -> None:
    assert set(topics.SUBSCRIBE) == {
        "desk/node/posture_light", "desk/node/dock", "desk/node/status",
        "desk/gw/desk_env", "desk/vision/state", "desk/gw/status",
    }


@pytest.mark.parametrize(("topic", "measurement"), [
    (topics.POSTURE_LIGHT, "posture_light"),
    (topics.VISION_STATE, "vision_state"),
    (topics.DESK_ENV, "desk_env"),
])
def test_sample_payload_written_as_is(topic: str, measurement: str) -> None:
    ingest, w = _ingest()
    assert ingest.handle(topic, _msg(SAMPLES[topic])) is True
    assert w.points == [(measurement, SAMPLES[topic], "sess_test", None)]


def test_posture_light_line_protocol() -> None:
    ingest, w = _ingest()
    ingest.handle(topics.POSTURE_LIGHT, _msg(SAMPLES[topics.POSTURE_LIGHT]))
    assert w.lines == ["posture_light,session_id=sess_test "
                       "chair_tilt_deg=4.2,ldr_raw=3120i,light_ok_int=1i,motion_rms=0.031 0"]


def test_dock_writes_change_and_is_merged_into_desk_env() -> None:
    ingest, w = _ingest()
    ingest.handle(topics.DESK_ENV, _msg(SAMPLES[topics.DESK_ENV]))  # before any dock message
    ingest.handle(topics.DOCK, b'{"phone_docked_int":1}')
    ingest.handle(topics.DESK_ENV, _msg(SAMPLES[topics.DESK_ENV]))
    assert [p[:2] for p in w.points] == [
        ("desk_env", SAMPLES[topics.DESK_ENV]),
        ("desk_env", {"phone_docked_int": 1}),
        ("desk_env", {**SAMPLES[topics.DESK_ENV], "phone_docked_int": 1}),
    ]


def test_missing_sensor_value_is_left_out() -> None:
    ingest, w = _ingest()
    ingest.handle(topics.DESK_ENV, b'{"dist_cm":null,"seated_int":0,"too_close_int":0,"temp_c":29}')
    assert w.lines == ["desk_env,session_id=sess_test seated_int=0i,temp_c=29,too_close_int=0i 0"]


@pytest.mark.parametrize("payload", [b"offline", b'"offline"', b" offline\n"])
def test_status_updates_latest_without_writing(payload: bytes) -> None:
    ingest, w = _ingest()
    assert ingest.handle(topics.GW_STATUS, payload) is True
    assert ingest.latest[topics.GW_STATUS].value == "offline"
    assert w.points == []


def test_latest_keeps_parsed_model_and_receive_time() -> None:
    ingest, _ = _ingest()
    ingest.clock.t = 1234.5
    ingest.handle(topics.POSTURE_LIGHT, _msg(SAMPLES[topics.POSTURE_LIGHT]))
    reading = ingest.latest[topics.POSTURE_LIGHT]
    assert reading.received_at == 1234.5
    assert reading.value == PostureLight(**SAMPLES[topics.POSTURE_LIGHT])


BAD = [*MALFORMED,
       (topics.POSTURE_LIGHT, b""),
       (topics.POSTURE_LIGHT, b"[1,2]"),
       (topics.DESK_ENV, b'{"dist_cm":54.2,"seated_int":1,"too_close_int":0}'),  # temp_c missing
       (topics.GW_STATUS, b"\xff"),
       ("desk/unknown/topic", b"{}")]


@pytest.mark.parametrize(("topic", "payload"), BAD)
def test_bad_message_is_logged_and_skipped(topic: str, payload: bytes, caplog: pytest.LogCaptureFixture) -> None:
    ingest, w = _ingest()
    with caplog.at_level(logging.WARNING, logger="app.mqtt_ingest"):
        assert ingest.handle(topic, payload) is False
    assert w.points == [] and topic not in ingest.latest
    assert ingest.counts["skipped"] == 1
    assert any(r.levelno == logging.WARNING and topic in r.getMessage() for r in caplog.records)
    # the loop carries on: the next good message is written
    assert ingest.handle(topics.DOCK, b'{"phone_docked_int":0}') is True
    assert w.points == [("desk_env", {"phone_docked_int": 0}, "sess_test", None)]


def test_bad_message_keeps_last_good_reading() -> None:
    ingest, _ = _ingest()
    ingest.handle(topics.DOCK, b'{"phone_docked_int":1}')
    ingest.handle(topics.DOCK, b'{"phone_docked_int":2}')
    assert ingest.latest[topics.DOCK].value == Dock(phone_docked_int=1)


def test_writer_failure_is_logged_not_raised(caplog: pytest.LogCaptureFixture) -> None:
    ingest, _ = _ingest(FakeWriter(fail=ConnectionError("influx down")))
    with caplog.at_level(logging.ERROR, logger="app.mqtt_ingest"):
        assert ingest.handle(topics.POSTURE_LIGHT, _msg(SAMPLES[topics.POSTURE_LIGHT])) is False
    assert ingest.counts["write_failed"] == 1
    assert topics.POSTURE_LIGHT in ingest.latest  # fusion still sees the reading
    assert "write failed" in caplog.text


def test_paho_callback_never_raises() -> None:
    ingest, w = _ingest()
    client = mqtt_ingest.build_client(ingest, client_id="test")
    for topic, payload in [*BAD, (topics.VISION_STATE, _msg(SAMPLES[topics.VISION_STATE]))]:
        client.on_message(client, None, SimpleNamespace(topic=topic, payload=payload))
    assert ingest.counts == {"skipped": len(BAD), "ok": 1}
    assert [p[0] for p in w.points] == ["vision_state"]


def test_session_id_is_read_per_message() -> None:
    sessions = iter(["a", "b"])
    w = FakeWriter()
    ingest = mqtt_ingest.Ingest(w, session_id=lambda: next(sessions))
    ingest.handle(topics.DOCK, b'{"phone_docked_int":0}')
    ingest.handle(topics.DOCK, b'{"phone_docked_int":1}')
    assert [p[2] for p in w.points] == ["a", "b"]


def test_new_session_id_format() -> None:
    sid = mqtt_ingest.new_session_id()
    assert sid.startswith("sess_") and len(sid) == len("sess_20261125_120000")
