"""M5 Fusion loop, offline: Ingest + Fusion on a fake clock, FakeWriter for InfluxDB, FakePublisher for MQTT.

Each scenario feeds the §1.3 sample payloads (scripts/fake_publisher.py) with overrides, one second at a time.
"""

import json
import logging
import re
import threading

import pytest

from app import fusion as fusion_mod
from app import topics
from app.config import SETTINGS
from app.fusion import Fusion
from app.mqtt_ingest import Ingest
from app.slouch import Baseline
from scripts.fake_publisher import SHORT, payload_for

from .fakes import FakePublisher, FakeWriter
from .test_fake_publisher import PLAN


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def ov(**by_name: dict) -> dict[str, dict]:
    """ov(desk_env={"seated_int": 0}) → fake_publisher overrides."""
    return {SHORT[name]: fields for name, fields in by_name.items()}


AWAKE_COOL = ov(vision_state={"drowsy_int": 0}, desk_env={"temp_c": 25.0})
HUNCHED = ov(vision_state={"drowsy_int": 0, "head_pitch_deg": 25.0}, desk_env={"temp_c": 25.0, "dist_cm": 40.0})


class Rig:
    def __init__(self, demo: bool = True, auto_calibrate: bool = True, writer: FakeWriter | None = None,
                 publisher: FakePublisher | None = None) -> None:
        self.clock = Clock()
        self.writer = writer or FakeWriter()
        self.pub = publisher or FakePublisher()
        self.ingest = Ingest(self.writer, session_id=lambda: "sess_test", clock=self.clock)
        self.fusion = Fusion(self.ingest, self.writer, self.pub, session_id=lambda: "sess_test", demo=demo,
                             auto_calibrate=auto_calibrate)

    def run(self, seconds: int, overrides: dict | None = None, feed: bool = True) -> list[str]:
        """Each second: the devices publish (unless feed=False), then fusion ticks. Returns the reasons."""
        reasons = []
        for _ in range(seconds):
            self.clock.t += 1
            if feed:
                for topic in (topics.POSTURE_LIGHT, topics.DESK_ENV, topics.VISION_STATE):
                    self.ingest.handle(topic, json.dumps(payload_for(topic, overrides or {})).encode())
                    assert self.ingest.latest[topic].received_at == self.clock.t  # parsed (even if Influx is down)
            reasons.append(self.fusion.tick().reason)
        return reasons

    def cmds(self) -> list[dict]:
        return [json.loads(payload) for _, payload, _, _ in self.pub.messages]

    def points(self, measurement: str) -> list[tuple[dict, dict | None]]:
        return [(fields, tags) for m, fields, _, tags in self.writer.points if m == measurement]


def changes(reasons: list[str]) -> int:
    return sum(a != b for a, b in zip(reasons, reasons[1:]))


def test_nothing_received_yet_means_stale_off() -> None:
    rig = Rig()
    assert rig.run(1, feed=False) == ["STALE"]
    assert rig.pub.messages == [(topics.FAN_CMD, '{"fan_on_int":0,"reason":"STALE"}', 1, False)]
    assert rig.points("posture_state") == []


@pytest.mark.skipif(not PLAN.is_file(), reason="docs/plan.md not mounted (set PLAN_MD)")
def test_fan_cmd_payload_is_the_plan_sample() -> None:
    row = re.search(r"^\| C1 \| `desk/fan/cmd` \|.*\| `(\{.*\})` \|$", PLAN.read_text(encoding="utf-8"), re.M)
    rig = Rig()
    rig.run(1)  # the §1.3 samples are drowsy with light → DROWSY
    assert rig.pub.messages[-1][1] == row.group(1) == '{"fan_on_int":1,"reason":"DROWSY"}'


SCENARIOS = [
    ("drowsy_with_light", {}, None, "DROWSY", 1),  # the §1.3 samples as published
    ("seated_and_hot", ov(vision_state={"drowsy_int": 0}), None, "HEAT", 1),  # temp_c 31.1
    ("away_from_desk", ov(desk_env={"seated_int": 0}), None, "AWAY", 0),
    ("drowsy_in_the_dark", ov(posture_light={"light_ok_int": 0}, desk_env={"temp_c": 25.0}), None, "OFF", 0),
    ("awake_and_cool", AWAKE_COOL, None, "OFF", 0),
    ("gateway_offline", {}, topics.GW_STATUS, "STALE", 0),
    ("node_offline", {}, topics.NODE_STATUS, "STALE", 0),
]


@pytest.mark.parametrize("name,overrides,offline,reason,fan_on", SCENARIOS, ids=[s[0] for s in SCENARIOS])
def test_scenarios(name, overrides, offline, reason, fan_on) -> None:
    rig = Rig()
    if offline:
        rig.ingest.handle(offline, b"offline")
    assert rig.run(3, overrides) == [reason] * 3
    assert rig.cmds() == [{"fan_on_int": fan_on, "reason": reason}]
    assert rig.points("actuator_events") == [({"fan_on_int": fan_on}, {"trigger_source": reason})]


def test_publishes_on_change_and_every_5s_and_logs_each_publish() -> None:
    rig = Rig()
    rig.run(12)  # t = 1..12: DROWSY, published at t = 1, 6, 11
    rig.run(1, ov(desk_env={"seated_int": 0}))  # stand up: published at once
    assert rig.cmds() == [{"fan_on_int": 1, "reason": "DROWSY"}] * 3 + [{"fan_on_int": 0, "reason": "AWAY"}]
    assert {(qos, retain) for _, _, qos, retain in rig.pub.messages} == {(1, False)}  # §1.3 C1: QoS 1, no retain
    assert rig.points("actuator_events") == [({"fan_on_int": 1}, {"trigger_source": "DROWSY"})] * 3 + [
        ({"fan_on_int": 0}, {"trigger_source": "AWAY"})]


def test_inputs_go_stale_after_15s_of_silence() -> None:
    rig = Rig()
    rig.run(1)
    assert rig.run(14, feed=False) == ["DROWSY"] * 14  # newest reading is 14 s old
    assert rig.run(2, feed=False) == ["DROWSY", "STALE"]  # 15 s is still fresh, 16 s is not
    assert rig.cmds()[-1] == {"fan_on_int": 0, "reason": "STALE"}


def test_one_dead_input_is_enough_for_stale() -> None:
    rig = Rig()
    rig.run(1)
    rig.clock.t += 16
    rig.ingest.handle(topics.DESK_ENV, json.dumps(payload_for(topics.DESK_ENV, {})).encode())
    assert rig.fusion.tick().reason == "STALE"  # desk_env fresh, vision_state and posture_light 16 s old


def test_drowsy_hold_10s_in_demo_mode() -> None:
    rig = Rig(demo=True)
    rig.run(3)  # drowsy at t = 1..3
    assert rig.run(10, AWAKE_COOL) == ["DROWSY"] * 9 + ["OFF"]  # held until 10 s after the last drowsy tick


def test_drowsy_hold_60s_in_production() -> None:
    rig = Rig(demo=False)
    rig.run(1)
    assert rig.run(60, AWAKE_COOL) == ["DROWSY"] * 59 + ["OFF"]


def test_standing_up_ends_the_hold() -> None:
    rig = Rig()
    rig.run(3)
    assert rig.run(1, ov(desk_env={"seated_int": 0})) == ["AWAY"]
    assert rig.run(1, AWAKE_COOL) == ["OFF"]  # sitting back down does not bring the old hold back


def test_drowsy_flicker_keeps_the_fan_on() -> None:
    rig = Rig()
    reasons = []
    for i in range(20):
        reasons += rig.run(1, {} if i % 2 == 0 else AWAKE_COOL)
    assert reasons == ["DROWSY"] * 20
    assert {json.dumps(c) for c in rig.cmds()} == {'{"fan_on_int": 1, "reason": "DROWSY"}'}


def test_heat_noise_does_not_flap_the_relay() -> None:
    rig = Rig()
    hot = lambda temp: ov(vision_state={"drowsy_int": 0}, desk_env={"temp_c": temp})  # noqa: E731
    reasons = []
    for i in range(30):
        reasons += rig.run(1, hot(30.2 if i % 2 else 29.8))
    assert reasons == ["OFF"] + ["HEAT"] * 29 and changes(reasons) == 1
    reasons = rig.run(1, hot(29.4))
    for i in range(10):
        reasons += rig.run(1, hot(30.0 if i % 2 else 29.9))
    assert reasons == ["OFF"] * 11  # below 29.5 it switched off and 29.9 / 30.0 noise does not switch it back
    published = [c["reason"] for c in rig.cmds()]
    assert changes(published) == 2  # OFF → HEAT → OFF, the rest are 5 s refreshes


def test_heat_latch_survives_a_drowsy_spell() -> None:
    rig = Rig(demo=True)
    between_off_and_on = (SETTINGS.heat_off_c + SETTINGS.heat_on_c) / 2
    ticks_held_after_last_drowsy = int(fusion_mod.DROWSY_HOLD_S_DEMO) - 1
    assert rig.run(3, ov(vision_state={"drowsy_int": 0}, desk_env={"temp_c": SETTINGS.heat_on_c + 1}))[-1] == "HEAT"
    drowsy_warm = ov(vision_state={"drowsy_int": 1}, desk_env={"temp_c": between_off_and_on})
    assert rig.run(2, drowsy_warm) == ["DROWSY"] * 2
    reasons = rig.run(15, ov(vision_state={"drowsy_int": 0}, desk_env={"temp_c": between_off_and_on}))
    assert reasons == ["DROWSY"] * ticks_held_after_last_drowsy + ["HEAT"] * (15 - ticks_held_after_last_drowsy)


def test_disconnected_publishes_nothing_then_resends_at_once() -> None:
    rig = Rig(publisher=FakePublisher(connected=False))
    rig.run(3)
    # nothing queued either: paho would replay a queued ON as if it were fresh once the link comes back
    assert rig.pub.messages == rig.pub.queued == [] and rig.points("actuator_events") == []
    assert rig.fusion.counts["publish_failed"] == 0
    rig.pub.connected = True
    rig.run(1)
    assert rig.cmds() == [{"fan_on_int": 1, "reason": "DROWSY"}]


def test_publish_failure_is_logged_and_retried(caplog: pytest.LogCaptureFixture) -> None:
    rig = Rig(publisher=FakePublisher(fail=OSError("socket closed")))
    with caplog.at_level(logging.ERROR, logger="app.fusion"):
        assert rig.run(1) == ["DROWSY"]
    assert rig.fusion.counts["publish_failed"] == 1 and "publish desk/fan/cmd failed" in caplog.text
    rig.pub.fail = None
    rig.run(1)
    assert rig.cmds() == [{"fan_on_int": 1, "reason": "DROWSY"}]


def test_influx_down_does_not_stop_the_fan_command() -> None:
    rig = Rig(writer=FakeWriter(fail=ConnectionError("influx down")))
    rig.run(8)  # calibrates at t = 6, so posture_state writes fail too
    assert rig.cmds() == [{"fan_on_int": 1, "reason": "DROWSY"}] * 2
    assert rig.fusion.counts["write_failed"] == 5  # 2 actuator_events + posture_state at t = 6, 7, 8


def test_no_posture_state_before_calibration() -> None:
    rig = Rig()
    rig.run(5, AWAKE_COOL)  # 4 s of upright sitting so far
    assert rig.fusion.baseline is None and rig.points("posture_state") == []


def test_auto_calibration_slouch_and_recovery() -> None:
    rig = Rig(demo=True)
    rig.run(6, AWAKE_COOL)  # t = 1..6: 5 s upright with the §1.3 samples
    assert rig.fusion.baseline == Baseline(dist_baseline_cm=54.2, pitch_neutral=11.5, chair_tilt_neutral=4.2,
                                           ear_baseline=0.18)
    rig.run(6, HUNCHED)  # dist 40 (−14.2 cm), head 25° (+13.5°)
    rig.run(3, AWAKE_COOL)  # sit up
    posture = [fields for fields, _ in rig.points("posture_state")]
    assert [p["slouch_int"] for p in posture] == [0] + [0, 0, 0, 0, 0, 1] + [1, 1, 0]
    assert posture[1]["dist_delta_cm"] == pytest.approx(14.2)
    assert posture[-1] == {"slouch_int": 0, "dist_delta_cm": pytest.approx(0.0), "chair_lean_deg": pytest.approx(0.0)}
    assert all(tags is None for _, tags in rig.points("posture_state"))
    assert {c["reason"] for c in rig.cmds()} == {"OFF"}  # slouch is logged, it never drives the fan


NO_FACE = ov(vision_state={"drowsy_int": 0, "ear": None, "head_pitch_deg": None}, desk_env={"temp_c": 25.0})


def test_no_face_frames_never_become_the_baseline() -> None:
    rig = Rig(demo=True)
    rig.run(4, NO_FACE)
    assert rig.fusion.baseline is None
    rig.run(6, AWAKE_COOL)
    assert rig.fusion.baseline is not None and rig.fusion.baseline.pitch_neutral == 11.5
    no_face_points = [fields for fields, _ in rig.points("vision_state")][:4]
    assert all(f["ear"] is None and f["head_pitch_deg"] is None for f in no_face_points)


def test_losing_the_face_is_not_a_slouch_reading() -> None:
    rig = Rig(demo=True)
    rig.run(6, AWAKE_COOL)
    hunched_no_face = ov(vision_state={"drowsy_int": 0, "ear": None, "head_pitch_deg": None},
                         desk_env={"temp_c": 25.0, "dist_cm": 40.0})
    rig.run(8, hunched_no_face)
    assert rig.fusion.slouch_int == 0


def test_gateway_lwt_offline_stops_posture_at_once() -> None:
    rig = Rig()
    rig.run(6, AWAKE_COOL)
    rig.run(6, HUNCHED)
    assert rig.fusion.slouch_int == 1
    written = len(rig.points("posture_state"))
    rig.ingest.handle(topics.GW_STATUS, b"offline")  # its last desk_env / vision_state are still < 15 s old
    assert rig.run(3, feed=False) == ["STALE"] * 3
    after = [fields for fields, _ in rig.points("posture_state")[written:]]
    # the chair pod (ESP32) is still online, so chair_lean_deg keeps coming; nothing from the dead gateway
    assert [p["dist_delta_cm"] for p in after] == [None] * 3
    assert [p["slouch_int"] for p in after] == [1, 1, 0]  # the 3 s break counts from the LWT, not 15 s later


def test_an_old_offline_status_still_counts() -> None:
    # Status is retained and sent once. 30 s after "offline" (long past the 15 s freshness window, and
    # long enough to auto-calibrate), readings arriving without a new "online" must not bring back the
    # fan, calibration or posture_state.
    rig = Rig()
    rig.ingest.handle(topics.GW_STATUS, b"offline")
    assert set(rig.run(30)) == {"STALE"}
    assert rig.fusion.baseline is None and rig.points("posture_state") == []
    rig.ingest.handle(topics.GW_STATUS, b"online")
    assert rig.run(1) == ["DROWSY"]


def test_calibration_restarts_when_the_user_stands_up() -> None:
    rig = Rig()
    rig.run(4, AWAKE_COOL)
    rig.run(1, ov(desk_env={"seated_int": 0}))
    rig.run(5, AWAKE_COOL)
    assert rig.fusion.baseline is None  # only 4 s since sitting back down
    rig.run(1, AWAKE_COOL)
    assert rig.fusion.baseline is not None


def test_calibrate_from_outside_when_auto_is_off() -> None:
    rig = Rig(auto_calibrate=False)
    rig.run(10, AWAKE_COOL)
    assert rig.fusion.baseline is None and rig.points("posture_state") == []
    rig.fusion.calibrate(Baseline(dist_baseline_cm=60.0, pitch_neutral=10.0, chair_tilt_neutral=5.0))
    rig.run(1, AWAKE_COOL)
    assert rig.points("posture_state")[-1][0] == {"slouch_int": 0, "dist_delta_cm": pytest.approx(5.8),
                                                  "chair_lean_deg": pytest.approx(0.8)}


def test_head_down_reading_stays_off_while_the_pi_says_awake() -> None:
    # The Pi folds HEAD_DROP_DROWSY into drowsy_int (C2); reading down gives EAR ~0.26x open, so the
    # backend must not second-guess drowsy_int from head_pitch_deg + ear.
    rig = Rig()
    rig.run(6, AWAKE_COOL)  # calibrate: pitch 11.5, ear 0.18
    reading = ov(vision_state={"drowsy_int": 0, "head_pitch_deg": 50.0, "ear": 0.05}, desk_env={"temp_c": 25.0})
    assert rig.run(5, reading) == ["OFF"] * 5


def test_stop_switches_the_fan_off_now() -> None:
    rig = Rig()
    rig.run(1)
    rig.fusion.stop()
    assert rig.cmds()[-1] == {"fan_on_int": 0, "reason": "OFF"}
    assert rig.points("actuator_events")[-1] == ({"fan_on_int": 0}, {"trigger_source": "OFF"})


def test_background_loop_ticks_survives_errors_and_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fusion_mod, "TICK_S", 0.01)
    rig = Rig()
    real_tick, calls, ticked = rig.fusion.tick, [], threading.Event()

    def flaky_tick():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")
        result = real_tick()
        ticked.set()
        return result

    rig.fusion.tick = flaky_tick
    rig.fusion.start()
    assert ticked.wait(2.0)
    rig.fusion.stop()
    assert rig.cmds()[0] == {"fan_on_int": 0, "reason": "STALE"} and rig.cmds()[-1]["reason"] == "OFF"
