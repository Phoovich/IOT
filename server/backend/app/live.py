"""Live state for the dashboard (M7): the latest annotated frame and the /ws/live snapshot.

The snapshot is built from what the backend already holds: Ingest.latest (§1.3 payloads as received),
Fusion (fan command, slouch, baseline), PhoneTracker and the FrameStore. Nothing here does I/O.
Frames live in memory only; they are never written to disk.
"""

import threading
import time
from collections.abc import Callable
from typing import Any

from . import topics
from .slouch import chair_lean_deg, dist_delta_cm

# Reading keys in the snapshot → topic (payloads exactly as §1.3, plus age_s).
READINGS = {
    "posture_light": topics.POSTURE_LIGHT,
    "dock": topics.DOCK,
    "desk_env": topics.DESK_ENV,
    "vision_state": topics.VISION_STATE,
}
JPEG_SOI, JPEG_EOI = b"\xff\xd8\xff", b"\xff\xd9"


def is_jpeg(data: bytes) -> bool:
    return len(data) > 4 and data.startswith(JPEG_SOI) and data.rstrip(b"\x00").endswith(JPEG_EOI)


class FrameStore:
    """Latest annotated JPEG from the Pi (/api/upload-frame, every 1.5 s)."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._frame: tuple[bytes, float] | None = None
        self._lock = threading.Lock()

    def put(self, jpeg: bytes) -> None:
        with self._lock:
            self._frame = (jpeg, self.clock())

    def get(self) -> tuple[bytes, float] | None:
        """(jpeg, age_s) or None before the first upload."""
        with self._lock:
            if self._frame is None:
                return None
            jpeg, at = self._frame
            return jpeg, self.clock() - at


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def snapshot(state: Any, stale_after_s: float) -> dict[str, Any]:
    """One /ws/live message. `state` is app.state; parts that are not running yet are null."""
    ingest = getattr(state, "ingest", None)
    fusion = getattr(state, "fusion", None)
    phone = getattr(state, "phone", None)
    frames = getattr(state, "frames", None)
    now = ingest.clock() if ingest is not None else time.time()
    latest = dict(ingest.latest) if ingest is not None else {}

    readings: dict[str, Any] = {}
    for key, topic in READINGS.items():
        r = latest.get(topic)
        readings[key] = None if r is None else {**r.value.model_dump(), "age_s": round(now - r.received_at, 2)}

    def fresh(topic: str) -> Any:
        r = latest.get(topic)
        return r.value if r is not None and now - r.received_at <= stale_after_s else None

    links = {}
    for key, topic in (("node", topics.NODE_STATUS), ("gw", topics.GW_STATUS)):
        r = latest.get(topic)
        links[key] = r.value if r is not None else None

    baseline = fusion.baseline if fusion is not None else None
    env, pl = fresh(topics.DESK_ENV), fresh(topics.POSTURE_LIGHT)
    posture = {
        "calibrated": baseline is not None,
        "slouch_int": fusion.slouch_int if fusion is not None else None,
        "dist_delta_cm": _round(dist_delta_cm(env.dist_cm, baseline)) if baseline and env else None,
        "chair_lean_deg": _round(chair_lean_deg(pl.chair_tilt_deg, baseline)) if baseline and pl else None,
    }
    decision = fusion.decision if fusion is not None else None
    fan = None if decision is None else {"fan_on_int": int(decision.on), "reason": decision.reason}
    phone_status = phone.status.as_dict() if phone is not None else None

    if decision is not None and decision.reason == "AWAY":
        session_status = "SESSION_PAUSED"
    elif phone_status is not None and phone_status["phone_distraction_int"]:
        session_status = "PHONE_PAUSED"
    elif decision is None or decision.reason == "STALE":
        session_status = "NO_DATA"
    else:
        session_status = "ACTIVE"

    frame = frames.get() if frames is not None else None
    session_id = getattr(state, "session_id", None)
    return {
        "type": "live",
        "ts": round(time.time(), 3),
        "session": {"session_id": session_id, "status": session_status},
        "links": links,
        "readings": readings,
        "posture_state": posture,
        "fan": fan,
        "phone": phone_status,
        "frame": None if frame is None else {"age_s": round(frame[1], 2), "url": "/api/latest-frame.jpg"},
    }
