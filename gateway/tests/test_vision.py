import argparse
import math
import queue
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

import vision
from vision import (
    CALIBRATE_S,
    CLIP_ACTION_S,
    CLIP_STRAIGHT_S,
    COCO_CLASSES,
    HEAD_DROP_S,
    LEFT_EYE,
    LETTERBOX_FILL,
    PERCLOS_WINDOW_S,
    PERCLOS_WINDOW_S_DEMO,
    PHONE_CHECK_FRAMES,
    PHONE_CHECK_MIN_HITS,
    POSE_LANDMARKS,
    POSE_MODEL_MM,
    RIGHT_EYE,
    Calibration,
    DrowsinessTracker,
    FpsMeter,
    PhoneDetector,
    PhoneHit,
    PhoneRun,
    VisionPipeline,
    camera_matrix,
    decode_best,
    ear_from_landmarks,
    eye_aspect_ratio,
    eye_closed,
    head_pitch_deg,
    letterbox,
    score_clip,
)

# p1..p6 in pixels: corners 30 px apart, both lid pairs 10 px apart -> EAR = (10 + 10) / (2 * 30)
OPEN_EYE = np.array([[0, 0], [10, -5], [20, -5], [30, 0], [20, 5], [10, 5]], dtype=float)


def test_ear_open_eye() -> None:
    assert eye_aspect_ratio(OPEN_EYE) == pytest.approx(1 / 3)


def test_ear_closed_eye_is_zero() -> None:
    closed = OPEN_EYE.copy()
    closed[:, 1] = 0.0
    assert eye_aspect_ratio(closed) == 0.0


def test_ear_degenerate_corners_do_not_divide_by_zero() -> None:
    assert eye_aspect_ratio(np.zeros((6, 2))) == 0.0


def fake_landmarks(eye_px: np.ndarray, width: int, height: int) -> list[SimpleNamespace]:
    """478 landmarks with both eyes placed at eye_px (pixels), stored normalized like MediaPipe."""
    lms = [SimpleNamespace(x=0.5, y=0.5) for _ in range(478)]
    for idx, offset in ((RIGHT_EYE, 200.0), (LEFT_EYE, 400.0)):
        for i, (x, y) in zip(idx, eye_px):
            lms[i] = SimpleNamespace(x=(x + offset) / width, y=(y + 240.0) / height)
    return lms


def test_ear_from_landmarks_scales_to_pixels() -> None:
    # On a 4:3 frame, EAR from raw normalized coords would be off by 640/480; pixels give the true 1/3.
    lms = fake_landmarks(OPEN_EYE, 640, 480)
    assert ear_from_landmarks(lms, 640, 480) == pytest.approx(1 / 3)


def test_eye_indices_are_six_distinct_mesh_points() -> None:
    for eye in (RIGHT_EYE, LEFT_EYE):
        assert len(set(eye)) == 6
        assert all(0 <= i < 468 for i in eye)
    assert not set(RIGHT_EYE) & set(LEFT_EYE)


def test_fps_meter_steady_10hz() -> None:
    meter = FpsMeter(window_s=2.0)
    fps = 0.0
    for k in range(31):
        fps = meter.tick(k * 0.1)
    assert fps == pytest.approx(10.0)


def test_fps_meter_first_tick_is_zero() -> None:
    assert FpsMeter().tick(5.0) == 0.0


# ---------------------------------------------------------------- C2 head pitch

W, H = 640, 480


def posed_landmarks(pitch_deg: float, yaw_deg: float = 0.0, distance_mm: float = 1500.0) -> list[SimpleNamespace]:
    """Project the head model, turned by pitch (about camera x, + = chin down) then yaw, into landmarks."""
    p, y = math.radians(pitch_deg), math.radians(yaw_deg)
    rot_x = np.array([[1, 0, 0], [0, math.cos(p), -math.sin(p)], [0, math.sin(p), math.cos(p)]])
    rot_y = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
    rvec, _ = cv2.Rodrigues(rot_y @ rot_x)
    pts, _ = cv2.projectPoints(POSE_MODEL_MM, rvec, np.array([0.0, 0.0, distance_mm]), camera_matrix(W, H), None)
    lms = [SimpleNamespace(x=0.5, y=0.5) for _ in range(478)]
    for i, (u, v) in zip(POSE_LANDMARKS, pts.reshape(-1, 2)):
        lms[i] = SimpleNamespace(x=u / W, y=v / H)
    return lms


@pytest.mark.parametrize("pitch", [0.0, 10.0, 25.0, 40.0, -15.0])
def test_head_pitch_recovers_the_posed_pitch(pitch: float) -> None:
    assert head_pitch_deg(posed_landmarks(pitch), W, H) == pytest.approx(pitch, abs=1.0)


def test_head_pitch_ignores_turning_the_head_sideways() -> None:
    assert head_pitch_deg(posed_landmarks(20.0, yaw_deg=25.0), W, H) == pytest.approx(20.0, abs=1.0)


def test_positive_pitch_is_chin_down() -> None:
    # Looking down tips the nose toward the mouth in the image: the nose-to-mouth gap shrinks.
    def nose_to_mouth_px(lms: list[SimpleNamespace]) -> float:
        return (lms[61].y - lms[1].y) * H

    level, down = posed_landmarks(0.0), posed_landmarks(20.0)
    assert nose_to_mouth_px(down) < nose_to_mouth_px(level)
    assert head_pitch_deg(down, W, H) > 0


def test_head_pitch_indices_are_distinct_mesh_points() -> None:
    assert len(set(POSE_LANDMARKS)) == 6
    assert all(0 <= i < 468 for i in POSE_LANDMARKS)


# ---------------------------------------------------------------- C2 closed-eye bands

EAR_OPEN = 0.30


@pytest.mark.parametrize(
    ("ear_ratio", "rel_pitch", "closed"),
    [
        (0.20, 0.0, True),  # looking straight: < 0.25x is closed
        (0.30, 0.0, False),
        (0.59, 0.0, False),  # a glance at a phone with the head level (p10 on the Pi camera) is open
        (0.20, -10.0, True),  # head up uses the straight band
        (0.26, 14.9, False),  # lowered lids with the head still under 15 deg are open (Pi desk p05 0.28x)
        (0.26, 15.0, False),  # reading band starts at 15 deg: 0.26x (measured reading EAR) is open there
        (0.10, 15.0, True),
        (0.20, 25.0, False),  # reading-down p10 on the C2 clip
        (0.05, 32.0, True),  # closed eyes (measured 0.05x) still count in the reading band
        (0.20, 40.0, False),  # above 32 deg keeps the reading-band ratio
        (0.05, 40.0, True),
    ],
)
def test_eye_closed_threshold_follows_pitch_band(ear_ratio: float, rel_pitch: float, closed: bool) -> None:
    assert eye_closed(ear_ratio * EAR_OPEN, rel_pitch, EAR_OPEN) is closed


# ---------------------------------------------------------------- C2 DrowsinessTracker

FPS = 10.0
NEUTRAL = 5.0  # raw pitch while looking straight (includes the camera's tilt)


def feed(tracker: DrowsinessTracker, t0: float, seconds: float, reading):
    """Feed FPS frames per second from t0; reading is (ear, pitch), None, or a function of t."""
    out = []
    for k in range(round(seconds * FPS)):
        t = t0 + k / FPS
        out.append((t, tracker.update(t, reading(t) if callable(reading) else reading)))
    return out


def calibrated(window_s: float = PERCLOS_WINDOW_S) -> tuple[DrowsinessTracker, float]:
    """A tracker calibrated on EAR_OPEN / NEUTRAL, and the time of the next frame."""
    tracker = DrowsinessTracker(window_s)
    feed(tracker, 0.0, CALIBRATE_S + 1 / FPS, (EAR_OPEN, NEUTRAL))
    assert tracker.calibration is not None
    return tracker, CALIBRATE_S + 1 / FPS


def test_calibration_takes_medians_of_the_first_5_s_of_face_frames() -> None:
    tracker = DrowsinessTracker(PERCLOS_WINDOW_S)
    feed(tracker, 0.0, 2.0, None)  # no face yet: calibration has not started
    # Eyes open with one blink per second, so the median ignores blinks.
    out = feed(tracker, 2.0, CALIBRATE_S, lambda t: (0.05 if round(t * FPS) % 10 == 0 else EAR_OPEN, NEUTRAL))
    assert tracker.calibration is None
    assert all(d.drowsy_int == 0 and d.perclos == 0.0 for _, d in out)
    tracker.update(2.0 + CALIBRATE_S, (EAR_OPEN, NEUTRAL))
    assert tracker.calibration == Calibration(ear_open=pytest.approx(EAR_OPEN), pitch_neutral=pytest.approx(NEUTRAL))


@pytest.mark.parametrize("window_s", [PERCLOS_WINDOW_S, PERCLOS_WINDOW_S_DEMO])
def test_eyes_closed_fires_once_the_window_is_full(window_s: float) -> None:
    tracker, t0 = calibrated(window_s)
    out = feed(tracker, t0, window_s + 2.0, (0.1 * EAR_OPEN, NEUTRAL))
    fired = [t for t, d in out if d.drowsy_int]
    assert fired, "eyes closed for a whole window must be drowsy"
    # Not before the window has filled after calibration ended (t0 - 1 frame).
    assert fired[0] >= t0 - 1 / FPS + window_s - 1e-9
    # Until then PERCLOS reads 0.0 (not yet known), never a partial-window 1.0.
    assert all(d.perclos == 0.0 for t, d in out if t < fired[0])
    assert out[-1][1].perclos == pytest.approx(1.0)
    assert not any(d.head_drop for _, d in out)


def test_one_long_blink_right_after_calibration_is_not_drowsy() -> None:
    tracker, t0 = calibrated(PERCLOS_WINDOW_S_DEMO)
    blink = feed(tracker, t0, 0.5, (0.1 * EAR_OPEN, NEUTRAL))
    rest = feed(tracker, t0 + 0.5, PERCLOS_WINDOW_S_DEMO + 5.0, (EAR_OPEN, NEUTRAL))
    assert not any(d.drowsy_int for _, d in blink + rest)


def test_normal_blinking_is_not_drowsy() -> None:
    tracker, t0 = calibrated(PERCLOS_WINDOW_S_DEMO)
    # 0.2 s blink every 3 s (20 per minute): PERCLOS stays near 0.07.
    out = feed(tracker, t0, 30.0, lambda t: (0.1 * EAR_OPEN if (t - t0) % 3.0 < 0.2 else EAR_OPEN, NEUTRAL))
    assert max(d.perclos for _, d in out) < 0.30
    assert not any(d.drowsy_int for _, d in out)


@pytest.mark.parametrize("window_s", [PERCLOS_WINDOW_S, PERCLOS_WINDOW_S_DEMO])
def test_reading_down_with_lowered_lids_is_not_drowsy(window_s: float) -> None:
    tracker, t0 = calibrated(window_s)
    # Head 25 deg down, lids at 0.26x open (the C2 reading clip): closed under the straight band, open here.
    out = feed(tracker, t0, 30.0, (0.26 * EAR_OPEN, NEUTRAL + 25.0))
    assert all(d.perclos == 0.0 and d.drowsy_int == 0 for _, d in out)


def test_no_face_frames_do_not_count_as_closed_eyes() -> None:
    tracker, t0 = calibrated(PERCLOS_WINDOW_S_DEMO)
    out = feed(tracker, t0, PERCLOS_WINDOW_S_DEMO + 5.0, lambda t: None if round(t * FPS) % 2 else (EAR_OPEN, NEUTRAL))
    assert all(d.perclos == 0.0 and d.drowsy_int == 0 for _, d in out)


def test_perclos_is_not_trusted_when_most_frames_have_no_face() -> None:
    tracker, t0 = calibrated(PERCLOS_WINDOW_S_DEMO)
    # 1 closed face frame in 4: every face frame is closed, but 75% of the window has no face.
    out = feed(tracker, t0, PERCLOS_WINDOW_S_DEMO + 5.0,
               lambda t: (0.1 * EAR_OPEN, NEUTRAL) if round(t * FPS) % 4 == 0 else None)
    assert not any(d.perclos or d.drowsy_int for _, d in out)


def head_drop_reading(t: float) -> tuple[float, float]:
    return (0.05 * EAR_OPEN, NEUTRAL + 40.0)


def test_head_drop_fires_after_3_s_even_with_a_long_window() -> None:
    tracker, t0 = calibrated(PERCLOS_WINDOW_S)
    out = feed(tracker, t0, HEAD_DROP_S + 1.0, head_drop_reading)
    first = next(t for t, d in out if d.head_drop)
    assert HEAD_DROP_S - 1e-9 <= first - t0 <= HEAD_DROP_S + 1 / FPS + 1e-9
    assert all(d.drowsy_int == 1 for t, d in out if t >= first)
    assert not any(d.drowsy_int for t, d in out if t < first)


def test_head_drop_needs_low_ear() -> None:
    tracker, t0 = calibrated(PERCLOS_WINDOW_S)
    out = feed(tracker, t0, 10.0, (0.7 * EAR_OPEN, NEUTRAL + 40.0))  # head down, eyes open
    assert not any(d.head_drop or d.drowsy_int for _, d in out)


@pytest.mark.parametrize("gap", [(EAR_OPEN, NEUTRAL + 40.0), (0.05 * EAR_OPEN, NEUTRAL + 30.0), None])
def test_head_drop_timer_restarts_when_the_condition_breaks(gap) -> None:
    tracker, t0 = calibrated(PERCLOS_WINDOW_S)
    before = feed(tracker, t0, 2.5, head_drop_reading)
    tracker.update(t0 + 2.5, gap)  # eyes open, head only 30 deg down, or no face
    after = feed(tracker, t0 + 2.6, 2.5, head_drop_reading)
    assert not any(d.head_drop for _, d in before + after)


# ---------------------------------------------------------------- C2 gaps, bad landmarks, check CLI


@pytest.mark.parametrize("window_s", [PERCLOS_WINDOW_S, PERCLOS_WINDOW_S_DEMO])
def test_a_frame_gap_restarts_the_perclos_window(window_s: float) -> None:
    tracker, t0 = calibrated(window_s)
    feed(tracker, t0, 30.0, (EAR_OPEN, NEUTRAL))
    t_back = t0 + 30.0 + window_s + 1.0  # the camera or loop stalled: no frames at all
    out = feed(tracker, t_back, 0.3, (0.1 * EAR_OPEN, NEUTRAL))  # the first frames back are a blink
    out += feed(tracker, t_back + 0.3, window_s + 1.0, (EAR_OPEN, NEUTRAL))
    assert not any(d.drowsy_int for _, d in out)
    assert all(d.perclos == 0.0 for t, d in out if t < t_back + window_s - 1e-9)


def test_a_face_glimpse_before_a_gap_does_not_seed_calibration() -> None:
    tracker = DrowsinessTracker(PERCLOS_WINDOW_S)
    tracker.update(0.0, (0.08, NEUTRAL + 15.0))  # someone walks past, looking down
    feed(tracker, 1 / FPS, 60.0, None)  # empty desk
    feed(tracker, 60.0, CALIBRATE_S - 0.5, (EAR_OPEN, NEUTRAL))  # the student sits down
    assert tracker.calibration is None
    feed(tracker, 60.0 + CALIBRATE_S - 0.5, 1.0, (EAR_OPEN, NEUTRAL))
    assert tracker.calibration == Calibration(ear_open=pytest.approx(EAR_OPEN), pitch_neutral=pytest.approx(NEUTRAL))


def test_short_face_dropouts_do_not_restart_calibration() -> None:
    tracker = DrowsinessTracker(PERCLOS_WINDOW_S)
    feed(tracker, 0.0, CALIBRATE_S + 0.2, lambda t: None if round(t * FPS) % 10 == 5 else (EAR_OPEN, NEUTRAL))
    assert tracker.calibration is not None


def test_head_pitch_is_none_for_degenerate_or_nan_landmarks() -> None:
    one_point = [SimpleNamespace(x=0.5, y=0.5) for _ in range(478)]
    assert head_pitch_deg(one_point, W, H) is None
    nan = posed_landmarks(0.0)
    nan[1] = SimpleNamespace(x=float("nan"), y=0.5)
    assert head_pitch_deg(nan, W, H) is None


# ---------------------------------------------------------------- C2 recalibrate (Calibrate, topic C3)


class PosedFaceMesh:
    """Stands in for FaceMesh: every frame shows the head model at `pitch`."""

    def __init__(self) -> None:
        self.pitch = 0.0

    def detect(self, frame: np.ndarray, ts_ms: int = 0) -> list[SimpleNamespace]:
        return posed_landmarks(self.pitch)

    def close(self) -> None:
        pass


def test_recalibrate_replaces_a_baseline_taken_while_reading_down() -> None:
    mesh = PosedFaceMesh()
    pipe = vision.VisionPipeline(face_mesh=mesh, demo=False)
    frame = np.zeros((H, W, 3), np.uint8)
    mesh.pitch = 20.0  # the first face after boot is reading down
    for k in range(80):  # 8 s at 10 fps
        pipe.process(frame, k * 100)
    assert pipe.calibration is not None
    assert pipe.calibration.pitch_neutral == pytest.approx(20.0, abs=1.0)

    pipe.recalibrate()  # the user sits upright and presses Calibrate
    assert pipe.calibration is None
    mesh.pitch = 0.0
    states = [pipe.process(frame, 8000 + k * 100)[0] for k in range(60)]
    assert pipe.calibration is not None
    assert pipe.calibration.pitch_neutral == pytest.approx(0.0, abs=1.0)
    assert all(s.drowsy_int == 0 and s.perclos == 0.0 for s in states)


def test_face_without_a_head_pose_is_reported_as_no_face() -> None:
    # read_clip and the published state key on face_found, so it must match what the tracker saw.
    class NanPoseMesh(PosedFaceMesh):
        def detect(self, frame: np.ndarray, ts_ms: int = 0) -> list[SimpleNamespace]:
            landmarks = posed_landmarks(0.0)
            landmarks[1] = SimpleNamespace(x=float("nan"), y=0.5)  # solvePnP gives no pitch
            return landmarks

    state, _ = vision.VisionPipeline(face_mesh=NanPoseMesh()).process(np.zeros((H, W, 3), np.uint8), 0)
    assert (state.face_found, state.ear, state.head_pitch_deg) == (False, None, None)


def test_the_calibrate_topic_is_the_same_in_the_plan_gateway_and_backend() -> None:
    import topics

    repo = Path(__file__).resolve().parents[2]
    backend = (repo / "server" / "backend" / "app" / "topics.py").read_text("utf-8")
    plan = (repo / "docs" / "plan.md").read_text("utf-8")
    assert topics.CALIBRATE == "desk/vision/calibrate"
    assert f'CALIBRATE = "{topics.CALIBRATE}"' in backend
    assert f"| C3 | `{topics.CALIBRATE}` | backend | RPi |" in plan


def clip_readings(action_s: float, reading: tuple[float, float]) -> list:
    """Readings shaped like a `record` clip at 15 fps: CLIP_STRAIGHT_S looking straight, then the action."""
    n = round(CLIP_STRAIGHT_S * 15)
    out = [(k / 15, (EAR_OPEN, NEUTRAL)) for k in range(n)]
    return out + [((n + k) / 15, reading) for k in range(round(action_s * 15))]


@pytest.mark.parametrize("window_s", [PERCLOS_WINDOW_S, PERCLOS_WINDOW_S_DEMO])
def test_a_clip_too_short_to_fill_the_window_is_invalid(window_s: float) -> None:
    closed = (0.05 * EAR_OPEN, NEUTRAL)
    short = score_clip(clip_readings(6.0, closed), window_s)
    assert short.invalid is not None and short.drowsy_int == 0
    full = score_clip(clip_readings(CLIP_ACTION_S, closed), window_s)
    assert full.invalid is None and full.drowsy_int == 1


class FakeCamera:
    """Grey frames; every read advances the shared fake clock by 1/15 s."""

    def __init__(self, clock: list[float]) -> None:
        self.clock = clock

    def read(self) -> tuple[bool, np.ndarray]:
        self.clock[0] += 1 / 15
        return True, np.full((120, 160, 3), 128, np.uint8)

    def release(self) -> None:
        pass


def frame_count(path: Path) -> int:
    cap = cv2.VideoCapture(str(path))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()
    return n


def fake_recording(monkeypatch: pytest.MonkeyPatch) -> None:
    """`record` against FakeCamera and a fake clock, with no beeps."""
    clock = [0.0]
    monkeypatch.setattr(vision, "open_source", lambda source: FakeCamera(clock))
    monkeypatch.setattr(vision, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(vision, "_beep", lambda: None)
    monkeypatch.setattr(vision.cv2, "destroyAllWindows", lambda: None)


def record_args(clip: Path, show: bool) -> argparse.Namespace:
    return argparse.Namespace(action="reading", out=str(clip), fps=15.0, prep=1.0, source="0", show=show)


def test_record_without_show_never_opens_a_window(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                                                   capsys: pytest.CaptureFixture[str]) -> None:
    fake_recording(monkeypatch)

    def no_window(frame, text=""):
        raise AssertionError("record opened a preview window without --show (fails on a headless Pi)")

    monkeypatch.setattr(vision, "_show", no_window)
    clip = tmp_path / "reading.mp4"
    assert vision.cmd_record(record_args(clip, show=False)) == 0
    assert abs(frame_count(clip) - (CLIP_STRAIGHT_S + CLIP_ACTION_S) * 15) <= 1
    out = capsys.readouterr().out
    assert "LOOK STRAIGHT" in out and "beep: READ" in out  # the prompts reach the terminal instead


def test_record_aborted_with_q_keeps_the_previous_take(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake_recording(monkeypatch)
    clip = tmp_path / "reading.mp4"
    args = record_args(clip, show=True)

    monkeypatch.setattr(vision, "_show", lambda frame, text="": True)
    assert vision.cmd_record(args) == 0
    full = frame_count(clip)
    assert abs(full - (CLIP_STRAIGHT_S + CLIP_ACTION_S) * 15) <= 1

    shows = iter(range(1000))
    monkeypatch.setattr(vision, "_show", lambda frame, text="": next(shows) < 90)  # q about 5 s in
    assert vision.cmd_record(args) == 1
    assert frame_count(clip) == full
    assert list(tmp_path.iterdir()) == [clip]  # the partial take was not left behind


# ---------------------------------------------------------------- C3 YOLO decode


def test_letterbox_scales_pads_and_converts_to_rgb_chw() -> None:
    frame = np.zeros((480, 640, 3), np.uint8)
    frame[:, :, 0] = 255  # pure blue in BGR
    blob, scale, pad = letterbox(frame, 320)
    assert blob.shape == (3, 320, 320) and blob.dtype == np.float32 and blob.flags.c_contiguous
    assert scale == pytest.approx(0.5) and pad == (0, 40)
    grey = LETTERBOX_FILL / 255
    assert blob[:, :40].min() == blob[:, :40].max() == pytest.approx(grey)  # top band
    assert blob[:, 280:].min() == blob[:, 280:].max() == pytest.approx(grey)  # bottom band
    assert blob[2, 40:280].min() == pytest.approx(1.0)  # blue lands in the RGB blue channel
    assert blob[0, 40:280].max() == blob[1, 40:280].max() == 0.0


def yolo_output(*candidates: tuple[tuple[float, float, float, float], dict[int, float]]) -> np.ndarray:
    """A (4 + 80, N) YOLO output: each candidate is (cx, cy, w, h) in input pixels and {class: score}."""
    out = np.zeros((4 + COCO_CLASSES, len(candidates)), np.float32)
    for i, (box, scores) in enumerate(candidates):
        out[:4, i] = box
        for cls, score in scores.items():
            out[4 + cls, i] = score
    return out


PHONE = 67


def test_decode_best_takes_the_top_phone_score_and_maps_its_box_to_the_frame() -> None:
    out = yolo_output(
        ((100, 100, 50, 50), {0: 0.95}),  # a person: higher score, other class
        ((160, 160, 40, 80), {PHONE: 0.70}),
        ((200, 150, 30, 30), {PHONE: 0.40, 65: 0.90}),  # remote scores higher here, phone still 0.40
    )
    hit = decode_best(out, PHONE, scale=0.5, pad=(0, 40), frame_hw=(480, 640))
    assert hit.conf == pytest.approx(0.70)
    # input box x 140..180, y 120..200 -> minus pad (0, 40) -> divided by 0.5
    assert hit.box == (280, 160, 360, 320)


def test_decode_best_clips_the_box_to_the_frame() -> None:
    # input x -20..40, y 30..70 -> frame x -40..80, y -20..60 -> clipped at 0
    out = yolo_output(((10, 50, 60, 40), {PHONE: 0.8}))
    assert decode_best(out, PHONE, 0.5, (0, 40), (480, 640)).box == (0, 0, 80, 60)


def test_decode_best_rejects_an_output_that_is_not_a_yolo_coco_export() -> None:
    with pytest.raises(ValueError):
        decode_best(np.zeros((2100, 84), np.float32), PHONE, 0.5, (0, 40), (480, 640))


# ---------------------------------------------------------------- C3 YOLO gate


class FakeFaceMesh:
    def detect(self, frame: np.ndarray, ts_ms: int = 0) -> None:
        return None

    def close(self) -> None:
        pass


class FakePhone:
    def __init__(self, conf: float = 0.8) -> None:
        self.conf = conf
        self.calls = 0
        self.closed = False

    def detect(self, frame: np.ndarray) -> PhoneHit:
        self.calls += 1
        return PhoneHit(conf=self.conf, box=(1, 2, 3, 4))

    def close(self) -> None:
        self.closed = True


FRAME = np.zeros((480, 640, 3), np.uint8)


def test_yolo_runs_only_while_the_phone_is_lifted() -> None:
    phone = FakePhone()
    pipe = VisionPipeline(face_mesh=FakeFaceMesh(), phone=phone)
    docked, _ = pipe.process(FRAME, 0, now=0.0)
    assert phone.calls == 0
    assert (docked.phone_conf, docked.yolo_active_int, docked.phone_box) == (0.0, 0, None)
    pipe.phone_docked = False
    lifted, _ = pipe.process(FRAME, 100, now=0.1)
    assert phone.calls == 1
    assert (lifted.phone_conf, lifted.yolo_active_int, lifted.phone_box) == (pytest.approx(0.8), 1, (1, 2, 3, 4))
    pipe.phone_docked = True
    again, _ = pipe.process(FRAME, 200, now=0.2)
    assert phone.calls == 1 and again.yolo_active_int == 0
    pipe.close()
    assert phone.closed


def test_the_ncnn_model_loads_only_when_the_phone_is_first_lifted(monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[FakePhone] = []

    def make() -> FakePhone:
        made.append(FakePhone())
        return made[-1]

    monkeypatch.setattr(vision, "PhoneDetector", make)
    pipe = VisionPipeline(face_mesh=FakeFaceMesh())
    for k in range(5):
        pipe.process(FRAME, k * 100, now=k * 0.1)
    assert made == []  # YOLO-off tools (C1, C2) never need the model
    pipe.phone_docked = False
    for k in range(5, 8):
        pipe.process(FRAME, k * 100, now=k * 0.1)
    assert len(made) == 1 and made[0].calls == 3


# ---------------------------------------------------------------- C3 check scoring


def gate_state(yolo_on: bool, conf: float = 0.0) -> vision.VisionState:
    return vision.VisionState(ear=0.0, head_pitch_deg=0.0, perclos=0.0, drowsy_int=0, phone_conf=conf,
                              yolo_active_int=int(yolo_on), fps=0.0)


def phone_run(docked_s: float, lifted_conf: list[float], lifted_s: float) -> PhoneRun:
    """15 fps docked for docked_s, then the lifted confs spread evenly over lifted_s."""
    run = PhoneRun()
    t = 0.0
    for _ in range(round(docked_s * 15) + 1):  # + 1: the first frame only starts the clock
        run.add(t, gate_state(False))
        t += 1 / 15
    t -= 1 / 15
    for conf in lifted_conf:
        t += lifted_s / len(lifted_conf)
        run.add(t, gate_state(True, conf))
    return run


def test_phone_run_times_each_gate_state_and_skips_the_warm_up_frame() -> None:
    run = phone_run(12.0, [0.9] * 60, 12.0)
    assert run.docked.frames == 180 and run.docked.fps == pytest.approx(15.0)
    assert run.lifted.frames == 60 and run.lifted.fps == pytest.approx(5.0)
    assert run.invalid is None


def test_check_frames_are_spread_over_the_lifted_time() -> None:
    conf = [k / 100 for k in range(100)]  # conf encodes the frame index
    run = phone_run(12.0, conf, 12.0)
    assert run.check_conf == pytest.approx([0.05, 0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 0.95])


@pytest.mark.parametrize("good", [10, 8, 7])
def test_check_counts_frames_strictly_above_0_60(good: int) -> None:
    picks = [0.9] * good + [0.60] * (PHONE_CHECK_FRAMES - good)  # exactly 0.60 is not > 0.60
    run = phone_run(12.0, [c for c in picks for _ in range(3)], 12.0)
    assert run.hits == good
    verdict, _ = vision._phone_report(run, "0", (640, 480), "fake")
    assert verdict == ("PASS" if good >= PHONE_CHECK_MIN_HITS else "FAIL")


@pytest.mark.parametrize(("docked_s", "lifted_s"), [(5.0, 12.0), (12.0, 5.0)])
def test_a_run_shorter_than_10_s_in_either_state_is_invalid(docked_s: float, lifted_s: float) -> None:
    run = phone_run(docked_s, [0.9] * 30, lifted_s)
    assert run.invalid is not None
    verdict, _ = vision._phone_report(run, "0", (640, 480), "fake")
    assert verdict == "INVALID"


def test_too_few_lifted_frames_is_invalid_not_a_fail() -> None:
    run = phone_run(12.0, [0.9] * 8, 12.0)  # 12 s lifted at 0.7 fps: not enough frames for 10 picks
    assert run.invalid is not None and "8 lifted frames" in run.invalid
    verdict, _ = vision._phone_report(run, "0", (640, 480), "fake")
    assert verdict == "INVALID"


def write_metadata(folder: Path, imgsz_lines: str) -> Path:
    folder.mkdir()
    (folder / "metadata.yaml").write_text(f"task: detect\nbatch: 1\nimgsz:\n{imgsz_lines}names:\n  0: person\n",
                                          encoding="utf-8")
    return folder


def test_export_imgsz_reads_the_size_ultralytics_wrote(tmp_path: Path) -> None:
    assert vision.export_imgsz(write_metadata(tmp_path / "m", "- 640\n- 640\n")) == 640


@pytest.mark.parametrize("imgsz_lines", ["- 640\n- 480\n", "- 320\n", ""])
def test_export_imgsz_rejects_a_missing_or_non_square_size(tmp_path: Path, imgsz_lines: str) -> None:
    with pytest.raises(ValueError):
        vision.export_imgsz(write_metadata(tmp_path / "m", imgsz_lines))


class ScriptedKeys:
    """Stands in for _stdin_lines(): each (time, line) becomes readable once the fake clock reaches it."""

    def __init__(self, clock: list[float], script: list[tuple[float, str]]) -> None:
        self.clock = clock
        self.script = list(script)

    def empty(self) -> bool:
        return not (self.script and self.script[0][0] <= self.clock[0])

    def get_nowait(self) -> str:
        return self.script.pop(0)[1]


class FakeWebcam(FakeCamera):
    """FakeCamera that can also end the run with Ctrl+C at a given time."""

    def __init__(self, clock: list[float], interrupt_at: float | None = None) -> None:
        super().__init__(clock)
        self.interrupt_at = interrupt_at

    def read(self) -> tuple[bool, np.ndarray]:
        if self.interrupt_at is not None and self.clock[0] >= self.interrupt_at:
            raise KeyboardInterrupt
        return super().read()

    def get(self, prop: int) -> float:
        return 0.0  # like PicamCapture: no video position, so live sources must use the wall clock


class VideoModeMesh(FakeFaceMesh):
    """Raises like MediaPipe's VIDEO mode when a frame timestamp does not increase."""

    def __init__(self) -> None:
        self.last_ts = -1

    def detect(self, frame: np.ndarray, ts_ms: int = 0) -> None:
        if ts_ms <= self.last_ts:
            raise ValueError(f"Input timestamp must be monotonically increasing: {ts_ms} after {self.last_ts}")
        self.last_ts = ts_ms
        return None


@pytest.mark.parametrize("source", ["0", "picam"])
@pytest.mark.parametrize("end", ["q", "ctrl-c"])
def test_cmd_phone_enter_toggles_the_gate_and_q_or_ctrl_c_prints_the_verdict(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], end: str, source: str) -> None:
    clock = [0.0]
    script = [(12.0, ""), (24.0, "q")] if end == "q" else [(12.0, "")]
    phone = FakePhone(conf=0.9)
    phone.label = "fake imgsz=320"
    monkeypatch.setattr(vision, "open_source",
                        lambda source: FakeWebcam(clock, interrupt_at=24.0 if end == "ctrl-c" else None))
    monkeypatch.setattr(vision, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(vision, "_stdin_lines", lambda: ScriptedKeys(clock, script))
    monkeypatch.setattr(vision, "PhoneDetector", lambda: phone)
    monkeypatch.setattr(vision, "FaceMesh", lambda video=True: VideoModeMesh())
    monkeypatch.setattr(vision.cv2, "destroyAllWindows", lambda: None)

    code = vision.cmd_phone(argparse.Namespace(source=source, show=False, web=None))

    out = capsys.readouterr().out.splitlines()
    assert code == 0 and out[-1].endswith(f"-> PASS (>= {PHONE_CHECK_MIN_HITS}/{PHONE_CHECK_FRAMES}; "
                                          "fps counts for E4 only on the Pi)")
    assert "gate: LIFTED (YOLO on)" in out
    assert "model=fake imgsz=320" in out[-1]
    # 15 fps fake camera: about 12 s docked and 12 s lifted; YOLO ran only on the lifted frames.
    assert abs(phone.calls - 12 * 15) <= 2
    assert phone.closed


class FakePreview:
    """Stands in for webpreview.WebPreview: records what a check publishes. stop_after=n presses the page's
    Stop button (puts "q" on the command queue) after n published frames."""

    def __init__(self, port: int, commands: queue.Queue, page: str, stop_after: int | None = None) -> None:
        self.commands, self.page, self.stop_after = commands, page, stop_after
        self.statuses: list[dict] = []
        self.closed = False
        self.linger_s: float | None = None  # how long the page kept serving after the check ended

    def urls(self) -> list[str]:
        return ["http://fake:8080/"]

    def publish(self, frame: np.ndarray, status: dict) -> None:
        self.statuses.append(status)
        if len(self.statuses) == self.stop_after:
            self.commands.put("q")

    def close(self, linger_s: float = 0.0) -> None:
        self.closed, self.linger_s = True, linger_s


def record_previews(monkeypatch: pytest.MonkeyPatch, stop_after: int | None = None) -> list[FakePreview]:
    """Replace webpreview.WebPreview with FakePreview; the list collects each page a check opens."""
    import webpreview

    previews: list[FakePreview] = []
    monkeypatch.setattr(webpreview, "WebPreview", lambda port, commands, page: previews.append(
        FakePreview(port, commands, page, stop_after)) or previews[-1])
    return previews


class FailingMesh(VideoModeMesh):
    """A face mesh that raises on its 5th frame, standing in for any error in the middle of a check."""

    def __init__(self) -> None:
        super().__init__()
        self.frames = 0

    def detect(self, frame: np.ndarray, ts_ms: int = 0) -> None:
        self.frames += 1
        if self.frames == 5:
            raise RuntimeError("camera glitch")
        return super().detect(frame, ts_ms)


def test_cmd_phone_web_publishes_live_status_and_the_final_verdict(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    clock = [0.0]
    previews = record_previews(monkeypatch)
    monkeypatch.setattr(vision, "open_source", lambda source: FakeWebcam(clock))
    monkeypatch.setattr(vision, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(vision, "_stdin_lines", lambda: ScriptedKeys(clock, [(12.0, ""), (24.0, "q")]))
    phone = FakePhone(conf=0.9)
    phone.label = "fake imgsz=320"
    monkeypatch.setattr(vision, "PhoneDetector", lambda: phone)
    monkeypatch.setattr(vision, "FaceMesh", lambda video=True: VideoModeMesh())
    monkeypatch.setattr(vision.cv2, "destroyAllWindows", lambda: None)

    code = vision.cmd_phone(argparse.Namespace(source="picam", show=False, web=8080))

    (preview,) = previews
    assert code == 0 and preview.closed and preview.page == "phone"
    assert preview.linger_s > 0  # the page keeps serving a moment, so an open tab can show the verdict
    gates = [s["gate"] for s in preview.statuses]
    assert gates[0] == "docked" and gates[-1] == "lifted"
    assert any(s["verdict"] == "INVALID" for s in preview.statuses[:20])  # too short yet early in the run
    final = preview.statuses[-1]
    assert final["ended"] and final["verdict"] == "PASS" and final["report"].endswith("| web preview on")
    out = capsys.readouterr().out.splitlines()
    assert "http://fake:8080/" in out[1] and out[-1] == final["report"]


def test_cmd_phone_web_closes_the_page_at_once_when_the_check_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [0.0]
    previews = record_previews(monkeypatch)
    monkeypatch.setattr(vision, "open_source", lambda source: FakeWebcam(clock))
    monkeypatch.setattr(vision, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(vision, "_stdin_lines", lambda: ScriptedKeys(clock, []))
    monkeypatch.setattr(vision, "PhoneDetector", lambda: FakePhone())
    monkeypatch.setattr(vision, "FaceMesh", lambda video=True: FailingMesh())
    monkeypatch.setattr(vision.cv2, "destroyAllWindows", lambda: None)

    with pytest.raises(RuntimeError, match="camera glitch"):
        vision.cmd_phone(argparse.Namespace(source="picam", show=False, web=8080))

    (preview,) = previews
    assert preview.closed and preview.linger_s == 0.0


def test_cmd_phone_web_on_a_busy_port_stops_before_the_camera_opens(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    opened: list[str] = []
    monkeypatch.setattr(vision, "open_source", lambda source: opened.append(source))
    monkeypatch.setattr(vision, "PhoneDetector", lambda: FakePhone())
    monkeypatch.setattr(vision, "FaceMesh", lambda video=True: VideoModeMesh())
    monkeypatch.setattr(vision, "_stdin_lines", lambda: ScriptedKeys([0.0], []))
    with socket.socket() as busy:
        busy.bind(("0.0.0.0", 0))
        busy.listen()
        port = busy.getsockname()[1]
        with pytest.raises(SystemExit, match=f"port {port}"):
            vision.cmd_phone(argparse.Namespace(source="picam", show=False, web=port))
    assert opened == []


@pytest.mark.skipif(not (Path(vision.CONFIG.yolo_model_dir) / "model.ncnn.bin").is_file(),
                    reason="no NCNN export in CONFIG.yolo_model_dir")
def test_the_real_ncnn_export_runs_and_sees_no_phone_in_a_grey_frame() -> None:
    detector = PhoneDetector()
    try:
        hit = detector.detect(np.full((480, 640, 3), 128, np.uint8))
    finally:
        detector.close()
    assert 0.0 <= hit.conf < vision.CONFIG.phone_conf_ambiguous
    x1, y1, x2, y2 = hit.box
    assert 0 <= x1 <= x2 <= 640 and 0 <= y1 <= y2 <= 480


# ---------------------------------------------------------------- C4 privacy crop


def test_grow_box_grows_each_side_and_clips_to_the_frame() -> None:
    assert vision.grow_box((100, 100, 200, 300), 0.15, (480, 640)) == (85, 70, 215, 330)
    assert vision.grow_box((0, 10, 50, 470), 0.25, (480, 640)) == (0, 0, 62, 480)


def test_landmark_box_spans_every_landmark_in_pixels() -> None:
    lms = [SimpleNamespace(x=0.25, y=0.5), SimpleNamespace(x=0.5, y=0.25), SimpleNamespace(x=0.375, y=0.75)]
    assert vision.landmark_box(lms, 640, 480) == (160, 120, 320, 360)


def test_redact_faces_fills_every_face_box_flat_and_leaves_the_rest() -> None:
    rng = np.random.default_rng(0)
    img = rng.integers(0, 256, (100, 120, 3), dtype=np.uint8)
    out = vision.redact_faces(img, [(10, 20, 40, 60), (100, 80, 200, 200)])  # the 2nd runs off the image
    for x1, y1, x2, y2 in ((10, 20, 40, 60), (100, 80, 120, 100)):
        region = out[y1:y2, x1:x2].reshape(-1, 3)
        assert (region == region[0]).all()  # one flat colour, no detail left
    assert (out[:20] == img[:20]).all() and (out[60:80, :100] == img[60:80, :100]).all()
    assert (vision.redact_faces(img, []) == img).all()


def test_crop_and_redact_crops_the_padded_phone_box_and_shifts_faces_into_it() -> None:
    frame = np.zeros((480, 640, 3), np.uint8)
    frame[100:200, 300:400] = 200  # a bright "face"
    out = vision.crop_and_redact(frame, (280, 120, 380, 320), [(300, 100, 400, 200)])
    assert out.shape[:2] == (260, 130)  # phone box 100 x 200 + 15% per side
    # The face box lands at x 300-265 = 35.., y 100-90 = 10..; its fill is the face's mean (200 and the 0 it covers).
    assert out[10, 35].tolist() == out[109, 129].tolist() != [0, 0, 0]
    assert out[150, 10].tolist() == [0, 0, 0]


class FakeFaceDetector:
    """Returns a face for the whole frame (640 wide) and another for the crop area, in their own pixels."""

    def __init__(self, in_frame: list | None = None, in_crop: list | None = None) -> None:
        self.in_frame = in_frame or []
        self.in_crop = in_crop or []
        self.calls = 0
        self.closed = False

    def detect(self, image: np.ndarray) -> list:
        self.calls += 1
        return list(self.in_frame if image.shape[1] == 640 else self.in_crop)

    def close(self) -> None:
        self.closed = True


def test_find_faces_takes_faces_from_the_frame_and_the_crop_area_grown_in_frame_pixels() -> None:
    det = FakeFaceDetector(in_frame=[(400, 40, 480, 120)], in_crop=[(10, 10, 50, 50)])
    faces = vision.find_faces(np.zeros((480, 640, 3), np.uint8), (100, 100, 200, 300), det)
    # crop area starts at (85, 70); grown by 25% per side
    assert faces == [(380, 20, 500, 140), (85, 70, 145, 130)]


class LandmarkMesh(FakeFaceMesh):
    """Face mesh that returns the next item of a script per frame: landmarks or None."""

    def __init__(self, script: list) -> None:
        self.script = list(script)

    def detect(self, frame: np.ndarray, ts_ms: int = 0):
        return self.script.pop(0)


# 478 landmarks inside the face box (320, 48)-(480, 240), two of them on its corners.
FACE_LMS = [SimpleNamespace(x=0.5, y=0.1), SimpleNamespace(x=0.75, y=0.5)] + \
    [SimpleNamespace(x=0.6, y=0.3) for _ in range(476)]


def crop_faces(monkeypatch: pytest.MonkeyPatch) -> list:
    """Records the faces each privacy_crop() hands to crop_and_redact."""
    seen: list = []
    real = vision.crop_and_redact

    def spy(frame, phone_box, faces):
        seen.append(list(faces))
        return real(frame, phone_box, faces)

    monkeypatch.setattr(vision, "crop_and_redact", spy)
    return seen


def test_privacy_crop_is_none_while_yolo_is_off() -> None:
    pipe = VisionPipeline(face_mesh=LandmarkMesh([FACE_LMS]), phone=FakePhone(), face_detector=FakeFaceDetector())
    pipe.process(FRAME, 0, now=0.0)
    assert pipe.privacy_crop() is None


def test_privacy_crop_is_a_jpeg_of_the_padded_phone_box_with_the_landmark_face(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = crop_faces(monkeypatch)
    phone = FakePhone(conf=0.45)
    phone.detect = lambda frame: PhoneHit(conf=0.45, box=(200, 200, 300, 400))
    det = FakeFaceDetector()
    pipe = VisionPipeline(face_mesh=LandmarkMesh([FACE_LMS]), phone=phone, face_detector=det)
    pipe.phone_docked = False
    pipe.process(FRAME, 0, now=0.0)
    jpeg = pipe.privacy_crop()
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    assert img.shape[:2] == (260, 130)
    assert seen == [[(280, 0, 520, 288)]]  # the landmark box (320, 48)-(480, 240) grown by 25%, clipped at y 0
    pipe.close()
    assert det.closed


@pytest.mark.parametrize(("gap_s", "reused"), [(0.9, True), (1.5, False)])
def test_a_frame_without_landmarks_reuses_the_face_box_for_1_s(
        monkeypatch: pytest.MonkeyPatch, gap_s: float, reused: bool) -> None:
    seen = crop_faces(monkeypatch)
    phone = FakePhone()
    phone.detect = lambda frame: PhoneHit(conf=0.45, box=(200, 200, 300, 400))
    pipe = VisionPipeline(face_mesh=LandmarkMesh([FACE_LMS, None]), phone=phone, face_detector=FakeFaceDetector())
    pipe.phone_docked = False
    pipe.process(FRAME, 0, now=0.0)
    pipe.process(FRAME, round(gap_s * 1000), now=gap_s)  # the phone now hides the face from the landmarker
    assert pipe.privacy_crop() is not None
    assert seen == [[(280, 0, 520, 288)] if reused else []]


class ScriptedFaces:
    """FaceDetector stand-in that returns the next item of a script per call, then no faces."""

    def __init__(self, script: list) -> None:
        self.script = list(script)
        self.calls = 0

    def detect(self, image: np.ndarray) -> list:
        self.calls += 1
        return self.script.pop(0) if self.script else []


def textured(h: int = 120, w: int = 100) -> np.ndarray:
    return np.random.default_rng(1).integers(0, 256, (h, w, 3), dtype=np.uint8)


def test_encode_clean_sends_a_crop_with_no_face_after_one_check() -> None:
    det = ScriptedFaces([])
    jpeg = vision.encode_clean(textured(), det)
    assert jpeg is not None and det.calls == 1
    assert cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR).shape == (120, 100, 3)


def test_encode_clean_redacts_a_face_still_found_in_the_jpeg_and_checks_again() -> None:
    det = ScriptedFaces([[(20, 30, 60, 70)]])  # a borderline face shows up only on the JPEG
    jpeg = vision.encode_clean(textured(), det)
    assert jpeg is not None and det.calls == 2
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR).astype(int)
    region = img[25:75, 15:65]  # the face grown by 25% per side, as filled before the 2nd encode
    assert region.std(axis=(0, 1)).max() < 3  # flat, apart from JPEG noise


def test_encode_clean_refuses_a_crop_that_keeps_showing_a_face() -> None:
    det = ScriptedFaces([[(20, 30, 60, 70)]] * (vision.REDACT_ROUNDS + 1))
    assert vision.encode_clean(textured(), det) is None
    assert det.calls == vision.REDACT_ROUNDS + 1


@pytest.mark.parametrize(
    ("saved", "control", "after", "verdict"),
    [
        (20, 12, [0] * 20, "PASS"),
        (20, 12, [0] * 19 + [1], "FAIL"),
        (15, 12, [0] * 15, "INVALID"),  # too few crops
        (20, 3, [0] * 20, "INVALID"),  # the redaction was hardly tested
    ],
)
def test_crop_verdict(saved: int, control: int, after: list, verdict: str) -> None:
    assert vision.crop_verdict(saved, control, after)[0] == verdict


@pytest.mark.parametrize("source", ["0", "picam"])
def test_cmd_crops_saves_20_crops_and_reads_them_back(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path, source: str) -> None:
    web = None
    clock = [0.0]
    phone = FakePhone(conf=0.45)
    phone.label = "fake imgsz=320"
    phone.detect = lambda frame: PhoneHit(conf=0.45, box=(40, 30, 80, 90))
    det = FakeFaceDetector()
    monkeypatch.setattr(vision, "open_source", lambda source: FakeWebcam(clock))
    monkeypatch.setattr(vision, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(vision, "PhoneDetector", lambda: phone)
    monkeypatch.setattr(vision, "FaceDetector", lambda min_conf=0.2: det)
    monkeypatch.setattr(vision, "FaceMesh", lambda video=True: VideoModeMesh())
    monkeypatch.setattr(vision.cv2, "destroyAllWindows", lambda: None)

    args = argparse.Namespace(source=source, show=False, out=str(tmp_path), prep=1.0, timeout=60.0, web=web)
    code = vision.cmd_crops(args)

    assert sorted(p.name for p in tmp_path.iterdir()) == [f"crop_{k:02d}.jpg" for k in range(20)]
    last = capsys.readouterr().out.splitlines()[-1]
    # The fake detector finds no face anywhere, so the control is 0/20 and the run is invalid.
    assert code == 1 and "saved 20/20" in last and "-> INVALID" in last
    assert det.closed


class TexturedWebcam(FakeWebcam):
    """FakeWebcam with a noisy frame: a stand-in "face" that the content-based fakes below can see."""

    def read(self) -> tuple[bool, np.ndarray]:
        ok, _ = super().read()
        return ok, np.random.default_rng(2).integers(0, 256, (120, 160, 3), dtype=np.uint8)


class TextureFaces:
    """Finds one face covering the whole image when it has detail (std > 20), none in a flat or filled one.
    always=True finds it even in a flat image, so the gate can never clean the crop."""

    def __init__(self, always: bool = False, never: bool = False) -> None:
        self.always, self.never = always, never
        self.closed = False

    def detect(self, image: np.ndarray) -> list:
        h, w = image.shape[:2]
        found = self.always or (not self.never and image.std() > 20)
        return [(0, 0, w, h)] if found else []

    def close(self) -> None:
        self.closed = True


def run_cmd_crops(monkeypatch, capsys, tmp_path, redact: TextureFaces, interrupt_at: float | None = None,
                  timeout: float = 60.0, web: int | None = None, mesh=FakeFaceMesh) -> tuple[int, str]:
    clock = [0.0]
    phone = FakePhone(conf=0.45)
    phone.label = "fake imgsz=320"
    phone.detect = lambda frame: PhoneHit(conf=0.45, box=(40, 30, 80, 90))
    check = TextureFaces()
    monkeypatch.setattr(vision, "open_source", lambda source: TexturedWebcam(clock, interrupt_at=interrupt_at))
    monkeypatch.setattr(vision, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(vision, "PhoneDetector", lambda: phone)
    monkeypatch.setattr(vision, "FaceDetector",
                        lambda min_conf=vision.FACE_REDACT_MIN_CONF: check if min_conf == vision.FACE_CHECK_MIN_CONF
                        else redact)
    monkeypatch.setattr(vision, "FaceMesh", lambda video=True: mesh())
    monkeypatch.setattr(vision.cv2, "destroyAllWindows", lambda: None)
    args = argparse.Namespace(source="0", show=False, out=str(tmp_path), prep=1.0, timeout=timeout, web=web)
    code = vision.cmd_crops(args)
    assert redact.closed and check.closed
    return code, capsys.readouterr().out.splitlines()[-1]


def test_cmd_crops_web_shows_the_counts_and_its_stop_button_ends_the_run(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    previews = record_previews(monkeypatch, stop_after=45)

    code, last = run_cmd_crops(monkeypatch, capsys, tmp_path, TextureFaces(), web=8080)

    (preview,) = previews
    assert preview.page == "crops" and preview.closed and preview.linger_s > 0
    live, final = preview.statuses[:-1], preview.statuses[-1]
    assert len(live) == 45  # 3 s at 15 fps, then Stop ends the run before the next frame
    assert live[0]["saved"] == 0 and live[0]["elapsed"] < live[0]["prep"]
    assert not any(s["ended"] for s in live)
    # One crop every 0.5 s once the 1 s prep is over: about 4 in 3 s, far from 20, so the run is invalid.
    assert 3 <= final["saved"] <= 5 and final["ended"] and final["verdict"] == "INVALID"
    assert last == final["report"] and last.endswith("| web preview on")
    assert code == 1


def test_cmd_crops_web_closes_the_page_at_once_when_the_check_fails(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    previews = record_previews(monkeypatch)

    with pytest.raises(RuntimeError, match="camera glitch"):
        run_cmd_crops(monkeypatch, capsys, tmp_path, TextureFaces(), web=8080, mesh=FailingMesh)

    (preview,) = previews
    assert preview.closed and preview.linger_s == 0.0
    assert list(tmp_path.iterdir()) == []  # the error came before the 1 s prep ended, so no crop was saved


def test_cmd_crops_passes_when_every_face_is_filled(monkeypatch, capsys, tmp_path: Path) -> None:
    code, last = run_cmd_crops(monkeypatch, capsys, tmp_path, TextureFaces())
    assert code == 0 and last.endswith("-> PASS (want 0/20)")
    assert "unredacted crops with a face (in memory, never saved): 20/20" in last and "not sent: 0" in last


def test_cmd_crops_fails_when_the_redaction_misses_a_face(monkeypatch, capsys, tmp_path: Path) -> None:
    code, last = run_cmd_crops(monkeypatch, capsys, tmp_path, TextureFaces(never=True))
    assert code == 2 and "saved crops with a face: 20/20" in last and last.endswith("-> FAIL (want 0/20)")


def test_cmd_crops_counts_crops_the_gate_refuses(monkeypatch, capsys, tmp_path: Path) -> None:
    code, last = run_cmd_crops(monkeypatch, capsys, tmp_path, TextureFaces(always=True), timeout=5.0)
    assert code == 1 and "saved 0/20" in last and "-> INVALID" in last
    refused = int(last.split("not sent: ")[1].split(" ")[0])
    assert refused == 8  # one try per 0.5 s from 1 s to 5 s
    assert list(tmp_path.iterdir()) == []  # a refused crop is never written


def test_cmd_crops_ctrl_c_still_prints_the_result(monkeypatch, capsys, tmp_path: Path) -> None:
    code, last = run_cmd_crops(monkeypatch, capsys, tmp_path, TextureFaces(), interrupt_at=4.0)
    assert code == 1 and last.startswith("C4 crops:") and "saved 6/20" in last and "-> INVALID" in last


def test_cmd_crops_clears_crops_of_an_earlier_run(monkeypatch, capsys, tmp_path: Path) -> None:
    for k in (18, 19, 25):
        (tmp_path / f"crop_{k:02d}.jpg").write_bytes(b"old")
    (tmp_path / "notes.txt").write_text("keep")
    run_cmd_crops(monkeypatch, capsys, tmp_path, TextureFaces(), interrupt_at=2.0)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["crop_00.jpg", "crop_01.jpg", "notes.txt"]


def test_an_unreadable_crop_counts_as_a_crop_with_a_face(tmp_path: Path) -> None:
    bad = tmp_path / "crop_00.jpg"
    bad.write_bytes(b"not a jpeg")
    assert vision._faces_in_file(TextureFaces(), bad) == -1
    verdict, line = vision.crop_verdict(20, 12, [0] * 19 + [-1])
    assert verdict == "FAIL" and "saved crops with a face: 1/20" in line and line.count("?") == 2


@pytest.mark.skipif(not Path(vision.CONFIG.face_detector_path).is_file(),
                    reason="no blaze_face_short_range.tflite in gateway/models/")
def test_the_real_face_detector_finds_no_face_in_a_grey_frame() -> None:
    det = vision.FaceDetector()
    try:
        assert det.detect(np.full((480, 640, 3), 128, np.uint8)) == []
    finally:
        det.close()
