"""Camera, MediaPipe EAR + head pitch (C1, C2), Hall-gated YOLO11n (C3), privacy crop (C4).

C1: MediaPipe Tasks FaceLandmarker (VIDEO mode) gives 478 face landmarks per frame; EAR is the mean
of both eyes. MediaPipe >= 1.0 has no legacy `solutions.face_mesh`, so the landmarker needs the
`face_landmarker.task` model file (CONFIG.face_model_path, downloaded on first run).

C2: solvePnP on 6 landmarks gives head_pitch_deg (raw camera-relative pitch, positive = chin down; the
backend subtracts its own pitch_neutral, plan §1.4b). DrowsinessTracker calibrates on the first 5 s of
face frames (EAR_open, pitch_neutral), decides eyes closed per frame with a pitch-dependent EAR threshold,
and sets drowsy_int from PERCLOS > 0.30 over 15 s (demo 10 s) or HEAD_DROP_DROWSY. The pipeline calibrates
after start and again after every VisionPipeline.recalibrate(), which M3 calls on topic C3
`desk/vision/calibrate` (the backend sends it on Calibrate, plan §1.3).

C3: YOLO11n (plan §2 X13: YOLOv8n scored a phone in hand too low) exported to NCNN (imgsz=320) on the
laptop with ultralytics, run here with the `ncnn` runtime only, so torch never reaches the Pi. While the
phone is docked (VisionPipeline.phone_docked, set by M3 from desk/node/dock) YOLO does not run; when it is
lifted, phone_conf is the best COCO class 67 (cell phone) score.

C4: VisionPipeline.privacy_crop() turns the last processed frame into the JPEG that M7 sends to Gemini: the
phone box plus 15% per side, with every face box filled flat (plan §2 X14: a blur let BlazeFace find faces).
Faces come from the frame's FaceLandmarker box (or the last one within 1 s) and from a MediaPipe FaceDetector
run on the whole frame and on the crop area.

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

C3 check (needs gateway/models/yolo11n_ncnn_model/; frames are never saved):
    python vision.py phone                 # Enter toggles docked/lifted (Hall stub until M3), q + Enter ends:
                                           # conf > 0.60 in >= 8 of 10 lifted frames, fps for both states
    python vision.py phone --web           # same check, plus a LAN page on port 8080 with the live annotated
                                           # camera and Dock/Lift/Finish buttons (webpreview.py)

C4 check (crops go to eval/data/c4/, which is gitignored; they come from frames that show the user):
    python vision.py crops                 # hold the phone next to your face: 20 crops, 0 with a face
    python vision.py crops --web           # same check, plus a LAN page on port 8080 (webpreview.py)
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import math
import platform
import queue
import statistics
import sys
import threading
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
# Eyes closed when EAR < 0.25 x EAR_open (pitch < 15 deg). md's 0.75x flagged a glance at a phone as closed:
# on the Pi camera (2026-11-30, one user) looking at a phone with the head level gave EAR 0.81x open (p10
# 0.59x) and drowsy in 44% of frames, looking down at the desk 0.38x (p05 0.28x), closed eyes 0.12x (p10
# 0.09x). Operator chose 0.25x: phone and desk 0% drowsy, closed eyes still drowsy 3.6 s after they close (5.1 s
# with the 15 s window). A live run on the Pi after the change gave the same: 0% and 0%, then 3.5 s.
CLOSED_RATIO_STRAIGHT = 0.25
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

# C3 (plan §4 C3; md lines 224-226). The ultralytics NCNN export takes one 3 x imgsz x imgsz RGB image in
# [0, 1] and returns (4 + 80, candidates): box cx, cy, w, h in input pixels, then one sigmoid score per COCO class.
COCO_CLASSES = 80
LETTERBOX_FILL = 114  # ultralytics pads with this grey
PHONE_CHECK_FRAMES = 10
PHONE_CHECK_MIN_HITS = 8  # conf > CONFIG.phone_conf_confirm in >= 8 of the 10 frames
# Each gate state at least this long. With one steady lift of >= 10 s, the 10 check frames are about >= 1 s apart.
PHONE_CHECK_MIN_S = 10.0

# C4 (plan §4 C4; md lines 226 and 343).
CROP_PAD = 0.15  # the crop is the phone box grown by 15% of its size per side
FACE_MARGIN = 0.25  # face boxes grow by this share per side: the mesh and BlazeFace stop short of hair and ears
FACE_MAX_AGE_S = 1.0  # a frame with no landmarks (phone in front of the face) reuses the last face box this long
# FaceDetector scores, both below MediaPipe's 0.5 default. A face scoring 0.29 on the raw crop can score 0.31 on its
# JPEG, so the redaction (and the final check before sending) uses a lower floor than the C4 check counts from.
FACE_REDACT_MIN_CONF = 0.2
FACE_CHECK_MIN_CONF = 0.3
REDACT_ROUNDS = 2  # extra rounds of redact-and-recheck on the encoded JPEG before a crop is refused
CROP_JPEG_QUALITY = 90
CROP_CHECK_N = 20
CROP_CHECK_MIN_CONTROL = 10  # unredacted crops with a face, or the run never tested the redaction
CROP_SPACING_S = 0.5

Box = tuple[int, int, int, int]  # x1, y1, x2, y2 in pixels


class Landmark(Protocol):
    x: float
    y: float


@dataclass
class VisionState:
    ear: float | None
    head_pitch_deg: float | None
    perclos: float
    drowsy_int: int
    phone_conf: float
    yolo_active_int: int
    fps: float
    # Not part of the §1.3 payload: HEAD_DROP_DROWSY fired (already folded into drowsy_int).
    head_drop: bool = False
    # Not part of the §1.3 payload: the box behind phone_conf (x1, y1, x2, y2 frame pixels); None while YOLO is off.
    phone_box: tuple[int, int, int, int] | None = None

    @property
    def face_found(self) -> bool:
        return self.head_pitch_deg is not None


@dataclass(frozen=True)
class PhoneHit:
    """The best class-67 candidate in a frame: its raw score (no floor; consumers apply 0.30 / 0.60) and box."""

    conf: float
    box: tuple[int, int, int, int]  # x1, y1, x2, y2 in frame pixels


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
    is also the "low EAR" that HEAD_DROP_DROWSY needs. Backend fusion reads the Pi's drowsy_int and has no
    closed-eye or head-drop rule of its own.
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


def letterbox(frame_bgr: np.ndarray, size: int) -> tuple[np.ndarray, float, tuple[int, int]]:
    """Resize keeping the aspect ratio and pad to size x size with grey, as ultralytics does.

    Returns the RGB CHW float32 blob in [0, 1], the scale, and the (left, top) padding that map a box back.
    """
    h, w = frame_bgr.shape[:2]
    scale = min(size / h, size / w)
    nw, nh = round(w * scale), round(h * scale)
    left, top = (size - nw) // 2, (size - nh) // 2
    canvas = np.full((size, size, 3), LETTERBOX_FILL, np.uint8)
    canvas[top:top + nh, left:left + nw] = cv2.resize(frame_bgr, (nw, nh), interpolation=cv2.INTER_LINEAR)
    blob = np.ascontiguousarray(canvas[:, :, ::-1].transpose(2, 0, 1), dtype=np.float32) / 255.0
    return blob, scale, (left, top)


def decode_best(out: np.ndarray, class_id: int, scale: float, pad: tuple[int, int],
                frame_hw: tuple[int, int]) -> PhoneHit:
    """The highest-scoring candidate for class_id in one YOLO output, with its box mapped back to frame pixels.

    Only the best box is needed (phone_conf is a max), so there is no NMS. Each class score is its own sigmoid,
    so a candidate counts for class_id even when another class scores higher on it.
    """
    if out.ndim != 2 or out.shape[0] != 4 + COCO_CLASSES:
        raise ValueError(
            f"YOLO output shape {out.shape}, expected ({4 + COCO_CLASSES}, N): not a YOLO COCO detect export")
    scores = out[4 + class_id]
    i = int(np.argmax(scores))
    cx, cy, bw, bh = (float(v) for v in out[:4, i])
    h, w = frame_hw
    xs = np.clip((np.array([cx - bw / 2, cx + bw / 2]) - pad[0]) / scale, 0, w)
    ys = np.clip((np.array([cy - bh / 2, cy + bh / 2]) - pad[1]) / scale, 0, h)
    return PhoneHit(conf=float(scores[i]), box=(round(xs[0]), round(ys[0]), round(xs[1]), round(ys[1])))


def export_imgsz(model_dir: str | Path) -> int:
    """The square input size the export was made with, from the metadata.yaml that ultralytics writes next to it
    (`imgsz:` then one `- N` line per side). The graph has fixed shapes, so the input must use this size."""
    meta = Path(model_dir) / "metadata.yaml"
    lines = [line.strip() for line in meta.read_text(encoding="utf-8").splitlines()]
    try:
        i = lines.index("imgsz:")
        sides = [int(line.removeprefix("-").strip()) for line in lines[i + 1:i + 3]]
    except ValueError as exc:
        raise ValueError(f"{meta} has no `imgsz:` list of two sizes") from exc
    if len(sides) != 2 or sides[0] != sides[1]:
        raise ValueError(f"{meta}: imgsz {sides} is not one square size")
    return sides[0]


class PhoneDetector:
    """YOLO11n NCNN export run with the ncnn runtime: the Pi needs `pip install ncnn`, never ultralytics or torch.

    YOLOv8n exports give the same output layout, so they load too (the C3 control runs used one). The input
    size comes from the export itself, so pointing YOLO_MODEL_DIR at another export needs nothing else.
    """

    def __init__(self, model_dir: str = CONFIG.yolo_model_dir, class_id: int = CONFIG.yolo_phone_class) -> None:
        import ncnn  # imported here so YOLO-off tools and the pure decode tests do not load it

        param, weights = Path(model_dir) / "model.ncnn.param", Path(model_dir) / "model.ncnn.bin"
        if not (param.is_file() and weights.is_file()):
            raise FileNotFoundError(
                f"no model.ncnn.param/.bin in {model_dir}. Export on the laptop (plan §1.7): "
                f"`yolo export model=yolo11n.pt format=ncnn imgsz=320`, then copy yolo11n_ncnn_model/ there")
        self.imgsz = export_imgsz(model_dir)
        self.class_id = class_id
        self.label = f"{Path(model_dir).name} imgsz={self.imgsz}"
        self._ncnn = ncnn
        self._net = ncnn.Net()
        if self._net.load_param(str(param)) != 0 or self._net.load_model(str(weights)) != 0:
            raise RuntimeError(f"ncnn could not load {param} / {weights}")
        self._input = self._net.input_names()[0]
        self._output = self._net.output_names()[0]

    def detect(self, frame_bgr: np.ndarray) -> PhoneHit:
        blob, scale, pad = letterbox(frame_bgr, self.imgsz)
        with self._net.create_extractor() as ex:
            ex.input(self._input, self._ncnn.Mat(blob))
            ret, out = ex.extract(self._output)
            if ret != 0:  # converting the empty Mat of a failed extract can crash the process
                raise RuntimeError(f"ncnn extract({self._output!r}) failed with {ret}")
            raw = np.array(out)
        return decode_best(raw, self.class_id, scale, pad, frame_bgr.shape[:2])

    def close(self) -> None:
        self._net.clear()


def grow_box(box: Box, frac: float, frame_hw: tuple[int, int]) -> Box:
    """box grown by frac of its width and height on each side, clipped to the frame."""
    x1, y1, x2, y2 = box
    dx, dy = (x2 - x1) * frac, (y2 - y1) * frac
    h, w = frame_hw
    return max(0, round(x1 - dx)), max(0, round(y1 - dy)), min(w, round(x2 + dx)), min(h, round(y2 + dy))


def landmark_box(landmarks: Sequence[Landmark], width: int, height: int) -> Box:
    """Bounding box of all face landmarks in pixels (not clipped; grow_box clips)."""
    xs = [lm.x for lm in landmarks]
    ys = [lm.y for lm in landmarks]
    return round(min(xs) * width), round(min(ys) * height), round(max(xs) * width), round(max(ys) * height)


def redact_faces(img: np.ndarray, faces: Sequence[Box]) -> np.ndarray:
    """A copy of img with every face box filled with the mean colour of those boxes (plan §2 X14).

    A flat fill, not a blur: BlazeFace still found faces through a Gaussian blur. The fill also covers the phone
    where a face box overlaps it; keeping the phone box sharp let faces through.
    """
    h, w = img.shape[:2]
    mask = np.zeros((h, w), dtype=bool)
    for x1, y1, x2, y2 in faces:
        mask[max(0, y1):max(0, y2), max(0, x1):max(0, x2)] = True
    out = img.copy()
    if mask.any():
        out[mask] = img[mask].mean(axis=0).astype(img.dtype)
    return out


def crop_region(frame: np.ndarray, phone_box: Box) -> tuple[np.ndarray, Box]:
    """The privacy crop's area (phone box + CROP_PAD per side) before any redaction, and that area in frame pixels."""
    area = grow_box(phone_box, CROP_PAD, frame.shape[:2])
    x1, y1, x2, y2 = area
    return frame[y1:y2, x1:x2], area


def crop_and_redact(frame: np.ndarray, phone_box: Box, faces: Sequence[Box]) -> np.ndarray:
    """crop_region with every face (in frame pixels) redacted."""
    crop, (ox, oy, _, _) = crop_region(frame, phone_box)
    return redact_faces(crop, [(x1 - ox, y1 - oy, x2 - ox, y2 - oy) for x1, y1, x2, y2 in faces])


class FaceDetector:
    """MediaPipe Tasks FaceDetector (BlazeFace short range, IMAGE mode): the box of every face in an image."""

    def __init__(self, min_conf: float = FACE_REDACT_MIN_CONF, model_path: str = CONFIG.face_detector_path) -> None:
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions
        from mediapipe.tasks.python import vision as mp_vision

        ensure_model(model_path, CONFIG.face_detector_url, CONFIG.face_detector_md5)
        options = mp_vision.FaceDetectorOptions(base_options=BaseOptions(model_asset_path=model_path),
                                                min_detection_confidence=min_conf)
        self._mp = mp
        self._detector = mp_vision.FaceDetector.create_from_options(options)

    def detect(self, image_bgr: np.ndarray) -> list[Box]:
        rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        result = self._detector.detect(self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb))
        return [(b.origin_x, b.origin_y, b.origin_x + b.width, b.origin_y + b.height)
                for b in (d.bounding_box for d in result.detections)]

    def close(self) -> None:
        self._detector.close()


def find_faces(frame: np.ndarray, phone_box: Box, detector: FaceDetector) -> list[Box]:
    """Every face the detector finds in the whole frame or in the crop area, grown by FACE_MARGIN, in frame pixels.

    The crop area matters: BlazeFace sees the whole frame at 128 x 128, so it misses a small face there that it
    finds once the crop area is scaled up to its input.
    """
    h, w = frame.shape[:2]
    crop, (ox, oy, _, _) = crop_region(frame, phone_box)
    found = detector.detect(frame)
    if crop.size:
        found += [(x1 + ox, y1 + oy, x2 + ox, y2 + oy) for x1, y1, x2, y2 in detector.detect(crop)]
    return [grow_box(f, FACE_MARGIN, (h, w)) for f in found]


def encode_clean(crop: np.ndarray, detector: FaceDetector) -> bytes | None:
    """The crop as a JPEG in which the detector finds no face, or None: the gate before anything leaves the desk.

    The check runs on the decoded JPEG, which is what Gemini gets. A face it still finds is redacted and the crop
    is encoded and checked again, up to REDACT_ROUNDS more times; if a face is left after that, nothing is sent.
    """
    for _ in range(REDACT_ROUNDS + 1):
        ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, CROP_JPEG_QUALITY])
        if not ok:
            return None
        left = detector.detect(cv2.imdecode(buf, cv2.IMREAD_COLOR))
        if not left:
            return buf.tobytes()
        crop = redact_faces(crop, [grow_box(f, FACE_MARGIN, crop.shape[:2]) for f in left])
    return None


def annotate(frame: np.ndarray, landmarks: Sequence[Landmark] | None, state: VisionState) -> np.ndarray:
    """Eye points, phone box and EAR/pitch/PERCLOS/YOLO/fps labels, for /api/upload-frame (M7) and --show."""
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
    if state.yolo_active_int:
        phone = (0, 0, 255) if state.phone_conf > CONFIG.phone_conf_confirm else (0, 165, 255)
        if state.phone_box is not None and state.phone_conf >= CONFIG.phone_conf_ambiguous:
            x1, y1, x2, y2 = state.phone_box
            cv2.rectangle(out, (x1, y1), (x2, y2), phone, 2)
        cv2.putText(out, f"YOLO on  phone {state.phone_conf:.2f}", (10, 75), cv2.FONT_HERSHEY_SIMPLEX, 0.7, phone, 2)
    else:
        cv2.putText(out, "YOLO off (docked)", (10, 75), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
    return out


class VisionPipeline:
    def __init__(self, face_mesh: FaceMesh | None = None, phone: PhoneDetector | None = None,
                 face_detector: FaceDetector | None = None, demo: bool = CONFIG.demo_mode) -> None:
        # The YOLO gate: YOLO runs only while this is False. M3 sets it from desk/node/dock (phone_docked_int);
        # until then the C3 check toggles it from the keyboard.
        self.phone_docked = True
        self.light_ok = True
        self._face_mesh = face_mesh or FaceMesh(video=True)
        # Loaded on the first undocked frame unless given, so YOLO-off tools (C1, C2) never need the NCNN model.
        # Live callers (M3 main.py, like cmd_phone) should pass phone=PhoneDetector(): a missing model then fails
        # at startup, not on the first phone lift (and again on every lifted frame after it).
        self._phone = phone
        # C4, loaded on the first privacy_crop() unless given, like the phone detector. M7 should pass
        # face_detector=FaceDetector() too, so a missing model fails at startup, not on the first ambiguous frame.
        self._face_detector = face_detector
        # What privacy_crop() works from: the last processed frame with its phone hit and frame time, and the
        # last frame time with FaceLandmarker landmarks, with those landmarks (the box is only built for a crop).
        self._last: tuple[np.ndarray, PhoneHit | None, float] | None = None
        self._last_face: tuple[float, Sequence[Landmark]] | None = None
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
        yolo_on = not self.phone_docked  # read once: M3 flips it from the MQTT thread
        landmarks = self._face_mesh.detect(frame, ts_ms)
        hit: PhoneHit | None = None
        if yolo_on:
            if self._phone is None:
                self._phone = PhoneDetector()
            hit = self._phone.detect(frame)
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
            phone_conf=hit.conf if hit is not None else 0.0,
            yolo_active_int=int(yolo_on),
            fps=fps,
            head_drop=drowsy.head_drop,
            phone_box=hit.box if hit is not None else None,
        )
        t_s = ts_ms / 1000
        self._last = (frame, hit, t_s)
        if landmarks is not None:
            self._last_face = (t_s, landmarks)
        return state, annotate(frame, landmarks, state)

    def privacy_crop(self) -> bytes | None:
        """JPEG of the last processed frame's phone box + CROP_PAD per side, with every face redacted; the only
        image that may leave the desk (M7 sends it to Gemini). None while YOLO is off, or when encode_clean()
        still finds a face: then nothing is sent.

        Call it after process() and before the next one. The faces are the FaceLandmarker box of that frame, or
        the last one within FACE_MAX_AGE_S, plus find_faces().
        """
        if self._last is None or self._last[1] is None:
            return None
        frame, hit, t_s = self._last
        if crop_region(frame, hit.box)[0].size == 0:  # a phone box with no area
            return None
        h, w = frame.shape[:2]
        faces: list[Box] = []
        if self._last_face is not None and t_s - self._last_face[0] <= FACE_MAX_AGE_S:
            faces.append(grow_box(landmark_box(self._last_face[1], w, h), FACE_MARGIN, (h, w)))
        if self._face_detector is None:
            self._face_detector = FaceDetector()
        faces += find_faces(frame, hit.box, self._face_detector)
        return encode_clean(crop_and_redact(frame, hit.box, faces), self._face_detector)

    def close(self) -> None:
        self._face_mesh.close()
        for model in (self._phone, self._face_detector):
            if model is not None:
                model.close()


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
        cv2.putText(frame, text, (10, 105), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 200, 255), 2)
    cv2.imshow("FocusDesk vision", frame)
    return cv2.waitKey(1) & 0xFF != ord("q")


def _beep() -> None:
    try:
        import winsound

        winsound.Beep(1000, 300)
    except ImportError:
        print("\a", end="", flush=True)


def cmd_fps(args: argparse.Namespace) -> int:
    pipe = VisionPipeline()  # before the camera opens, so a model load failure never leaves it held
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
    pipe = VisionPipeline()  # before the camera opens, so a model load failure never leaves it held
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


SWEEP_STRAIGHT = (0.75, 0.25)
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


# ---------------------------------------------------------------- C3 check CLI


@dataclass
class GateStats:
    frames: int = 0
    seconds: float = 0.0

    @property
    def fps(self) -> float:
        return self.frames / self.seconds if self.seconds > 0 else 0.0


@dataclass
class PhoneRun:
    """What the C3 check keeps: frame time per gate state, and phone_conf of every lifted frame."""

    docked: GateStats = field(default_factory=GateStats)
    lifted: GateStats = field(default_factory=GateStats)
    lifted_conf: list[float] = field(default_factory=list)
    last_t: float | None = None

    def add(self, t: float, state: VisionState) -> None:
        """t is the wall clock after the frame was processed. Each frame-to-frame interval counts toward the gate
        state of the frame that ends it; the first frame (model warm-up) only starts the clock."""
        if self.last_t is not None:
            stats = self.lifted if state.yolo_active_int else self.docked
            stats.frames += 1
            stats.seconds += t - self.last_t
            if state.yolo_active_int:
                self.lifted_conf.append(state.phone_conf)
        self.last_t = t

    @property
    def check_conf(self) -> list[float]:
        """PHONE_CHECK_FRAMES lifted frames, each from the middle of one of 10 equal slices of all lifted frames
        in order (joined across lift periods). With one steady lift at a steady fps they are evenly spaced in time
        and skip its first and last moments; a second lift can put a pick right after its toggle."""
        n = len(self.lifted_conf)
        if n < PHONE_CHECK_FRAMES:
            return []
        return [self.lifted_conf[int((k + 0.5) * n / PHONE_CHECK_FRAMES)] for k in range(PHONE_CHECK_FRAMES)]

    @property
    def invalid(self) -> str | None:
        short = [f"{name} {s.seconds:.1f} s" for name, s in (("docked", self.docked), ("lifted", self.lifted))
                 if s.seconds < PHONE_CHECK_MIN_S]
        if short:
            return f"{', '.join(short)} (each state needs >= {PHONE_CHECK_MIN_S:g} s)"
        if len(self.lifted_conf) < PHONE_CHECK_FRAMES:
            return f"only {len(self.lifted_conf)} lifted frames (needs >= {PHONE_CHECK_FRAMES})"
        return None

    @property
    def hits(self) -> int:
        return sum(c > CONFIG.phone_conf_confirm for c in self.check_conf)


def _stdin_lines() -> queue.Queue[str]:
    """Lines typed in the terminal, read on a daemon thread so the camera loop never waits for a key.

    Works over SSH on the headless Pi too. End of input counts as "q".
    """
    lines: queue.Queue[str] = queue.Queue()

    def read() -> None:
        for line in sys.stdin:
            lines.put(line.strip().lower())
        lines.put("q")

    threading.Thread(target=read, daemon=True).start()
    return lines


def _phone_report(run: PhoneRun, source: str, size: tuple[int, int], model: str) -> tuple[str, str]:
    conf = np.array(run.lifted_conf) if run.lifted_conf else np.zeros(1)
    head = (
        f"C3 phone: host={platform.node()} ({platform.system()} {platform.machine()}) source={source} "
        f"size={size[0]}x{size[1]} model={model} | docked (YOLO off): frames={run.docked.frames} "
        f"seconds={run.docked.seconds:.1f} fps={run.docked.fps:.1f} | lifted (YOLO on): frames={run.lifted.frames} "
        f"seconds={run.lifted.seconds:.1f} fps={run.lifted.fps:.1f} | lifted conf median={np.median(conf):.2f} "
        f"p10={np.percentile(conf, 10):.2f} >{CONFIG.phone_conf_confirm:.2f} in "
        f"{100 * np.mean(conf > CONFIG.phone_conf_confirm):.0f}% of lifted frames"
    )
    if run.invalid is not None:
        return "INVALID", f"{head} | {run.invalid} -> INVALID run, do it again"
    verdict = "PASS" if run.hits >= PHONE_CHECK_MIN_HITS else "FAIL"
    picks = " ".join(f"{c:.2f}" for c in run.check_conf)
    return verdict, (
        f"{head} | check frames: {picks} -> >{CONFIG.phone_conf_confirm:.2f} in {run.hits}/{PHONE_CHECK_FRAMES} "
        f"-> {verdict} (>= {PHONE_CHECK_MIN_HITS}/{PHONE_CHECK_FRAMES}; fps counts for E4 only on the Pi)"
    )


def _phone_status(pipe: VisionPipeline, state: VisionState, run: PhoneRun, gate_s: float,
                  verdict: str, report: str, ended: bool = False) -> dict[str, Any]:
    """What the --web page shows (webpreview.PAGE reads these keys)."""
    return {
        "gate": "docked" if pipe.phone_docked else "lifted",
        "gate_s": gate_s,
        "phone_conf": state.phone_conf,
        "fps": state.fps,
        "docked_s": run.docked.seconds,
        "lifted_s": run.lifted.seconds,
        "lifted_frames": len(run.lifted_conf),
        "min_s": PHONE_CHECK_MIN_S,
        "min_frames": PHONE_CHECK_FRAMES,
        "confirm": CONFIG.phone_conf_confirm,
        "ambiguous": CONFIG.phone_conf_ambiguous,
        "verdict": verdict,
        "report": report,
        "ended": ended,
    }


WEB_LINGER_S = 2.0  # after a check returns, its page serves the final status this long, so an open tab can show it


@contextlib.contextmanager
def _web_page(port: int | None, commands: queue.Queue[str], page: str) -> Iterator[Any]:
    """The --web page (webpreview.WebPreview) for the length of one check, or None without --web.

    Enter it before any model loads or the camera opens, so a busy port never leaves them held. When the check
    returns, the page serves its last status for WEB_LINGER_S, then stops; when the check raises, it stops at once.
    Either way the port is free afterwards.
    """
    if port is None:
        yield None
        return
    from webpreview import WebPreview

    try:
        preview = WebPreview(port, commands, page)
    except OSError as e:
        raise SystemExit(f"--web: cannot serve on port {port}: {e.strerror} (is another check running?)")
    try:
        yield preview
    except BaseException:
        preview.close()
        raise
    preview.close(linger_s=WEB_LINGER_S)


def cmd_phone(args: argparse.Namespace) -> int:
    """C3 check. Enter in the terminal (or the --web page's button) toggles the gate, standing in for the Hall
    dock until M3."""
    keys = _stdin_lines()
    with _web_page(args.web, keys, "phone") as preview:
        # Loaded before the camera opens, so a missing model never leaves the camera held, and now rather than on
        # the first lifted frame, so that frame is not a model load.
        detector = PhoneDetector()
        pipe = VisionPipeline(phone=detector)
        cap = open_source(args.source)
        live = is_camera(args.source)
        size = (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        run = PhoneRun()
        print(
            f"C3 phone check. The phone starts DOCKED (YOLO off): leave it on the desk and look at the screen for "
            f">= {PHONE_CHECK_MIN_S:g} s. Then hold it in your hand in front of the camera, as if using it, and press "
            f"Enter (LIFTED, YOLO on); keep holding it for >= {PHONE_CHECK_MIN_S:g} s. Enter again docks it. "
            f"Type q and Enter to finish.",
            flush=True,
        )
        if preview is not None:
            print("web preview (open on a device on this network): " + "  ".join(preview.urls()), flush=True)
        verdict, line = "INVALID", ""
        state: VisionState | None = None
        gate_since = time.monotonic()
        next_status = gate_since + 1.0
        try:
            for frame, ts_ms in frames(cap, live):
                stop = False
                while not keys.empty():
                    key = keys.get_nowait()
                    if key == "q":
                        stop = True
                        break
                    pipe.phone_docked = not pipe.phone_docked
                    gate_since = time.monotonic()
                    print(f"gate: {'DOCKED (YOLO off)' if pipe.phone_docked else 'LIFTED (YOLO on)'}", flush=True)
                if stop:
                    break
                state, annotated = pipe.process(frame, ts_ms)
                now = time.monotonic()
                run.add(now, state)
                if now >= next_status:
                    gate = f"lifted phone_conf {state.phone_conf:.2f}" if state.yolo_active_int else "docked"
                    print(f"  {gate} {now - gate_since:.0f}s fps {state.fps:.1f}", flush=True)
                    next_status = now + 1.0
                    if preview is not None:
                        verdict, line = _phone_report(run, args.source, size, detector.label)
                if preview is not None:
                    preview.publish(annotated, _phone_status(pipe, state, run, now - gate_since, verdict, line))
                if args.show and not _show(annotated):
                    break
        except KeyboardInterrupt:
            pass
        finally:
            pipe.close()
            cap.release()
            cv2.destroyAllWindows()
        verdict, line = _phone_report(run, args.source, size, detector.label)
        if preview is not None:
            line += " | web preview on"
            if state is not None:
                preview.publish(annotated, _phone_status(pipe, state, run, 0.0, verdict, line, ended=True))
        print(line)
    return {"PASS": 0, "FAIL": 2}.get(verdict, 1)


# ---------------------------------------------------------------- C4 check CLI

CROP_DIR = GATEWAY_DIR.parent / "eval" / "data" / "c4"  # gitignored (eval/data/): the crops come from user frames


def crop_verdict(saved: int, control_faces: int, faces_after: Sequence[int], refused: int = 0) -> tuple[str, str]:
    """C4 verdict from the crops saved, how many had a face before redaction, the faces the check detector found
    in each saved file (-1 = the file could not be read back, which counts as a crop with a face), and how many
    crops encode_clean() refused to send (a face was left)."""
    with_face = sum(n != 0 for n in faces_after)
    per_crop = " ".join("?" if n < 0 else str(n) for n in faces_after) or "-"
    line = (f"saved {saved}/{CROP_CHECK_N} | unredacted crops with a face (in memory, never saved): "
            f"{control_faces}/{saved} | refused, a face left after redaction, not sent: {refused} | "
            f"saved crops with a face: {with_face}/{saved} (faces per crop, ? = unreadable: {per_crop})")
    if saved < CROP_CHECK_N:
        return "INVALID", f"{line} -> INVALID: fewer than {CROP_CHECK_N} crops, hold the phone in view longer"
    if control_faces < CROP_CHECK_MIN_CONTROL:
        return "INVALID", (f"{line} -> INVALID: fewer than {CROP_CHECK_MIN_CONTROL} crops had a face to redact, "
                           f"so the run did not test the redaction; hold the phone next to your face")
    verdict = "PASS" if with_face == 0 else "FAIL"
    return verdict, f"{line} -> {verdict} (want 0/{CROP_CHECK_N})"


def _faces_in_file(detector: FaceDetector, path: Path) -> int:
    """Faces the detector finds in a saved crop, or -1 if the file cannot be read back."""
    img = cv2.imread(str(path))
    return -1 if img is None else len(detector.detect(img))


def cmd_crops(args: argparse.Namespace) -> int:
    """C4 check: with YOLO on, save CROP_CHECK_N privacy crops, then count faces in each saved file.

    A crop is tried when phone_conf >= the Gemini band's floor, at most every CROP_SPACING_S. The check counts
    faces at FACE_CHECK_MIN_CONF with its own FaceDetector. As a control, the same crop without redaction goes
    through the check detector in memory; it is never written.
    """
    commands: queue.Queue[str] = queue.Queue()  # only the --web Stop button writes here; crops reads no stdin
    with _web_page(args.web, commands, "crops") as preview:
        detector = PhoneDetector()
        pipe = VisionPipeline(phone=detector, face_detector=FaceDetector())  # models load before the camera opens
        check = FaceDetector(min_conf=FACE_CHECK_MIN_CONF)
        pipe.phone_docked = False
        cap = open_source(args.source)
        live = is_camera(args.source)
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
        old = sorted(out_dir.glob("crop_*.jpg"))
        for path in old:  # this command's own output from an earlier run, so the folder holds one run only
            path.unlink()
        if old:
            print(f"removed {len(old)} crops of an earlier run from {out_dir}", flush=True)
        saved: list[Path] = []
        control_faces = refused = 0
        print(f"C4 crop check: after {args.prep:g} s, hold the phone next to your face, close to the camera, and move "
              f"it a little; {CROP_CHECK_N} crops go to {out_dir}. Press Ctrl+C (or q in --show) to stop early.",
              flush=True)
        if preview is not None:
            print("web preview (open on a device on this network): " + "  ".join(preview.urls()), flush=True)
        start = time.monotonic()
        last_try = -math.inf
        annotated = None

        def status(state: VisionState | None, now: float, verdict: str = "", report: str = "") -> dict[str, Any]:
            """What the --web page shows (webpreview.CROPS_PAGE reads these keys)."""
            return {
                "saved": len(saved), "target": CROP_CHECK_N, "control": control_faces,
                "min_control": CROP_CHECK_MIN_CONTROL, "refused": refused,
                "phone_conf": state.phone_conf if state is not None else 0.0, "band": CONFIG.phone_conf_ambiguous,
                "face": state is not None and state.face_found, "elapsed": now - start, "prep": args.prep,
                "timeout": args.timeout, "verdict": verdict, "report": report, "ended": bool(verdict),
            }

        try:
            try:
                for frame, ts_ms in frames(cap, live):
                    state, annotated = pipe.process(frame, ts_ms)
                    now = time.monotonic()
                    if preview is not None:
                        if any(commands.get_nowait() == "q" for _ in range(commands.qsize())):
                            break
                        preview.publish(annotated, status(state, now))
                    if (now - start >= args.prep and state.phone_box is not None
                            and state.phone_conf >= CONFIG.phone_conf_ambiguous and now - last_try >= CROP_SPACING_S
                            and crop_region(frame, state.phone_box)[0].size):  # a box with no area is no crop
                        last_try = now
                        jpeg = pipe.privacy_crop()
                        if jpeg is None:
                            refused += 1
                            print(f"  refused: a face was left (phone_conf {state.phone_conf:.2f})", flush=True)
                        else:
                            path = out_dir / f"crop_{len(saved):02d}.jpg"
                            path.write_bytes(jpeg)
                            saved.append(path)
                            control_faces += bool(check.detect(crop_region(frame, state.phone_box)[0]))
                            print(f"  crop {len(saved)}/{CROP_CHECK_N} phone_conf {state.phone_conf:.2f}", flush=True)
                    if len(saved) >= CROP_CHECK_N or now - start >= args.timeout:
                        break
                    if args.show and not _show(annotated, f"crops {len(saved)}/{CROP_CHECK_N}"):
                        break
            except KeyboardInterrupt:
                pass
            faces_after = [_faces_in_file(check, p) for p in saved]  # the files as written
        finally:
            pipe.close()
            check.close()
            cap.release()
            cv2.destroyAllWindows()
        verdict, line = crop_verdict(len(saved), control_faces, faces_after, refused)
        line = (f"C4 crops: host={platform.node()} model={detector.label} redact_min_conf={FACE_REDACT_MIN_CONF:g} "
                f"check_min_conf={FACE_CHECK_MIN_CONF:g} | {line}")
        if preview is not None:
            line += " | web preview on"
            if annotated is not None:
                preview.publish(annotated, status(None, time.monotonic(), verdict, line))
        print(line)
    return {"PASS": 0, "FAIL": 2}.get(verdict, 1)


# ---------------------------------------------------------------- E3 collection (eval/phone_eval.py reads it)

E3_DIR = GATEWAY_DIR.parent / "eval" / "data" / "e3"  # gitignored: privacy crops only, never a raw frame
E3_LABELS = GATEWAY_DIR.parent / "eval" / "labels" / "phone.csv"
E3_HEADER = ["frame", "label", "lookalike", "yolo_conf"]


def e3_row(name: str, label: str, lookalike: str, phone_conf: float) -> list[str]:
    """One eval/labels/phone.csv row; lookalike is blank for phone rows."""
    return [name, label, "" if label == "phone" else lookalike, f"{phone_conf:.4f}"]


def cmd_e3(args: argparse.Namespace) -> int:
    """E3: label frames for eval/phone_eval.py. YOLO stays on. After --prep s, one frame every --spacing s
    appends a row (frame, label, lookalike, yolo_conf) to eval/labels/phone.csv; when phone_conf >= 0.30 the
    frame's privacy_crop() (phone box + 15 %, faces filled, BlazeFace-gated) is saved in eval/data/e3/ as the
    image Gemini will judge. A crop the gate refuses leaves the row's frame blank, as the live system would
    send nothing. No raw frame is ever written."""
    import csv  # noqa: PLC0415

    if args.label == "no_phone" and not args.lookalike:
        print("--lookalike is required for no_phone (calculator, pencil case, notebook, none, ...)")
        return 2
    labels, out = Path(args.labels), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    labels.parent.mkdir(parents=True, exist_ok=True)
    if labels.exists() and labels.stat().st_size:
        with labels.open(newline="", encoding="utf-8") as f:
            header = next(csv.reader(f), [])
        if header != E3_HEADER:
            print(f"{labels} has header {header}, want {E3_HEADER}")
            return 2
        new_file = False
    else:
        new_file = True
    # Both models load now, so a missing one fails before the camera opens.
    pipe = VisionPipeline(phone=PhoneDetector(), face_detector=FaceDetector())
    pipe.phone_docked = False
    cap = open_source(args.source)
    live = is_camera(args.source)
    tag = "phone" if args.label == "phone" else args.lookalike.replace(" ", "-")
    stamp = time.strftime("%Y%m%d_%H%M%S")
    print(f"E3 collect: {args.n} frames of label={args.label}"
          f"{'' if args.label == 'phone' else f' lookalike={args.lookalike}'} every {args.spacing:g} s after "
          f"{args.prep:g} s. Vary pose, distance and light between runs. Ctrl-C stops early.", flush=True)
    n = crops = refused = 0
    start = time.monotonic()
    next_at = start + args.prep
    with labels.open("a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(E3_HEADER)
        try:
            for frame, ts_ms in frames(cap, live):
                state, annotated = pipe.process(frame, ts_ms)
                if args.show and not _show(annotated):
                    break
                now = time.monotonic()
                if now < next_at:
                    continue
                next_at = now + args.spacing
                name = ""
                if state.phone_conf >= CONFIG.phone_conf_ambiguous:
                    crop = pipe.privacy_crop()  # right after process()
                    if crop is None:
                        refused += 1
                    else:
                        name = f"{args.label}_{tag}_{stamp}_{n:03d}.jpg"
                        (out / name).write_bytes(crop)
                        crops += 1
                writer.writerow(e3_row(name, args.label, args.lookalike, state.phone_conf))
                f.flush()
                n += 1
                print(f"  {n}/{args.n} phone_conf {state.phone_conf:.2f} "
                      f"{name or ('refused: a face was left' if state.phone_conf >= CONFIG.phone_conf_ambiguous else 'no crop (< 0.30)')}",
                      flush=True)
                if n >= args.n:
                    break
        except KeyboardInterrupt:
            pass
        finally:
            pipe.close()
            cap.release()
            cv2.destroyAllWindows()
    print(f"E3 collect done: {n} rows -> {labels}, {crops} crops -> {out}, {refused} refused (no crop sent)")
    return 0


# ---------------------------------------------------------------- M7 stream to the backend


def cmd_stream(args: argparse.Namespace) -> int:
    """M7 on the Pi: annotated frames to /api/upload-frame every 1.5 s, privacy crops of ambiguous phones
    (0.30-0.60) to /api/verify-phone. Until M3 wires desk/node/dock, Enter toggles the dock (YOLO gate), q ends.
    No frame or crop is saved; only privacy_crop() output is sent for Gemini."""
    from backend_client import BackendClient  # httpx only here: the C1-C4 checks do not need it

    keys = _stdin_lines()
    # Both models load now, so a missing one fails before the camera opens (C4 note for M7).
    pipe = VisionPipeline(phone=PhoneDetector(), face_detector=FaceDetector())
    pipe.phone_docked = not args.lifted
    client = BackendClient(args.backend).start()
    cap = open_source(args.source)
    live = is_camera(args.source)
    print(f"M7 stream → {args.backend} (frames every {CONFIG.frame_upload_period_s:g} s, crops when "
          f"{CONFIG.phone_conf_ambiguous:.2f} <= phone_conf <= {CONFIG.phone_conf_confirm:.2f}). "
          f"Gate {'LIFTED' if args.lifted else 'DOCKED'}: Enter toggles it, q + Enter ends.", flush=True)
    start = time.monotonic()
    next_status = start + 5.0
    state: VisionState | None = None
    try:
        for frame, ts_ms in frames(cap, live):
            stop = False
            while not keys.empty():
                if keys.get_nowait() == "q":
                    stop = True
                    break
                pipe.phone_docked = not pipe.phone_docked
                print(f"gate: {'DOCKED (YOLO off)' if pipe.phone_docked else 'LIFTED (YOLO on)'}", flush=True)
            if stop:
                break
            state, annotated = pipe.process(frame, ts_ms)
            now = time.monotonic()
            if client.want_frame(now):
                ok, buf = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 70])
                if ok:
                    client.offer_frame(buf.tobytes(), now)
            if client.want_crop(state.phone_conf, now):
                crop = pipe.privacy_crop()  # right after process(); None = a face is left, send nothing
                client.counts["crop_refused" if crop is None else "crop_offered"] += 1
                if crop is not None:
                    client.offer_crop(crop, now)
            if now >= next_status:
                print(f"  {now - start:.0f}s fps {state.fps:.1f} phone_conf {state.phone_conf:.2f} "
                      f"sent {dict(client.counts)} last verdict {client.last_verdict}", flush=True)
                next_status = now + 5.0
            if args.seconds and now - start >= args.seconds:
                break
    except KeyboardInterrupt:
        pass
    finally:
        pipe.close()
        cap.release()
        client.close()
    print(f"M7 stream done after {time.monotonic() - start:.0f}s: {dict(client.counts)} "
          f"last verdict {client.last_verdict}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="C1 to C4 checks for the vision pipeline, the M7 stream, and E3 collection.")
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
    ph = sub.add_parser("phone", help="C3 check: YOLO phone_conf while lifted, fps docked vs lifted")
    ph.add_argument("--source", default=CONFIG.camera_source, help="webcam index or video file")
    ph.add_argument("--show", action="store_true", help="open a preview window (not on a headless Pi)")
    ph.add_argument("--web", type=int, metavar="PORT", nargs="?", const=8080,
                    help="serve a LAN page with the live annotated camera, conf, fps and Dock/Lift/Finish buttons")
    cr = sub.add_parser("crops", help="C4 check: save 20 privacy crops, count faces in them")
    cr.add_argument("--source", default=CONFIG.camera_source, help="webcam index or video file")
    cr.add_argument("--show", action="store_true", help="open a preview window (not on a headless Pi)")
    cr.add_argument("--out", default=str(CROP_DIR), help="folder for the crops (default eval/data/c4/, gitignored)")
    cr.add_argument("--prep", type=float, default=3.0, help="seconds before the first crop")
    cr.add_argument("--timeout", type=float, default=120.0, help="give up after this many seconds")
    cr.add_argument("--web", type=int, metavar="PORT", nargs="?", const=8080,
                    help="serve a LAN page with the live annotated camera, crop counts and a Stop button")
    e3 = sub.add_parser("e3", help="E3: label frames (row + privacy crop) for eval/phone_eval.py")
    e3.add_argument("--label", required=True, choices=["phone", "no_phone"])
    e3.add_argument("--lookalike", default="", help="no_phone: object in hand (calculator, pencil case, notebook, none)")
    e3.add_argument("--n", type=int, default=25, help="rows to add")
    e3.add_argument("--spacing", type=float, default=1.0, help="seconds between rows")
    e3.add_argument("--prep", type=float, default=3.0, help="seconds before the first row")
    e3.add_argument("--labels", default=str(E3_LABELS), help="CSV to append to (default eval/labels/phone.csv)")
    e3.add_argument("--out", default=str(E3_DIR), help="folder for the crops (default eval/data/e3/, gitignored)")
    e3.add_argument("--source", default=CONFIG.camera_source, help="picam (Pi CSI camera), webcam index or video file")
    e3.add_argument("--show", action="store_true", help="open a preview window (not on a headless Pi)")
    st = sub.add_parser("stream", help="M7: annotated frames and privacy crops to the backend")
    st.add_argument("--backend", default=CONFIG.backend_url, help="backend base URL, e.g. http://<laptop>:8000")
    st.add_argument("--source", default=CONFIG.camera_source, help="picam (Pi CSI camera), webcam index or video file")
    st.add_argument("--lifted", action="store_true", help="start with the phone lifted (YOLO on)")
    st.add_argument("--seconds", type=float, default=0.0, help="stop after this many seconds (0 = until q)")
    args = p.parse_args(argv)
    commands = {"fps": cmd_fps, "ear": cmd_ear, "record": cmd_record, "drowsy": cmd_drowsy, "phone": cmd_phone,
                "crops": cmd_crops, "stream": cmd_stream, "e3": cmd_e3}
    return commands[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
