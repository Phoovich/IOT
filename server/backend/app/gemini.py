"""Gemini phone verification and session coach (C5). Uses google-genai with a response schema.

Both calls go to `SETTINGS.gemini_model` (`GEMINI_MODEL`, default gemini-3.6-flash; see plan §1.7) with JSON output
constrained by a pydantic schema, thinking level LOW (latency; Gemini 3 flash-lite rejects thinking_budget=0), and a hard `SETTINGS.gemini_timeout_s` (5 s) timeout. The reply text is
parsed with the same pydantic model, so a malformed reply raises instead of leaking a bad payload.
Errors (no key, timeout, API error, schema mismatch) propagate; the caller (M7, D3) decides the fallback.
"""

import asyncio
import time
from typing import Any, TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel

from .config import SETTINGS
from .models import AiVerify

M = TypeVar("M", bound=BaseModel)

class PhoneVerdict(BaseModel):
    using_phone: bool
    object_seen: str


class CoachSummary(BaseModel):
    coaching_summary: str


class SessionStats(BaseModel):
    """End-of-session stats the coach sees (plan §4 C5)."""

    duration_min: float
    drowsy_count: int  # drowsy episodes (drowsy_int 0→1 edges)
    slouch_pct: float  # % of seated time with posture_state.slouch_int == 1
    mean_motion_rms: float  # g, MPU6050 fidget level (§1.4b)
    mean_temp_c: float | None  # DS18B20; None if the sensor was missing


VERIFY_PROMPT = (
    "This image is a privacy crop from a study-desk camera: the area around an object that an on-device "
    "detector scored as a possible cell phone (confidence 0.30-0.60). Any face has been blurred on purpose. "
    "Set using_phone to true only if the main object is a smartphone (held, in use, or screen visible). "
    "Calculators, notebooks, pencil cases, erasers, rulers, books and other desk items are false. "
    "Set object_seen to a short lowercase English noun phrase for the main object, e.g. 'smartphone', "
    "'calculator', 'pencil case'."
)

COACH_SYSTEM = (
    "You are a friendly study coach for a university student using FocusDesk, a smart study desk. "
    "Write coaching_summary in Thai only: 3 to 5 short sentences, second person, encouraging, concrete. "
    "Comment on focus (drowsy episodes), posture (slouch percentage), restlessness (motion_rms in g: "
    "about 0.02 is calm, above 0.1 is restless) and room temperature (above 30 C is too warm; the desk fan "
    "turns on). End with one specific tip for the next session. No markdown, no emoji."
)

_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        if not SETTINGS.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not set; add it to .env (see .env.example)")
        _client = genai.Client(api_key=SETTINGS.gemini_api_key)
    return _client


async def _generate(contents: Any, schema: type[M], client: Any, timeout_s: float | None = None, **config: Any) -> M:
    cfg = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=schema,
        thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW),
        **config,
    )
    resp = await asyncio.wait_for(
        (client or _get_client()).aio.models.generate_content(
            model=SETTINGS.gemini_model, contents=contents, config=cfg
        ),
        timeout=timeout_s or SETTINGS.gemini_timeout_s,
    )
    return schema.model_validate_json(resp.text or "")


async def verify_phone(jpeg_bytes: bytes, client: Any = None) -> PhoneVerdict:
    """Ask Gemini whether a privacy-cropped JPEG shows a smartphone."""
    image = types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg")
    return await _generate([image, VERIFY_PROMPT], PhoneVerdict, client, temperature=0.0)


async def ai_verify(jpeg_bytes: bytes, client: Any = None) -> AiVerify:
    """verify_phone, timed and shaped as the `desk/ai/verify` payload (plan §1.3 #5)."""
    t0 = time.perf_counter()
    verdict = await verify_phone(jpeg_bytes, client)
    return AiVerify(
        using_phone_int=int(verdict.using_phone),
        object_seen=verdict.object_seen,
        latency_ms=round((time.perf_counter() - t0) * 1000),
    )


async def coach(session_stats: dict | SessionStats, client: Any = None, timeout_s: float | None = None) -> CoachSummary:
    """Turn end-of-session stats into a short Thai coaching summary. timeout_s overrides gemini_timeout_s (D3: 8 s)."""
    stats = SessionStats.model_validate(session_stats)
    prompt = f"Session stats (JSON):\n{stats.model_dump_json(indent=2)}"
    summary = await _generate(prompt, CoachSummary, client, timeout_s, system_instruction=COACH_SYSTEM)
    if not summary.coaching_summary.strip():
        raise ValueError("Gemini returned an empty coaching_summary")
    return summary
