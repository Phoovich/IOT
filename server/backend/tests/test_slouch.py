import pytest

from app.slouch import Baseline, PostureTick, decide_slouch

pytestmark = pytest.mark.skip(reason="decide_slouch lands in M5")

BASE = Baseline(dist_baseline_cm=60.0, pitch_neutral=5.0, chair_tilt_neutral=92.0)


def hold(seconds: float, dist_cm: float, head: float) -> list[PostureTick]:
    return [PostureTick(t, 1, dist_cm, head) for t in range(int(seconds) + 1)]


CASES = [
    ("hunched_60s", hold(60, 45.0, 17.0), 1),
    ("hunched_59s", hold(59, 45.0, 17.0), 0),
    ("lean_in_head_up", hold(60, 45.0, 7.0), 0),
    ("small_dist_drop", hold(60, 55.0, 17.0), 0),
]


@pytest.mark.parametrize("name,window,expected", CASES, ids=[c[0] for c in CASES])
def test_decide_slouch(name, window, expected) -> None:
    assert decide_slouch(window, BASE, hold_s=60.0) == expected
