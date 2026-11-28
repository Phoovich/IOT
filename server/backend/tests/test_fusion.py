"""M5 fan rule (plan §1.4). decide_fan and head_drop are pure, so these tables are the spec."""

import math
from typing import get_args

import pytest

from app.fusion import FanReason, FusionInput, decide_fan, head_drop
from app.models import FanCmd
from app.slouch import Baseline, PostureTick


def base(**kw) -> FusionInput:
    d = dict(seated_int=1, drowsy_int=0, head_drop=False, light_ok_int=1, temp_c=25.0,
             oldest_input_age_s=1.0, node_online=True, gw_online=True, drowsy_hold_remaining_s=0.0)
    d.update(kw)
    return FusionInput(**d)


CASES = [
    # the M5 unit check line
    ("away", base(seated_int=0, drowsy_int=1), False, "AWAY"),
    ("stale", base(oldest_input_age_s=16.0, drowsy_int=1), False, "STALE"),
    ("drowsy_light", base(drowsy_int=1), True, "DROWSY"),
    ("drowsy_dark", base(drowsy_int=1, light_ok_int=0), False, "OFF"),
    ("heat_seated", base(temp_c=31.0), True, "HEAT"),
    ("heat_away", base(temp_c=31.0, seated_int=0), False, "AWAY"),
    # rule order
    ("idle", base(), False, "OFF"),
    ("away_beats_stale", base(seated_int=0, oldest_input_age_s=math.inf, gw_online=False), False, "AWAY"),
    ("drowsy_beats_heat", base(drowsy_int=1, temp_c=31.0), True, "DROWSY"),
    ("heat_in_the_dark", base(temp_c=31.0, light_ok_int=0), True, "HEAT"),
    # stale and missing readings
    ("age_15s_is_fresh", base(oldest_input_age_s=15.0, drowsy_int=1), True, "DROWSY"),
    ("age_15.1s_is_stale", base(oldest_input_age_s=15.1, drowsy_int=1), False, "STALE"),
    ("input_never_received", base(oldest_input_age_s=math.inf, temp_c=31.0), False, "STALE"),
    ("node_lwt_offline", base(node_online=False, drowsy_int=1), False, "STALE"),
    ("gw_lwt_offline", base(gw_online=False, temp_c=31.0), False, "STALE"),
    ("no_seated_reading", base(seated_int=None, temp_c=31.0), False, "STALE"),
    ("no_vision_reading", base(drowsy_int=None, temp_c=31.0), False, "STALE"),
    ("no_light_reading", base(light_ok_int=None, drowsy_int=1), False, "STALE"),
    ("ds18b20_null", base(temp_c=None), False, "OFF"),
    # HEAD_DROP_DROWSY and the drowsy hold
    ("head_drop_light", base(head_drop=True), True, "DROWSY"),
    ("head_drop_dark", base(head_drop=True, light_ok_int=0), False, "OFF"),
    ("hold_keeps_fan_on", base(drowsy_hold_remaining_s=4.0), True, "DROWSY"),
    ("hold_survives_dark", base(drowsy_hold_remaining_s=4.0, light_ok_int=0), True, "DROWSY"),
    ("hold_loses_to_away", base(drowsy_hold_remaining_s=4.0, seated_int=0), False, "AWAY"),
    ("hold_loses_to_stale", base(drowsy_hold_remaining_s=4.0, gw_online=False), False, "STALE"),
    # HEAT threshold and hysteresis (on above 30, off below 29.5)
    ("heat_exactly_30_is_off", base(temp_c=30.0), False, "OFF"),
    ("heat_30.1", base(temp_c=30.1), True, "HEAT"),
    ("heat_latched_29.6", base(temp_c=29.6, heat_latched=True), True, "HEAT"),
    ("heat_latched_29.5", base(temp_c=29.5, heat_latched=True), True, "HEAT"),
    ("heat_latched_29.4", base(temp_c=29.4, heat_latched=True), False, "OFF"),
    ("heat_unlatched_29.6", base(temp_c=29.6), False, "OFF"),
]


@pytest.mark.parametrize("name,state,on,reason", CASES, ids=[c[0] for c in CASES])
def test_decide_fan(name, state, on, reason) -> None:
    d = decide_fan(state)
    assert (d.on, d.reason) == (on, reason)


def test_heat_noise_around_30c_switches_once_each_way() -> None:
    # DS18B20 noise around the threshold. Feeding the HEAT latch back (as Fusion does) switches the relay on
    # once and off once; `temp_c > 30` alone would toggle it on 3 separate readings.
    temps = [29.9, 30.1, 29.9, 30.05, 29.8, 30.1, 29.7, 29.6, 29.55, 29.9, 29.4, 29.6, 29.9, 30.0, 29.8]
    latched, states = False, []
    for temp in temps:
        d = decide_fan(base(temp_c=temp, heat_latched=latched))
        latched = d.reason == "HEAT"
        states.append(d.on)
    assert states == [False] + [True] * 9 + [False] * 5


def test_reasons_match_the_fan_cmd_payload() -> None:
    assert set(get_args(FanReason)) == set(get_args(FanCmd.model_fields["reason"].annotation))


CAL = Baseline(dist_baseline_cm=60.0, pitch_neutral=5.0, chair_tilt_neutral=92.0, ear_baseline=0.30)


def nod(seconds: int, pitch: float = 45.0, ear: float = 0.12) -> list[PostureTick]:
    return [PostureTick(t, 1, 55.0, pitch, ear=ear) for t in range(seconds + 1)]


HEAD_DROP = [
    ("held_3s", nod(3), CAL, True),  # 40° past neutral, EAR 0.12 < 0.55 × 0.30
    ("held_2s", nod(2), CAL, False),
    ("exactly_35_deg", nod(3, pitch=40.0), CAL, False),  # must be more than 35°
    ("eyes_open", nod(3, ear=0.20), CAL, False),  # reading with the head down
    ("head_back_up", [*nod(3)[:-1], PostureTick(3, 1, 55.0, 10.0, ear=0.12)], CAL, False),
    ("vision_gap", [*nod(5)[:3], PostureTick(3, 1, 55.0, None), *nod(5)[4:]], CAL, False),
    ("no_ear_baseline", nod(3), Baseline(60.0, 5.0), False),
    ("not_calibrated", nod(3), None, False),
    ("empty", [], CAL, False),
]


@pytest.mark.parametrize("name,window,baseline,expected", HEAD_DROP, ids=[c[0] for c in HEAD_DROP])
def test_head_drop(name, window, baseline, expected) -> None:
    assert head_drop(window, baseline) is expected
