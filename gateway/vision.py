"""Camera, MediaPipe EAR + head pitch (C1, C2), Hall-gated YOLOv8n (C3), privacy crop (C4).

C1: MediaPipe Tasks FaceLandmarker (VIDEO mode) gives 478 face landmarks per frame; EAR is the mean
of both eyes. MediaPipe >= 1.0 has no legacy `solutions.face_mesh`, so the landmarker needs the
`face_landmarker.task` model file (CONFIG.face_model_path, downloaded on first run).

C2: solvePnP on 6 landmarks gives head_pitch_deg (raw camera-relative pitch, positive = chin down; the
backend subtracts its own pitch_neutral, plan §1.4b). DrowsinessTracker calibrates on the first 5 s of
face frames (EAR_open, pitch_neutral), decides eyes closed per frame with a pitch-dependent EAR threshold,
and sets drowsy_int from PERCLOS > 0.30 over 15 s (demo 10 s) or HEAD_DROP_DROWSY. The pipeline calibrates
after start and again after every VisionPipeline.recalibrate(), which M3 calls on topic C3
`desk/vision/calibrate` (the backend sends it on Calibrate, plan §1.3).

C1 check (run from gateway/; the plan's fps check counts only when run on the Pi):
    python vision.py fps --seconds 60      # YOLO off: mean fps >= 12
    python vision.py ear                   # 10 s eyes open, then 10 s eyes closed: mean diff >= 0.08
The camera is CONFIG.camera_source: "picam" (Pi CSI camera) on the Pi, webcam 0 elsewhere.
Add --source <file.mp4> to use a recorded clip, --source 0 for a webcam, --show to open a preview window.

C2 check (clips go to eval/data/c2/, which is gitignored: face video is never committed; `record` prints
its prompts and beeps, and --show adds a preview window on the laptop):
    python vision.py record closed         # 7 s look straight, then 25 s eyes closed
    python vision.py record reading        # 7 s look straight, then 25 s reading down, eyes open
    python vision.py record straight       # 7 s look straight, then 25 s more looking straight
    python vision.py drowsy                # drowsy_int must be 1 / 0 / 0, with the 15 s and the 10 s window
"""

from __future__ import annotations

import argparse
import hashlib
import math
import platform
import statistics
import sys
import time
import urllib.request
from collections import deque
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np

from config import CONFIG, GATEWAY_DIR

# Face-mesh landmark indices ordered p1..p6 for EAR = (|p2-p6| + |p3-p5|) / (2 |p1-p4|).
# p1/p4 are the eye corners, p2/p6 and p3/p5 the upper/lower lid pairs.
RIGHT_EYE = (33, 160, 158, 133, 153, 144)  # subject's right eye (image left)
LEFT_EYE = (362, 385, 387, 263, 373, 380)

# solvePnP head pose: nose tip, chin, image-left eye outer corner, image-right eye outer corner,
# image-left mouth corner, image-right mouth corner. The 3D points are the common generic head model (mm)
# in camera axes (x right, y down, z away from the camera), so a face looking straight at the camera
# has rotation ~identity and pitch ~0.
POSE_LANDMARKS = (1, 152, 33, 263, 61, 291)
POSE_MODEL_MM = np.array(
    [[0.0, 0.0, 0.0], [0.0, 330.0, 65.0], [-225.0, -170.0, 135.0], [225.0, -170.0, 135.0],
     [-150.0, 150.0, 125.0], [150.0, 150.0, 125.0]],
    dtype=np.float64,
)

FPS_CHECK_MIN = 12.0  # C1: YOLO off
EAR_DIFF_CHECK_MIN = 0.08  # C1: mean EAR open - mean EAR closed

# C2 (plan §4 C2; md lines 218-222 and 239). Pitches below are relative to the calibrated pitch_neutral.
CALIBRATE_S = 5.0
READING_PITCH_DEG = 15.0  # at or above: reading/writing band, EAR threshold relaxes
CLOSED_RATIO_STRAIGHT = 0.75  # eyes closed when EAR < 0.75 x EAR_open (pitch < 15 deg)
# Eyes closed when EAR < 0.15 x EAR_open (pitch >= 15 deg). md's guess was 0.55x for 15-32 deg, but on the
# C2 reading clip (laptop webcam, 2026-11-29) reading down gave EAR 0.26x open (p10 0.20x) and closed eyes
# 0.05x, so 0.55x flagged reading as closed in 87% of frames. Operator chose 0.15x; recheck on the Pi (E2b).
CLOSED_RATIO_DOWN = 0.15
HEAD_DROP_DEG = 35.0
HEAD_DROP_S = 3.0
PERCLOS_WINDOW_S = 15.0
# Plan said demo 3 s. On the C2 clips the reading clip read PERCLOS 0.60 in a 3 s window (eyes drop before
# the head passes 15 deg) and 0.18 in 10 s; 8 s passed with less margin (0.23). Operator chose 10 s.
PERCLOS_WINDOW_S_DEMO = 10.0
PERCLOS_DROWSY = 0.30  # md line 239: drowsy when PERCLOS > 0.30
# PERCLOS ignores no-face frames, so it is trusted only while at least this share of window frames has a face.
PERCLOS_MIN_FACE_FRAC = 0.5
# A longer gap between frames (camera or loop stall), or between face frames while calibrating, restarts
# the PERCLOS window or the calibration: what was collected before it no longer describes the last seconds.
MAX_GAP_S = 1.0


class Landmark(Protocol):
    x: float
    y: float


@dataclass
class VisionState:
    ear: float | None  # None (null in the §1.3 payload) when no face this frame
    head_pitch_deg: float | None
    perclos: float
    drowsy_int: int
    phone_conf: float
    yolo_active_int: int
    fps: float
    # Not part of the §1.3 payload. False means no face this frame, so `ear` and `head_pitch_deg` are None.
    face_found: bool = False
    # Not part of the §1.3 payload: HEAD_DROP_DROWSY fired (already folded into drowsy_int).
    head_drop: bool = False


@dataclass(frozen=True)
class Calibration:
    ear_open: float
    pitch_neutral: float


@dataclass(frozen=True)
class Drowsiness:
    perclos: float
    drowsy_int: int
    head_drop: bool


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


def camera_matrix(width: int, height: int) -> np.ndarray:
    """Uncalibrated pinhole guess: focal length = image width, principal point = image centre."""
    return np.array([[width, 0.0, width / 2], [0.0, width, height / 2], [0.0, 0.0, 1.0]], dtype=np.float64)


def head_pitch_deg(landmarks: Sequence[Landmark], width: int, height: int) -> float | None:
    """Head pitch in degrees from solvePnP, positive = chin down. None if solvePnP fails.

    The value includes the camera's own tilt; callers compare it with a calibrated pitch_neutral.
    Degenerate or NaN landmarks make solvePnP raise; that is a "no reading" frame, never a crash.
    """
    image_pts = eye_points(landmarks, POSE_LANDMARKS, width, height)
    if not np.isfinite(image_pts).all():
        return None
    try:
        ok, rvec, _ = cv2.solvePnP(POSE_MODEL_MM, image_pts, camera_matrix(width, height), None,
                                   flags=cv2.SOLVEPNP_ITERATIVE)
    except cv2.error:
        return None
    if not ok:
        return None
    rot, _ = cv2.Rodrigues(rvec)
    # Rotation about the camera x axis (ZYX Euler). Positive turns the face normal toward +y (image down).
    return math.degrees(math.atan2(rot[2, 1], rot[2, 2]))


@dataclass(frozen=True)
class ClosedRatios:
    """Eyes count as closed when EAR < ratio x EAR_open; `down` applies from READING_PITCH_DEG."""

    straight: float = CLOSED_RATIO_STRAIGHT
    down: float = CLOSED_RATIO_DOWN


def eye_closed(ear: float, rel_pitch_deg: float, ear_open: float, ratios: ClosedRatios = ClosedRatios()) -> bool:
    """Pitch-compensated closed-eye test. Looking down lowers the lids, so the threshold relaxes from 15 deg.

    md defines the reading band as 15-32 deg and nothing above; above 32 deg keeps the `down` ratio, which
    is also the "low EAR" that HEAD_DROP_DROWSY needs. (Backend fusion's own head-drop check still uses
    0.55x; it should follow CLOSED_RATIO_DOWN.)
    """
    ratio = ratios.straight if rel_pitch_deg < READING_PITCH_DEG else ratios.down
    return ear < ratio * ear_open


class DrowsinessTracker:
    """Owns all C2 state: calibration, the PERCLOS window and the head-drop timer.

    Feed every frame in order with its frame time (video position or camera clock, seconds) and
    (ear, head_pitch_deg), or None when there is no face. Nothing fires until calibration is done.
    """

    def __init__(self, window_s: float, ratios: ClosedRatios = ClosedRatios()) -> None:
        self.window_s = window_s
        self.ratios = ratios
        self.calibration: Calibration | None = None
        self._cal_t0 = 0.0
        self._cal_last_t = 0.0
        self._cal_samples: list[tuple[float, float]] = []
        self._last_t = 0.0
        self._window_start = 0.0  # the window has been filling, with no gap, since this time
        self._window: deque[tuple[float, bool | None]] = deque()  # (t, eyes closed), None = no face
        self._drop_since: float | None = None

    def update(self, t_s: float, reading: tuple[float, float] | None) -> Drowsiness:
        cal = self.calibration
        if cal is None:
            self._calibrate(t_s, reading)
            return Drowsiness(perclos=0.0, drowsy_int=0, head_drop=False)

        if t_s - self._last_t > MAX_GAP_S:
            self._window.clear()
            self._window_start = t_s
            self._drop_since = None
        self._last_t = t_s

        closed: bool | None = None
        dropped = False
        if reading is not None:
            ear, pitch = reading
            rel_pitch = pitch - cal.pitch_neutral
            closed = eye_closed(ear, rel_pitch, cal.ear_open, self.ratios)
            dropped = closed and rel_pitch > HEAD_DROP_DEG
        # Any frame that is not a head drop (including no face) restarts the 3 s timer.
        if not dropped:
            self._drop_since = None
        elif self._drop_since is None:
            self._drop_since = t_s
        head_drop = self._drop_since is not None and t_s - self._drop_since >= HEAD_DROP_S

        self._window.append((t_s, closed))
        while self._window[0][0] <= t_s - self.window_s:
            self._window.popleft()
        faces = [c for _, c in self._window if c is not None]
        # PERCLOS is 0.0 (like ear without a face) until the window has filled after calibration or a gap,
        # where one blink would otherwise read as 1.0, and while most window frames have no face.
        trusted = (t_s - self._window_start >= self.window_s
                   and len(faces) >= PERCLOS_MIN_FACE_FRAC * len(self._window))
        perclos = sum(faces) / len(faces) if trusted else 0.0
        drowsy = perclos > PERCLOS_DROWSY or head_drop
        return Drowsiness(perclos=perclos, drowsy_int=int(drowsy), head_drop=head_drop)

    def _calibrate(self, t_s: float, reading: tuple[float, float] | None) -> None:
        """Medians over the first CALIBRATE_S of face frames with no face gap > MAX_GAP_S (the user looks
        straight, eyes open). A face glimpsed once, then gone, does not seed the calibration."""
        if reading is None:
            return
        if not self._cal_samples or t_s - self._cal_last_t > MAX_GAP_S:
            self._cal_samples = []
            self._cal_t0 = t_s
        self._cal_samples.append(reading)
        self._cal_last_t = t_s
        if t_s - self._cal_t0 >= CALIBRATE_S:
            ears, pitches = zip(*self._cal_samples)
            self.calibration = Calibration(ear_open=statistics.median(ears),
                                           pitch_neutral=statistics.median(pitches))
            self._window_start = self._last_t = t_s
            self._cal_samples = []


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
    """Eye points + EAR/pitch/PERCLOS/fps labels, for /api/upload-frame (M7) and the --show preview."""
    out = frame.copy()
    h, w = out.shape[:2]
    if landmarks is not None and state.face_found:
        for i in RIGHT_EYE + LEFT_EYE:
            cv2.circle(out, (int(landmarks[i].x * w), int(landmarks[i].y * h)), 2, (0, 255, 0), -1)
        label = f"EAR {state.ear:.3f}  pitch {state.head_pitch_deg:+.0f}  FPS {state.fps:.1f}"
    else:
        label = f"no face  FPS {state.fps:.1f}"
    alarm = "  HEAD DROP" if state.head_drop else "  DROWSY" if state.drowsy_int else ""
    cv2.putText(out, label, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
    cv2.putText(out, f"PERCLOS {state.perclos:.2f}{alarm}", (10, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                (0, 0, 255) if state.drowsy_int else (0, 255, 0), 2)
    return out


class VisionPipeline:
    def __init__(self, face_mesh: FaceMesh | None = None, demo: bool = CONFIG.demo_mode) -> None:
        self.phone_docked = True
        self.light_ok = True
        self._face_mesh = face_mesh or FaceMesh(video=True)
        self._fps = FpsMeter()
        self._drowsiness = DrowsinessTracker(PERCLOS_WINDOW_S_DEMO if demo else PERCLOS_WINDOW_S)

    @property
    def calibration(self) -> Calibration | None:
        """None until the first CALIBRATE_S of face frames have been seen."""
        return self._drowsiness.calibration

    def recalibrate(self) -> None:
        """Drop EAR_open and pitch_neutral and calibrate again on the next 5 s of face frames.

        Called at every Calibrate (topic C3 `desk/vision/calibrate`, plan §1.3), so the baseline comes from
        the user sitting upright, not from whichever face the camera saw first after boot or from the
        previous user. Until the new calibration completes, perclos and drowsy_int are 0.
        """
        self._drowsiness = DrowsinessTracker(self._drowsiness.window_s, self._drowsiness.ratios)

    def process(self, frame: np.ndarray, ts_ms: int, now: float | None = None) -> tuple[VisionState, np.ndarray]:
        """Return the state and an annotated frame for /api/upload-frame.

        ts_ms is the frame time for MediaPipe tracking and for the C2 windows (camera clock or video
        position); now is the wall clock for fps (defaults to time.monotonic()).
        """
        h, w = frame.shape[:2]
        landmarks = self._face_mesh.detect(frame, ts_ms)
        fps = self._fps.tick(time.monotonic() if now is None else now)
        # A face whose pose solvePnP cannot solve counts as no face, here and in everything that reads face_found.
        pitch = head_pitch_deg(landmarks, w, h) if landmarks is not None else None
        reading = (ear_from_landmarks(landmarks, w, h), pitch) if landmarks is not None and pitch is not None else None
        drowsy = self._drowsiness.update(ts_ms / 1000, reading)
        ear, pitch_out = reading if reading is not None else (None, None)
        state = VisionState(
            ear=ear,
            head_pitch_deg=pitch_out,
            perclos=drowsy.perclos,
            drowsy_int=drowsy.drowsy_int,
            phone_conf=0.0,  # C3
            yolo_active_int=0,  # C3
            fps=fps,
            face_found=reading is not None,
            head_drop=drowsy.head_drop,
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
        cv2.putText(frame, text, (10, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 200, 255), 2)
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


# ---------------------------------------------------------------- C2 check CLI

CLIP_DIR = GATEWAY_DIR.parent / "eval" / "data" / "c2"  # gitignored (eval/data/)
CLIP_STRAIGHT_S = 7.0  # calibration uses the first 5 s of face frames; 2 s spare if the face shows up late
CLIP_ACTION_S = 25.0  # > 15 s, so the full PERCLOS window is judged for 10 s or more
CLIP_ACTIONS = {
    "closed": "CLOSE YOUR EYES, head straight",
    "reading": "READ at the desk, head down, eyes open",
    "straight": "KEEP LOOKING STRAIGHT, blink normally",
}
C2_EXPECT = {"closed": 1, "reading": 0, "straight": 0}


def cmd_record(args: argparse.Namespace) -> int:
    """Webcam clip: CLIP_STRAIGHT_S looking straight (calibration), a beep, then CLIP_ACTION_S of the action.

    Frames are written on a fixed args.fps grid by wall clock (repeated or dropped as needed), so the
    clip's video time matches real time whatever rate the camera delivers.
    """
    out = Path(args.out) if args.out else CLIP_DIR / f"{args.action}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f"{out.stem}.part{out.suffix}")  # renamed to `out` only when the take completes
    total = CLIP_STRAIGHT_S + CLIP_ACTION_S
    action = CLIP_ACTIONS[args.action]
    abort = "press q in the window" if args.show else "press Ctrl+C"
    print(f"{out}: {CLIP_STRAIGHT_S:.0f} s look straight with eyes open; at the beep, {action} "
          f"for {CLIP_ACTION_S:.0f} s; a 2nd beep ends the clip. To abort, {abort}.", flush=True)
    cap = open_source(args.source)
    writer: cv2.VideoWriter | None = None
    written = 0
    beeped = False
    completed = False
    t_start = time.monotonic()
    t0 = 0.0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                print(f"camera read failed: {out} was not changed", file=sys.stderr)
                return 1
            now = time.monotonic()
            if now - t_start < args.prep:
                label = f"get ready {args.prep - (now - t_start):.0f}: look straight, eyes open"
            else:
                if writer is None:
                    h, w = frame.shape[:2]
                    writer = cv2.VideoWriter(str(part), cv2.VideoWriter_fourcc(*"mp4v"), args.fps, (w, h))
                    if not writer.isOpened():
                        raise SystemExit(f"cannot write {part}")
                    t0 = now
                    print(f"recording: LOOK STRAIGHT, eyes open ({CLIP_STRAIGHT_S:.0f} s)", flush=True)
                t = now - t0
                if t >= total:
                    completed = True
                    break
                while written < int(t * args.fps) + 1:
                    writer.write(frame)
                    written += 1
                if t < CLIP_STRAIGHT_S:
                    label = f"LOOK STRAIGHT, eyes open {CLIP_STRAIGHT_S - t:.0f}"
                else:
                    if not beeped:
                        _beep()
                        beeped = True
                        print(f"beep: {action} ({CLIP_ACTION_S:.0f} s)", flush=True)
                    label = f"{action} {total - t:.0f}"
            if args.show and not _show(frame.copy(), label):
                print(f"aborted with q: {out} was not changed, record it again", file=sys.stderr)
                return 1
    finally:
        _beep()
        if writer is not None:
            writer.release()
            if completed:
                part.replace(out)
            else:
                part.unlink(missing_ok=True)
        cap.release()
        cv2.destroyAllWindows()
    print(f"saved {out}: {written} frames at {args.fps:g} fps = {written / args.fps:.1f} s")
    return 0


@dataclass
class ClipRun:
    window_s: float
    frames: int = 0
    face_frames: int = 0
    calibration: Calibration | None = None
    calibrated_at_s: float = 0.0
    end_s: float = 0.0  # time of the last frame
    rel_pitch: list[float] = field(default_factory=list)  # pitch - pitch_neutral, face frames after calibration
    ear_ratio: list[float] = field(default_factory=list)  # ear / EAR_open on the same frames
    closed_frames: int = 0  # of those frames, how many eye_closed() called closed
    perclos_max: float = 0.0
    drowsy_frames: int = 0
    head_drop_frames: int = 0
    first_drowsy_s: float | None = None

    @property
    def invalid(self) -> str | None:
        """Why the clip cannot give a verdict: a "0" from a clip that never filled a PERCLOS window means nothing."""
        if self.calibration is None:
            return "never calibrated (no 5 s of face frames)"
        if self.end_s - self.calibrated_at_s < self.window_s:
            return (f"only {self.end_s - self.calibrated_at_s:.1f} s after calibration, "
                    f"needs {self.window_s:g} s to fill the PERCLOS window")
        return None

    @property
    def drowsy_int(self) -> int:
        """Clip verdict: 1 if drowsy_int was 1 on any frame (one false alarm fails a negative clip)."""
        return int(self.drowsy_frames > 0)


Reading = tuple[float, tuple[float, float] | None]  # (frame time s, (ear, head_pitch_deg) or None = no face)


def read_clip(path: str) -> list[Reading]:
    """Run VisionPipeline over a clip once and keep what DrowsinessTracker is fed, so it can be replayed."""
    cap = open_source(path)
    pipe = VisionPipeline()
    readings: list[Reading] = []
    try:
        for frame, ts_ms in frames(cap, live=False):
            state, _ = pipe.process(frame, ts_ms)
            readings.append((ts_ms / 1000, (state.ear, state.head_pitch_deg) if state.face_found else None))
    finally:
        pipe.close()
        cap.release()
    return readings


def score_clip(readings: Sequence[Reading], window_s: float, ratios: ClosedRatios = ClosedRatios()) -> ClipRun:
    """Replay a clip from frame 0 through a fresh tracker, so the clip's first 5 s of face frames calibrate it."""
    tracker = DrowsinessTracker(window_s, ratios)
    run = ClipRun(window_s, frames=len(readings), face_frames=sum(r is not None for _, r in readings),
                  end_s=readings[-1][0] if readings else 0.0)
    for t_s, reading in readings:
        state = tracker.update(t_s, reading)
        cal = tracker.calibration
        if cal is None:
            continue
        if run.calibration is None:
            run.calibration, run.calibrated_at_s = cal, t_s
        if reading is not None:
            ear, pitch = reading
            run.rel_pitch.append(pitch - cal.pitch_neutral)
            run.ear_ratio.append(ear / cal.ear_open)
            run.closed_frames += eye_closed(ear, pitch - cal.pitch_neutral, cal.ear_open, ratios)
        run.perclos_max = max(run.perclos_max, state.perclos)
        run.head_drop_frames += state.head_drop
        if state.drowsy_int:
            run.drowsy_frames += 1
            if run.first_drowsy_s is None:
                run.first_drowsy_s = t_s
    return run


def _clip_line(name: str, run: ClipRun) -> str:
    want = C2_EXPECT[name]
    face_pct = 100 * run.face_frames / max(run.frames, 1)
    head = f"C2 {name:<8} window={run.window_s:g}s: frames={run.frames} face={face_pct:.1f}%"
    if run.invalid is not None or run.calibration is None:
        return f"{head} {run.invalid} -> INVALID clip, record it again"
    rel = np.array(run.rel_pitch) if run.rel_pitch else np.zeros(1)
    ratio = np.array(run.ear_ratio) if run.ear_ratio else np.zeros(1)
    first = f"{run.first_drowsy_s:.1f}s" if run.first_drowsy_s is not None else "-"
    return (
        f"{head} EAR_open={run.calibration.ear_open:.3f} pitch_neutral={run.calibration.pitch_neutral:+.1f} "
        f"rel_pitch median={np.median(rel):+.1f} p10={np.percentile(rel, 10):+.1f} "
        f"p90={np.percentile(rel, 90):+.1f} ear/open median={np.median(ratio):.2f} "
        f"p10={np.percentile(ratio, 10):.2f} closed={100 * run.closed_frames / max(len(run.ear_ratio), 1):.0f}% "
        f"perclos_max={run.perclos_max:.2f} drowsy_frames={run.drowsy_frames} first_drowsy={first} "
        f"head_drop_frames={run.head_drop_frames} -> drowsy_int={run.drowsy_int} (want {want}) "
        f"{'ok' if run.drowsy_int == want else 'WRONG'}"
    )


SWEEP_STRAIGHT = (0.75, 0.65)
SWEEP_DOWN = (0.20, 0.15, 0.10)
SWEEP_WINDOWS_S = (3.0, 5.0, 8.0, 10.0, 15.0)
WINDOWS_S = (PERCLOS_WINDOW_S, PERCLOS_WINDOW_S_DEMO)


def _sweep(clips: dict[str, list[Reading]]) -> None:
    """drowsy_int and perclos_max per clip for each closed-eye ratio pair and PERCLOS window."""
    names = "/".join(clips)
    print(f"C2 sweep: ratio straight/down -> per window: drowsy_int {names} (perclos_max {names}); * = 1/0/0")
    for straight in SWEEP_STRAIGHT:
        for down in SWEEP_DOWN:
            ratios = ClosedRatios(straight, down)
            cells = []
            for window_s in SWEEP_WINDOWS_S:
                runs = {name: score_clip(r, window_s, ratios) for name, r in clips.items()}
                ok = all(run.invalid is None and run.drowsy_int == C2_EXPECT[name] for name, run in runs.items())
                verdicts = "/".join("-" if x.invalid else str(x.drowsy_int) for x in runs.values())
                perclos = "/".join(f"{x.perclos_max:.2f}" for x in runs.values())
                cells.append(f"{window_s:g}s {verdicts}{'*' if ok else ' '}({perclos})")
            print(f"  {straight:.2f}/{down:.2f} -> {' | '.join(cells)}")


def cmd_drowsy(args: argparse.Namespace) -> int:
    """C2 check: every clip with the 15 s window and the 10 s demo window."""
    clips = {name: getattr(args, name) for name in C2_EXPECT}
    missing = [p for p in clips.values() if not Path(p).is_file()]
    if missing:
        print(f"missing clips: {', '.join(missing)} (record them with `python vision.py record <name>`)",
              file=sys.stderr)
        return 1
    readings = {name: read_clip(path) for name, path in clips.items()}
    results: dict[float, dict[str, int | None]] = {}  # None = invalid clip (see ClipRun.invalid)
    for window_s in WINDOWS_S:
        results[window_s] = {}
        for name, clip in readings.items():
            run = score_clip(clip, window_s)
            results[window_s][name] = run.drowsy_int if run.invalid is None else None
            print(_clip_line(name, run), flush=True)
    if args.sweep:
        _sweep(readings)
    want = "/".join(str(v) for v in C2_EXPECT.values())
    got = ", ".join(f"window {w:g}s = {'/'.join('-' if r[n] is None else str(r[n]) for n in C2_EXPECT)}"
                    for w, r in results.items())
    verdict = "PASS" if all(r == C2_EXPECT for r in results.values()) else "FAIL"
    print(f"C2 drowsy_int {'/'.join(C2_EXPECT)}: {got} (want {want}) -> {verdict}")
    return 0 if verdict == "PASS" else 2


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="C1 and C2 checks for the vision pipeline (YOLO off).")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fps", help="C1: mean fps of the EAR pipeline")
    f.add_argument("--seconds", type=float, default=60.0)
    e = sub.add_parser("ear", help="C1: mean EAR eyes open vs eyes closed")
    e.add_argument("--prep", type=float, default=3.0)
    e.add_argument("--phase-seconds", type=float, default=10.0)
    for s in (f, e):
        s.add_argument("--source", default=CONFIG.camera_source, help="picam (Pi CSI camera), webcam index or video file")
        s.add_argument("--show", action="store_true", help="open a preview window (not on a headless Pi)")
    r = sub.add_parser("record", help="C2: record one webcam clip into eval/data/c2/ (gitignored)")
    r.add_argument("action", choices=list(CLIP_ACTIONS))
    r.add_argument("--out", help="output .mp4 (default eval/data/c2/<action>.mp4)")
    r.add_argument("--fps", type=float, default=15.0, help="clip frame rate (the Pi runs ~12-16 fps)")
    r.add_argument("--prep", type=float, default=3.0)
    r.add_argument("--source", default=CONFIG.camera_source, help="webcam index")
    r.add_argument("--show", action="store_true", help="preview window with the prompts (not on a headless Pi)")
    d = sub.add_parser("drowsy", help="C2 check: drowsy_int on the closed / reading / straight clips")
    for name in C2_EXPECT:
        d.add_argument(f"--{name}", default=str(CLIP_DIR / f"{name}.mp4"), help=f"{name} clip")
    d.add_argument("--sweep", action="store_true", help="also print drowsy_int for other closed-eye ratios")
    args = p.parse_args(argv)
    return {"fps": cmd_fps, "ear": cmd_ear, "record": cmd_record, "drowsy": cmd_drowsy}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
