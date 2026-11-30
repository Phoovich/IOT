// Mock /ws/live for demos and tests without the backend (D1). Open the dashboard with ?mock=1.
// Messages have exactly the shape of the M7 contract (PR #67): type, ts, session, links, readings
// (posture_light, dock, desk_env, vision_state with age_s), posture_state, fan, phone, frame.
// The values cycle through scenarios every SCENARIO_S seconds; ?drop=N also takes the "backend" down for
// DROP_FOR_S seconds every N seconds, to show the offline state and the reconnect.

export const SCENARIO_S = 6;
export const DROP_FOR_S = 5;
export const SCENARIOS = ["awake", "drowsy", "no_face", "slouch", "phone", "hot", "dark", "away", "pod_offline",
  "desk_offline"];

const wave = (t, period, amp) => amp * Math.sin((2 * Math.PI * t) / period);
const r = (x, d = 4) => (x === null ? null : Number(x.toFixed(d)));

/** The message the backend would send `t` seconds after the mock started. */
export function mockMessage(t, sessionId = "sess_mock_demo") {
  const scenario = SCENARIOS[Math.floor(t / SCENARIO_S) % SCENARIOS.length];
  const age = (period) => r((t % period) + 0.05, 2);
  const pl = { chair_tilt_deg: r(4.2 + wave(t, 7, 0.8)), motion_rms: r(0.031 + wave(t, 5, 0.01)), ldr_raw: 2150,
    light_ok_int: 1, age_s: age(1) };
  const dock = { phone_docked_int: 1, age_s: r(t + 0.4, 2) };
  const env = { dist_cm: r(54.2 + wave(t, 9, 1.5)), seated_int: 1, too_close_int: 0, temp_c: r(27.5 + wave(t, 11, 0.3)),
    age_s: age(2) };
  const vis = { ear: r(0.27 + wave(t, 3, 0.02)), head_pitch_deg: r(11.5 + wave(t, 8, 2)), perclos: r(0.08 + wave(t, 6, 0.03)),
    drowsy_int: 0, phone_conf: 0.0, yolo_active_int: 0, fps: r(14.8 + wave(t, 4, 0.6)), age_s: age(1) };
  const posture = { calibrated: true, slouch_int: 0, dist_delta_cm: r(54.2 - env.dist_cm, 2), chair_lean_deg: r(4.2 - Math.abs(pl.chair_tilt_deg), 2) };
  let fan = { fan_on_int: 0, reason: "OFF" };
  const phone = { phone_distraction_int: 0, source: null, docked: true, phone_conf: 0.0, last_verify: null };
  const links = { node: "online", gw: "online" };
  let status = "ACTIVE";

  if (scenario === "drowsy") {
    Object.assign(vis, { ear: r(0.12 + wave(t, 2, 0.02)), perclos: r(0.42 + wave(t, 5, 0.04)), drowsy_int: 1 });
    fan = { fan_on_int: 1, reason: "DROWSY" };
  } else if (scenario === "no_face") {
    Object.assign(vis, { ear: null, head_pitch_deg: null, perclos: 0.0 }); // §1.3: no face → null
  } else if (scenario === "slouch") {
    Object.assign(env, { dist_cm: r(40.0 + wave(t, 4, 0.5)) });
    Object.assign(vis, { head_pitch_deg: r(25 + wave(t, 4, 1)) });
    Object.assign(posture, { slouch_int: 1, dist_delta_cm: r(54.2 - env.dist_cm, 2) });
  } else if (scenario === "phone") {
    Object.assign(dock, { phone_docked_int: 0, age_s: r(t % SCENARIO_S, 2) });
    Object.assign(vis, { phone_conf: r(0.82 + wave(t, 3, 0.05)), yolo_active_int: 1, fps: r(9.6 + wave(t, 4, 0.5)) });
    Object.assign(phone, { phone_distraction_int: 1, source: "yolo", docked: false, phone_conf: vis.phone_conf,
      last_verify: { using_phone_int: 1, object_seen: "smartphone", latency_ms: 1420, age_s: r(t % SCENARIO_S, 2) } });
    status = "PHONE_PAUSED";
  } else if (scenario === "hot") {
    Object.assign(env, { temp_c: r(31.4 + wave(t, 5, 0.2)) });
    fan = { fan_on_int: 1, reason: "HEAT" };
  } else if (scenario === "dark") {
    Object.assign(pl, { ldr_raw: 420, light_ok_int: 0 });
    Object.assign(vis, { drowsy_int: 1, perclos: 0.38 });
  } else if (scenario === "away") {
    Object.assign(env, { seated_int: 0, dist_cm: 142.0 });
    Object.assign(posture, { dist_delta_cm: null });
    fan = { fan_on_int: 0, reason: "AWAY" };
    status = "SESSION_PAUSED";
  } else if (scenario === "pod_offline") {
    links.node = "offline";
    Object.assign(pl, { age_s: r(16 + (t % SCENARIO_S), 2) }); // last reading ages past the 15 s stale limit
    Object.assign(env, { temp_c: null }); // DS18B20 missing too
    Object.assign(posture, { chair_lean_deg: null });
    fan = { fan_on_int: 0, reason: "STALE" };
    status = "NO_DATA";
  } else if (scenario === "desk_offline") {
    links.gw = "offline"; // the Pi's LWT: its readings and the camera frame stop
    Object.assign(env, { age_s: r(16 + (t % SCENARIO_S), 2) });
    Object.assign(vis, { age_s: r(16 + (t % SCENARIO_S), 2) });
    Object.assign(posture, { dist_delta_cm: null });
    fan = { fan_on_int: 0, reason: "STALE" };
    status = "NO_DATA";
  }
  const frameAge = scenario === "desk_offline" ? 16 + (t % SCENARIO_S) : (t % 1.5) + 0.1;
  return {
    type: "live",
    ts: r(Date.now() / 1000, 3),
    session: { session_id: sessionId, status },
    links,
    readings: { posture_light: pl, dock, desk_env: env, vision_state: vis },
    posture_state: posture,
    fan,
    phone,
    frame: { age_s: r(frameAge, 2), url: "/api/latest-frame.jpg" },
    mock: { scenario }, // extra key, mock only: the dashboard ignores it
  };
}

/** Pretend backend: up, then down for DROP_FOR_S every `dropEveryS` (0 = never). */
export class MockServer {
  constructor({ dropEveryS = 0, now = () => Date.now() } = {}) {
    Object.assign(this, { dropEveryS, now, startedAt: now(), sockets: new Set() });
  }

  elapsed() {
    return (this.now() - this.startedAt) / 1000;
  }

  isDown() {
    if (!this.dropEveryS) return false;
    const cycle = this.elapsed() % (this.dropEveryS + DROP_FOR_S);
    return cycle >= this.dropEveryS;
  }
}

/** WebSocket stand-in: same readyState / onopen / onmessage / onclose / close(). */
export class MockSocket {
  constructor(server, { periodMs = 500, timers = globalThis } = {}) {
    Object.assign(this, { server, periodMs, timers, readyState: 0 });
    this.onopen = this.onmessage = this.onclose = this.onerror = null;
    this.timers.setTimeout(() => this.open(), 50);
  }

  open() {
    if (this.readyState === 3) return;
    if (this.server.isDown()) {
      this.finish(1006); // connection refused
      return;
    }
    this.readyState = 1;
    this.server.sockets.add(this);
    this.onopen?.({});
    this.send();
    this.timer = this.timers.setInterval(() => this.send(), this.periodMs);
  }

  send() {
    if (this.server.isDown()) {
      this.finish(1006); // backend went away mid-session
      return;
    }
    this.onmessage?.({ data: JSON.stringify(mockMessage(this.server.elapsed())) });
  }

  finish(code) {
    this.timers.clearInterval(this.timer);
    this.server.sockets.delete(this);
    const wasClosed = this.readyState === 3;
    this.readyState = 3;
    if (!wasClosed) this.onclose?.({ code });
  }

  close() {
    this.finish(1000);
  }
}

/** A mock camera frame (canvas → data URL), so the live-frame panel refreshes without the Pi. */
export function mockFrame(t, scenario) {
  const canvas = document.createElement("canvas");
  canvas.width = 640;
  canvas.height = 480;
  const g = canvas.getContext("2d");
  g.fillStyle = "#1e293b";
  g.fillRect(0, 0, 640, 480);
  g.fillStyle = "#334155";
  g.beginPath();
  g.ellipse(320, 230 + 8 * Math.sin(t), 95, 120, 0, 0, 2 * Math.PI);
  g.fill();
  g.fillStyle = "#e2e8f0";
  g.font = "bold 28px sans-serif";
  g.fillText("MOCK FRAME (no camera)", 140, 60);
  g.font = "22px monospace";
  g.fillText(`scenario: ${scenario}`, 30, 430);
  g.fillText(`t = ${t.toFixed(1)} s`, 470, 430);
  return canvas.toDataURL("image/jpeg", 0.7);
}
