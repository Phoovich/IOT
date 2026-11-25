"""C5 offline tests: request shape, schema parsing, payload mapping, timeout. The live check is scripts/gemini_check.py."""

import asyncio
import dataclasses
import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from app import gemini
from app.models import AiVerify

from .fakes import FakeGemini

FIXTURES = Path(__file__).parent / "fixtures"
CROPS = sorted((FIXTURES / "crops").glob("*.jpg"))
THAI = re.compile(r"[฀-๿]")


def _labels() -> dict[bytes, str]:
    return {p.read_bytes(): p.stem for p in CROPS}


def test_ten_sample_crops_exist() -> None:
    assert len(CROPS) == 10


def test_verify_sends_jpeg_and_schema() -> None:
    fake = FakeGemini()
    asyncio.run(gemini.verify_phone(CROPS[0].read_bytes(), fake))
    call = fake.calls[0]
    assert call["model"] == gemini.SETTINGS.gemini_model
    image, prompt = call["contents"]
    assert image.inline_data.mime_type == "image/jpeg"
    assert "smartphone" in prompt
    assert call["config"].response_mime_type == "application/json"
    assert call["config"].response_schema is gemini.PhoneVerdict
    assert call["config"].thinking_config.thinking_level == "LOW"


def test_all_crops_parse_against_schema() -> None:
    fake = FakeGemini(labels=_labels())
    for path in CROPS:
        verdict = asyncio.run(gemini.verify_phone(path.read_bytes(), fake))
        assert isinstance(verdict, gemini.PhoneVerdict)
        assert verdict.using_phone == path.stem.startswith("phone")


def test_ai_verify_matches_mqtt_payload() -> None:
    fake = FakeGemini(reply='{"using_phone": true, "object_seen": "smartphone"}')
    payload = asyncio.run(gemini.ai_verify(b"jpeg", fake))
    assert isinstance(payload, AiVerify)
    assert payload.using_phone_int == 1 and payload.object_seen == "smartphone"
    assert payload.latency_ms >= 0
    assert set(json.loads(payload.model_dump_json())) == {"using_phone_int", "object_seen", "latency_ms"}


def test_malformed_reply_raises() -> None:
    fake = FakeGemini(reply='{"using_phone": "maybe"}')
    with pytest.raises(ValidationError):
        asyncio.run(gemini.verify_phone(b"jpeg", fake))


def test_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gemini, "SETTINGS", dataclasses.replace(gemini.SETTINGS, gemini_timeout_s=0.05))
    with pytest.raises(TimeoutError):
        asyncio.run(gemini.verify_phone(b"jpeg", FakeGemini(delay_s=1.0)))


def test_default_timeout_is_5s() -> None:
    assert gemini.SETTINGS.gemini_timeout_s == 5.0


def test_coach_fixture_gives_thai_summary() -> None:
    fake = FakeGemini()
    stats = json.loads((FIXTURES / "coach_session.json").read_text())
    summary = asyncio.run(gemini.coach(stats, fake))
    assert summary.coaching_summary.strip() and THAI.search(summary.coaching_summary)
    call = fake.calls[0]
    assert call["config"].response_schema is gemini.CoachSummary
    assert "Thai" in call["config"].system_instruction
    for key in ("drowsy_count", "slouch_pct", "mean_motion_rms", "mean_temp_c"):
        assert key in call["contents"]


def test_coach_rejects_empty_summary() -> None:
    with pytest.raises(ValueError):
        asyncio.run(gemini.coach(json.loads((FIXTURES / "coach_session.json").read_text()),
                                 FakeGemini(reply='{"coaching_summary": "  "}')))


def test_coach_rejects_bad_stats() -> None:
    with pytest.raises(ValidationError):
        asyncio.run(gemini.coach({"drowsy_count": 1}, FakeGemini()))


def test_missing_key_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gemini, "SETTINGS", dataclasses.replace(gemini.SETTINGS, gemini_api_key=""))
    monkeypatch.setattr(gemini, "_client", None)
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        asyncio.run(gemini.verify_phone(b"jpeg"))
