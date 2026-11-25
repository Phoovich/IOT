"""scripts/fake_publisher.py builds exactly the §1.3 payloads, and they pass the backend's own models."""

import json
import os
import random
import re
from pathlib import Path

import pytest

from app import mqtt_ingest, topics
from scripts.fake_publisher import MALFORMED, SAMPLES, parse_overrides, payload_for

_REPO = Path(__file__).resolve().parents[2].parent  # server/backend/tests → repo root
PLAN = Path(os.getenv("PLAN_MD") or _REPO / "docs" / "plan.md")


@pytest.mark.skipif(not PLAN.is_file(), reason="docs/plan.md not mounted (set PLAN_MD)")
def test_samples_are_verbatim_from_plan_1_3() -> None:
    rows = re.findall(r"^\| \w+ \| `(desk/[^`]+)` \|.*\| `(\{.*\})` \|$", PLAN.read_text(encoding="utf-8"), re.M)
    plan = {topic: json.loads(payload) for topic, payload in rows}
    for topic, sample in SAMPLES.items():
        assert plan[topic] == sample, topic


@pytest.mark.parametrize("topic", list(SAMPLES))
def test_samples_parse_with_backend_models(topic: str) -> None:
    mqtt_ingest.parse(topic, json.dumps(payload_for(topic, {})).encode())


@pytest.mark.parametrize(("topic", "payload"), MALFORMED)
def test_malformed_samples_are_rejected(topic: str, payload: bytes) -> None:
    with pytest.raises(ValueError):
        mqtt_ingest.parse(topic, payload)


def test_overrides() -> None:
    fields, status = parse_overrides(["desk_env.seated_int=0", "vision_state.drowsy_int=1", "gw_status=offline",
                                      "desk_env.temp_c=null"])
    assert fields == {topics.DESK_ENV: {"seated_int": 0, "temp_c": None}, topics.VISION_STATE: {"drowsy_int": 1}}
    assert status == {topics.GW_STATUS: "offline"}
    assert payload_for(topics.DESK_ENV, fields) == {"dist_cm": 54.2, "seated_int": 0, "too_close_int": 0, "temp_c": None}


@pytest.mark.parametrize("bad", ["desk_env.seated", "desk.seated_int=1", "desk_env.pitch=1", "gw_status=maybe",
                                 "node_status.x=online"])
def test_bad_overrides(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_overrides([bad])


def test_jitter_moves_floats_only_and_overrides_win() -> None:
    out = payload_for(topics.VISION_STATE, {topics.VISION_STATE: {"ear": 0.3}}, jitter=0.05, rng=random.Random(1))
    sample = SAMPLES[topics.VISION_STATE]
    assert out["ear"] == 0.3
    assert out["perclos"] != sample["perclos"] and abs(out["perclos"] / sample["perclos"] - 1) < 0.3
    assert {k: out[k] for k in ("drowsy_int", "yolo_active_int")} == {"drowsy_int": 1, "yolo_active_int": 1}
    mqtt_ingest.parse(topics.VISION_STATE, json.dumps(out).encode())
