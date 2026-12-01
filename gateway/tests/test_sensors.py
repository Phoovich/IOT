import argparse
import threading
import time
from dataclasses import dataclass

import pytest
from gpiozero import Device
from gpiozero.pins.mock import MockFactory, MockPin
from gpiozero.pins.pi import PiPin

import sensors
from config import CONFIG
from sensors import DistanceReader

SPEED_OF_SOUND_M_S = 346.0  # plan H6: speed of sound at 25 °C
MAX_CM = 200.0  # plan H6: 2 m or more reads None
ECHO_TIMEOUT_S = 0.030  # plan §1.2: 30 ms timeout
# The 35 ms budget belongs to the Pi, where `sensors.py empty` proves it. A host stops the 30 ms wait late by up to
# a timer tick (15.6 ms on Windows, timer coalescing on macOS). This bound still catches a 100 ms per-ping wait.
HOST_MAX_CALL_S = ECHO_TIMEOUT_S + 0.020
PING_GAP_S = 0.060  # HC-SR04 measurement cycle


def round_trip_s(cm: float) -> float:
    return 2 * cm / 100 / SPEED_OF_SOUND_M_S


@dataclass
class Echo:
    """One echo pulse as wide as the round trip to `cm`, sent `after_s` after the trigger falls."""
    cm: float
    after_s: float = 0.0
    rise_seen: bool = True


class EchoPin(MockPin):
    """Echo input whose edges report chosen ticks, so a distance never depends on real timing."""

    def __init__(self, factory, info) -> None:
        super().__init__(factory, info)
        self._ticks = 0.0
        self._report = True

    def edge(self, level: bool, ticks: float, report: bool = True) -> None:
        self._ticks, self._report = ticks, report
        if level:
            self.drive_high()
        else:
            self.drive_low()

    def _call_when_changed(self) -> None:
        if self._report:
            PiPin._call_when_changed(self, self._ticks, self._state)


class TriggerPin(MockPin):
    """Trigger output: each high-to-low edge is one ping, answered by the fake sensor."""

    def __init__(self, factory, info, sensor: "FakeHCSR04") -> None:
        super().__init__(factory, info)
        self.sensor = sensor
        self._high_at = 0.0

    def _set_state(self, value) -> None:
        was = self._state
        super()._set_state(value)
        if value and not was:
            self._high_at = time.perf_counter()
        elif was and not value:
            self.sensor.ping(self._high_at, time.perf_counter() - self._high_at)


class FakeHCSR04:
    """Answers each ping with the next of `answers` (then `answer`): an Echo, or None for no echo."""

    def __init__(self, factory: MockFactory) -> None:
        self.echo = factory.pin(CONFIG.pins.echo, pin_class=EchoPin)
        factory.pin(CONFIG.pins.trig, pin_class=TriggerPin, sensor=self)
        self.answers: list[Echo | None] = []
        self.answer: Echo | None = None
        self.stall_s = 0.0
        self.ping_starts: list[float] = []
        self.trigger_widths: list[float] = []
        self._clock = 1.7e9
        self._senders: list[threading.Thread] = []

    def ping(self, started: float, width_s: float) -> None:
        self.ping_starts.append(started)
        self.trigger_widths.append(width_s)
        time.sleep(self.stall_s)
        answer = self.answers.pop(0) if self.answers else self.answer
        if answer is None:
            return
        rise = self._clock + 0.0005  # the sensor's 8-cycle burst precedes the echo
        self._clock += 1.0
        if answer.after_s:
            sender = threading.Thread(target=self._send, args=(answer, rise))
            self._senders.append(sender)
            sender.start()
        else:
            self._send(answer, rise)

    def _send(self, echo: Echo, rise: float) -> None:
        time.sleep(echo.after_s)
        self.echo.edge(True, rise, report=echo.rise_seen)
        self.echo.edge(False, rise + round_trip_s(echo.cm))

    def join(self) -> None:
        for sender in self._senders:
            sender.join()


@pytest.fixture
def factory(monkeypatch: pytest.MonkeyPatch):
    factory = MockFactory()
    monkeypatch.setattr(Device, "pin_factory", factory)
    yield factory
    factory.reset()


@pytest.fixture
def fake(factory: MockFactory):
    fake = FakeHCSR04(factory)
    yield fake
    fake.join()


@pytest.fixture
def reader(factory: MockFactory, fake: FakeHCSR04):
    reader = DistanceReader(pin_factory=factory)
    yield reader
    reader.close()


def timed_read(reader: DistanceReader) -> tuple[float | None, float]:
    t0 = time.perf_counter()
    cm = reader.read_cm()
    return cm, time.perf_counter() - t0


@pytest.mark.parametrize("cm", [30.0, 60.0, 100.0])
def test_one_ping_reads_the_distance_of_its_echo(reader: DistanceReader, fake: FakeHCSR04, cm: float) -> None:
    fake.answer = Echo(cm)
    assert reader.read_cm() == pytest.approx(cm, abs=0.5)
    assert len(fake.ping_starts) == 1
    assert fake.trigger_widths[0] >= 10e-6


def test_an_echo_that_comes_later_on_another_thread_is_still_read(reader: DistanceReader,
                                                                   fake: FakeHCSR04) -> None:
    fake.answer = Echo(60.0, after_s=0.005)
    assert reader.read_cm() == pytest.approx(60.0, abs=0.5)


def test_no_echo_reads_none_at_the_echo_timeout(reader: DistanceReader, fake: FakeHCSR04) -> None:
    fake.answer = None
    results = [timed_read(reader) for _ in range(5)]
    durations_ms = [round(s * 1000, 2) for _, s in results]
    assert [cm for cm, _ in results] == [None] * 5
    assert max(s for _, s in results) <= HOST_MAX_CALL_S, durations_ms
    assert len(fake.ping_starts) == 5


def test_an_echo_still_high_reads_none_without_a_ping_or_a_wait(reader: DistanceReader, fake: FakeHCSR04) -> None:
    fake.answer = Echo(30.0)
    fake.echo.drive_high()
    cm, seconds = timed_read(reader)
    assert cm is None
    assert fake.ping_starts == []
    assert seconds < ECHO_TIMEOUT_S / 2


@pytest.mark.parametrize("cm, expected", [(199.0, 199.0), (MAX_CM + 1, None), (350.0, None)])
def test_two_metres_or_more_reads_none(reader: DistanceReader, fake: FakeHCSR04, cm: float,
                                       expected: float | None) -> None:
    fake.answer = Echo(cm)
    assert reader.read_cm() == (None if expected is None else pytest.approx(expected, abs=0.5))


def test_a_fall_without_a_rise_reads_none(reader: DistanceReader, fake: FakeHCSR04) -> None:
    fake.answer = Echo(30.0, rise_seen=False)
    assert reader.read_cm() is None


def test_median_of_five_uses_the_valid_reads_and_paces_the_pings(reader: DistanceReader, fake: FakeHCSR04) -> None:
    fake.answers = [Echo(30.0), Echo(31.0), None, Echo(29.0), Echo(30.5)]
    assert reader.median_cm(5) == pytest.approx(30.25, abs=0.01)
    gaps = [b - a for a, b in zip(fake.ping_starts, fake.ping_starts[1:])]
    assert len(fake.ping_starts) == 5
    assert min(gaps) >= PING_GAP_S - 0.001, gaps


def test_median_of_three_valid_in_five_is_their_median(reader: DistanceReader, fake: FakeHCSR04) -> None:
    fake.answers = [None, Echo(40.0), None, Echo(42.0), Echo(41.0)]
    assert reader.median_cm(5) == pytest.approx(41.0, abs=0.01)


def test_median_without_a_valid_majority_is_none(reader: DistanceReader, fake: FakeHCSR04) -> None:
    fake.answers = [None, Echo(40.0), None, Echo(42.0), None]
    assert reader.median_cm(5) is None


def run_distance(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], fake: FakeHCSR04,
                 targets: list[float], echoes: list[Echo | None]) -> tuple[int, list[str], list[str]]:
    prompts: list[str] = []
    placed = iter(echoes)

    def enter(prompt: str = "") -> str:
        prompts.append(prompt)
        fake.answer = next(placed)
        return ""

    monkeypatch.setattr("builtins.input", enter)
    code = sensors.cmd_distance(argparse.Namespace(targets=targets))
    return code, prompts, capsys.readouterr().out.splitlines()


def test_cli_distance_passes_when_every_median_is_within_3_cm(monkeypatch, capsys, fake: FakeHCSR04) -> None:
    code, prompts, out = run_distance(monkeypatch, capsys, fake, [30.0, 60.0, 100.0],
                                      [Echo(32.5), Echo(60.0), Echo(97.5)])
    assert code == 0 and out[-1].endswith("-> PASS")
    assert prompts == [f"place a flat target at {t} cm, then press Enter" for t in (30, 60, 100)]
    assert "32.5 32.5 32.5 32.5 32.5" in out[0]


@pytest.mark.parametrize("echo", [Echo(64.0), None], ids=["4 cm off", "no echo"])
def test_cli_distance_fails_when_one_target_is_off_or_silent(monkeypatch, capsys, fake: FakeHCSR04,
                                                            echo: Echo | None) -> None:
    code, _, out = run_distance(monkeypatch, capsys, fake, [30.0, 60.0], [Echo(30.0), echo])
    assert code == 2 and out[-1].endswith("-> FAIL")
    if echo is None:
        assert "none none none none none" in out[1]


def test_cli_empty_passes_when_every_read_is_none_and_quick(monkeypatch, capsys, fake: FakeHCSR04) -> None:
    monkeypatch.setattr(sensors, "EMPTY_MAX_CALL_S", HOST_MAX_CALL_S)
    fake.answer = None
    code = sensors.cmd_empty(argparse.Namespace(reads=5))
    out = capsys.readouterr().out.splitlines()
    assert code == 0 and out[-1].endswith(f"-> PASS (want every read pinged and None, each call <= {HOST_MAX_CALL_S * 1000:g} ms)"), out[-1]
    assert "reads=5 pinged=5 none=5 values=0" in out[-1]
    assert len(fake.ping_starts) == 5


def test_cli_empty_fails_when_the_echo_is_stuck_high_and_nothing_pings(monkeypatch, capsys, fake: FakeHCSR04) -> None:
    def stuck_high_reader() -> DistanceReader:
        reader = DistanceReader()
        fake.echo.drive_high()  # after the reader, whose pull-down setup drives the mock pin low
        return reader

    monkeypatch.setattr(sensors, "DistanceReader", stuck_high_reader)
    code = sensors.cmd_empty(argparse.Namespace(reads=3))
    last = capsys.readouterr().out.splitlines()[-1]
    assert code == 2 and "reads=3 pinged=0 none=3 values=0" in last and "-> FAIL" in last
    assert fake.ping_starts == []


@pytest.mark.parametrize("reads", ["0", "-3"])
def test_cli_empty_rejects_fewer_than_one_read(capsys, reads: str) -> None:
    with pytest.raises(SystemExit) as exit_info:
        sensors.main(["empty", "--reads", reads])
    assert exit_info.value.code == 2
    assert "must be at least 1" in capsys.readouterr().err


def test_cli_empty_fails_on_any_distance(capsys, fake: FakeHCSR04) -> None:
    fake.answers = [None, Echo(150.0), None]
    code = sensors.cmd_empty(argparse.Namespace(reads=3))
    last = capsys.readouterr().out.splitlines()[-1]
    assert code == 2 and "-> FAIL" in last
    assert "values=1 (150.0)" in last


def test_cli_empty_fails_on_a_call_slower_than_the_bound(monkeypatch, capsys, fake: FakeHCSR04) -> None:
    monkeypatch.setattr(sensors, "EMPTY_MAX_CALL_S", HOST_MAX_CALL_S)
    fake.answer = None
    fake.stall_s = 0.030  # 30 ms stall + 30 ms echo timeout is over the 50 ms bound
    code = sensors.cmd_empty(argparse.Namespace(reads=2))
    last = capsys.readouterr().out.splitlines()[-1]
    assert code == 2 and "pinged=2 none=2 values=0" in last and "-> FAIL" in last


def fake_w1(tmp_path, text: str | None, name: str = "28-0316a2795c1f") -> str:
    """A fake /sys/bus/w1/devices folder; returns the glob pattern for its temperature files."""
    if text is not None:
        (tmp_path / name).mkdir()
        (tmp_path / name / "temperature").write_text(text)
    return str(tmp_path / "28-*" / "temperature")


@pytest.mark.parametrize("text,want", [("24812\n", 24.812), ("-1500\n", -1.5), ("31000", 31.0)])
def test_read_c_converts_millidegrees(tmp_path, text: str, want: float) -> None:
    assert sensors.TemperatureReader(fake_w1(tmp_path, text)).read_c() == want


@pytest.mark.parametrize("text", [None, "", "garbage", "85000\n"])
def test_read_c_is_none_for_a_missing_device_or_a_failed_read(tmp_path, text: str | None) -> None:
    assert sensors.TemperatureReader(fake_w1(tmp_path, text)).read_c() is None


def test_read_c_is_none_when_the_read_raises(tmp_path) -> None:
    pattern = fake_w1(tmp_path, None)
    (tmp_path / "28-0316a2795c1f" / "temperature").mkdir(parents=True)  # reading a directory raises OSError
    assert sensors.TemperatureReader(pattern).read_c() is None


def test_read_c_finds_a_device_that_appears_after_the_reader(tmp_path) -> None:
    reader = sensors.TemperatureReader(fake_w1(tmp_path, None))
    assert reader.read_c() is None
    fake_w1(tmp_path, "20000")
    assert reader.read_c() == 20.0


def test_cli_temp_prints_each_reading_and_fails_on_a_miss(monkeypatch, capsys, tmp_path) -> None:
    pattern = fake_w1(tmp_path, "24812")
    real = sensors.TemperatureReader
    monkeypatch.setattr(sensors, "TemperatureReader", lambda: real(pattern))
    monkeypatch.setattr(sensors.time, "sleep", lambda s: None)
    assert sensors.main(["temp", "--reads", "2"]) == 0
    assert capsys.readouterr().out.count("temp_c=24.812") == 2
    (tmp_path / "28-0316a2795c1f" / "temperature").unlink()
    assert sensors.main(["temp", "--reads", "1"]) == 2
    assert "temp_c=none" in capsys.readouterr().out


@pytest.fixture
def temp_fps_rig(monkeypatch, tmp_path):
    """A DS18B20 in a fake w1 tree, a fake camera stack, and a clock the fake frames advance.

    Returns a setter for the fps the camera gives while main.py's poll thread ("temp") is alive.
    """
    import vision

    pattern = fake_w1(tmp_path, "24812")
    real = sensors.TemperatureReader
    monkeypatch.setattr(sensors, "TemperatureReader", lambda: real(pattern))
    clock = [0.0]
    monkeypatch.setattr(sensors, "time", type("FakeTime", (), {"monotonic": staticmethod(lambda: clock[0])}))
    fps_when_polling = [30.0]

    def fake_frames(cap, live):
        while True:
            polling = any(t.name == "temp" for t in threading.enumerate())
            clock[0] += 1 / (fps_when_polling[0] if polling else 30.0)
            yield None, 0

    class FakePipeline:
        def process(self, frame, ts_ms):
            return None, frame

        def close(self) -> None:
            pass

    monkeypatch.setattr(vision, "VisionPipeline", FakePipeline)
    monkeypatch.setattr(vision, "open_source", lambda source: type("Cap", (), {"release": lambda self: None})())
    monkeypatch.setattr(vision, "frames", fake_frames)
    return lambda fps: fps_when_polling.__setitem__(0, fps)


@pytest.mark.parametrize("fps_on,code,verdict", [(30.0, 0, "PASS"), (29.2, 0, "PASS"), (28.0, 2, "FAIL")])
def test_cli_temp_fps_compares_fps_with_the_poll_thread_off_and_on(temp_fps_rig, capsys, fps_on: float, code: int,
                                                                    verdict: str) -> None:
    temp_fps_rig(fps_on)
    assert sensors.main(["temp-fps", "--seconds", "60", "--window", "15", "--source", "0"]) == code
    out = capsys.readouterr().out
    assert out.count("window warm-up") == 1 and out.count("window off") == 2 and out.count("window on") == 2
    last = out.strip().splitlines()[-1]
    assert "windows=2 off+2 on fps_off=30.00" in last and f"fps_on={fps_on:.2f}" in last and f"-> {verdict}" in last
    assert not any(t.name == "temp" for t in threading.enumerate())  # every poll thread was joined


def test_cli_temp_fps_cannot_run_without_a_reading(monkeypatch, capsys, tmp_path) -> None:
    real = sensors.TemperatureReader
    monkeypatch.setattr(sensors, "TemperatureReader", lambda: real(fake_w1(tmp_path, None)))
    assert sensors.main(["temp-fps"]) == 1
    assert "dtoverlay=w1-gpio-pi5,gpiopin=4" in capsys.readouterr().err
