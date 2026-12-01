// D2 unit tests, no browser: node --test   (from server/web)
import assert from "node:assert/strict";
import { test } from "node:test";

import { request } from "../js/api.js";
import { EVERY_MS, bands, formatTick, historyError, historyView, toPoints } from "../js/history.js";
import { HISTORY_FIELDS, mockApi, mockHistory } from "../js/mock.js";

const MIN = 60e3;
const pt = (minute, v) => ({ t: new Date(Date.UTC(2026, 10, 30, 12, minute)).toISOString().slice(0, 19) + "Z", v });

test("toPoints sorts, keeps null as a gap and breaks the line across missing steps", () => {
  const out = toPoints([pt(3, 0.3), pt(1, 0.1), pt(2, null), pt(9, 0.9), { t: "bad", v: 1 }, null], MIN);
  assert.deepEqual(out.map((p) => p.y), [0.1, null, 0.3, null, 0.9]);
  assert.equal(out[3].x, Date.parse(pt(4, 0).t)); // the break sits one step after the last point
  assert.deepEqual(toPoints(undefined, MIN), []);
});

test("bands merge runs of 1 and cover one step each", () => {
  const b = bands([pt(0, 0), pt(1, 1), pt(2, 1), pt(3, 0), pt(5, 1), pt(6, null), pt(7, 1)], MIN);
  assert.deepEqual(b.map((x) => [(x.xMin - Date.parse(pt(0, 0).t)) / MIN, (x.xMax - Date.parse(pt(0, 0).t)) / MIN]),
    [[1, 3], [5, 6], [7, 8]]);
  assert.deepEqual(bands([], MIN), []);
});

test("formatTick", () => {
  const ms = new Date(2026, 10, 30, 14, 5).getTime(); // local time, a Monday
  assert.equal(formatTick(ms, "1h"), "14:05");
  assert.equal(formatTick(ms, "7d"), "Mon 14:05");
});

test("historyView on a body in the #67 shape", () => {
  const now = Date.parse(pt(10, 0).t);
  const body = { window: "1h", every: "1m", session_id: null, series: Object.fromEntries(HISTORY_FIELDS.map((f) => [f, []])) };
  body.series.perclos = [pt(1, 0.36), pt(2, 0.4)];
  body.series.temp_c = [pt(1, 31.2)];
  body.series.fan_on_int = [pt(1, 1), pt(2, 1)];
  body.series.slouch_int = [pt(2, 1)];
  const v = historyView(body, "1h", now);
  assert.equal(v.everyMs, EVERY_MS["1m"]);
  assert.deepEqual([v.xMin, v.xMax], [now - 3600e3, now]);
  assert.equal(v.a.perclos.length, 2);
  assert.equal(v.a.fan.length, 1);
  assert.equal(v.b.slouch.length, 1);
  assert.deepEqual(v.counts, { a: 3, b: 0, bands: 3 });
});

test("historyView on an empty or broken body draws nothing and does not throw", () => {
  for (const body of [{ window: "24h", every: "10m", session_id: null, series: {} }, {}, null]) {
    const v = historyView(body, "24h");
    assert.deepEqual(v.counts, { a: 0, b: 0, bands: 0 });
    assert.equal(v.everyMs, EVERY_MS["10m"]);
  }
});

test("mock /api/history has the M7 shape for every window and mode", () => {
  const now = Date.UTC(2026, 10, 30, 7, 30); // 14:30 in Bangkok: inside a study block
  for (const [window, every] of [["1h", "1m"], ["24h", "10m"], ["7d", "1h"]]) {
    for (const mode of ["", "nulls", "empty"]) {
      const body = mockHistory(window, { now, mode });
      assert.deepEqual(Object.keys(body), ["window", "every", "session_id", "series"]);
      assert.equal(body.every, every);
      assert.deepEqual(Object.keys(body.series).sort(), [...HISTORY_FIELDS].sort());
      const n = body.series.perclos.length;
      if (mode === "empty") assert.equal(n, 0);
      else {
        assert.ok(n > 0, `${window} ${mode}`);
        assert.ok(body.series.perclos.every((p) => /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(p.t)));
      }
      if (mode === "nulls") assert.ok(body.series.perclos.some((p) => p.v === null));
      const v = historyView(body, window, now);
      assert.equal(v.counts.a > 0, mode !== "empty");
    }
  }
  const hour = mockHistory("1h", { now });
  assert.ok(hour.series.fan_on_int.some((p) => p.v === 1) && hour.series.slouch_int.some((p) => p.v === 1));
});

test("mock api failure modes", async () => {
  const instant = { delay: async () => {} };
  const fail = await mockApi(new URLSearchParams("history=fail"), instant).history("1h");
  assert.deepEqual([fail.ok, fail.status], [false, 503]);
  const once = mockApi(new URLSearchParams("history=failonce"), instant);
  assert.equal((await once.history("1h")).ok, false);
  assert.equal((await once.history("1h")).ok, true); // Retry works
  assert.equal(historyError(fail), "InfluxDB unavailable: InfluxDB query failed: ConnectionError (mock)");
  assert.equal(historyError({ status: 0, detail: "network error: x" }), "Backend unreachable (network error: x)");
});

test("request() normalises answers, errors and Retry-After", async () => {
  const fake = (status, body, headers = {}) => async () => ({
    ok: status >= 200 && status < 300, status, statusText: "x",
    headers: { get: (k) => headers[k.toLowerCase()] ?? null }, json: async () => body,
  });
  assert.deepEqual(await request("/a", { fetchFn: fake(200, { a: 1 }) }), { ok: true, status: 200, data: { a: 1 } });
  assert.deepEqual(await request("/a", { fetchFn: fake(503, { detail: "InfluxDB down" }) }),
    { ok: false, status: 503, detail: "InfluxDB down", retryAfterS: null });
  assert.equal((await request("/a", { fetchFn: fake(429, { detail: "slow down" }, { "retry-after": "8" }) })).retryAfterS, 8);
  const down = await request("/a", { fetchFn: async () => { throw new TypeError("Failed to fetch"); } });
  assert.deepEqual([down.ok, down.status, down.detail], [false, 0, "network error: Failed to fetch"]);
});
