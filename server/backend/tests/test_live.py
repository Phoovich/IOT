"""M7 /ws/live snapshot and the latest-frame store, built from real Ingest + Fusion + PhoneTracker on fakes."""

import json
from types import SimpleNamespace

from app import topics
from app.fusion import Fusion
from app.live import FrameStore, is_jpeg, snapshot
from app.mqtt_ingest import Ingest
from app.phone import PhoneTracker
from scripts.fake_publisher import SAMPLES

from .fakes import FakePublisher, FakeWriter


class Clock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _state(seconds: int = 7, **vision: object) -> tuple[SimpleNamespace, Clock]:
    """Backend parts fed `seconds` of the §1.3 samples, one fusion tick per second (auto-calibrates after 5 s)."""
    clock, writer = Clock(), FakeWriter()
    ingest = Ingest(writer, session_id=lambda: "sess_t", clock=clock)
    fusion = Fusion(ingest, writer, FakePublisher(), session_id=lambda: "sess_t", demo=True)
    tracker = PhoneTracker(ingest, writer, session_id=lambda: "sess_t")
    for topic in (topics.NODE_STATUS, topics.GW_STATUS):
        ingest.handle(topic, b"online")
    ingest.handle(topics.DOCK, b'{"phone_docked_int":0}')
    for _ in range(seconds):
        for topic in (topics.POSTURE_LIGHT, topics.DESK_ENV):
            ingest.handle(topic, json.dumps(SAMPLES[topic]).encode())
        ingest.handle(topics.VISION_STATE, json.dumps({**SAMPLES[topics.VISION_STATE], **vision}).encode())
        fusion.tick()
        tracker.tick()
        clock.t += 1.0
    frames = FrameStore(clock=clock)
    return SimpleNamespace(session_id="sess_t", ingest=ingest, fusion=fusion, phone=tracker, frames=frames), clock


def test_snapshot_shape_and_values() -> None:
    state, clock = _state()
    msg = snapshot(state, stale_after_s=15.0)
    assert set(msg) == {"type", "ts", "session", "links", "readings", "posture_state", "fan", "phone", "frame"}
    assert msg["type"] == "live"
    assert msg["session"] == {"session_id": "sess_t", "status": "ACTIVE"}
    assert msg["links"] == {"node": "online", "gw": "online"}
    assert set(msg["readings"]) == {"posture_light", "dock", "desk_env", "vision_state"}
    pl = msg["readings"]["posture_light"]
    assert {k: pl[k] for k in SAMPLES[topics.POSTURE_LIGHT]} == SAMPLES[topics.POSTURE_LIGHT] and pl["age_s"] == 1.0
    assert msg["readings"]["dock"]["phone_docked_int"] == 0
    assert msg["posture_state"] == {"calibrated": True, "slouch_int": 0, "dist_delta_cm": 0.0, "chair_lean_deg": 0.0}
    assert msg["fan"] == {"fan_on_int": 1, "reason": "DROWSY"}  # the §1.3 samples are drowsy with light
    assert msg["phone"]["phone_distraction_int"] == 0 and msg["phone"]["phone_conf"] == 0.47
    assert msg["frame"] is None
    json.dumps(msg)  # JSON-serialisable as sent


def test_snapshot_phone_paused_and_frame_age() -> None:
    state, clock = _state(phone_conf=0.82)
    state.frames.put(b"\xff\xd8\xff jpeg \xff\xd9")
    clock.t += 1.25
    msg = snapshot(state, stale_after_s=15.0)
    assert msg["session"]["status"] == "PHONE_PAUSED"
    assert msg["phone"]["source"] == "yolo"
    assert msg["frame"] == {"age_s": 1.25, "url": "/api/latest-frame.jpg"}


def test_snapshot_away() -> None:
    state, _ = _state()
    state.ingest.handle(topics.DESK_ENV, json.dumps({**SAMPLES[topics.DESK_ENV], "seated_int": 0}).encode())
    state.fusion.tick()
    assert snapshot(state, 15.0)["session"]["status"] == "SESSION_PAUSED"


def test_snapshot_stale() -> None:
    state, clock = _state()
    clock.t += 29  # every reading 30 s old
    state.fusion.tick()
    msg = snapshot(state, 15.0)
    assert msg["session"]["status"] == "NO_DATA" and msg["fan"]["reason"] == "STALE"
    assert msg["posture_state"]["dist_delta_cm"] is None
    assert msg["readings"]["desk_env"]["age_s"] == 30.0  # last value still shown, with its age


def test_snapshot_before_startup_is_all_null() -> None:
    msg = snapshot(SimpleNamespace(), 15.0)
    assert msg["session"] == {"session_id": None, "status": "NO_DATA"}
    assert msg["readings"] == {"posture_light": None, "dock": None, "desk_env": None, "vision_state": None}
    assert msg["fan"] is None and msg["phone"] is None and msg["frame"] is None


def test_frame_store() -> None:
    clock = Clock()
    store = FrameStore(clock=clock)
    assert store.get() is None
    store.put(b"a")
    clock.t += 2.5
    assert store.get() == (b"a", 2.5)


def test_is_jpeg() -> None:
    assert is_jpeg(b"\xff\xd8\xff\xe0....\xff\xd9")
    assert not is_jpeg(b"\x89PNG\r\n\x1a\n....")
    assert not is_jpeg(b"\xff\xd8\xff\xe0 truncated")
    assert not is_jpeg(b"")
