"""Fan decision (docs/plan.md §1.4). Pure function: no I/O, no clock reads."""

from dataclasses import dataclass
from typing import Literal

FanReason = Literal["AWAY", "STALE", "DROWSY", "HEAT", "OFF"]


@dataclass(frozen=True)
class FusionInput:
    seated_int: int
    drowsy_int: int
    head_drop: bool
    light_ok_int: int
    temp_c: float | None
    newest_input_age_s: float
    node_online: bool
    gw_online: bool
    drowsy_hold_remaining_s: float


@dataclass(frozen=True)
class FanDecision:
    on: bool
    reason: FanReason


def decide_fan(state: FusionInput) -> FanDecision:
    raise NotImplementedError("M5")
