from types import SimpleNamespace

import numpy as np
import pytest

from vision import LEFT_EYE, RIGHT_EYE, FpsMeter, ear_from_landmarks, eye_aspect_ratio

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
