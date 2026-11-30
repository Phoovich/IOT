"""Slouch decision (docs/plan.md §1.4b, option A). Pure functions over a time-ordered window of ticks."""

from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median

SLOUCH_DIST_CM = 12.0
SLOUCH_HEAD_DEG = 10.0
HOLD_S = 60.0
HOLD_S_DEMO = 5.0
RESET_S = 3.0
CALIBRATE_S = 5.0


@dataclass(frozen=True)
class Baseline:
    """Session calibration (§1.4b): the user sitting upright for CALIBRATE_S."""

    dist_baseline_cm: float
    pitch_neutral: float
    chair_tilt_neutral: float | None = None  # None: the chair pod was not publishing during calibration
    ear_baseline: float | None = None  # open-eye EAR, kept with the session baseline (M6 /api/state)


@dataclass(frozen=True)
class PostureTick:
    """What fusion saw at `t_s`. None = no fresh reading (sensor missing or topic stale)."""

    t_s: float
    seated_int: int
    dist_cm: float | None
    head_pitch_deg: float | None
    ear: float | None = None
    chair_tilt_deg: float | None = None


def chair_lean_deg(chair_tilt_deg: float | None, baseline: Baseline) -> float | None:
    """|neutral| - |tilt|: 0 = upright for this session's chair and clip angle, positive = leaning back.

    With the X arrow along the backrest, upright reads near +-90 and leaning back moves it toward 0.
    """
    if chair_tilt_deg is None or baseline.chair_tilt_neutral is None:
        return None
    return abs(baseline.chair_tilt_neutral) - abs(chair_tilt_deg)


def dist_delta_cm(dist_cm: float | None, baseline: Baseline) -> float | None:
    """How far the chest moved toward the stand since calibration (positive = closer)."""
    return None if dist_cm is None else baseline.dist_baseline_cm - dist_cm


def is_candidate(tick: PostureTick, baseline: Baseline) -> bool:
    if tick.seated_int != 1 or tick.dist_cm is None or tick.head_pitch_deg is None:
        return False
    return (baseline.dist_baseline_cm - tick.dist_cm >= SLOUCH_DIST_CM
            and tick.head_pitch_deg - baseline.pitch_neutral >= SLOUCH_HEAD_DEG)


def window_s(hold_s: float) -> float:
    """Ticks older than this before the newest one cannot change decide_slouch, so callers may drop them."""
    return hold_s + 2 * RESET_S + 1.0


def decide_slouch(window: Sequence[PostureTick], baseline: Baseline, hold_s: float) -> int:
    """1 once the candidate has held `hold_s`. The last tick is "now".

    A break shorter than RESET_S is bridged (no flapping on one noisy reading); once the candidate has been
    absent for RESET_S the hold starts again from zero.
    """
    run_start = last_hit = None
    for tick in window:
        if is_candidate(tick, baseline):
            if last_hit is None or tick.t_s - last_hit > RESET_S:
                run_start = tick.t_s
            last_hit = tick.t_s
    if last_hit is None:
        return 0
    return int(last_hit - run_start >= hold_s and window[-1].t_s - last_hit < RESET_S)


def baseline_from(ticks: Sequence[PostureTick]) -> Baseline | None:
    """Medians over an unbroken upright stretch (seated, distance and head pitch present) of >= CALIBRATE_S."""
    if len(ticks) < 3 or ticks[-1].t_s - ticks[0].t_s < CALIBRATE_S:
        return None
    if any(t.seated_int != 1 or t.dist_cm is None or t.head_pitch_deg is None for t in ticks):
        return None
    tilts = [t.chair_tilt_deg for t in ticks if t.chair_tilt_deg is not None]
    ears = [t.ear for t in ticks if t.ear is not None]
    return Baseline(
        dist_baseline_cm=median(t.dist_cm for t in ticks),
        pitch_neutral=median(t.head_pitch_deg for t in ticks),
        chair_tilt_neutral=median(tilts) if tilts else None,
        ear_baseline=median(ears) if ears else None,
    )
