"""Slouch decision (docs/plan.md §1.4b, option A). Pure function over a time-ordered window."""

from dataclasses import dataclass

SLOUCH_DIST_CM = 12.0
SLOUCH_HEAD_DEG = 10.0
HOLD_S = 60.0
HOLD_S_DEMO = 5.0
RESET_S = 3.0


@dataclass(frozen=True)
class Baseline:
    dist_baseline_cm: float
    pitch_neutral: float


@dataclass(frozen=True)
class PostureTick:
    t_s: float
    seated_int: int
    dist_cm: float | None
    head_pitch_deg: float


def is_candidate(tick: PostureTick, baseline: Baseline) -> bool:
    raise NotImplementedError("M5")


def decide_slouch(window: list[PostureTick], baseline: Baseline, hold_s: float) -> int:
    raise NotImplementedError("M5")
