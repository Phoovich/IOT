"""REST + WebSocket (M7) through FastAPI's TestClient, with fakes on app.state (no broker, InfluxDB or Gemini)."""

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.live import FrameStore
from app.main import app
from app.phone import PhoneVerifier
from app.influx_io import HISTORY_FIELDS

from .fakes import FakeGemini, FakePublisher
from .test_live import _state

client = TestClient(app)
JPEG = (Path(__file__).parent / "fixtures" / "crops" / "phone_1.jpg").read_bytes()


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """app.state as main.lifespan would set it, on fakes; removed again after the test."""
    state, clock = _state()
    pub = FakePublisher()
    verifier = PhoneVerifier(pub, state.phone, client=FakeGemini(), clock=clock)
    calls: list[tuple[str | None, str]] = []
    fail: list[Exception] = []

    def history(session_id: str | None, window: str) -> dict:
        if fail:
            raise fail[0]
        calls.append((session_id, window))
        return {"window": window, "every": "1m", "session_id": session_id,
                "series": {f: [{"t": "2026-11-30T10:00:00Z", "v": 1.0}] for f in HISTORY_FIELDS}}

    parts = {"session_id": state.session_id, "ingest": state.ingest, "fusion": state.fusion,
             "phone": state.phone, "frames": FrameStore(clock=clock), "verifier": verifier, "history": history}
    for name, value in parts.items():
        monkeypatch.setattr(app.state, name, value, raising=False)
    return SimpleNamespace(**parts, pub=pub, clock=clock, history_calls=calls, history_fail=fail)


def test_health() -> None:
    assert client.get("/api/health").json() == {"status": "ok"}


def test_history_rejects_unknown_window() -> None:
    assert client.get("/api/history", params={"window": "2h"}).status_code == 400


# ---------------------------------------------------------------- frames


def test_latest_frame_404_before_upload(live: SimpleNamespace) -> None:
    assert client.get("/api/latest-frame.jpg").status_code == 404


def test_upload_then_latest_frame(live: SimpleNamespace) -> None:
    r = client.post("/api/upload-frame", files={"file": ("f.jpg", JPEG, "image/jpeg")})
    assert r.status_code == 200 and r.json() == {"ok": True, "bytes": len(JPEG)}
    live.clock.t += 1.2
    r = client.get("/api/latest-frame.jpg")
    assert r.status_code == 200 and r.content == JPEG
    assert r.headers["content-type"] == "image/jpeg"
    assert r.headers["cache-control"] == "no-store"
    assert float(r.headers["x-frame-age-s"]) == pytest.approx(1.2)


@pytest.mark.parametrize(("data", "status"), [(b"not a jpeg", 400), (b"", 400), (b"\x89PNG\r\n\x1a\n" * 10, 400)])
def test_upload_rejects_non_jpeg(live: SimpleNamespace, data: bytes, status: int) -> None:
    assert client.post("/api/upload-frame", files={"file": ("f.jpg", data, "image/jpeg")}).status_code == status
    assert live.frames.get() is None


def test_upload_rejects_oversize(live: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.api as api

    monkeypatch.setattr(api, "SETTINGS", SimpleNamespace(max_upload_bytes=1000))
    assert client.post("/api/upload-frame", files={"file": ("f.jpg", JPEG, "image/jpeg")}).status_code == 413


def test_routes_503_before_startup() -> None:
    assert client.get("/api/latest-frame.jpg").status_code == 503
    assert client.post("/api/verify-phone", files={"file": ("c.jpg", JPEG, "image/jpeg")}).status_code == 503


# ---------------------------------------------------------------- verify-phone


def test_verify_phone_publishes_ai_verify(live: SimpleNamespace) -> None:
    r = client.post("/api/verify-phone", files={"file": ("crop.jpg", JPEG, "image/jpeg")})
    assert r.status_code == 200
    body = r.json()
    assert body["using_phone_int"] == 1 and body["object_seen"] == "smartphone" and body["published"] is True
    (topic, payload, qos, _), = live.pub.messages
    assert topic == "desk/ai/verify" and qos == 1
    assert json.loads(payload) == {k: body[k] for k in ("using_phone_int", "object_seen", "latency_ms")}
    assert live.phone.status.source == "gemini"


def test_verify_phone_throttled_with_retry_after(live: SimpleNamespace) -> None:
    assert client.post("/api/verify-phone", files={"file": ("c.jpg", JPEG, "image/jpeg")}).status_code == 200
    live.clock.t += 4
    r = client.post("/api/verify-phone", files={"file": ("c.jpg", JPEG, "image/jpeg")})
    assert r.status_code == 429 and r.headers["retry-after"] == "8"
    assert "retry in 8 s" in r.json()["detail"]
    assert len(live.pub.messages) == 1


def test_verify_phone_without_key_is_503(live: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    import dataclasses

    from app import gemini

    monkeypatch.setattr(gemini, "SETTINGS", dataclasses.replace(gemini.SETTINGS, gemini_api_key=""))
    live.verifier.client = None  # the real Gemini client, which needs the key
    r = client.post("/api/verify-phone", files={"file": ("c.jpg", JPEG, "image/jpeg")})
    assert r.status_code == 503 and "GEMINI_API_KEY" in r.json()["detail"]


def test_verify_phone_rejects_non_jpeg(live: SimpleNamespace) -> None:
    assert client.post("/api/verify-phone", files={"file": ("c.png", b"\x89PNG....", "image/png")}).status_code == 400
    assert live.pub.messages == []


# ---------------------------------------------------------------- history


@pytest.mark.parametrize("window", ["1h", "24h", "7d"])
def test_history_windows(live: SimpleNamespace, window: str) -> None:
    r = client.get("/api/history", params={"window": window})
    assert r.status_code == 200
    assert set(r.json()["series"]) == set(HISTORY_FIELDS)
    assert live.history_calls == [(None, window)]


def test_history_session_filter_is_validated(live: SimpleNamespace) -> None:
    assert client.get("/api/history", params={"window": "1h", "session_id": "seed"}).status_code == 200
    assert client.get("/api/history", params={"session_id": 'x") |> drop('}).status_code == 400
    assert live.history_calls == [("seed", "1h")]


def test_history_influx_down_is_503(live: SimpleNamespace) -> None:
    live.history_fail.append(ConnectionError("influx down"))
    assert client.get("/api/history", params={"window": "1h"}).status_code == 503


# ---------------------------------------------------------------- websocket


def test_ws_live_streams_snapshots_twice_a_second(live: SimpleNamespace) -> None:
    with client.websocket_connect("/ws/live") as ws:
        t0 = time.monotonic()
        msgs = [ws.receive_json() for _ in range(5)]
        elapsed = time.monotonic() - t0
    assert 1.5 <= elapsed < 3.0  # 4 gaps of 0.5 s
    first = msgs[0]
    assert first["type"] == "live" and first["session"] == {"session_id": "sess_t", "status": "ACTIVE"}
    assert first["readings"]["vision_state"]["perclos"] == 0.36
    assert first["posture_state"]["calibrated"] is True and first["fan"]["reason"] == "DROWSY"


def test_ws_live_works_before_startup() -> None:
    with client.websocket_connect("/ws/live") as ws:
        msg = ws.receive_json()
    assert msg["session"]["status"] == "NO_DATA" and msg["readings"]["desk_env"] is None
