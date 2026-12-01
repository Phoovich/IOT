"""Fusion (M5, docs/plan.md §1.4, §1.4b): latest readings → fan decision, slouch, posture_state, desk/fan/cmd.

decide_fan is pure (no I/O, no clock reads). `Fusion` keeps the little state the rules need
(drowsy hold, HEAT latch, slouch window, calibration) and does the I/O. Once per second it reads
`Ingest.latest`, writes one posture_state point, and publishes desk/fan/cmd when the command changes and
every 5 s. Every publish also writes one actuator_events point (trigger_source = reason).
"""

import logging
import math
import threading
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from . import topics
from .config import SETTINGS
from .models import FanCmd
from .mqtt_ingest import Ingest, Writer
from .slouch import (
    HOLD_S,
    HOLD_S_DEMO,
    Baseline,
    PostureTick,
    baseline_from,
    chair_lean_deg,
    decide_slouch,
    dist_delta_cm,
    window_s,
)

log = logging.getLogger(__name__)

FanReason = Literal["AWAY", "STALE", "DROWSY", "HEAT", "OFF"]

TICK_S = 1.0
DROWSY_HOLD_S = 60.0
DROWSY_HOLD_S_DEMO = 10.0
# Topics the fan rule reads. Any one older than stale_after_s, or never received, means STALE.
FAN_INPUTS = (topics.DESK_ENV, topics.VISION_STATE, topics.POSTURE_LIGHT)


@dataclass(frozen=True)
class FusionInput:
    seated_int: int | None  # None = no reading yet
    drowsy_int: int | None  # the Pi's verdict; C2 already folds HEAD_DROP_DROWSY into it
    light_ok_int: int | None
    temp_c: float | None  # None = no reading, or the DS18B20 reported null: HEAT cannot fire
    oldest_input_age_s: float  # age of the stalest FAN_INPUTS reading; inf if one never arrived
    node_online: bool  # desk/node/status != "offline"
    gw_online: bool  # desk/gw/status != "offline"
    drowsy_hold_remaining_s: float  # > 0 keeps a DROWSY fan on (hold >= 60 s, demo 10 s)
    heat_latched: bool = False


@dataclass(frozen=True)
class FanDecision:
    on: bool
    reason: FanReason


def drowsy_signal(state: FusionInput) -> bool:
    """Drowsiness that may switch the fan on. The camera is trusted only while light_ok_int == 1."""
    return state.drowsy_int == 1 and state.light_ok_int == 1


def heat_on(latched: bool, temp_c: float | None) -> bool:
    if temp_c is None:
        return False
    return temp_c > SETTINGS.heat_on_c or (latched and temp_c >= SETTINGS.heat_off_c)


def decide_fan(state: FusionInput) -> FanDecision:
    """§1.4, first match wins."""
    if state.seated_int == 0:
        return FanDecision(False, "AWAY")
    if (state.oldest_input_age_s > SETTINGS.stale_after_s or not (state.node_online and state.gw_online)
            or None in (state.seated_int, state.drowsy_int, state.light_ok_int)):
        return FanDecision(False, "STALE")
    if drowsy_signal(state) or state.drowsy_hold_remaining_s > 0:
        return FanDecision(True, "DROWSY")
    if heat_on(state.heat_latched, state.temp_c):
        return FanDecision(True, "HEAT")
    return FanDecision(False, "OFF")


def _status(latest: dict, topic: str) -> str | None:
    reading = latest.get(topic)
    return reading.value if reading else None


class Publisher(Protocol):  # paho.mqtt.client.Client fits
    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> Any: ...

    def is_connected(self) -> bool: ...


class Fusion:
    def __init__(
        self, ingest: Ingest, writer: Writer, publisher: Publisher, session_id: Callable[[], str],
        clock: Callable[[], float] | None = None, demo: bool = SETTINGS.demo_mode, auto_calibrate: bool = True,
    ) -> None:
        self.ingest, self.writer, self.publisher, self.session_id = ingest, writer, publisher, session_id
        self.clock = clock or ingest.clock  # the same clock that stamps Reading.received_at
        self.slouch_hold_s = HOLD_S_DEMO if demo else HOLD_S
        self.drowsy_hold_s = DROWSY_HOLD_S_DEMO if demo else DROWSY_HOLD_S
        # With no stored baseline (M6), take one from the first CALIBRATE_S of upright sitting.
        self.auto_calibrate = auto_calibrate
        self.baseline: Baseline | None = None
        # Called with (baseline, source) after every new baseline; M6 stores it in SQLite.
        self.on_baseline: Callable[[Baseline, str], None] | None = None
        self._calib_done: threading.Event | None = None  # set while /api/calibrate waits for a fresh baseline
        self.decision: FanDecision | None = None
        self.slouch_int: int | None = None
        self.counts: Counter[str] = Counter()
        self._calib: list[PostureTick] = []
        self._window: deque[PostureTick] = deque()
        self._hold_until = -math.inf
        self._heat = False
        self._sent: FanCmd | None = None
        self._sent_at = -math.inf
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def calibrate(self, baseline: Baseline, source: str = "api") -> None:
        with self._lock:
            self.baseline, self.slouch_int = baseline, None
            self._calib.clear()
            self._window.clear()
        log.info("baseline (%s): dist=%.1f cm pitch=%.1f deg chair_tilt=%s ear=%s", source,
                 baseline.dist_baseline_cm, baseline.pitch_neutral, baseline.chair_tilt_neutral, baseline.ear_baseline)
        if self.on_baseline is not None:
            try:
                self.on_baseline(baseline, source)
            except Exception:  # noqa: BLE001 - the baseline is in use even if storing it failed
                self.counts["baseline_store_failed"] += 1
                log.exception("storing the %s baseline failed", source)

    def clear_baseline(self) -> None:
        """New session (End Session, D3): drop the baseline; the next 5 s upright or a Calibrate sets one."""
        with self._lock:
            self.baseline, self.slouch_int = None, None
            self._calib.clear()
            self._window.clear()
        log.info("baseline cleared (new session)")

    def request_calibration(self) -> threading.Event:
        """Calibrate (/api/calibrate): collect a fresh CALIBRATE_S upright baseline with the same rule as the
        automatic one. The old baseline stays in use until the new one is complete. Returns an Event set when the
        new baseline is in place (and passed to on_baseline); a request already running is joined."""
        with self._lock:
            if self._calib_done is None or self._calib_done.is_set():
                self._calib_done = threading.Event()
                self._calib.clear()
            return self._calib_done

    def cancel_calibration(self) -> None:
        with self._lock:
            if self.calibrating:
                self._calib_done = None
                self._calib.clear()

    @property
    def calibrating(self) -> bool:
        done = self._calib_done
        return done is not None and not done.is_set()

    def tick(self) -> FanDecision:
        """One fusion step. Writer and publisher errors are logged and counted, never raised."""
        with self._lock:
            now = self.clock()
            latest = dict(self.ingest.latest)  # snapshot: paho's thread keeps updating the dict
            fresh = {t: r.value for t, r in latest.items() if now - r.received_at <= SETTINGS.stale_after_s}
            # A device whose LWT says offline contributes nothing, even if its last reading is < 15 s old.
            # Status is retained and sent once, so it is read from `latest`, never aged out.
            gw_up, node_up = (_status(latest, t) != "offline" for t in (topics.GW_STATUS, topics.NODE_STATUS))
            env = fresh.get(topics.DESK_ENV) if gw_up else None
            vis = fresh.get(topics.VISION_STATE) if gw_up else None
            pl = fresh.get(topics.POSTURE_LIGHT) if node_up else None
            tick = PostureTick(
                t_s=now,
                seated_int=env.seated_int if env else 0,
                dist_cm=env.dist_cm if env else None,
                head_pitch_deg=vis.head_pitch_deg if vis else None,
                ear=vis.ear if vis else None,
                chair_tilt_deg=pl.chair_tilt_deg if pl else None,
            )
            self._auto_calibrate(tick)
            self._window.append(tick)
            while self._window[0].t_s < now - window_s(self.slouch_hold_s):
                self._window.popleft()

            decision = self._decide(now, latest)
            if self.baseline is not None:
                self._update_posture(tick)
            self._send(FanCmd(fan_on_int=int(decision.on), reason=decision.reason), now)
            return decision

    def _auto_calibrate(self, tick: PostureTick) -> None:
        requested = self.calibrating
        if not requested and (self.baseline is not None or not self.auto_calibrate):
            return
        if tick.seated_int == 1 and tick.dist_cm is not None and tick.head_pitch_deg is not None:
            self._calib.append(tick)
        else:
            self._calib.clear()  # the upright stretch must be unbroken
        baseline = baseline_from(self._calib)
        if baseline is not None:
            self.calibrate(baseline, source="api" if requested else "auto")
            if requested and self._calib_done is not None:
                self._calib_done.set()

    def _decide(self, now: float, latest: dict) -> FanDecision:
        def value(topic: str) -> Any:
            reading = latest.get(topic)
            return reading.value if reading else None

        env, vis, pl = value(topics.DESK_ENV), value(topics.VISION_STATE), value(topics.POSTURE_LIGHT)
        state = FusionInput(
            seated_int=env.seated_int if env else None,
            drowsy_int=vis.drowsy_int if vis else None,
            light_ok_int=pl.light_ok_int if pl else None,
            temp_c=env.temp_c if env else None,
            oldest_input_age_s=max(now - latest[t].received_at if t in latest else math.inf for t in FAN_INPUTS),
            node_online=_status(latest, topics.NODE_STATUS) != "offline",
            gw_online=_status(latest, topics.GW_STATUS) != "offline",
            drowsy_hold_remaining_s=max(0.0, self._hold_until - now),
            heat_latched=self._heat,
        )
        decision = decide_fan(state)
        if decision.reason == "DROWSY" and drowsy_signal(state):
            self._hold_until = now + self.drowsy_hold_s  # re-armed while drowsiness is still seen
        elif decision.reason in ("AWAY", "STALE"):
            self._hold_until = -math.inf  # standing up or losing a device ends the hold
        self._heat = heat_on(self._heat, state.temp_c)
        if decision != self.decision:
            log.info("fan %s %s (seated=%s drowsy=%s light_ok=%s temp_c=%s oldest_input=%.1fs)",
                     "ON" if decision.on else "OFF", decision.reason, state.seated_int, state.drowsy_int,
                     state.light_ok_int, state.temp_c, state.oldest_input_age_s)
        self.decision = decision
        return decision

    def _update_posture(self, tick: PostureTick) -> None:
        baseline = self.baseline
        slouch = decide_slouch(self._window, baseline, self.slouch_hold_s)
        if slouch != self.slouch_int:
            log.info("slouch_int=%d (dist_delta=%s cm)", slouch, dist_delta_cm(tick.dist_cm, baseline))
        self.slouch_int = slouch
        if tick.dist_cm is None and tick.head_pitch_deg is None and tick.chair_tilt_deg is None:
            return  # every posture input is stale: nothing new to log
        self._write("posture_state", {
            "slouch_int": slouch,
            "dist_delta_cm": dist_delta_cm(tick.dist_cm, baseline),
            "chair_lean_deg": chair_lean_deg(tick.chair_tilt_deg, baseline),
        })

    def _send(self, cmd: FanCmd, now: float) -> None:
        """desk/fan/cmd on change and every fan_cmd_refresh_s (§1.3 C1)."""
        if cmd == self._sent and now - self._sent_at < SETTINGS.fan_cmd_refresh_s:
            return
        if not self.publisher.is_connected():
            return  # never queue: paho would replay old commands after a reconnect. The next tick retries.
        if self._publish(cmd):
            self._sent, self._sent_at = cmd, now

    def _publish(self, cmd: FanCmd, wait_s: float = 0.0) -> bool:
        try:
            info = self.publisher.publish(topics.FAN_CMD, cmd.model_dump_json(), qos=1, retain=False)
            if getattr(info, "rc", 0):
                raise RuntimeError(f"publish rc={info.rc}")
            if wait_s:
                info.wait_for_publish(timeout=wait_s)
        except Exception:  # noqa: BLE001 - the loop must keep refreshing the command
            self.counts["publish_failed"] += 1
            log.exception("publish %s failed", topics.FAN_CMD)
            return False
        self.counts["fan_cmd"] += 1
        self._write("actuator_events", {"fan_on_int": cmd.fan_on_int}, {"trigger_source": cmd.reason})
        return True

    def _write(self, measurement: str, fields: dict[str, Any], tags: dict[str, str] | None = None) -> None:
        try:
            self.writer.write_point(measurement, fields, self.session_id(), tags)
        except Exception:  # noqa: BLE001
            self.counts["write_failed"] += 1
            log.exception("write failed for %s", measurement)

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="fusion", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(TICK_S):
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - keep ticking: the ESP32 guard needs the 5 s refresh
                log.exception("fusion tick failed")

    def stop(self, wait_s: float = 2.0) -> None:
        """Stop ticking and switch the fan off now, instead of waiting for the ESP32's 15 s guard."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=wait_s)
            self._thread = None
        if self.publisher.is_connected():
            self._publish(FanCmd(fan_on_int=0, reason="OFF"), wait_s=wait_s)
