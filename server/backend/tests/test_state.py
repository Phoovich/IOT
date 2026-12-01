"""M6: SQLite session state, Calibrate and the restart the check line asks for (temporary SQLite files, no Docker)."""

import dataclasses
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import topics
from app.fusion import Fusion
from app.main import app
from app.mqtt_ingest import Ingest
from app.slouch import Baseline
from app.state import SessionState, StateStore, attach
from scripts.fake_publisher import SAMPLES

from .fakes import FakePublisher, FakeWriter

client = TestClient(app)
BASE = Baseline(dist_baseline_cm=54.2, pitch_neutral=11.5, chair_tilt_neutral=4.2, ear_baseline=0.18)


class Clock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _rig(store: StateStore) -> SimpleNamespace:
    clock, writer, pub = Clock(), FakeWriter(), FakePublisher()
    ingest = Ingest(writer, session_id=lambda: "s", clock=clock)
    fusion = Fusion(ingest, writer, pub, session_id=lambda: "s", demo=True)
    saved = attach(store, fusion)
    return SimpleNamespace(clock=clock, ingest=ingest, fusion=fusion, pub=pub, saved=saved)


def _feed(rig: SimpleNamespace, seconds: int, **desk_env: object) -> None:
    for _ in range(seconds):
        for topic in (topics.POSTURE_LIGHT, topics.VISION_STATE):
            rig.ingest.handle(topic, json.dumps(SAMPLES[topic]).encode())
        rig.ingest.handle(topics.DESK_ENV, json.dumps({**SAMPLES[topics.DESK_ENV], **desk_env}).encode())
        rig.fusion.tick()
        rig.clock.t += 1.0


# ---------------------------------------------------------------- store


def test_first_start_makes_a_session_and_a_restart_keeps_it(tmp_path: Path) -> None:
    path = str(tmp_path / "data" / "state.db")  # parent folder made on demand
    first = StateStore(path).ensure_session(lambda: "sess_20261201_080000")
    assert first.session_id == "sess_20261201_080000" and first.baseline is None
    again = StateStore(path).ensure_session(lambda: "sess_should_not_be_used")
    assert again.session_id == "sess_20261201_080000"


def test_baseline_round_trip(tmp_path: Path) -> None:
    path = str(tmp_path / "state.db")
    store = StateStore(path)
    store.ensure_session(lambda: "sess_a")
    saved = store.save_baseline(BASE)
    assert saved.baseline == BASE and saved.updated_at.endswith("Z")
    store.close()
    reopened = StateStore(path).load()
    assert reopened.as_dict() == {"session_id": "sess_a", "ear_baseline": 0.18, "pitch_neutral": 11.5,
                                  "dist_baseline_cm": 54.2, "chair_tilt_neutral": 4.2,
                                  "updated_at": saved.updated_at, "calibrated": True}


def test_baseline_without_chair_pod_or_ear(tmp_path: Path) -> None:
    store = StateStore(str(tmp_path / "state.db"))
    store.ensure_session(lambda: "s")
    saved = store.save_baseline(Baseline(dist_baseline_cm=50.0, pitch_neutral=10.0))
    assert saved.baseline == Baseline(50.0, 10.0) and saved.chair_tilt_neutral is None


def test_new_session_clears_the_baseline(tmp_path: Path) -> None:
    store = StateStore(str(tmp_path / "state.db"))
    store.ensure_session(lambda: "sess_a")
    store.save_baseline(BASE)
    fresh = store.start_session("sess_b")
    assert fresh.session_id == "sess_b" and fresh.baseline is None


def test_save_baseline_needs_a_session(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError):
        StateStore(str(tmp_path / "state.db")).save_baseline(BASE)


def test_session_state_needs_distance_and_pitch() -> None:
    assert SessionState("s", ear_baseline=0.2, pitch_neutral=10.0).baseline is None


# ---------------------------------------------------------------- fusion + store


def test_auto_baseline_is_stored_and_restored_after_restart(tmp_path: Path) -> None:
    path = str(tmp_path / "state.db")
    store = StateStore(path)
    store.ensure_session(lambda: "s")
    rig = _rig(store)
    assert rig.saved.baseline is None
    _feed(rig, 7)  # first start: fusion takes the first 5 s upright as the baseline
    stored = store.load().baseline
    assert stored is not None and stored == rig.fusion.baseline and stored.dist_baseline_cm == 54.2

    restarted = _rig(StateStore(path))  # docker compose restart backend
    assert restarted.fusion.baseline == stored
    calls: list[str] = []
    restarted.fusion.on_baseline = lambda b, source: calls.append(source)
    _feed(restarted, 8)
    assert calls == []  # a stored baseline means no new auto-calibration


def test_requested_calibration_replaces_the_baseline(tmp_path: Path) -> None:
    store = StateStore(str(tmp_path / "state.db"))
    store.ensure_session(lambda: "s")
    store.save_baseline(BASE)
    rig = _rig(store)
    done = rig.fusion.request_calibration()
    assert rig.fusion.calibrating and rig.fusion.request_calibration() is done  # joined, not restarted
    _feed(rig, 3, dist_cm=60.0)
    _feed(rig, 1, seated_int=0)  # standing up breaks the upright stretch
    _feed(rig, 5, dist_cm=60.0)
    assert not done.is_set() and rig.fusion.baseline == BASE  # old baseline in use until the new one is complete
    _feed(rig, 1, dist_cm=60.0)
    assert done.is_set() and not rig.fusion.calibrating
    assert store.load().dist_baseline_cm == 60.0 and rig.fusion.baseline.dist_baseline_cm == 60.0


def test_cancel_calibration(tmp_path: Path) -> None:
    store = StateStore(str(tmp_path / "state.db"))
    store.ensure_session(lambda: "s")
    store.save_baseline(BASE)
    rig = _rig(store)
    rig.fusion.request_calibration()
    rig.fusion.cancel_calibration()
    _feed(rig, 7, dist_cm=60.0)
    assert not rig.fusion.calibrating and store.load().baseline == BASE


def test_store_failure_does_not_stop_fusion(tmp_path: Path) -> None:
    store = StateStore(str(tmp_path / "state.db"))  # no session row: save_baseline raises
    rig = _rig(store)
    _feed(rig, 7)
    assert rig.fusion.baseline is not None and rig.fusion.counts["baseline_store_failed"] == 1


# ---------------------------------------------------------------- endpoints


@pytest.fixture
def backend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    path = str(tmp_path / "state.db")
    store = StateStore(path)
    saved = store.ensure_session(lambda: "sess_20261201_080000")
    rig = _rig(store)
    for name, value in {"store": store, "fusion": rig.fusion, "session_id": saved.session_id, "mqtt": rig.pub}.items():
        monkeypatch.setattr(app.state, name, value, raising=False)
    stop = threading.Event()

    def ticker() -> None:  # the fusion thread, with the fake clock one second per tick
        while not stop.is_set():
            _feed(rig, 1)
            time.sleep(0.01)

    rig.start_ticks = lambda: threading.Thread(target=ticker, daemon=True).start()
    rig.path, rig.store = path, store
    yield rig
    stop.set()


def test_state_before_calibrate(backend: SimpleNamespace) -> None:
    r = client.get("/api/state")
    assert r.status_code == 200
    assert r.json() == {"session_id": "sess_20261201_080000", "ear_baseline": None, "pitch_neutral": None,
                        "dist_baseline_cm": None, "chair_tilt_neutral": None,
                        "updated_at": r.json()["updated_at"], "calibrated": False, "calibrating": False}


def test_calibrate_publishes_c3_stores_and_survives_restart(backend: SimpleNamespace) -> None:
    backend.start_ticks()
    r = client.post("/api/calibrate")
    assert r.status_code == 200
    body = r.json()
    assert body["calibrated"] is True and body["calibrate_published"] is True and body["calibrating"] is False
    assert (body["dist_baseline_cm"], body["pitch_neutral"], body["chair_tilt_neutral"], body["ear_baseline"]) == \
        (54.2, 11.5, 4.2, 0.18)
    assert (topics.CALIBRATE, json.dumps({"session_id": "sess_20261201_080000"}), 1, False) in backend.pub.messages
    app.state.store = StateStore(backend.path)  # restart: a new connection to the file (fixture teardown removes it)
    after = client.get("/api/state").json()
    assert {k: after[k] for k in ("session_id", "ear_baseline", "pitch_neutral", "dist_baseline_cm",
                                  "chair_tilt_neutral")} == \
        {k: body[k] for k in ("session_id", "ear_baseline", "pitch_neutral", "dist_baseline_cm", "chair_tilt_neutral")}


def test_calibrate_times_out_with_409_and_keeps_the_old_baseline(backend: SimpleNamespace,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    import app.api as api

    backend.store.save_baseline(BASE)
    monkeypatch.setattr(api, "SETTINGS", dataclasses.replace(api.SETTINGS, calibrate_timeout_s=0.2))
    r = client.post("/api/calibrate")  # no ticks: nobody is sitting there
    assert r.status_code == 409 and "previous baseline is kept" in r.json()["detail"]
    assert backend.fusion.calibrating is False
    assert client.get("/api/state").json()["dist_baseline_cm"] == 54.2


def test_calibrate_without_broker_still_calibrates(backend: SimpleNamespace) -> None:
    backend.pub.connected = False
    backend.start_ticks()
    r = client.post("/api/calibrate")
    assert r.status_code == 200 and r.json()["calibrate_published"] is False and backend.pub.queued == []


def test_state_503_before_startup() -> None:
    assert client.get("/api/state").status_code == 503
    assert client.post("/api/calibrate").status_code == 503
