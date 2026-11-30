// D1 unit tests, no browser: node --test   (from server/web)
import assert from "node:assert/strict";
import { test } from "node:test";

import { LiveConnection, STALL_MS, backoffDelay } from "../js/live.js";
import { MockServer, MockSocket, SCENARIOS, SCENARIO_S, mockMessage } from "../js/mock.js";
import { CARD_IDS, STALE_S, connectionChip, viewModel } from "../js/realtime.js";

// The /ws/live message from PR #67's body (a real one from the M7 run), shape of the contract.
const PR67 = {
  type: "live", ts: 1796043373.757,
  session: { session_id: "sess_20261130_125248", status: "ACTIVE" },
  links: { node: "online", gw: "online" },
  readings: {
    posture_light: { chair_tilt_deg: 4.4389, motion_rms: 0.0308, ldr_raw: 2150, light_ok_int: 1, age_s: 0.76 },
    dock: { phone_docked_int: 0, age_s: 69.76 },
    desk_env: { dist_cm: 49.7384, seated_int: 1, too_close_int: 0, temp_c: 32.5698, age_s: 1.76 },
    vision_state: { ear: 0.1774, head_pitch_deg: 11.8679, perclos: 0.3674, drowsy_int: 1, phone_conf: 0.4847,
      yolo_active_int: 1, fps: 7.2825, age_s: 0.76 },
  },
  posture_state: { calibrated: true, slouch_int: 0, dist_delta_cm: 5.12, chair_lean_deg: -0.0 },
  fan: { fan_on_int: 1, reason: "DROWSY" },
  phone: { phone_distraction_int: 0, source: null, docked: false, phone_conf: 0.4847, last_verify: null },
  frame: { age_s: 1.45, url: "/api/latest-frame.jpg" },
};

const keys = (o) => Object.keys(o).sort();
const byId = (vm) => Object.fromEntries(vm.cards.map((c) => [c.id, c]));
const text = (vm) => JSON.stringify(vm);

test("mock messages have exactly the PR #67 contract keys", () => {
  for (let i = 0; i < SCENARIOS.length; i++) {
    const m = mockMessage(i * SCENARIO_S + 1);
    assert.deepEqual(keys(m).filter((k) => k !== "mock"), keys(PR67), SCENARIOS[i]);
    for (const k of ["session", "links", "posture_state", "fan", "phone", "frame"]) assert.deepEqual(keys(m[k]), keys(PR67[k]), k);
    for (const r of Object.keys(PR67.readings)) assert.deepEqual(keys(m.readings[r]), keys(PR67.readings[r]), r);
  }
});

test("the PR #67 sample renders", () => {
  const vm = viewModel(PR67);
  const c = byId(vm);
  assert.deepEqual(vm.cards.map((x) => x.id), CARD_IDS);
  assert.equal(vm.pod.text, "POD_ONLINE");
  assert.equal(vm.desk.text, "DESK_ONLINE");
  assert.deepEqual([vm.session.id, vm.session.status], ["sess_20261130_125248", "ACTIVE"]);
  assert.deepEqual([c.eyes.value, c.eyes.detail, c.eyes.tone], ["0.18 / 37%", "DROWSY", "bad"]);
  assert.deepEqual([c.slouch.value, c.slouch.detail], ["upright", "dist_delta +5.1 cm"]);
  assert.equal(c.eyes.detail, "DROWSY"); // light_ok_int 1: no LOW_LIGHT_UNRELIABLE
  assert.deepEqual([c.chair.value, c.chair.detail], ["+0.0°", "fidget 0.031 g (calm)"]);
  assert.deepEqual([c.temp.value, c.temp.tone], ["32.6 °C", "bad"]);
  assert.deepEqual([c.light.value, c.light.detail], ["OK", "ldr_raw 2150"]);
  assert.deepEqual([c.fan.value, c.fan.detail], ["ON", "DROWSY"]);
  assert.deepEqual([c.dock.value, c.dock.detail], ["LIFTED", "phone_conf 0.48"]);
  assert.deepEqual(vm.frame, { ageS: 1.45, stale: false });
});

test("every scenario renders without null / undefined / NaN text", () => {
  for (let i = 0; i < SCENARIOS.length; i++) {
    const vm = viewModel(mockMessage(i * SCENARIO_S + 2));
    assert.equal(vm.cards.length, CARD_IDS.length);
    assert.doesNotMatch(text(vm.cards.map((c) => [c.value, c.detail])), /null|undefined|NaN/, SCENARIOS[i]);
  }
});

test("scenario values reach the cards", () => {
  const at = (name) => byId(viewModel(mockMessage(SCENARIOS.indexOf(name) * SCENARIO_S + 2)));
  assert.equal(at("no_face").eyes.value, "no face");
  assert.equal(at("drowsy").eyes.detail, "DROWSY");
  assert.equal(at("slouch").slouch.value, "SLOUCH");
  assert.equal(at("phone").dock.value, "PHONE_PAUSED");
  assert.equal(at("hot").temp.tone, "bad");
  assert.equal(at("hot").fan.detail, "HEAT");
  assert.equal(at("dark").light.value, "LOW_LIGHT");
  assert.deepEqual([at("dark").eyes.detail, at("dark").eyes.tone], ["DROWSY · LOW_LIGHT_UNRELIABLE", "warn"]);
  assert.equal(at("awake").fan.detail, "no rule active");
  const desk = viewModel(mockMessage(SCENARIOS.indexOf("desk_offline") * SCENARIO_S + 2));
  assert.deepEqual([desk.desk.text, desk.pod.text, desk.frame.stale], ["DESK_OFFLINE", "POD_ONLINE", true]);
  assert.equal(byId(desk).eyes.stale, true);
  const pod = viewModel(mockMessage(SCENARIOS.indexOf("pod_offline") * SCENARIO_S + 2));
  assert.equal(pod.pod.text, "POD_OFFLINE");
  assert.equal(byId(pod).chair.stale, true); // posture_light older than STALE_S
  assert.equal(byId(pod).temp.value, "sensor missing");
  assert.equal(viewModel(mockMessage(SCENARIOS.indexOf("away") * SCENARIO_S + 2)).session.status, "SESSION_PAUSED");
});

test("nulls everywhere (backend before startup, M7 test_ws_live_works_before_startup)", () => {
  const empty = { type: "live", ts: 1, session: { session_id: null, status: "NO_DATA" }, links: { node: null, gw: null },
    readings: { posture_light: null, dock: null, desk_env: null, vision_state: null },
    posture_state: { calibrated: false, slouch_int: null, dist_delta_cm: null, chair_lean_deg: null },
    fan: null, phone: null, frame: null };
  for (const msg of [empty, {}, null, undefined]) {
    const vm = viewModel(msg);
    assert.equal(vm.cards.length, CARD_IDS.length);
    assert.equal(vm.pod.text, "POD ?");
    assert.equal(vm.frame, null);
    assert.doesNotMatch(text(vm.cards.map((c) => [c.value, c.detail])), /null|undefined|NaN/);
  }
  assert.equal(byId(viewModel(empty)).slouch.value, "not calibrated");
});

test("stale readings are greyed with their age", () => {
  const msg = structuredClone(PR67);
  msg.readings.desk_env.age_s = STALE_S + 6;
  const c = byId(viewModel(msg));
  assert.deepEqual([c.temp.stale, c.temp.tone, c.temp.age], [true, "muted", STALE_S + 6]);
});

test("connection chip", () => {
  assert.equal(connectionChip({ state: "live" }).text, "LIVE");
  assert.equal(connectionChip({ state: "connecting", attempt: 0 }).text, "CONNECTING…");
  assert.equal(connectionChip({ state: "connecting", attempt: 2, lastMessageAt: 1000 }, 4000).text,
    "OFFLINE · reconnecting… · last data 3 s ago");
  assert.equal(connectionChip({ state: "offline", retryInMs: 2000, lastMessageAt: 1000 }, 6000).text,
    "OFFLINE · retry in 2 s · last data 5 s ago");
});

test("backoff 0.5 s doubling, capped at 10 s", () => {
  assert.deepEqual([0, 1, 2, 3, 4, 5, 9].map(backoffDelay), [500, 1000, 2000, 4000, 8000, 10000, 10000]);
});

// ---------------------------------------------------------------- reconnect, with fake timers

class Timers {
  constructor() { this.t = 0; this.jobs = new Map(); this.n = 0; }
  now = () => this.t;
  setTimeout = (fn, ms) => { this.jobs.set(++this.n, { fn, at: this.t + ms }); return this.n; };
  setInterval = (fn, ms) => { this.jobs.set(++this.n, { fn, at: this.t + ms, every: ms }); return this.n; };
  clearTimeout = (id) => this.jobs.delete(id);
  clearInterval = (id) => this.jobs.delete(id);
  advance(ms) {
    const end = this.t + ms;
    for (;;) {
      const [id, job] = [...this.jobs].filter(([, j]) => j.at <= end).sort((a, b) => a[1].at - b[1].at)[0] ?? [];
      if (!job) break;
      this.t = job.at;
      if (job.every) job.at += job.every; else this.jobs.delete(id);
      job.fn();
    }
    this.t = end;
  }
}

class FakeSocket {
  static all = [];
  constructor() { FakeSocket.all.push(this); this.closed = false; }
  close() { this.closed = true; this.onclose?.({ code: 1000 }); }
}

test("LiveConnection: live, drop, backoff, reconnect, bad JSON, stall", () => {
  FakeSocket.all = [];
  const timers = new Timers();
  const statuses = [];
  const messages = [];
  const conn = new LiveConnection({ createSocket: () => new FakeSocket(), onMessage: (m) => messages.push(m),
    onStatus: (s) => statuses.push(s.state + (s.retryInMs ? `:${s.retryInMs}` : "")), now: timers.now, timers }).start();
  const s1 = FakeSocket.all[0];
  s1.onopen();
  s1.onmessage({ data: '{"type":"live"}' });
  s1.onmessage({ data: "not json" });
  assert.deepEqual(messages, [{ type: "live" }]);
  assert.equal(conn.bad, 1);
  s1.onclose({ code: 1006 }); // backend gone
  timers.advance(499);
  assert.equal(FakeSocket.all.length, 1);
  timers.advance(1);
  const s2 = FakeSocket.all[1]; // retried after 0.5 s
  s2.onclose({ code: 1006 }); // still down: next wait 1 s
  timers.advance(1000);
  const s3 = FakeSocket.all[2];
  s3.onopen();
  s3.onmessage({ data: "{}" });
  timers.advance(STALL_MS + 1000); // open but silent: closed by the watchdog and retried
  assert.equal(s3.closed, true);
  assert.deepEqual(statuses.slice(0, 7), ["connecting", "live", "offline:500", "connecting", "offline:1000", "connecting", "live"]);
  // the stall goes offline with a 0.5 s retry (the successful open reset the attempt counter), then reconnects
  assert.deepEqual(statuses.slice(7, 9), ["offline:500", "connecting"]);
  conn.stop();
});

test("MockSocket follows the MockServer outage schedule", () => {
  const timers = new Timers();
  const server = new MockServer({ dropEveryS: 10, now: timers.now });
  const events = [];
  const sock = new MockSocket(server, { timers });
  sock.onopen = () => events.push("open");
  sock.onmessage = () => events.push("msg");
  sock.onclose = (e) => events.push(`close:${e.code}`);
  timers.advance(9000);
  assert.equal(events[0], "open");
  assert.ok(events.filter((e) => e === "msg").length >= 17); // 2 per second
  timers.advance(2000); // down from 10 s to 15 s
  assert.equal(events.at(-1), "close:1006");
  const refused = new MockSocket(server, { timers });
  let refusedClose = null;
  refused.onclose = (e) => { refusedClose = e.code; };
  timers.advance(100);
  assert.equal(refusedClose, 1006);
});
