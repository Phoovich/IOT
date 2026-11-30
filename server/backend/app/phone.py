"""Phone use (M7, md policy table: "YOLO > 0.60 or Gemini confirm" → PHONE_PAUSED, log PHONE_DISTRACTION).

PhoneTracker turns the newest readings plus Gemini verdicts into phone_distraction_int and writes
actuator_events {phone_distraction_int} (tag trigger_source = yolo | gemini | none) on change and every 5 s.
PhoneVerifier runs /api/verify-phone: one Gemini call at a time, at most one per gemini_min_interval_s (free tier:
5 requests/min per model), publishes desk/ai/verify (§1.3 #5) and feeds the verdict to the tracker. Every
failure is a VerifyError with the HTTP status the API returns; nothing is queued, because a crop the Pi sent
12 s ago no longer says what the user is doing now.
"""

import asyncio
import logging
import math
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from google.genai import errors as genai_errors
from pydantic import ValidationError

from . import gemini, topics
from .config import SETTINGS
from .fusion import Publisher
from .models import AiVerify
from .mqtt_ingest import Ingest, Writer

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class PhoneStatus:
    phone_distraction_int: int  # 1 = PHONE_PAUSED
    source: str | None  # "yolo" | "gemini" while 1
    docked: bool | None  # desk/node/dock, or the Pi's YOLO gate (yolo_active_int 0) without a dock reading
    phone_conf: float | None  # newest fresh vision_state.phone_conf
    last_verify: dict[str, Any] | None  # newest desk/ai/verify payload + "age_s"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class PhoneTracker:
    def __init__(self, ingest: Ingest, writer: Writer, session_id: Callable[[], str],
                 clock: Callable[[], float] | None = None) -> None:
        self.ingest, self.writer, self.session_id = ingest, writer, session_id
        self.clock = clock or ingest.clock  # same clock as Reading.received_at
        self.status = PhoneStatus(0, None, None, None, None)
        self.counts: dict[str, int] = {}
        self._yolo_until = self._gemini_until = -math.inf
        self._verify: tuple[float, AiVerify] | None = None
        self._written: tuple[int, str] | None = None
        self._written_at = -math.inf
        self._lock = threading.Lock()

    def on_verify(self, payload: AiVerify) -> PhoneStatus:
        with self._lock:
            now = self.clock()
            self._gemini_until = now + SETTINGS.phone_gemini_hold_s if payload.using_phone_int else -math.inf
            self._verify = (now, payload)
        return self.tick()

    def tick(self) -> PhoneStatus:
        with self._lock:
            now = self.clock()
            latest = dict(self.ingest.latest)
            vis_r = latest.get(topics.VISION_STATE)
            vis = vis_r.value if vis_r and now - vis_r.received_at <= SETTINGS.stale_after_s else None
            dock_r = latest.get(topics.DOCK)  # retained, on change: its age says nothing
            docked = (dock_r.value.phone_docked_int == 1 if dock_r
                      else (vis.yolo_active_int == 0 if vis is not None else None))
            if vis is not None and vis.yolo_active_int == 1 and vis.phone_conf > SETTINGS.phone_conf_confirm:
                self._yolo_until = now + SETTINGS.phone_yolo_hold_s
            if docked:
                self._yolo_until = self._gemini_until = -math.inf  # phone back on the dock ends the pause
            source = "yolo" if now < self._yolo_until else "gemini" if now < self._gemini_until else None
            last = None
            if self._verify is not None:
                last = {**self._verify[1].model_dump(), "age_s": round(now - self._verify[0], 2)}
            self.status = PhoneStatus(int(source is not None), source, docked,
                                      vis.phone_conf if vis is not None else None, last)
            if vis is not None or source is not None:  # nothing to log while the camera is silent
                self._maybe_write(now, self.status)
            return self.status

    def _maybe_write(self, now: float, status: PhoneStatus) -> None:
        key = (status.phone_distraction_int, status.source or "none")
        if key == self._written and now - self._written_at < SETTINGS.phone_event_refresh_s:
            return
        if key[0] != (self._written or (0,))[0]:
            log.info("phone_distraction_int=%d (source=%s)", *key)
        try:
            self.writer.write_point("actuator_events", {"phone_distraction_int": key[0]}, self.session_id(),
                                    {"trigger_source": key[1]})
        except Exception:  # noqa: BLE001
            self.counts["write_failed"] = self.counts.get("write_failed", 0) + 1
            log.exception("write failed for actuator_events.phone_distraction_int")
            return
        self._written, self._written_at = key, now


class VerifyError(Exception):
    status = 502

    def __init__(self, detail: str, retry_after_s: float | None = None) -> None:
        super().__init__(detail)
        self.detail, self.retry_after_s = detail, retry_after_s


class Throttled(VerifyError):
    status = 429


class NotConfigured(VerifyError):
    status = 503


class UpstreamTimeout(VerifyError):
    status = 504


class UpstreamRateLimited(VerifyError):
    status = 429


class UpstreamError(VerifyError):
    status = 502


class PhoneVerifier:
    def __init__(self, publisher: Publisher, tracker: PhoneTracker | None = None, client: Any = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.publisher, self.tracker, self.client, self.clock = publisher, tracker, client, clock
        self.counts: dict[str, int] = {}
        self._lock = asyncio.Lock()
        self._next_at = -math.inf

    def _count(self, key: str) -> None:
        self.counts[key] = self.counts.get(key, 0) + 1

    async def verify(self, jpeg: bytes) -> tuple[AiVerify, bool]:
        """Gemini verdict for one privacy crop, published on desk/ai/verify. Returns (payload, published)."""
        if self.client is None and not gemini.SETTINGS.gemini_api_key:
            self._count("not_configured")
            raise NotConfigured("GEMINI_API_KEY is not set on the backend (.env)")
        now = self.clock()
        if self._lock.locked() or now < self._next_at:  # no await before `async with`: check and take are atomic
            self._count("throttled")
            wait = max(self._next_at - now, 1.0)
            raise Throttled(f"Gemini is limited to one call per {SETTINGS.gemini_min_interval_s:g} s; "
                            f"retry in {wait:.0f} s", retry_after_s=wait)
        async with self._lock:
            self._next_at = now + SETTINGS.gemini_min_interval_s  # every attempt uses a free-tier request
            try:
                payload = await gemini.ai_verify(jpeg, self.client)
            except TimeoutError as exc:
                self._count("timeout")
                raise UpstreamTimeout(f"Gemini did not answer within {gemini.SETTINGS.gemini_timeout_s:g} s") from exc
            except genai_errors.APIError as exc:
                if exc.code == 429:
                    self._next_at = self.clock() + SETTINGS.gemini_rate_limit_cooldown_s
                    self._count("rate_limited")
                    raise UpstreamRateLimited("Gemini quota exceeded (429)",
                                              retry_after_s=SETTINGS.gemini_rate_limit_cooldown_s) from exc
                self._count("api_error")
                raise UpstreamError(f"Gemini error {exc.code} {exc.status}") from exc
            except ValidationError as exc:
                self._count("bad_reply")
                raise UpstreamError("Gemini reply did not match the {using_phone, object_seen} schema") from exc
            except RuntimeError as exc:  # gemini._get_client: no key
                self._count("not_configured")
                raise NotConfigured(str(exc)) from exc
        self._count("ok")
        published = self._publish(payload)
        if self.tracker is not None:
            self.tracker.on_verify(payload)
        log.info("verify-phone: %s published=%s", payload.model_dump_json(), published)
        return payload, published

    def _publish(self, payload: AiVerify) -> bool:
        try:
            if not self.publisher.is_connected():
                return False
            info = self.publisher.publish(topics.AI_VERIFY, payload.model_dump_json(), qos=1, retain=False)
            return not getattr(info, "rc", 0)
        except Exception:  # noqa: BLE001 - the verdict is still returned to the caller
            log.exception("publish %s failed", topics.AI_VERIFY)
            return False
