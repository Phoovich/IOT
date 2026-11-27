"""M4: §1.5 write mapping. Line protocol is checked directly: `i` suffix = integer field, none = float."""

import math

import pytest

from app.influx_io import MEASUREMENTS, TAGS, to_point

PLAN_1_5 = {  # docs/plan.md §1.5, f = float, i = integer
    "posture_light": "chair_tilt_deg f, motion_rms f, ldr_raw i, light_ok_int i",
    "posture_state": "slouch_int i, dist_delta_cm f, chair_lean_deg f",
    "desk_env": "dist_cm f, seated_int i, too_close_int i, phone_docked_int i, temp_c f",
    "vision_state": "ear f, head_pitch_deg f, perclos f, drowsy_int i, phone_conf f, yolo_active_int i, fps f",
    "actuator_events": "fan_on_int i, phone_distraction_int i",
}


def _fields(line: str) -> dict[str, str]:
    """`m,tags f1=1i,f2=4.2 0` → {"f1": "1i", "f2": "4.2"}."""
    return dict(kv.split("=", 1) for kv in line.split(" ")[1].split(","))


def _tags(line: str) -> dict[str, str]:
    return dict(kv.split("=", 1) for kv in line.split(" ")[0].split(",")[1:])


def test_schema_matches_plan() -> None:
    want = {
        m: {name: {"f": float, "i": int}[t] for name, t in (item.split() for item in spec.split(", "))}
        for m, spec in PLAN_1_5.items()
    }
    assert MEASUREMENTS == want
    assert TAGS == {"actuator_events": {"trigger_source"}}


@pytest.mark.parametrize("measurement", list(MEASUREMENTS))
def test_types_fixed_even_when_json_sends_an_int(measurement: str) -> None:
    # JSON 54 (int) for a float field must still be written as float, or InfluxDB raises "field type conflict".
    tags = {"trigger_source": "test"} if measurement in TAGS else None
    line = to_point(measurement, {f: 1 for f in MEASUREMENTS[measurement]}, "s1", tags, time_ns=0).to_line_protocol()
    fields = _fields(line)
    for name, kind in MEASUREMENTS[measurement].items():
        assert fields[name] == ("1i" if kind is int else "1"), (name, line)
    assert line.startswith(measurement + ",") and line.endswith(" 0")


def test_plan_sample_posture_light() -> None:
    line = to_point("posture_light", {"chair_tilt_deg": 4.2, "motion_rms": 0.031, "ldr_raw": 2150,
                                      "light_ok_int": 1}, "sess_1", time_ns=0).to_line_protocol()
    assert _fields(line) == {"chair_tilt_deg": "4.2", "motion_rms": "0.031", "ldr_raw": "2150i", "light_ok_int": "1i"}
    assert _tags(line) == {"session_id": "sess_1"}


def test_actuator_events_carry_trigger_source_tag() -> None:
    line = to_point("actuator_events", {"fan_on_int": 1}, "s1", {"trigger_source": "DROWSY"}, 0).to_line_protocol()
    assert _tags(line) == {"session_id": "s1", "trigger_source": "DROWSY"}
    assert _fields(line) == {"fan_on_int": "1i"}


def test_none_and_non_finite_are_left_out() -> None:
    line = to_point("desk_env", {"dist_cm": None, "seated_int": 1, "too_close_int": 0, "temp_c": math.nan},
                    "s1", time_ns=0).to_line_protocol()
    assert _fields(line) == {"seated_int": "1i", "too_close_int": "0i"}


def test_bool_becomes_int() -> None:
    assert _fields(to_point("desk_env", {"seated_int": True}, "s1", time_ns=0).to_line_protocol()) == {"seated_int": "1i"}


@pytest.mark.parametrize(
    ("measurement", "fields", "session", "tags", "match"),
    [
        ("posture", {"ldr_raw": 1}, "s1", None, "unknown measurement"),
        ("posture_light", {"pitch_deg": 1.0}, "s1", None, "unknown fields"),
        ("posture_light", {"ldr_raw": 1}, "", None, "session_id"),
        ("posture_light", {"ldr_raw": 1}, "s1", {"trigger_source": "x"}, "unknown tags"),
        ("desk_env", {"dist_cm": None}, "s1", None, "no fields"),
        ("posture_light", {"ldr_raw": "2150"}, "s1", None, "expected a number"),
        ("posture_light", {"ldr_raw": 2150.5}, "s1", None, "expected an integer"),
    ],
)
def test_rejects(measurement: str, fields: dict, session: str, tags: dict | None, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        to_point(measurement, fields, session, tags)
