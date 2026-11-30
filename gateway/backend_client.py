"""Gateway → backend HTTP (M7, plan §4 M7 and the C4 note).

Annotated frames go to /api/upload-frame every CONFIG.frame_upload_period_s (1.5 s). A privacy crop goes to
/api/verify-phone when phone_conf is ambiguous (0.30 <= conf <= 0.60), at most every 1.5 s, and never while the
backend has asked to wait (429/503 Retry-After). One background thread does the HTTP, so a slow or absent backend
never stalls the camera loop, and each slot keeps only the newest item: an old frame is dropped, not queued.

Camera loop (vision.py stream, later M3 main.py):
    state, annotated = pipe.process(frame, ts_ms)
    if client.want_frame():
        client.offer_frame(jpeg_of(annotated))
    if client.want_crop(state.phone_conf):
        crop = pipe.privacy_crop()   # right after process(); None = nothing may leave the desk
        if crop is not None:
            client.offer_crop(crop)
"""

import logging
import math
import threading
import time
from collections import Counter
from collections.abc import Callable
from typing import Any

import httpx

from config import CONFIG

log = logging.getLogger(__name__)


class BackendClient:
    def __init__(self, base_url: str = CONFIG.backend_url, period_s: float = CONFIG.frame_upload_period_s,
                 http: httpx.Client | None = None, clock: Callable[[], float] = time.monotonic) -> None:
        self.base_url, self.period_s, self.clock = base_url, period_s, clock
        self._http = http or httpx.Client(base_url=base_url, timeout=10.0)
        self.counts: Counter[str] = Counter()
        self.last_verdict: dict[str, Any] | None = None
        self._frame: bytes | None = None
        self._crop: bytes | None = None
        self._next_frame_at = self._next_crop_at = -math.inf
        self._stop = False
        self._cv = threading.Condition()
        self._thread = threading.Thread(target=self._run, name="backend-http", daemon=True)

    def start(self) -> "BackendClient":
        self._thread.start()
        return self

    def want_frame(self, now: float | None = None) -> bool:
        return (self.clock() if now is None else now) >= self._next_frame_at

    def offer_frame(self, jpeg: bytes, now: float | None = None) -> None:
        with self._cv:
            if self._frame is not None:
                self.counts["frame_dropped"] += 1
            self._frame = jpeg
            self._next_frame_at = (self.clock() if now is None else now) + self.period_s
            self._cv.notify()

    def want_crop(self, phone_conf: float, now: float | None = None) -> bool:
        if not CONFIG.phone_conf_ambiguous <= phone_conf <= CONFIG.phone_conf_confirm:
            return False
        return (self.clock() if now is None else now) >= self._next_crop_at

    def offer_crop(self, jpeg: bytes, now: float | None = None) -> None:
        with self._cv:
            if self._crop is not None:
                self.counts["crop_dropped"] += 1
            self._crop = jpeg
            self._next_crop_at = max(self._next_crop_at, (self.clock() if now is None else now) + self.period_s)
            self._cv.notify()

    def _run(self) -> None:
        while True:
            with self._cv:
                while not self._stop and self._frame is None and self._crop is None:
                    self._cv.wait()
                if self._stop:
                    return
                frame, crop, self._frame, self._crop = self._frame, self._crop, None, None
            if crop is not None:
                self._post_crop(crop)
            if frame is not None:
                self._post_frame(frame)

    def _post(self, path: str, jpeg: bytes, name: str) -> httpx.Response | None:
        try:
            return self._http.post(path, files={"file": (name, jpeg, "image/jpeg")})
        except httpx.HTTPError as exc:
            self.counts[f"{name.split('.')[0]}_error"] += 1
            log.warning("POST %s failed: %s", path, exc)
            return None

    def _post_frame(self, jpeg: bytes) -> None:
        r = self._post("/api/upload-frame", jpeg, "frame.jpg")
        if r is not None:
            self.counts["frame_ok" if r.status_code == 200 else f"frame_{r.status_code}"] += 1

    def _post_crop(self, jpeg: bytes) -> None:
        r = self._post("/api/verify-phone", jpeg, "crop.jpg")
        if r is None:
            return
        if r.status_code == 200:
            self.counts["verify_ok"] += 1
            self.last_verdict = r.json()
            return
        self.counts[f"verify_{r.status_code}"] += 1
        retry = r.headers.get("retry-after")
        if retry is not None:
            try:
                wait = float(retry)
            except ValueError:
                wait = 0.0
            with self._cv:
                self._next_crop_at = max(self._next_crop_at, self.clock() + wait)
        if r.status_code not in (429,):
            log.warning("verify-phone %d: %s", r.status_code, r.text[:200])

    def close(self) -> None:
        with self._cv:
            self._stop = True
            self._cv.notify()
        if self._thread.is_alive():
            self._thread.join(timeout=5)
        self._http.close()
