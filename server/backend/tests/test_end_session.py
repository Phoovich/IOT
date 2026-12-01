"""D3 End Session: session stats, the coach's error mapping and POST /api/end-session (fakes, no Docker)."""

import asyncio
import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from google.genai import errors as genai_errors

from app import coach, gemini
from app.influx_io import session_stats_from
from app.main import app
from app.slouch import Baseline
from app.state import StateStore

from .fakes import THAI_SUMMARY, FakeGemini
from .test_phone import RaisingGemini
from .test_state import _rig

client = TestClient(app)
STATS = {"duration_min": 95.0, "drowsy_count": 4, "slouch_pct": 38.5, "mean_motion_rms": 0.072, "mean_temp_c": 31.4}
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def rec(result: str, value: object = None, minutes: float = 0) -> SimpleNamespace:
    return SimpleNamespace(values={"result": result, "_value": value, "_time": T0 + timedelta(minutes=minutes)})


# ---------------------------------------------------------------- stats


def test_session_stats_from_records() -> None:
    stats = session_stats_from([
        rec("slouch", 0.385), rec("motion", 0.07234), rec("temp", 31.416), rec("drowsy_rises", 3), rec("drowsy_first", 1),
        rec("first", minutes=0), rec("first", minutes=2), rec("last", minutes=90), rec("last", minutes=95),
    ])
    assert stats == {"duration_min": 95.0, "drowsy_count": 4, "slouch_pct": 38.5, "mean_motion_rms": 0.0723,
                     "mean_temp_c": 31.42}
    gemini.SessionStats.model_validate(stats)  # what the coach accepts


def test_session_stats_of_an_empty_session() -> None:
    assert session_stats_from([]) == {"duration_min": 0.0, "drowsy_count": 0, "slouch_pct": 0.0,
                                      "mean_motion_rms": 0.0, "mean_temp_c": None}


# ---------------------------------------------------------------- coach_text


def run(coro):  # noqa: ANN001, ANN201
    return asyncio.run(coro)


def test_coach_text_ok() -> None:
    text, error = run(coach.coach_text(STATS, FakeGemini()))
    assert text == THAI_SUMMARY and error is None


def test_coach_uses_the_longer_coach_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gemini, "SETTINGS", dataclasses.replace(gemini.SETTINGS, gemini_timeout_s=0.05))
    text, error = run(coach.coach_text(STATS, FakeGemini(delay_s=0.2)))  # over verify's 0.05 s, under the 8 s
    assert text == THAI_SUMMARY and error is None


@pytest.mark.parametrize(("client", "status", "retry"), [
    (RaisingGemini(genai_errors.ClientError(429, {"error": {"code": 429, "message": "q", "status": "RESOURCE_EXHAUSTED"}})),
     429, 30.0),
    (RaisingGemini(genai_errors.ServerError(503, {"error": {"code": 503, "message": "busy", "status": "UNAVAILABLE"}})),
     502, None),
    (FakeGemini(reply='{"coaching_summary": "  "}'), 502, None),
    (FakeGemini(reply="not json"), 502, None),
    (RaisingGemini(RuntimeError("GEMINI_API_KEY is not set; add it to .env")), 503, None),
])
def test_coach_text_errors(client: object, status: int, retry: float | None) -> None:
    text, error = run(coach.coach_text(STATS, client))
    assert text is None and error["status"] == status and error["retry_after_s"] == retry and error["detail"]


def test_coach_text_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(coach, "SETTINGS", dataclasses.replace(coach.SETTINGS, coach_timeout_s=0.05))
    text, error = run(coach.coach_text(STATS, FakeGemini(delay_s=1.0)))
    assert text is None and error["status"] == 504


def test_coach_text_no_readings_skips_gemini() -> None:
    fake = FakeGemini()
    text, error = run(coach.coach_text({**STATS, "duration_min": 0.0}, fake))
    assert error["status"] == 409 and fake.calls == []


def test_coach_text_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gemini, "SETTINGS", dataclasses.replace(gemini.SETTINGS, gemini_api_key=""))
    text, error = run(coach.coach_text(STATS))
    assert error["status"] == 503 and "GEMINI_API_KEY" in error["detail"]


def test_one_coach_call_at_a_time() -> None:
    async def both() -> list:
        return await asyncio.gather(coach.coach_text(STATS, FakeGemini(delay_s=0.2)), coach.coach_text(STATS, FakeGemini()))

    (text1, err1), (text2, err2) = run(both())
    assert text1 == THAI_SUMMARY and err1 is None
    assert text2 is None and err2["status"] == 429 and err2["retry_after_s"] == 5.0


# ---------------------------------------------------------------- POST /api/end-session


@pytest.fixture
def backend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    store = StateStore(str(tmp_path / "state.db"))
    saved = store.ensure_session(lambda: "sess_20261201_090000")
    store.save_baseline(Baseline(54.2, 11.5, 4.2, 0.18))
    rig = _rig(store)
    asked: list[str] = []
    fail: list[Exception] = []

    def stats_of(session_id: str) -> dict:
        if fail:
            raise fail[0]
        asked.append(session_id)
        return dict(STATS)

    gem = SimpleNamespace(client=FakeGemini())
    for name, value in {"store": store, "fusion": rig.fusion, "session_id": saved.session_id,
                        "session_stats": stats_of, "gemini_client": gem.client}.items():
        monkeypatch.setattr(app.state, name, value, raising=False)
    return SimpleNamespace(store=store, fusion=rig.fusion, asked=asked, fail=fail)


def test_end_session_ends_coaches_and_starts_a_new_session(backend: SimpleNamespace) -> None:
    assert backend.fusion.baseline is not None
    r = client.post("/api/end-session")
    assert r.status_code == 200
    body = r.json()
    assert body["session_id"] == "sess_20261201_090000" and body["ended"] is True
    assert body["new_session_id"] != body["session_id"] and body["new_session_id"].startswith("sess_")
    assert body["stats"] == STATS and body["coaching_summary"] == THAI_SUMMARY and body["coach_error"] is None
    assert backend.asked == ["sess_20261201_090000"]
    saved = backend.store.load()
    assert saved.session_id == body["new_session_id"] and saved.baseline is None  # new session, no baseline yet
    assert app.state.session_id == body["new_session_id"]
    assert backend.fusion.baseline is None  # next 5 s upright or Calibrate sets one
    assert client.get("/api/state").json()["session_id"] == body["new_session_id"]


def test_retry_with_the_ended_session_only_reruns_the_coach(backend: SimpleNamespace) -> None:
    first = client.post("/api/end-session").json()
    again = client.post("/api/end-session", json={"session_id": first["session_id"]}).json()
    assert again["ended"] is False and again["session_id"] == first["session_id"]
    assert again["new_session_id"] == first["new_session_id"]  # nothing new was ended
    assert again["coaching_summary"] == THAI_SUMMARY
    assert backend.asked == [first["session_id"], first["session_id"]]


def test_coach_error_still_ends_the_session(backend: SimpleNamespace) -> None:
    app.state.gemini_client = RaisingGemini(TimeoutError())
    body = client.post("/api/end-session").json()
    assert body["ended"] is True and body["coaching_summary"] is None
    assert body["coach_error"]["status"] == 504 and backend.store.load().session_id == body["new_session_id"]


def test_end_session_bad_id_and_influx_down(backend: SimpleNamespace) -> None:
    assert client.post("/api/end-session", json={"session_id": 'x") |> drop('}).status_code == 400
    backend.fail.append(ConnectionError("influx down"))
    r = client.post("/api/end-session")
    assert r.status_code == 503
    assert backend.store.load().session_id == "sess_20261201_090000"  # nothing ended


def test_end_session_503_before_startup() -> None:
    assert client.post("/api/end-session").status_code == 503
