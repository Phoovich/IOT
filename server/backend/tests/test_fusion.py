import pytest

from app.fusion import FusionInput, decide_fan

pytestmark = pytest.mark.skip(reason="decide_fan lands in M5")


def base(**kw) -> FusionInput:
    d = dict(seated_int=1, drowsy_int=0, head_drop=False, light_ok_int=1, temp_c=25.0,
             newest_input_age_s=1.0, node_online=True, gw_online=True, drowsy_hold_remaining_s=0.0)
    d.update(kw)
    return FusionInput(**d)


CASES = [
    ("away", base(seated_int=0, drowsy_int=1), False, "AWAY"),
    ("stale", base(newest_input_age_s=16.0, drowsy_int=1), False, "STALE"),
    ("drowsy_light", base(drowsy_int=1), True, "DROWSY"),
    ("drowsy_dark", base(drowsy_int=1, light_ok_int=0), False, "OFF"),
    ("heat_seated", base(temp_c=31.0), True, "HEAT"),
    ("heat_away", base(temp_c=31.0, seated_int=0), False, "AWAY"),
]


@pytest.mark.parametrize("name,state,on,reason", CASES, ids=[c[0] for c in CASES])
def test_decide_fan(name, state, on, reason) -> None:
    d = decide_fan(state)
    assert (d.on, d.reason) == (on, reason)
