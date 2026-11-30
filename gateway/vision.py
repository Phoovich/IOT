"""Camera, MediaPipe EAR + head pitch (C1, C2), Hall-gated YOLOv8n (C3), privacy crop (C4).

C1: MediaPipe Tasks FaceLandmarker (VIDEO mode) gives 478 face landmarks per frame; EAR is the mean
of both eyes. MediaPipe >= 1.0 has no legacy `solutions.face_mesh`, so the landmarker needs the
`face_landmarker.task` model file (CONFIG.face_model_path, downloaded on first run).

C1 check (run from gateway/; the plan's fps check counts only when run on the Pi):
    python vision.py fps --seconds 60      # YOLO off: mean fps >= 12
    python vision.py ear                   # 10 s eyes open, then 10 s eyes closed: mean diff >= 0.08
The camera is CONFIG.camera_source: "picam" (Pi CSI camera) on the Pi, webcam 0 elsewhere.
Add --source <file.mp4> to use a recorded clip, --source 0 for a webcam, --show to open a preview window.
"""

from __future__ import annotations

import argparse
import hashlib
import platform
import statistics
import sys
import time
import urllib.request
from collections import deque
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np

from config import CONFIG

# Face-mesh landmark indices ordered p1..p6 for EAR = (|p2-p6| + |p3-p5|) / (2 |p1-p4|).
# p1/p4 are the eye corners, p2/p6 and p3/p5 the upper/lower lid pairs.
RIGHT_EYE = (33, 160, 158, 133, 153, 144)  # subject's right eye (image left)
LEFT_EYE = (362, 385, 387, 263, 373, 380)

FPS_CHECK_MIN = 12.0  # C1: YOLO off
EAR_DIFF_CHECK_MIN = 0.08  # C1: mean EAR open - mean EAR closed


class Landmark(Protocol):
    x: float
    y: float


@dataclass
class VisionState:
    ear: float
    head_pitch_deg: float
    perclos: float
    drowsy_int: int
    phone_conf: float
    yolo_active_int: int
    fps: float
    # Not part of the §1.3 payload. False means no face this frame, so `ear` is meaningless (0.0).
    face_found: bool = False


@dataclass
class Calibration:
    ear_open: float
    pitch_neutral: float


def eye_aspect_ratio(p: np.ndarray) -> float:
    """EAR of one eye from a (6, 2) array of pixel points ordered p1..p6."""
    horizontal = 2.0 * float(np.linalg.norm(p[0] - p[3]))
    if horizontal == 0.0:
        return 0.0
    vertical = float(np.linalg.norm(p[1] - p[5]) + np.linalg.norm(p[2] - p[4]))
    return vertical / horizontal


def eye_points(landmarks: Sequence[Landmark], idx: Sequence[int], width: int, height: int) -> np.ndarray:
    """Landmarks are normalized to [0, 1] per axis; scale to pixels so x and y share one unit."""
    return np.array([[landmarks[i].x * width, landmarks[i].y * height] for i in idx], dtype=np.float64)


def ear_from_landmarks(landmarks: Sequence[Landmark], width: int, height: int) -> float:
    """Mean EAR of both eyes."""
    right = eye_aspect_ratio(eye_points(landmarks, RIGHT_EYE, width, height))
    left = eye_aspect_ratio(eye_points(landmarks, LEFT_EYE, width, height))
    return (right + left) / 2.0


class FpsMeter:
    """Frames per second over a sliding time window."""

    def __init__(self, window_s: float = 2.0) -> None:
        self._window_s = window_s
        self._times: deque[float] = deque()

    def tick(self, now: float) -> float:
        self._times.append(now)
        while self._times[0] < now - self._window_s:
            self._times.popleft()
        span = self._times[-1] - self._times[0]
        return (len(self._times) - 1) / span if span > 0 else 0.0


def ensure_model(path: str = CONFIG.face_model_path, url: str = CONFIG.face_model_url,
                 md5: str = CONFIG.face_model_md5) -> None:
    """Download the FaceLandmarker model once and check its MD5."""
    target = Path(path)
    if target.is_file():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"downloading {url} -> {target}", file=sys.stderr)
    part = target.with_suffix(".part")
    urllib.request.urlretrieve(url, part)
    digest = hashlib.md5(part.read_bytes()).hexdigest()
    if digest != md5:
        part.unlink()
        raise RuntimeError(f"model MD5 {digest} != expected {md5}")
    part.replace(target)


class FaceMesh:
    """MediaPipe FaceLandmarker. VIDEO mode tracks between frames (live/clips); IMAGE mode is for stills (E1)."""

    def __init__(self, video: bool = True, model_path: str = CONFIG.face_model_path) -> None:
        # Imported here so the pure EAR math (and its tests) does not load MediaPipe.
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions
        from mediapipe.tasks.python import vision as mp_vision

        ensure_model(model_path)
        mode = mp_vision.RunningMode.VIDEO if video else mp_vision.RunningMode.IMAGE
        options = mp_vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=model_path), running_mode=mode, num_faces=1
        )
        self._mp = mp
        self._video = video
        self._landmarker = mp_vision.FaceLandmarker.create_from_options(options)
        self._last_ts_ms = -1

    def detect(self, frame_bgr: np.ndarray, ts_ms: int = 0) -> list[Any] | None:
        """Landmarks of the first face, or None. VIDEO mode needs strictly increasing timestamps."""
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        if self._video:
            ts_ms = max(ts_ms, self._last_ts_ms + 1)
            self._last_ts_ms = ts_ms
            result = self._landmarker.detect_for_video(image, ts_ms)
        else:
            result = self._landmarker.detect(image)
        return result.face_landmarks[0] if result.face_landmarks else None

    def close(self) -> None:
        self._landmarker.close()


def annotate(frame: np.ndarray, landmarks: Sequence[Landmark] | None, state: VisionState) -> np.ndarray:
    """Eye points + EAR/fps label, for /api/upload-frame (M7) and the --show preview."""
    out = frame.copy()
    h, w = out.shape[:2]
    if landmarks is not None:
        for i in RIGHT_EYE + LEFT_EYE:
            cv2.circle(out, (int(landmarks[i].x * w), int(landmarks[i].y * h)), 2, (0, 255, 0), -1)
        label = f"EAR {state.ear:.3f}  FPS {state.fps:.1f}"
    else:
        label = f"no face  FPS {state.fps:.1f}"
    cv2.putText(out, label, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
    return out


class VisionPipeline:
    def __init__(self, face_mesh: FaceMesh | None = None) -> None:
        self.phone_docked = True
        self.light_ok = True
        self.calibration: Calibration | None = None
        self._face_mesh = face_mesh or FaceMesh(video=True)
        self._fps = FpsMeter()

    def process(self, frame: np.ndarray, ts_ms: int, now: float | None = None) -> tuple[VisionState, np.ndarray]:
        """Return the state and an annotated frame for /api/upload-frame.

        ts_ms is the frame time for MediaPipe tracking (camera clock or video position);
        now is the wall clock for fps (defaults to time.monotonic()).
        """
        h, w = frame.shape[:2]
        landmarks = self._face_mesh.detect(frame, ts_ms)
        fps = self._fps.tick(time.monotonic() if now is None else now)
        state = VisionState(
            ear=ear_from_landmarks(landmarks, w, h) if landmarks is not None else 0.0,
            head_pitch_deg=0.0,  # C2
            perclos=0.0,  # C2
            drowsy_int=0,  # C2
            phone_conf=0.0,  # C3
            yolo_active_int=0,  # C3
            fps=fps,
            face_found=landmarks is not None,
        )
        return state, annotate(frame, landmarks, state)

    def privacy_crop(self, frame: np.ndarray, bbox: tuple[int, int, int, int]) -> np.ndarray:
        """Crop bbox +15% padding and blur MediaPipe face regions before any upload."""
        raise NotImplementedError("C4")

    def close(self) -> None:
        self._face_mesh.close()


# ---------------------------------------------------------------- C1 check CLI


PICAM = "picam"


def is_camera(source: str) -> bool:
    """A live camera ("picam" or a webcam index such as "0"), not a video file."""
    return source == PICAM or source.isdigit()


class PicamCapture:
    """The Pi CSI camera (Camera Module 3) through picamera2, with the cv2.VideoCapture calls frames() uses.

    On a Pi 5, cv2.VideoCapture(0) opens the raw CSI node and reads no frames; only libcamera can.
    picamera2 comes from apt (python3-picamera2); the venv sees it through --system-site-packages.
    """

    def __init__(self, size: tuple[int, int]) -> None:
        from picamera2 import Picamera2

        self._cam = Picamera2()
        # RGB888 is BGR in memory, the order OpenCV and MediaPipe input code here expect.
        config = self._cam.create_video_configuration(main={"size": size, "format": "RGB888"},
                                                      controls={"FrameRate": 30})
        self._cam.configure(config)
        self._size = size
        self._cam.start()

    def read(self) -> tuple[bool, np.ndarray]:
        return True, self._cam.capture_array()

    def get(self, prop: int) -> float:
        return {cv2.CAP_PROP_FRAME_WIDTH: self._size[0], cv2.CAP_PROP_FRAME_HEIGHT: self._size[1]}.get(prop, 0.0)

    def release(self) -> None:
        self._cam.stop()
        self._cam.close()


def open_source(source: str) -> cv2.VideoCapture | PicamCapture:
    """"picam" (Pi CSI camera), webcam index ("0") or video file. Cameras are asked for CONFIG.camera_size."""
    if source == PICAM:
        return PicamCapture(CONFIG.camera_size)
    camera = source.isdigit()
    cap = cv2.VideoCapture(int(source) if camera else source)
    if not cap.isOpened():
        raise SystemExit(f"cannot open video source {source!r}")
    if camera:
        w, h = CONFIG.camera_size
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
    return cap


def frames(cap: cv2.VideoCapture | PicamCapture, live: bool) -> Iterator[tuple[np.ndarray, int]]:
    """Yield (frame, ts_ms). Camera time is wall clock since start; file time is the video position."""
    t0 = time.monotonic()
    while True:
        ok, frame = cap.read()
        if not ok:
            return
        ts_ms = int((time.monotonic() - t0) * 1000) if live else int(cap.get(cv2.CAP_PROP_POS_MSEC))
        yield frame, ts_ms


def _show(frame: np.ndarray, text: str = "") -> bool:
    """Draw the preview; False when the user pressed q."""
    if text:
        cv2.putText(frame, text, (10, 55), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 200, 255), 2)
    cv2.imshow("FocusDesk vision", frame)
    return cv2.waitKey(1) & 0xFF != ord("q")


def _beep() -> None:
    try:
        import winsound

        winsound.Beep(1000, 300)
    except ImportError:
        print("\a", end="", flush=True)


def cmd_fps(args: argparse.Namespace) -> int:
    cap = open_source(args.source)
    camera = is_camera(args.source)
    pipe = VisionPipeline()
    size = (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    stamps: list[float] = []
    faces = 0
    start = None
    try:
        for frame, ts_ms in frames(cap, camera):
            state, annotated = pipe.process(frame, ts_ms)
            now = time.monotonic()
            if start is None:
                start = now  # first frame includes model warm-up; measure from here
            stamps.append(now)
            faces += state.face_found
            if args.show and not _show(annotated):
                break
            if now - start >= args.seconds:
                break
    finally:
        pipe.close()
        cap.release()
        cv2.destroyAllWindows()
    if len(stamps) < 2:
        print("no frames read", file=sys.stderr)
        return 1
    elapsed = stamps[-1] - stamps[0]
    per_second = [0] * int(elapsed)
    for t in stamps[1:]:
        k = int(t - stamps[0])
        if k < len(per_second):
            per_second[k] += 1
    mean_fps = (len(stamps) - 1) / elapsed
    std_fps = statistics.pstdev(per_second) if per_second else 0.0
    verdict = "PASS" if mean_fps >= FPS_CHECK_MIN else "FAIL"
    print(
        f"C1 fps: host={platform.node()} ({platform.system()} {platform.machine()}) source={args.source} "
        f"size={size[0]}x{size[1]} frames={len(stamps)} seconds={elapsed:.1f} fps_mean={mean_fps:.1f} "
        f"fps_std_1s={std_fps:.1f} fps_min_1s={min(per_second, default=0)} "
        f"face_found={100 * faces / len(stamps):.1f}% -> {verdict} (>= {FPS_CHECK_MIN:g}; counts on the Pi only)"
    )
    return 0 if verdict == "PASS" else 2


def cmd_ear(args: argparse.Namespace) -> int:
    """Phases by frame time: prep, eyes open, transition (beep), eyes closed, end (beep)."""
    prep, phase, gap = args.prep, args.phase_seconds, 2.0
    t_open, t_gap = prep, prep + phase
    t_closed, t_end = t_gap + gap, t_gap + gap + phase
    cap = open_source(args.source)
    camera = is_camera(args.source)
    pipe = VisionPipeline()
    ears: dict[str, list[float]] = {"open": [], "closed": []}
    seen: dict[str, int] = {"open": 0, "closed": 0}
    beeped_close = False
    print(f"look at the camera with eyes OPEN; after {t_gap:.0f} s a beep means CLOSE your eyes until the 2nd beep")
    try:
        for frame, ts_ms in frames(cap, camera):
            t = ts_ms / 1000
            state, annotated = pipe.process(frame, ts_ms)
            if t < t_open:
                label = f"get ready {t_open - t:.0f}"
            elif t < t_gap:
                label = "EYES OPEN"
                seen["open"] += 1
                if state.face_found:
                    ears["open"].append(state.ear)
            elif t < t_closed:
                label = "CLOSE EYES"
                if not beeped_close and camera:
                    _beep()
                    beeped_close = True
            elif t < t_end:
                label = "EYES CLOSED"
                seen["closed"] += 1
                if state.face_found:
                    ears["closed"].append(state.ear)
            else:
                break
            if args.show and not _show(annotated, label):
                break
    finally:
        if camera:
            _beep()
        pipe.close()
        cap.release()
        cv2.destroyAllWindows()
    if not ears["open"] or not ears["closed"]:
        print(f"not enough face frames: open={len(ears['open'])} closed={len(ears['closed'])}", file=sys.stderr)
        return 1
    m_open, m_closed = statistics.fmean(ears["open"]), statistics.fmean(ears["closed"])
    diff = m_open - m_closed
    verdict = "PASS" if diff >= EAR_DIFF_CHECK_MIN else "FAIL"
    print(
        f"C1 ear: source={args.source} open: n={len(ears['open'])}/{seen['open']} mean={m_open:.3f} "
        f"sd={statistics.pstdev(ears['open']):.3f} | closed: n={len(ears['closed'])}/{seen['closed']} "
        f"mean={m_closed:.3f} sd={statistics.pstdev(ears['closed']):.3f} | diff={diff:.3f} "
        f"-> {verdict} (>= {EAR_DIFF_CHECK_MIN:g})"
    )
    return 0 if verdict == "PASS" else 2


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="C1 checks for the vision pipeline (YOLO off).")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fps", help="mean fps of the EAR pipeline")
    f.add_argument("--seconds", type=float, default=60.0)
    e = sub.add_parser("ear", help="mean EAR eyes open vs eyes closed")
    e.add_argument("--prep", type=float, default=3.0)
    e.add_argument("--phase-seconds", type=float, default=10.0)
    for s in (f, e):
        s.add_argument("--source", default=CONFIG.camera_source, help="picam (Pi CSI camera), webcam index or video file")
        s.add_argument("--show", action="store_true", help="open a preview window (not on a headless Pi)")
    args = p.parse_args(argv)
    return cmd_fps(args) if args.cmd == "fps" else cmd_ear(args)


if __name__ == "__main__":
    sys.exit(main())
