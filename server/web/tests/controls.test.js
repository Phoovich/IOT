// D3 unit tests, no browser: node --test   (from server/web)
import assert from "node:assert/strict";
import { test } from "node:test";

import { baselineView, calibrateResult, coachView, phoneVerdictLine, statsLines } from "../js/controls.js";
import { MOCK_COACH_TEXT, mockApi, withMockControls } from "../js/mock.js";

// /api/state after the M6 Compose run (PR #69 body)
const STATE = { session_id: "sess_20261130_143844", ear_baseline: 0.1728, pitch_neutral: 11.58455, dist_baseline_cm: 60.0,
  chair_tilt_neutral: 4.1663499999999996, updated_at: "2026-11-30T14:42:11Z", calibrated: true, calibrating: false };
const STATS = { duration_min: 95.0, drowsy_count: 4, slouch_pct: 38.5, mean_motion_rms: 0.072, mean_temp_c: 31.4 };
const ended = (extra) => ({ ok: true, status: 200, data: { session_id: "sess_a", ended: true, new_session_id: "sess_b",
  stats: STATS, coaching_summary: null, coach_error: null, ...extra } });

test("baseline panel from /api/state, nulls included", () => {
  const v = baselineView(STATE);
  assert.deepEqual(v.lines, [["distance", "60.0 cm"], ["head pitch", "11.6°"], ["chair tilt", "4.2°"], ["eyes open (EAR)", "0.173"]]);
  assert.equal(v.calibrated, true);
  const fresh = baselineView({ session_id: "sess_new", ear_baseline: null, pitch_neutral: null, dist_baseline_cm: null,
    chair_tilt_neutral: null, updated_at: "2026-12-01T09:00:00Z", calibrated: false });
  assert.deepEqual(fresh.lines.map((l) => l[1]), ["—", "—", "—", "—"]);
  assert.equal(baselineView(null).calibrated, false);
});

test("calibrate results: 409 keeps the old baseline", () => {
  assert.deepEqual(calibrateResult({ ok: true, status: 200, data: STATE }), { tone: "ok", text: "Calibrated: new baseline stored.", keepOld: false });
  const sit = calibrateResult({ ok: false, status: 409, detail: "no 5 s..." });
  assert.equal(sit.tone, "warn");
  assert.match(sit.text, /^Sit upright/);
  assert.equal(sit.keepOld, true);
  assert.match(calibrateResult({ ok: false, status: 0, detail: "network error: x" }).text, /Backend unreachable/);
  assert.equal(calibrateResult({ ok: false, status: 503, detail: "backend not started" }).text, "Calibrate failed (503): backend not started");
});

test("coach card: text", () => {
  const v = coachView(ended({ coaching_summary: "วันนี้ตั้งใจอ่านได้ดี" }));
  assert.deepEqual([v.state, v.text, v.retry.allowed], ["text", "วันนี้ตั้งใจอ่านได้ดี", false]);
  assert.equal(v.note, "Session sess_a ended; new session sess_b.");
  assert.deepEqual(v.stats, ["95 min", "4 drowsy episodes", "38.5 % slouched", "fidget 0.072 g", "31.4 °C"]);
});

test("coach card: every error keeps an answer on screen and the right Retry", () => {
  const cases = [
    [409, null, false, "Nothing to coach"],
    [429, 30, true, "Gemini is busy or out of quota"],
    [502, null, true, "Gemini answered with an error"],
    [503, null, true, "No Gemini key on the backend"],
    [504, null, true, "Gemini did not answer in time"],
  ];
  for (const [status, retryAfter, allowed, title] of cases) {
    const v = coachView(ended({ coach_error: { status, detail: "d", retry_after_s: retryAfter } }));
    assert.equal(v.state, "error");
    assert.equal(v.title, title);
    assert.equal(v.retry.allowed, allowed, String(status));
    assert.equal(v.retry.waitS, retryAfter ?? 0);
    assert.equal(v.retry.sessionId, "sess_a"); // Retry re-asks for the ended session, it never ends the new one
    assert.ok(v.text.length > 0 && v.stats.length === 5);
  }
  assert.match(coachView(ended({ coach_error: { status: 503, detail: "GEMINI_API_KEY is not set", retry_after_s: null } })).text,
    /Set GEMINI_API_KEY in \.env/);
});

test("coach card: the end-session request itself failed", () => {
  const v = coachView({ ok: false, status: 503, detail: "InfluxDB query failed: ConnectionError" });
  assert.deepEqual([v.state, v.retry.allowed, v.retry.sessionId], ["failed", true, null]);
  assert.match(v.text, /Nothing was ended/);
  assert.match(coachView({ ok: false, status: 0, detail: "no answer within 20 s" }).text, /Backend unreachable/);
});

test("stats with missing temperature", () => {
  assert.equal(statsLines({ ...STATS, mean_temp_c: null, drowsy_count: 1 })[1], "1 drowsy episode");
  assert.equal(statsLines({ ...STATS, mean_temp_c: null }).at(-1), "temp n/a");
  assert.deepEqual(statsLines(null), []);
});

test("phone verdict line from /ws/live", () => {
  assert.match(phoneVerdictLine({ phone: { last_verify: null } }), /No Gemini phone check yet/);
  assert.equal(phoneVerdictLine({ phone: { last_verify: { using_phone_int: 1, object_seen: "smartphone", latency_ms: 1420, age_s: 12.4 } } }),
    "Last Gemini phone check: smartphone → phone in use (1420 ms, 12 s ago). Sent by the Pi as a privacy crop.");
  assert.match(phoneVerdictLine(null), /No Gemini phone check yet/);
});

test("mock controls: calibrate, end, retry, failures", async () => {
  const instant = { delay: async () => {} };
  const api = withMockControls(mockApi(new URLSearchParams(), instant), new URLSearchParams(), instant);
  assert.equal((await api.calibrate()).ok, true);
  const end = await api.endSession();
  assert.deepEqual([end.data.ended, end.data.coaching_summary], [true, MOCK_COACH_TEXT]);
  assert.notEqual(end.data.new_session_id, end.data.session_id);
  const retry = await api.endSession(end.data.session_id);
  assert.equal(retry.data.ended, false);
  assert.equal((await api.state()).data.session_id, end.data.new_session_id);
  assert.equal((await api.state()).data.calibrated, false);

  const mk = (q) => withMockControls(mockApi(new URLSearchParams(q), instant), new URLSearchParams(q), instant);
  assert.equal((await mk("calib=409").calibrate()).status, 409);
  assert.equal((await mk("calib=fail").calibrate()).status, 0);
  const once = mk("coach=504once");
  const first = await once.endSession();
  assert.equal(first.data.coach_error.status, 504);
  assert.equal((await once.endSession(first.data.session_id)).data.coaching_summary, MOCK_COACH_TEXT);
  assert.equal((await mk("coach=429").endSession()).data.coach_error.retry_after_s, 12);
  assert.equal((await mk("coach=nodata").endSession()).data.coach_error.status, 409);
  assert.equal((await mk("coach=endfail").endSession()).ok, false);
  assert.ok(MOCK_COACH_TEXT.startsWith("[MOCK, not from Gemini]"));
});
