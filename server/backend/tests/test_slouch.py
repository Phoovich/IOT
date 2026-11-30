"""M5 slouch rule (plan §1.4b). The plan's slouch unit check first, then edges."""

import random

import pytest

from app.slouch import (
    SLOUCH_DIST_CM,
    SLOUCH_HEAD_DEG,
    Baseline,
    PostureTick,
    baseline_from,
    chair_lean_deg,
    decide_slouch,
    dist_delta_cm,
    is_candidate,
    window_s,
)

BASE = Baseline(dist_baseline_cm=60.0, pitch_neutral=5.0, chair_tilt_neutral=92.0)
HUNCHED = (45.0, 17.0)  # dist −15 cm, head +12°
UPRIGHT = (60.0, 5.0)


def hold(seconds: float, dist_cm: float | None, head: float | None, start: int = 0) -> list[PostureTick]:
    return [PostureTick(start + t, 1, dist_cm, head) for t in range(int(seconds) + 1)]


CASES = [
    ("hunched_60s", hold(60, 45.0, 17.0), 1),
    ("hunched_59s", hold(59, 45.0, 17.0), 0),
    ("lean_in_head_up", hold(60, 45.0, 7.0), 0),
    ("small_dist_drop", hold(60, 55.0, 17.0), 0),
]


@pytest.mark.parametrize("name,window,expected", CASES, ids=[c[0] for c in CASES])
def test_decide_slouch(name, window, expected) -> None:
    assert decide_slouch(window, BASE, hold_s=60.0) == expected


def after_slouch(break_s: int) -> list[PostureTick]:
    """60 s hunched (slouch_int = 1), then `break_s` one-second ticks sitting upright."""
    return hold(60, *HUNCHED) + [PostureTick(60 + i, 1, *UPRIGHT) for i in range(1, break_s + 1)]


def test_break_3s_resets() -> None:
    assert decide_slouch(after_slouch(3), BASE, hold_s=60.0) == 0


def test_break_2s_is_bridged() -> None:
    assert decide_slouch(after_slouch(2), BASE, hold_s=60.0) == 1
    # hunched again after the 2 s break: the hold continues, it does not restart
    assert decide_slouch([*after_slouch(2), PostureTick(63, 1, *HUNCHED)], BASE, hold_s=60.0) == 1


def test_after_a_reset_the_hold_starts_again() -> None:
    window = after_slouch(3) + hold(59, *HUNCHED, start=64)
    assert decide_slouch(window, BASE, hold_s=60.0) == 0
    assert decide_slouch([*window, PostureTick(124, 1, *HUNCHED)], BASE, hold_s=60.0) == 1


def test_demo_hold_5s() -> None:
    assert decide_slouch(hold(4, *HUNCHED), BASE, hold_s=5.0) == 0
    assert decide_slouch(hold(5, *HUNCHED), BASE, hold_s=5.0) == 1


def test_noise_at_the_distance_threshold_does_not_flap_the_output() -> None:
    # dist_delta 12.1 / 11.9 cm on alternate seconds: the candidate flickers, but 1 s breaks are bridged,
    # so slouch_int rises once after the hold and then stays 1.
    window = [PostureTick(t, 1, 60 - SLOUCH_DIST_CM + (0.1 if t % 2 else -0.1), 17.0) for t in range(81)]
    outputs = [decide_slouch(window[: i + 1], BASE, hold_s=60.0) for i in range(len(window))]
    assert outputs == [0] * 60 + [1] * 21


@pytest.mark.parametrize(("seated", "dist", "head", "expected"), [
    (1, 60 - SLOUCH_DIST_CM, 5 + SLOUCH_HEAD_DEG, True),  # exactly at both thresholds counts (>=)
    (1, 60 - SLOUCH_DIST_CM + 0.01, 17.0, False),
    (1, 45.0, 5 + SLOUCH_HEAD_DEG - 0.01, False),
    (0, 45.0, 17.0, False),  # stood up
    (1, None, 17.0, False),  # HC-SR04 gave no echo
    (1, 45.0, None, False),  # no face / vision stale
])
def test_is_candidate_edges(seated: int, dist: float | None, head: float | None, expected: bool) -> None:
    assert is_candidate(PostureTick(0, seated, dist, head), BASE) is expected


def test_missing_readings_for_3s_count_as_a_break() -> None:
    window = hold(30, *HUNCHED) + [PostureTick(t, 1, None, 17.0) for t in (31, 32, 33)] + hold(29, *HUNCHED, start=34)
    assert decide_slouch(window, BASE, hold_s=60.0) == 0  # held 30 s + 29 s, never 60 s in one run


def test_a_gap_with_no_ticks_counts_as_a_break() -> None:
    assert decide_slouch(hold(30, *HUNCHED) + hold(30, *HUNCHED, start=40), BASE, hold_s=60.0) == 0


def test_empty_window() -> None:
    assert decide_slouch([], BASE, hold_s=60.0) == 0


@pytest.mark.parametrize("hold_s", [5.0, 60.0])
def test_dropping_ticks_older_than_window_s_never_changes_the_result(hold_s: float) -> None:
    rng = random.Random(20)
    ticks, t = [], 0.0
    for _ in range(700):
        t += 4.0 if rng.random() < 0.01 else rng.choice([0.5, 1.0, 1.0, 1.0, 2.0])
        candidate = rng.random() < 0.85
        ticks.append(PostureTick(t, 1, 45.0 if candidate else 55.0, 17.0))
    results = set()
    for i in range(len(ticks)):
        full = ticks[: i + 1]
        trimmed = [k for k in full if k.t_s >= full[-1].t_s - window_s(hold_s)]
        result = decide_slouch(full, BASE, hold_s)
        assert decide_slouch(trimmed, BASE, hold_s) == result, i
        results.add(result)
    assert results == {0, 1}  # the sequence exercised both outcomes


@pytest.mark.parametrize(("neutral", "tilt", "lean"), [
    (92.0, 92.0, 0.0),
    (92.0, 80.0, 12.0),  # leaning back
    (-92.0, -80.0, 12.0),  # same with the X arrow pointing down
    (92.0, 95.0, -3.0),  # forward of this session's upright
])
def test_chair_lean_deg(neutral: float, tilt: float, lean: float) -> None:
    assert chair_lean_deg(tilt, Baseline(60.0, 5.0, neutral)) == pytest.approx(lean)


def test_chair_lean_and_dist_delta_need_their_inputs() -> None:
    assert chair_lean_deg(None, BASE) is None
    assert chair_lean_deg(80.0, Baseline(60.0, 5.0)) is None  # chair pod absent during calibration
    assert dist_delta_cm(45.0, BASE) == 15.0
    assert dist_delta_cm(None, BASE) is None


def upright(n: int) -> list[PostureTick]:
    return [PostureTick(t, 1, 59.0 + t % 3, 5.0 + t % 2, ear=0.30, chair_tilt_deg=92.0) for t in range(n)]


def test_baseline_from_5s_upright_takes_medians() -> None:
    assert baseline_from(upright(5)) is None  # 4 s
    assert baseline_from(upright(6)) == Baseline(dist_baseline_cm=60.0, pitch_neutral=5.5,
                                                 chair_tilt_neutral=92.0, ear_baseline=0.30)


@pytest.mark.parametrize("bad", [PostureTick(3, 0, 60.0, 5.0), PostureTick(3, 1, None, 5.0),
                                 PostureTick(3, 1, 60.0, None)])
def test_baseline_from_needs_an_unbroken_upright_stretch(bad: PostureTick) -> None:
    ticks = upright(7)
    ticks[3] = bad
    assert baseline_from(ticks) is None


def test_baseline_without_chair_pod_or_ear() -> None:
    ticks = [PostureTick(t, 1, 60.0, 5.0) for t in range(6)]
    assert baseline_from(ticks) == Baseline(60.0, 5.0, None, None)
