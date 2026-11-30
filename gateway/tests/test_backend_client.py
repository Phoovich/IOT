"""M7 gateway → backend client, against httpx.MockTransport (no backend, no camera, no MediaPipe)."""

import threading
import time

import httpx
import pytest

from backend_client import BackendClient

JPEG = b"\xff\xd8\xff\xe0 jpeg \xff\xd9"


class Clock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


class Backend:
    """Records requests; answers verify-phone with `verify` (status, headers, json)."""

    def __init__(self, verify: tuple[int, dict, dict] = (200, {}, {"using_phone_int": 1})) -> None:
        self.paths: list[str] = []
        self.bodies: list[bytes] = []
        self.verify = verify
        self.seen = threading.Event()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(request.url.path)
        self.bodies.append(request.content)
        self.seen.set()
        if request.url.path == "/api/verify-phone":
            status, headers, body = self.verify
            return httpx.Response(status, headers=headers, json=body)
        return httpx.Response(200, json={"ok": True})


def _client(backend: Backend, clock: Clock) -> BackendClient:
    http = httpx.Client(base_url="http://backend", transport=httpx.MockTransport(backend))
    return BackendClient(period_s=1.5, http=http, clock=clock)


def _drain(client: BackendClient, backend: Backend, n: int) -> None:
    deadline = time.monotonic() + 3
    while len(backend.paths) < n and time.monotonic() < deadline:
        time.sleep(0.01)


def test_frames_every_period() -> None:
    clock, backend = Clock(), Backend()
    client = _client(backend, clock).start()
    try:
        assert client.want_frame()
        client.offer_frame(JPEG)
        assert not client.want_frame()
        _drain(client, backend, 1)  # else the next offer replaces this frame in the slot (newest wins)
        clock.t += 1.4
        assert not client.want_frame()
        clock.t += 0.1
        assert client.want_frame()
        client.offer_frame(JPEG)
        _drain(client, backend, 2)
    finally:
        client.close()
    assert backend.paths == ["/api/upload-frame", "/api/upload-frame"]
    assert b'name="file"' in backend.bodies[0] and JPEG in backend.bodies[0]
    assert client.counts["frame_ok"] == 2


@pytest.mark.parametrize(("conf", "want"), [(0.0, False), (0.29, False), (0.30, True), (0.47, True),
                                            (0.60, True), (0.61, False), (0.95, False)])
def test_crops_only_in_the_ambiguous_band(conf: float, want: bool) -> None:
    client = _client(Backend(), Clock())
    assert client.want_crop(conf) is want
    client.close()


def test_crop_posts_verify_and_keeps_the_verdict() -> None:
    clock, backend = Clock(), Backend()
    client = _client(backend, clock).start()
    try:
        client.offer_crop(JPEG)
        assert not client.want_crop(0.5)
        _drain(client, backend, 1)
        deadline = time.monotonic() + 2
        while client.last_verdict is None and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        client.close()
    assert backend.paths == ["/api/verify-phone"]
    assert client.last_verdict == {"using_phone_int": 1} and client.counts["verify_ok"] == 1


def test_retry_after_holds_crops_back() -> None:
    clock, backend = Clock(), Backend(verify=(429, {"retry-after": "9"}, {"detail": "throttled"}))
    client = _client(backend, clock).start()
    try:
        client.offer_crop(JPEG)
        _drain(client, backend, 1)
        deadline = time.monotonic() + 2
        while client.counts["verify_429"] == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        clock.t += 1.5
        assert not client.want_crop(0.5)  # the period passed, Retry-After has not
        clock.t += 7.6
        assert client.want_crop(0.5)
    finally:
        client.close()


def test_backend_down_is_counted_not_raised() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    http = httpx.Client(base_url="http://backend", transport=httpx.MockTransport(down))
    client = BackendClient(http=http, clock=Clock()).start()
    try:
        client.offer_frame(JPEG)
        client.offer_crop(JPEG)
        deadline = time.monotonic() + 2
        while sum(client.counts.values()) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        client.close()
    assert client.counts["frame_error"] == 1 and client.counts["crop_error"] == 1


def test_only_the_newest_frame_is_sent() -> None:
    clock, backend = Clock(), Backend()
    client = _client(backend, clock)  # not started: frames pile up in the slot
    client.offer_frame(b"\xff\xd8\xff old \xff\xd9")
    client.offer_frame(JPEG)
    client.start()
    try:
        _drain(client, backend, 1)
        time.sleep(0.1)
    finally:
        client.close()
    assert backend.paths == ["/api/upload-frame"] and JPEG in backend.bodies[0]
    assert client.counts["frame_dropped"] == 1
