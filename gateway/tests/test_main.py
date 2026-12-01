"""M3 gateway service pieces, on fakes: no broker, camera, models or GPIO."""

import importlib.util
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import main
import topics
from backend_client import BackendClient
from mqtt_io import GatewayMqtt
from vision import VisionState

MODELS_PY = Path(__file__).resolve().parents[2] / "server" / "backend" / "app" / "models.py"


def backend_models():
    """The backend's own payload models (plan §1.3), loaded by path so the gateway tests need no `app` package."""
    pytest.importorskip("pydantic")
    spec = importlib.util.spec_from_file_location("backend_models", MODELS_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- MQTT messages


class Callbacks:
    def __init__(self) -> None:
        self.docked: list[bool] = []
        self.light: list[bool] = []
        self.calibrations = 0
        self.gw = GatewayMqtt(self.docked.append, self.light.append, self.calibrate)

    def calibrate(self) -> None:
        self.calibrations += 1

    def send(self, topic: str, payload: bytes | str) -> None:
        data = payload.encode() if isinstance(payload, str) else payload
        self.gw.client.on_message(self.gw.client, None, SimpleNamespace(topic=topic, payload=data))


@pytest.fixture
def cb() -> Callbacks:
    return Callbacks()


@pytest.mark.parametrize("payload,docked", [('{"phone_docked_int":0}', False), ('{"phone_docked_int":1}', True)])
def test_dock_message_sets_the_gate(cb: Callbacks, payload: str, docked: bool) -> None:
    cb.send(topics.DOCK, payload)
    assert cb.docked == [docked]


@pytest.mark.parametrize("payload,ok", [('{"light_ok_int":0}', False), ('{"light_ok_int":1}', True)])
def test_light_gate_message_sets_light_ok(cb: Callbacks, payload: str, ok: bool) -> None:
    cb.send(topics.LIGHT_GATE, payload)
    assert cb.light == [ok]


@pytest.mark.parametrize("payload", ["", "{}", '{"session_id":"sess_20261130_052010"}', "not json", b"\xff\xfe"])
def test_calibrate_message_recalibrates_whatever_the_payload(cb: Callbacks, payload: bytes | str) -> None:
    cb.send(topics.CALIBRATE, payload)
    assert cb.calibrations == 1


@pytest.mark.parametrize("payload", [
    "", "not json", b"\xff\xfe", "null", "[]", "[1]", "{}", '{"phone_docked_int":2}', '{"phone_docked_int":"1"}',
    '{"phone_docked_int":null}', '{"phone_docked_int":true}', '{"phone_docked_int":0.5}', '{"other":1}'])
def test_malformed_dock_payload_is_ignored_with_a_log_line(cb: Callbacks, caplog, payload: bytes | str) -> None:
    with caplog.at_level(logging.WARNING, logger="mqtt_io"):
        cb.send(topics.DOCK, payload)
    assert cb.docked == [] and cb.calibrations == 0
    assert any("ignored" in r.message for r in caplog.records)


def test_malformed_light_gate_payload_is_ignored(cb: Callbacks, caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="mqtt_io"):
        cb.send(topics.LIGHT_GATE, '{"light_ok_int":7}')
    assert cb.light == [] and any("ignored" in r.message for r in caplog.records)


def test_a_failing_callback_does_not_escape_paho_thread(caplog) -> None:
    def boom() -> None:
        raise RuntimeError("recalibrate broke")

    gw = GatewayMqtt(lambda d: None, lambda ok: None, boom)
    with caplog.at_level(logging.WARNING, logger="mqtt_io"):
        gw.client.on_message(gw.client, None, SimpleNamespace(topic=topics.CALIBRATE, payload=b""))
    assert any("recalibrate broke" in r.message for r in caplog.records)


def test_connect_publishes_online_retained_and_subscribes(cb: Callbacks) -> None:
    calls: list[tuple] = []
    fake = SimpleNamespace(publish=lambda *a, **k: calls.append(("publish", a, k)),
                           subscribe=lambda *a, **k: calls.append(("subscribe", a, k)))
    cb.gw.client.on_connect(fake, None, None, SimpleNamespace(is_failure=False), None)
    assert ("publish", (topics.GW_STATUS, "online"), {"qos": 1, "retain": True}) in calls
    subscribe = next(c for c in calls if c[0] == "subscribe")
    assert dict(subscribe[1][0]) == {topics.DOCK: 1, topics.LIGHT_GATE: 1, topics.CALIBRATE: 1}


def test_refused_connect_publishes_nothing(cb: Callbacks) -> None:
    calls: list = []
    fake = SimpleNamespace(publish=calls.append, subscribe=calls.append)
    cb.gw.client.on_connect(fake, None, None, SimpleNamespace(is_failure=True), None)
    assert calls == []


# ---------------------------------------------------------------- vision state


def state(**over) -> VisionState:
    base = dict(ear=0.18, head_pitch_deg=11.5, perclos=0.36, drowsy_int=1, phone_conf=0.47, yolo_active_int=1, fps=7.4)
    return VisionState(**{**base, **over})


def test_vision_payload_has_exactly_the_plan_fields() -> None:
    payload = main.vision_payload(state())
    assert payload == {"ear": 0.18, "head_pitch_deg": 11.5, "perclos": 0.36, "drowsy_int": 1, "phone_conf": 0.47,
                       "yolo_active_int": 1, "fps": 7.4}
    assert json.loads(json.dumps(payload)) == payload


def test_vision_payload_is_null_without_a_face() -> None:
    payload = main.vision_payload(state(ear=None, head_pitch_deg=None, head_drop=True, phone_box=(1, 2, 3, 4)))
    assert payload["ear"] is None and payload["head_pitch_deg"] is None
    assert '"ear": null' in json.dumps(payload) and "head_drop" not in payload and "phone_box" not in payload


@pytest.mark.parametrize("s", [state(), state(ear=None, head_pitch_deg=None, drowsy_int=0, yolo_active_int=0)])
def test_vision_payload_parses_as_the_backend_model(s: VisionState) -> None:
    models = backend_models()
    assert models.VisionState.model_validate_json(json.dumps(main.vision_payload(s))).fps == s.fps
    assert set(main.vision_payload(s)) == set(models.VisionState.model_fields)


# ---------------------------------------------------------------- desk_env and temperature


class FakeDistance:
    def __init__(self, cm: float | None = None, error: Exception | None = None) -> None:
        self.cm, self.error = cm, error

    def median_cm(self) -> float | None:
        if self.error:
            raise self.error
        return self.cm


def shared_with(temp_c: float | None) -> main.Shared:
    shared = main.Shared()
    shared.temp_c = temp_c
    return shared


def test_desk_env_from_readings() -> None:
    assert main.read_desk_env(FakeDistance(54.2), shared_with(31.1)) == {
        "dist_cm": 54.2, "seated_int": 1, "too_close_int": 0, "temp_c": 31.1}
    assert main.read_desk_env(FakeDistance(30.0), shared_with(24.0)) == {
        "dist_cm": 30.0, "seated_int": 1, "too_close_int": 1, "temp_c": 24.0}
    assert main.read_desk_env(FakeDistance(150.0), shared_with(24.0))["seated_int"] == 0


def test_desk_env_nulls_for_each_failed_sensor(caplog) -> None:
    assert main.read_desk_env(FakeDistance(None), shared_with(None)) == {
        "dist_cm": None, "seated_int": 0, "too_close_int": 0, "temp_c": None}
    assert main.read_desk_env(None, shared_with(25.0))["dist_cm"] is None  # HC-SR04 never started
    with caplog.at_level(logging.ERROR, logger="gateway"):
        env = main.read_desk_env(FakeDistance(error=OSError("gpio gone")), shared_with(25.0))
    assert env["dist_cm"] is None and env["temp_c"] == 25.0 and "distance read failed" in caplog.text


def test_desk_env_parses_as_the_backend_model() -> None:
    models = backend_models()
    for dist, temp in [(54.2, 31.1), (None, None)]:
        env = main.read_desk_env(FakeDistance(dist), shared_with(temp))
        assert models.DeskEnv.model_validate_json(json.dumps(env)).temp_c == temp
        assert set(env) == set(models.DeskEnv.model_fields)


class FakeThermometer:
    def __init__(self, *values: float | None | Exception) -> None:
        self.values = list(values)

    def read_c(self) -> float | None:
        v = self.values.pop(0)
        if isinstance(v, Exception):
            raise v
        return v


def test_poll_temp_keeps_the_latest_reading_and_clears_it_on_failure(caplog) -> None:
    shared = main.Shared()
    reader = FakeThermometer(24.5, None, 25.0, OSError("w1 gone"))
    seen = []
    for _ in range(4):
        main.poll_temp(reader, shared)
        seen.append(shared.temp_c)
    assert seen == [24.5, None, 25.0, None]
    assert "temperature read failed" in caplog.text


# ---------------------------------------------------------------- camera loop


class FakePipe:
    def __init__(self, conf: float, crop: bytes | None) -> None:
        self.conf, self.crop, self.crop_calls = conf, crop, 0

    def process(self, frame, ts_ms):
        return state(phone_conf=self.conf), frame

    def privacy_crop(self) -> bytes | None:
        self.crop_calls += 1
        return self.crop


class RecordingClient(BackendClient):
    """The real want_* rules; offers are recorded, nothing is sent."""

    def __init__(self) -> None:
        super().__init__("http://127.0.0.1:9")
        self.frames: list[bytes] = []
        self.crops: list[bytes] = []

    def offer_frame(self, jpeg: bytes, now: float | None = None) -> None:
        self.frames.append(jpeg)
        super().offer_frame(jpeg, now)

    def offer_crop(self, jpeg: bytes, now: float | None = None) -> None:
        self.crops.append(jpeg)
        super().offer_crop(jpeg, now)


class FakeMqtt:
    def __init__(self) -> None:
        self.published: list[tuple[str, dict]] = []

    def publish_json(self, topic: str, payload: dict, qos: int = 0) -> None:
        self.published.append((topic, payload))


def run_camera(monkeypatch, pipe: FakePipe, n_frames: int = 5) -> tuple[FakeMqtt, RecordingClient]:
    cap = SimpleNamespace(release=lambda: None)
    monkeypatch.setattr(main, "open_source", lambda source: cap)
    monkeypatch.setattr(main, "frames", lambda c, live: ((np.zeros((8, 8, 3), np.uint8), i * 100) for i in range(n_frames)))
    mqtt, client = FakeMqtt(), RecordingClient()
    main.camera_loop(pipe, mqtt, client, "clip.mp4", main.threading.Event())
    return mqtt, client


def test_camera_loop_publishes_state_once_and_uploads_one_frame_in_a_burst(monkeypatch) -> None:
    mqtt, client = run_camera(monkeypatch, FakePipe(0.0, None))
    assert [t for t, _ in mqtt.published] == [topics.VISION_STATE]  # 5 frames in well under 1 s
    assert len(client.frames) == 1 and client.frames[0].startswith(b"\xff\xd8")
    assert client.crops == []


def test_camera_loop_sends_a_crop_only_inside_the_ambiguous_band(monkeypatch) -> None:
    for conf in (0.29, 0.61, 0.0):
        pipe = FakePipe(conf, b"crop")
        assert run_camera(monkeypatch, pipe)[1].crops == [] and pipe.crop_calls == 0
    for conf in (0.30, 0.45, 0.60):
        pipe = FakePipe(conf, b"crop")
        assert run_camera(monkeypatch, pipe)[1].crops == [b"crop"] and pipe.crop_calls == 1  # not every frame


def test_camera_loop_sends_nothing_when_the_crop_is_refused_and_does_not_retry_every_frame(monkeypatch) -> None:
    pipe = FakePipe(0.45, None)
    _, client = run_camera(monkeypatch, pipe)
    assert client.crops == [] and pipe.crop_calls == 1
