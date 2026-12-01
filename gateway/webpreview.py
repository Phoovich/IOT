"""Temporary LAN web pages for the checks on the headless Pi: `python vision.py phone --web` (C3) and
`python vision.py crops --web` (C4).

The page shows the annotated camera frames as MJPEG, the live gate, phone_conf and fps, and Dock/Lift and
Finish buttons. The buttons put the same lines into the command queue that Enter and "q" put there from the
terminal, so the check loop has one control path. Frames go only to open browser tabs and are never saved,
but anyone on the network can watch while the page runs, so run it only during the check.

The camera loop calls publish() once per frame, which only stores a reference. The HTTP threads do the JPEG
encoding (cv2.imencode releases the GIL), capped at STREAM_FPS, so the loop's fps changes little.
"""

from __future__ import annotations

import json
import platform
import queue
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import cv2
import numpy as np

STREAM_FPS = 15.0
JPEG_QUALITY = 70


class WebPreview:
    def __init__(self, port: int, commands: queue.Queue[str], page: str = "phone", host: str = "0.0.0.0") -> None:
        """page names the check the page shows: a key of PAGES."""
        self.commands = commands
        self.html = PAGES[page].encode()
        self._cond = threading.Condition()
        self._frame: np.ndarray | None = None
        self._seq = 0
        self._status: dict[str, Any] = {}
        self._closed = False
        self._server = ThreadingHTTPServer((host, port), _handler(self))
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def publish(self, frame: np.ndarray, status: dict[str, Any]) -> None:
        """The newest annotated frame and status. The caller must not modify the frame afterwards."""
        with self._cond:
            self._frame, self._status = frame, status
            self._seq += 1
            self._cond.notify_all()

    def status(self) -> dict[str, Any]:
        with self._cond:
            return self._status

    def next_frame(self, after: int, timeout: float) -> tuple[np.ndarray | None, int]:
        """The first frame published after sequence number `after`, or (None, after) on timeout or close."""
        with self._cond:
            self._cond.wait_for(lambda: self._seq > after or self._closed, timeout)
            if self._closed or self._seq <= after:
                return None, after
            return self._frame, self._seq

    def close(self, linger_s: float = 0.0) -> None:
        """Keep serving the last status for linger_s, so an open page can show the verdict, then stop.

        A Ctrl+C during the linger cuts it short and the server still stops. Closing a closed page does nothing.
        """
        if self._closed:
            return
        if linger_s > 0:
            try:
                time.sleep(linger_s)
            except KeyboardInterrupt:
                pass
        with self._cond:
            self._closed = True
            self._cond.notify_all()
        self._server.shutdown()
        self._server.server_close()

    @property
    def closed(self) -> bool:
        return self._closed

    def urls(self) -> list[str]:
        return [f"http://{platform.node()}.local:{self.port}/"] + [f"http://{ip}:{self.port}/" for ip in _lan_ips()]


def _lan_ips() -> list[str]:
    """The address of the interface that routes outward. A UDP connect sends no packet."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return [s.getsockname()[0]]
    except OSError:
        return []


def _handler(preview: WebPreview) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/":
                self._send(200, "text/html; charset=utf-8", preview.html)
            elif self.path == "/status":
                self._send(200, "application/json", json.dumps(preview.status()).encode())
            elif self.path == "/stream.mjpg":
                self._stream()
            else:
                self._send(404, "text/plain", b"not found")

        def do_POST(self) -> None:
            line = {"/toggle": "", "/stop": "q"}.get(self.path)
            if line is None:
                self._send(404, "text/plain", b"not found")
                return
            preview.commands.put(line)
            self._send(204, "text/plain", b"")

        def _send(self, code: int, kind: str, body: bytes) -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _stream(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            seq, last_sent = 0, 0.0
            while not preview.closed:
                frame, seq = preview.next_frame(seq, timeout=1.0)
                if frame is None:
                    continue
                ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
                if not ok:
                    continue
                data = jpg.tobytes()
                try:
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(data))
                    self.wfile.write(data + b"\r\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    return
                wait = 1 / STREAM_FPS - (time.monotonic() - last_sent)
                if wait > 0:
                    time.sleep(wait)
                last_sent = time.monotonic()

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 (BaseHTTPRequestHandler's name)
            pass

    return Handler


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FocusDesk C3 check</title>
<style>
  :root { --bg:#f6f6f4; --fg:#1c1c1a; --muted:#6b6b66; --card:#fff; --line:#e2e2dc;
          --ok:#1f7a3a; --warn:#b26a00; --bad:#b3261e; --accent:#2457c5; }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#141413; --fg:#ecece8; --muted:#9a9a93; --card:#1e1e1c; --line:#33332f;
            --ok:#4cc276; --warn:#e3a33a; --bad:#f07068; --accent:#7aa2ff; }
  }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--fg); font:15px/1.45 system-ui, sans-serif; }
  main { max-width:1100px; margin:0 auto; padding:16px; display:grid; gap:16px; grid-template-columns:1fr; }
  @media (min-width: 900px) { main { grid-template-columns: 3fr 2fr; } }
  h1 { font-size:18px; margin:0 0 4px; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:14px; }
  img { width:100%; display:block; border-radius:8px; background:#000; aspect-ratio:4/3; object-fit:contain; }
  .gate { font-size:22px; font-weight:700; }
  .big { font-size:44px; font-weight:800; font-variant-numeric:tabular-nums; }
  .muted { color:var(--muted); }
  .ok { color:var(--ok); } .warn { color:var(--warn); } .bad { color:var(--bad); }
  .row { display:flex; gap:10px; flex-wrap:wrap; margin-top:12px; }
  button { font:inherit; font-weight:700; padding:14px 18px; border-radius:10px; border:0; cursor:pointer; flex:1; }
  #toggle { background:var(--accent); color:#fff; }
  #stop { background:transparent; color:var(--bad); border:2px solid var(--bad); }
  button:disabled { opacity:.4; cursor:default; }
  table { width:100%; border-collapse:collapse; font-variant-numeric:tabular-nums; }
  td { padding:6px 0; border-bottom:1px solid var(--line); }
  td:last-child { text-align:right; }
  pre { white-space:pre-wrap; word-break:break-word; font-size:12px; margin:8px 0 0; }
  ol { margin:6px 0 0; padding-left:20px; }
</style>
</head>
<body>
<main>
  <section class="card">
    <h1>FocusDesk C3: what the camera sees</h1>
    <img src="/stream.mjpg" alt="Annotated camera frames">
    <p class="muted">Frames are not saved. Anyone on this network can open this page while the check runs.</p>
  </section>
  <section style="display:grid; gap:16px; align-content:start">
    <div class="card">
      <div class="gate" id="gate">connecting…</div>
      <div class="muted" id="gate_s"></div>
      <div class="big" id="conf">–</div>
      <div class="muted">phone_conf (pass needs &gt; <span id="confirm">0.60</span>)</div>
      <div class="row">
        <button id="toggle" disabled>…</button>
        <button id="stop" disabled>Finish</button>
      </div>
    </div>
    <div class="card">
      <table>
        <tr><td>fps now</td><td id="fps">–</td></tr>
        <tr><td>docked (YOLO off)</td><td id="docked">–</td></tr>
        <tr><td>lifted (YOLO on)</td><td id="lifted">–</td></tr>
        <tr><td>lifted frames</td><td id="frames">–</td></tr>
        <tr><td>verdict so far</td><td id="verdict">–</td></tr>
      </table>
      <pre id="report" class="muted"></pre>
    </div>
    <div class="card muted">
      <ol>
        <li>Phone on the desk, look at the screen, wait until "docked" shows a check mark.</li>
        <li>Press <b>Lift</b>, hold the phone the way you use it, keep it steady until "lifted" shows a check mark.</li>
        <li>Press <b>Finish</b>. The verdict line also prints in the SSH terminal.</li>
      </ol>
    </div>
  </section>
</main>
<script>
const $ = (id) => document.getElementById(id);
// True once the run this page shows has ended or the server went away. The page keeps polling, and reloads
// (which also restarts the stream) as soon as a new run answers, so a tab left open never goes stale.
let stale = false;
let lastVerdict = "";
async function post(path) { try { await fetch(path, { method: "POST" }); } catch (e) {} }
$("toggle").onclick = () => post("/toggle");
$("stop").onclick = () => post("/stop");
function secs(done, need) {
  return done.toFixed(1) + " s / " + need + " s " + (done >= need ? "✓" : "");
}
async function poll() {
  try {
    const s = await (await fetch("/status", { cache: "no-store" })).json();
    if (!s.gate) { setTimeout(poll, 500); return; }
    if (stale && !s.ended) { location.reload(); return; }
    const lifted = s.gate === "lifted";
    $("gate").textContent = lifted ? "LIFTED: YOLO on" : "DOCKED: YOLO off";
    $("gate_s").textContent = "in this state for " + s.gate_s.toFixed(0) + " s";
    $("confirm").textContent = s.confirm.toFixed(2);
    const conf = $("conf");
    conf.textContent = lifted ? s.phone_conf.toFixed(2) : "–";
    conf.className = "big " + (!lifted ? "muted" : s.phone_conf > s.confirm ? "ok" : s.phone_conf >= s.ambiguous ? "warn" : "bad");
    $("fps").textContent = s.fps.toFixed(1);
    $("docked").textContent = secs(s.docked_s, s.min_s);
    $("lifted").textContent = secs(s.lifted_s, s.min_s);
    $("frames").textContent = s.lifted_frames + " / " + s.min_frames + (s.lifted_frames >= s.min_frames ? " ✓" : "");
    const v = $("verdict");
    v.textContent = s.verdict;
    v.className = s.verdict === "PASS" ? "ok" : s.verdict === "FAIL" ? "bad" : "warn";
    $("report").textContent = s.report;
    $("toggle").textContent = lifted ? "Dock (YOLO off)" : "Lift (YOLO on)";
    $("toggle").disabled = $("stop").disabled = s.ended;
    if (s.ended) {
      stale = true;
      lastVerdict = s.verdict;
      $("gate").textContent = "Run ended: " + s.verdict;
      $("gate_s").textContent = "this page reloads when the next run starts";
      setTimeout(poll, 2000);
      return;
    }
  } catch (e) {
    stale = true;
    $("gate").textContent = lastVerdict ? "Run ended: " + lastVerdict : "No check running";
    $("gate_s").textContent = "this page reloads when the next run starts";
    $("toggle").disabled = $("stop").disabled = true;
    setTimeout(poll, 2000);
    return;
  }
  setTimeout(poll, 500);
}
poll();
</script>
</body>
</html>
"""


# The C4 page reuses the C3 page's styles; its script follows the same reconnect rules.
CROPS_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FocusDesk C4 check</title>
<!--STYLE-->
</head>
<body>
<main>
  <section class="card">
    <h1>FocusDesk C4: what the camera sees</h1>
    <img src="/stream.mjpg" alt="Annotated camera frames">
    <p class="muted">The stream is not saved. The crops are saved on the Pi only, with faces filled, in
      eval/data/c4/ (gitignored). Anyone on this network can open this page while the check runs.</p>
  </section>
  <section style="display:grid; gap:16px; align-content:start">
    <div class="card">
      <div class="gate" id="phase">connecting…</div>
      <div class="muted" id="time"></div>
      <div class="big" id="saved">–</div>
      <div class="muted">crops saved</div>
      <div class="row"><button id="stop" disabled>Stop</button></div>
    </div>
    <div class="card">
      <table>
        <tr><td>phone_conf now (crop needs &ge; <span id="band">0.30</span>)</td><td id="conf">–</td></tr>
        <tr><td>face in frame now</td><td id="face">–</td></tr>
        <tr><td>crops with a face before redaction</td><td id="control">–</td></tr>
        <tr><td>refused (a face was left, not sent)</td><td id="refused">–</td></tr>
        <tr><td>verdict</td><td id="verdict">–</td></tr>
      </table>
      <pre id="report" class="muted"></pre>
    </div>
    <div class="card muted">
      <ol>
        <li>Sit as at the desk, face in view. Wait for "saving crops".</li>
        <li>Hold the phone next to your face, close to the camera, and move it a little. A crop is saved each
          time phone_conf is at least 0.30, at most two a second.</li>
        <li>The check stops at 20 crops and counts faces in the saved files. It passes with 0 faces, and needs
          at least 10 crops that had a face before redaction.</li>
      </ol>
    </div>
  </section>
</main>
<script>
const $ = (id) => document.getElementById(id);
let stale = false;
let lastVerdict = "";
$("stop").onclick = async () => { try { await fetch("/stop", { method: "POST" }); } catch (e) {} };
async function poll() {
  try {
    const s = await (await fetch("/status", { cache: "no-store" })).json();
    if (s.saved === undefined) { setTimeout(poll, 500); return; }
    if (stale && !s.ended) { location.reload(); return; }
    const saving = s.elapsed >= s.prep;
    $("phase").textContent = saving ? "Saving crops" : "Get ready";
    $("time").textContent = saving
      ? "running for " + s.elapsed.toFixed(0) + " s, stops after " + s.timeout.toFixed(0) + " s"
      : "saving starts in " + (s.prep - s.elapsed).toFixed(0) + " s";
    $("saved").textContent = s.saved + " / " + s.target;
    $("saved").className = "big " + (s.saved >= s.target ? "ok" : "");
    $("band").textContent = s.band.toFixed(2);
    const conf = $("conf");
    conf.textContent = s.phone_conf.toFixed(2);
    conf.className = s.phone_conf >= s.band ? "ok" : "bad";
    $("face").textContent = s.face ? "yes" : "no";
    $("face").className = s.face ? "ok" : "warn";
    $("control").textContent = s.control + " / need " + s.min_control + (s.control >= s.min_control ? " ✓" : "");
    $("refused").textContent = s.refused;
    const v = $("verdict");
    v.textContent = s.verdict || "after 20 crops";
    v.className = s.verdict === "PASS" ? "ok" : s.verdict === "FAIL" ? "bad" : s.verdict ? "warn" : "muted";
    $("report").textContent = s.report;
    $("stop").disabled = s.ended;
    if (s.ended) {
      stale = true;
      lastVerdict = s.verdict;
      $("phase").textContent = "Run ended: " + s.verdict;
      $("time").textContent = "this page reloads when the next run starts";
      setTimeout(poll, 2000);
      return;
    }
  } catch (e) {
    stale = true;
    $("phase").textContent = lastVerdict ? "Run ended: " + lastVerdict : "No check running";
    $("time").textContent = "this page reloads when the next run starts";
    $("stop").disabled = true;
    setTimeout(poll, 2000);
    return;
  }
  setTimeout(poll, 500);
}
poll();
</script>
</body>
</html>
""".replace("<!--STYLE-->", PAGE[PAGE.index("<style>"):PAGE.index("</style>") + len("</style>")])

PAGES = {"phone": PAGE, "crops": CROPS_PAGE}
