"""REST routes. M7: frames, verify-phone, history. /calibrate and /state are M6 (#21), /end-session is D3 (#25).

The live parts (FrameStore, PhoneVerifier, history query) are on app.state, set by main.lifespan; tests set fakes.
"""

import email.utils
import logging
import math
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response, UploadFile

from . import influx_io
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


@router.post("/calibrate")
def calibrate() -> dict[str, str]:
    raise HTTPException(501, "M6")


@router.get("/state")
def get_state() -> dict[str, str]:
    raise HTTPException(501, "M6")


@router.post("/end-session")
def end_session() -> dict[str, str]:
    raise HTTPException(501, "D3")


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
