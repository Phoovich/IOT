"""Gemini phone verification and session coach (C5). Uses google-genai with a response schema."""

from pydantic import BaseModel


class PhoneVerdict(BaseModel):
    using_phone: bool
    object_seen: str


class CoachSummary(BaseModel):
    coaching_summary: str


async def verify_phone(jpeg_bytes: bytes) -> PhoneVerdict:
    raise NotImplementedError("C5")


async def coach(session_stats: dict) -> CoachSummary:
    raise NotImplementedError("C5")
