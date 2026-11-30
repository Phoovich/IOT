import http.client
import json
import queue
import time
from collections.abc import Iterator
from types import SimpleNamespace

import numpy as np
import pytest

import webpreview
from webpreview import WebPreview


@pytest.fixture
def preview() -> Iterator[WebPreview]:
    p = WebPreview(0, queue.Queue(), host="127.0.0.1")
    yield p
    if not p.closed:
        p.close()


def request(p: WebPreview, method: str, path: str) -> http.client.HTTPResponse:
    conn = http.client.HTTPConnection("127.0.0.1", p.port, timeout=5)
    conn.request(method, path)
    return conn.getresponse()


def test_the_page_and_the_latest_status_are_served(preview: WebPreview) -> None:
    preview.publish(np.zeros((48, 64, 3), np.uint8), {"gate": "lifted", "phone_conf": 0.83})
    page = request(preview, "GET", "/")
    assert page.status == 200 and b"/stream.mjpg" in page.read()
    status = request(preview, "GET", "/status")
    assert json.loads(status.read()) == {"gate": "lifted", "phone_conf": 0.83}


def test_the_stream_sends_the_published_frame_as_jpeg(preview: WebPreview) -> None:
    preview.publish(np.full((48, 64, 3), 200, np.uint8), {})
    resp = request(preview, "GET", "/stream.mjpg")
    assert resp.getheader("Content-Type") == "multipart/x-mixed-replace; boundary=frame"
    head = resp.readline() + resp.readline() + resp.readline() + resp.readline()
    assert head.startswith(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: ")
    length = int(head.split(b"Content-Length: ")[1].split(b"\r\n")[0])
    jpg = resp.read(length)
    assert jpg[:2] == b"\xff\xd8" and jpg[-2:] == b"\xff\xd9"  # JPEG start and end markers


def test_each_check_gets_its_own_page() -> None:
    crops = WebPreview(0, queue.Queue(), page="crops", host="127.0.0.1")
    try:
        body = request(crops, "GET", "/").read()
    finally:
        crops.close()
    assert b"C4" in body and b"/stream.mjpg" in body and b"<style>" in body
    with pytest.raises(KeyError):
        WebPreview(0, queue.Queue(), page="nope", host="127.0.0.1")


def test_the_buttons_send_the_same_lines_as_the_terminal(preview: WebPreview) -> None:
    assert request(preview, "POST", "/toggle").status == 204
    assert request(preview, "POST", "/stop").status == 204
    assert [preview.commands.get_nowait(), preview.commands.get_nowait()] == ["", "q"]
    assert request(preview, "POST", "/other").status == 404


def test_close_ends_an_open_stream(preview: WebPreview) -> None:
    resp = request(preview, "GET", "/stream.mjpg")  # no frame published yet: the handler waits
    preview.close()
    assert resp.read() == b""


def test_closing_a_closed_page_does_nothing(preview: WebPreview) -> None:
    preview.close()
    start = time.monotonic()
    preview.close(linger_s=5.0)  # no second linger, no second shutdown
    assert preview.closed and time.monotonic() - start < 0.5


def test_ctrl_c_during_the_linger_still_stops_the_server(preview: WebPreview,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    def ctrl_c(seconds: float) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(webpreview, "time", SimpleNamespace(sleep=ctrl_c, monotonic=time.monotonic))
    preview.close(linger_s=2.0)  # returns instead of raising
    assert preview.closed
    with pytest.raises(OSError):  # nothing listens on the port any more
        request(preview, "GET", "/status")
