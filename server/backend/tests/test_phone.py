"""M7 phone use: PHONE_PAUSED from YOLO > 0.60 or a Gemini confirm, and the throttled /api/verify-phone call."""

import asyncio
import dataclasses
import json
from types import SimpleNamespace

import pytest
from google.genai import errors as genai_errors

from app import gemini, phone, topics
from app.models import AiVerify
from app.mqtt_ingest import Ingest
from app.phone import (
    NotConfigured,
    PhoneTracker,
    PhoneVerifier,
    Throttled,
    UpstreamError,
    UpstreamRateLimited,
    UpstreamTimeout,
)
from scripts.fake_publisher import SAMPLES

from .fakes import FakeGemini, FakePublisher, FakeWriter

CROP = b"\xff\xd8\xff\xe0 fake crop \xff\xd9"


class Clock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _vision(**over: object) -> bytes:
    return json.dumps({**SAMPLES[topics.VISION_STATE], **over}).encode()


def _tracker() -> tuple[PhoneTracker, Ingest, FakeWriter, Clock]:
    clock, writer = Clock(), FakeWriter()
    ingest = Ingest(writer, session_id=lambda: "s", clock=clock)
    return PhoneTracker(ingest, writer, session_id=lambda: "s"), ingest, writer, clock


def _phone_events(writer: FakeWriter) -> list[tuple[int, str]]:
    return [(f["phone_distraction_int"], t["trigger_source"]) for m, f, _, t in writer.points
            if m == "actuator_events"]


def test_yolo_above_confirm_pauses_and_dock_ends_it() -> None:
    tracker, ingest, writer, clock = _tracker()
    ingest.handle(topics.DOCK, b'{"phone_docked_int":0}')
    ingest.handle(topics.VISION_STATE, _vision(phone_conf=0.75, yolo_active_int=1))
    assert tracker.tick().phone_distraction_int == 1
    assert tracker.status.source == "yolo" and tracker.status.docked is False
    ingest.handle(topics.DOCK, b'{"phone_docked_int":1}')
    clock.t += 0.5
    status = tracker.tick()
    assert (status.phone_distraction_int, status.source, status.docked) == (0, None, True)
    assert _phone_events(writer) == [(1, "yolo"), (0, "none")]


def test_ambiguous_yolo_alone_does_not_pause() -> None:
    tracker, ingest, _, _ = _tracker()
    ingest.handle(topics.VISION_STATE, _vision(phone_conf=0.47, yolo_active_int=1))  # the §1.3 sample
    assert tracker.tick().phone_distraction_int == 0


def test_yolo_confirm_holds_through_flicker_then_clears() -> None:
    tracker, ingest, _, clock = _tracker()
    ingest.handle(topics.VISION_STATE, _vision(phone_conf=0.8))
    tracker.tick()
    clock.t += 2.0
    ingest.handle(topics.VISION_STATE, _vision(phone_conf=0.2))
    assert tracker.tick().phone_distraction_int == 1  # within phone_yolo_hold_s (3 s)
    clock.t += 1.5
    assert tracker.tick().phone_distraction_int == 0


def test_gemini_confirm_holds_and_a_no_clears() -> None:
    tracker, ingest, writer, clock = _tracker()
    ingest.handle(topics.VISION_STATE, _vision(phone_conf=0.45))
    tracker.on_verify(AiVerify(using_phone_int=1, object_seen="smartphone", latency_ms=1200))
    assert (tracker.status.phone_distraction_int, tracker.status.source) == (1, "gemini")
    assert tracker.status.last_verify == {"using_phone_int": 1, "object_seen": "smartphone",
                                          "latency_ms": 1200, "age_s": 0.0}
    clock.t += 14.0
    ingest.handle(topics.VISION_STATE, _vision(phone_conf=0.45))
    assert tracker.tick().phone_distraction_int == 1  # held 15 s, past the 12 s Gemini throttle
    tracker.on_verify(AiVerify(using_phone_int=0, object_seen="calculator", latency_ms=900))
    assert tracker.status.phone_distraction_int == 0
    assert _phone_events(writer)[0] == (1, "gemini") and _phone_events(writer)[-1] == (0, "none")


def test_events_on_change_and_every_5_s_only_while_the_camera_reports() -> None:
    tracker, ingest, writer, clock = _tracker()
    tracker.tick()  # no camera yet: nothing to log
    assert writer.points == []
    for _ in range(12):  # 6 s of ticks at 0.5 s
        ingest.handle(topics.VISION_STATE, _vision(phone_conf=0.1))
        tracker.tick()
        clock.t += 0.5
    assert _phone_events(writer) == [(0, "none"), (0, "none")]  # first tick, then the 5 s refresh
    clock.t += 20  # camera stale
    tracker.tick()
    assert len(_phone_events(writer)) == 2


def test_tracker_survives_writer_failure() -> None:
    clock = Clock()
    ingest = Ingest(FakeWriter(), session_id=lambda: "s", clock=clock)
    tracker = PhoneTracker(ingest, FakeWriter(fail=ConnectionError("influx down")), session_id=lambda: "s")
    ingest.handle(topics.VISION_STATE, _vision(phone_conf=0.9))
    assert tracker.tick().phone_distraction_int == 1
    assert tracker.counts["write_failed"] == 1


# ---------------------------------------------------------------- verifier


class RaisingGemini:
    def __init__(self, exc: Exception) -> None:
        async def generate_content(**_: object) -> None:
            raise exc
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))


def _verifier(client: object, connected: bool = True) -> tuple[PhoneVerifier, FakePublisher, PhoneTracker, Clock]:
    tracker, _, _, _ = _tracker()
    clock = Clock()
    pub = FakePublisher(connected=connected)
    return PhoneVerifier(pub, tracker, client=client, clock=clock), pub, tracker, clock


def test_verify_publishes_ai_verify_and_feeds_tracker() -> None:
    verifier, pub, tracker, _ = _verifier(FakeGemini())
    payload, published = asyncio.run(verifier.verify(CROP))
    assert published and payload.using_phone_int == 1 and payload.object_seen == "smartphone"
    (topic, body, qos, retain), = pub.messages
    assert (topic, qos, retain) == ("desk/ai/verify", 1, False)
    assert set(json.loads(body)) == {"using_phone_int", "object_seen", "latency_ms"}
    assert tracker.status.source == "gemini"


def test_verify_not_published_while_disconnected() -> None:
    verifier, pub, _, _ = _verifier(FakeGemini(), connected=False)
    _, published = asyncio.run(verifier.verify(CROP))
    assert published is False and pub.messages == [] and pub.queued == []


def test_verify_throttles_to_one_call_per_interval() -> None:
    verifier, _, _, clock = _verifier(FakeGemini())
    asyncio.run(verifier.verify(CROP))
    clock.t += 5
    with pytest.raises(Throttled) as info:
        asyncio.run(verifier.verify(CROP))
    assert info.value.status == 429 and info.value.retry_after_s == pytest.approx(7.0)
    clock.t += 7
    asyncio.run(verifier.verify(CROP))
    assert verifier.counts == {"ok": 2, "throttled": 1}


def test_verify_rejects_a_second_call_while_one_is_running() -> None:
    verifier, _, _, _ = _verifier(FakeGemini(delay_s=0.2))

    async def both() -> list[object]:
        return await asyncio.gather(verifier.verify(CROP), verifier.verify(CROP), return_exceptions=True)

    first, second = asyncio.run(both())
    assert isinstance(first, tuple) and isinstance(second, Throttled)


@pytest.mark.parametrize(("exc", "error", "status"), [
    (genai_errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}}),
     UpstreamRateLimited, 429),
    (genai_errors.ServerError(503, {"error": {"code": 503, "message": "busy", "status": "UNAVAILABLE"}}),
     UpstreamError, 502),
    (RuntimeError("GEMINI_API_KEY is not set; add it to .env"), NotConfigured, 503),
])
def test_verify_upstream_errors(exc: Exception, error: type, status: int) -> None:
    verifier, pub, _, _ = _verifier(RaisingGemini(exc))
    with pytest.raises(error) as info:
        asyncio.run(verifier.verify(CROP))
    assert info.value.status == status and pub.messages == []


def test_upstream_429_backs_off_30_s() -> None:
    exc = genai_errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}})
    verifier, _, _, clock = _verifier(RaisingGemini(exc))
    with pytest.raises(UpstreamRateLimited):
        asyncio.run(verifier.verify(CROP))
    clock.t += 13  # past the normal 12 s interval, still inside the 30 s cooldown
    with pytest.raises(Throttled):
        asyncio.run(verifier.verify(CROP))


def test_verify_bad_reply_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    verifier, _, _, clock = _verifier(FakeGemini(reply='{"using_phone": "maybe"}'))
    with pytest.raises(UpstreamError):
        asyncio.run(verifier.verify(CROP))
    monkeypatch.setattr(gemini, "SETTINGS", dataclasses.replace(gemini.SETTINGS, gemini_timeout_s=0.05))
    verifier, _, _, _ = _verifier(FakeGemini(delay_s=1.0))
    with pytest.raises(UpstreamTimeout) as info:
        asyncio.run(verifier.verify(CROP))
    assert info.value.status == 504


def test_missing_key_fails_fast_without_using_the_interval(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gemini, "SETTINGS", dataclasses.replace(gemini.SETTINGS, gemini_api_key=""))
    verifier = PhoneVerifier(FakePublisher())  # no client: the real one would need the key
    for _ in range(2):
        with pytest.raises(NotConfigured) as info:
            asyncio.run(verifier.verify(CROP))
        assert info.value.status == 503
    assert phone.math.isinf(verifier._next_at)
