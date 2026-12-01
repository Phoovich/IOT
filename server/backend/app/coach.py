"""End Session coach (D3): session stats → gemini.coach (C5) → Thai coaching_summary, or a coach_error the card shows.

The dashboard always gets an answer it can render: either the text, or {status, detail, retry_after_s} with the
HTTP-like status of what went wrong (409 nothing to coach, 429 quota or busy, 502 bad reply, 503 no key, 504 slow).
One coach call at a time: Gemini's free tier is 5 requests/min per model, shared with /api/verify-phone.
"""

import asyncio
import logging
from typing import Any

from google.genai import errors as genai_errors
from pydantic import ValidationError

from . import gemini
from .config import SETTINGS

log = logging.getLogger(__name__)
_busy = asyncio.Lock()


def _error(status: int, detail: str, retry_after_s: float | None = None) -> dict[str, Any]:
    return {"status": status, "detail": detail, "retry_after_s": retry_after_s}


async def coach_text(stats: dict[str, Any], client: Any = None) -> tuple[str | None, dict[str, Any] | None]:
    """(coaching_summary, None) or (None, coach_error). Never raises."""
    if not stats.get("duration_min"):
        return None, _error(409, "this session has no readings, so there is nothing to coach")
    if client is None and not gemini.SETTINGS.gemini_api_key:
        return None, _error(503, "GEMINI_API_KEY is not set on the backend (.env)")
    if _busy.locked():  # no await before `async with`: check and take are atomic
        return None, _error(429, "a coach request is already running", 5.0)
    async with _busy:
        try:
            summary = await gemini.coach(stats, client, timeout_s=SETTINGS.coach_timeout_s)
        except TimeoutError:
            return None, _error(504, f"Gemini did not answer within {SETTINGS.coach_timeout_s:g} s")
        except genai_errors.APIError as exc:
            if exc.code == 429:
                return None, _error(429, "Gemini quota exceeded (429)", SETTINGS.coach_rate_limit_retry_s)
            return None, _error(502, f"Gemini error {exc.code} {exc.status}")
        except (ValidationError, ValueError):
            return None, _error(502, "Gemini's reply was empty or did not match the coaching_summary schema")
        except RuntimeError as exc:  # gemini._get_client: no key
            return None, _error(503, str(exc))
        except Exception as exc:  # noqa: BLE001 - the card must get an answer, never a 500
            log.exception("coach failed")
            return None, _error(502, f"coach failed: {type(exc).__name__}")
    return summary.coaching_summary, None
