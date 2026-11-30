import argparse
import math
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
    HEAD_DROP_S,
    LEFT_EYE,
    PERCLOS_WINDOW_S,
    PERCLOS_WINDOW_S_DEMO,
    POSE_LANDMARKS,
    POSE_MODEL_MM,
    RIGHT_EYE,
    Calibration,
    DrowsinessTracker,
    FpsMeter,
    camera_matrix,
    ear_from_landmarks,
    eye_aspect_ratio,
    eye_closed,
    head_pitch_deg,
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
        (0.70, 0.0, True),  # looking straight: < 0.75x is closed
        (0.80, 0.0, False),
        (0.70, -10.0, True),  # head up uses the straight band
        (0.26, 14.9, True),  # lowered lids with the head still under 15 deg count as closed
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
    assert (state.face_found, state.ear, state.head_pitch_deg) == (False, None, None)  # published as null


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
