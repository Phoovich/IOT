"""REST routes. M7: frames, verify-phone, history. M6: /calibrate, /state. D3: /end-session.

The live parts (FrameStore, PhoneVerifier, history query) are on app.state, set by main.lifespan; tests set fakes.
"""

import asyncio
import email.utils
import json
import logging
import math
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel

from . import coach, influx_io, mqtt_ingest, topics
from .config import SETTINGS
from .live import is_jpeg
from .phone import VerifyError

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


def _part(request: Request, name: str) -> Any:
    part = getattr(request.app.state, name, None)
    if part is None:
        raise HTTPException(503, f"backend not started ({name} missing)")
    return part


async def _read_jpeg(file: UploadFile) -> bytes:
    data = await file.read(SETTINGS.max_upload_bytes + 1)
    if len(data) > SETTINGS.max_upload_bytes:
        raise HTTPException(413, f"image larger than {SETTINGS.max_upload_bytes} bytes")
    if not is_jpeg(data):
        raise HTTPException(400, "file is not a JPEG")
    return data


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/upload-frame")
async def upload_frame(request: Request, file: UploadFile) -> dict[str, Any]:
    """The Pi's annotated camera frame (multipart field `file`), every 1.5 s. Kept in memory only."""
    data = await _read_jpeg(file)
    _part(request, "frames").put(data)
    return {"ok": True, "bytes": len(data)}


@router.get("/latest-frame.jpg")
def latest_frame(request: Request) -> Response:
    got = _part(request, "frames").get()
    if got is None:
        raise HTTPException(404, "no frame uploaded yet")
    jpeg, age_s = got
    return Response(jpeg, media_type="image/jpeg", headers={
        "Cache-Control": "no-store",
        "X-Frame-Age-S": f"{age_s:.2f}",
        "Last-Modified": email.utils.formatdate(time.time() - age_s, usegmt=True),
    })


@router.post("/verify-phone")
async def verify_phone(request: Request, file: UploadFile) -> dict[str, Any]:
    """Privacy crop (multipart field `file`) → Gemini → desk/ai/verify. 429 when throttled, with Retry-After."""
    data = await _read_jpeg(file)
    try:
        payload, published = await _part(request, "verifier").verify(data)
    except VerifyError as exc:
        headers = {"Retry-After": str(math.ceil(exc.retry_after_s))} if exc.retry_after_s else None
        raise HTTPException(exc.status, exc.detail, headers=headers) from exc
    return {**payload.model_dump(), "published": published}


def _state_body(request: Request) -> dict[str, Any]:
    saved = _part(request, "store").load()
    if saved is None:
        raise HTTPException(503, "no session yet")
    fusion = getattr(request.app.state, "fusion", None)
    return {**saved.as_dict(), "calibrating": bool(fusion is not None and fusion.calibrating)}


@router.post("/calibrate")
async def calibrate(request: Request) -> dict[str, Any]:
    """Calibrate (plan §1.4b): the user sits upright. Publishes C3 desk/vision/calibrate {"session_id"} so the Pi
    recalibrates EAR and head pitch, then waits for fusion's next 5 s unbroken upright baseline and stores it.
    409 if none arrives within calibrate_timeout_s (not seated, or no distance / head pitch readings)."""
    fusion = _part(request, "fusion")
    session_id = _part(request, "session_id")
    published = False
    mqtt = getattr(request.app.state, "mqtt", None)
    if mqtt is not None and mqtt.is_connected():
        info = mqtt.publish(topics.CALIBRATE, json.dumps({"session_id": session_id}), qos=1, retain=False)
        published = not getattr(info, "rc", 0)
    done = fusion.request_calibration()
    if not await asyncio.to_thread(done.wait, SETTINGS.calibrate_timeout_s):
        fusion.cancel_calibration()
        raise HTTPException(409, f"no 5 s of unbroken upright readings (seated, distance and head pitch) within "
                                 f"{SETTINGS.calibrate_timeout_s:g} s; the previous baseline is kept")
    return {**_state_body(request), "calibrate_published": published}


@router.get("/state")
def get_state(request: Request) -> dict[str, Any]:
    """The stored session: session_id, ear_baseline, pitch_neutral, dist_baseline_cm, chair_tilt_neutral."""
    return _state_body(request)


class EndSessionBody(BaseModel):
    session_id: str | None = None


@router.post("/end-session")
async def end_session(request: Request, body: EndSessionBody | None = None) -> dict[str, Any]:
    """End Session (D3): the current session's stats → Gemini coach; a new session starts (no baseline yet).

    With {"session_id": <an already ended session>} nothing ends: the coach runs again for that session (the coach
    card's Retry). Always 200 once the stats are read: either coaching_summary or coach_error {status, detail,
    retry_after_s} (409 nothing to coach, 429 busy / quota, 502 bad reply, 503 no key, 504 slow).
    """
    store = _part(request, "store")
    current = _part(request, "session_id")
    target = (body.session_id if body and body.session_id else None) or current
    if not influx_io.SESSION_ID_RE.match(target):
        raise HTTPException(400, "session_id may only hold letters, digits, '_', '.', '-'")
    stats_of = getattr(request.app.state, "session_stats", None) or influx_io.session_stats
    try:
        stats = await asyncio.to_thread(stats_of, target)
    except Exception as exc:  # noqa: BLE001 - InfluxDB down: nothing ends, the card offers a retry
        log.exception("session stats failed")
        raise HTTPException(503, f"InfluxDB query failed: {type(exc).__name__}") from exc
    ended = target == current
    if ended:
        new_id = mqtt_ingest.new_session_id()
        if new_id == current:
            new_id += "_2"
        store.start_session(new_id)
        request.app.state.session_id = new_id
        fusion = getattr(request.app.state, "fusion", None)
        if fusion is not None:
            fusion.clear_baseline()
        log.info("session %s ended (%s), new session %s", target, stats, new_id)
    text, error = await coach.coach_text(stats, getattr(request.app.state, "gemini_client", None))
    return {"session_id": target, "ended": ended, "new_session_id": request.app.state.session_id,
            "stats": stats, "coaching_summary": text, "coach_error": error}


@router.get("/history")
def history(request: Request, window: str = "1h", session_id: str | None = None) -> dict[str, Any]:
    """Chart series for 1h | 24h | 7d, all sessions unless session_id is given (D2 seeds session_id=seed)."""
    if window not in influx_io.HISTORY_WINDOWS:
        raise HTTPException(400, "window must be 1h, 24h or 7d")
    if session_id is not None and not influx_io.SESSION_ID_RE.match(session_id):
        raise HTTPException(400, "session_id may only hold letters, digits, '_', '.', '-'")
    query = getattr(request.app.state, "history", None) or influx_io.query_history
    try:
        return query(session_id, window)
    except Exception as exc:  # noqa: BLE001 - InfluxDB down or slow: the dashboard shows an empty chart
        log.exception("history query failed")
        raise HTTPException(503, f"InfluxDB query failed: {type(exc).__name__}") from exc
