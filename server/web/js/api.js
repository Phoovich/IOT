// REST calls for the dashboard rows: D2 history; D3 state / calibrate / end-session.
// Every call resolves to { ok, status, data } or { ok: false, status, detail, retryAfterS }: callers render
// states, they never catch. status 0 = the request never got an answer (backend down, network).

export async function request(path, { method = "GET", body, fetchFn = globalThis.fetch, timeoutMs = 20000 } = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetchFn(path, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: ctrl.signal,
    });
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    if (res.ok) return { ok: true, status: res.status, data };
    const retry = Number(res.headers?.get?.("retry-after"));
    return { ok: false, status: res.status, detail: data?.detail ?? res.statusText ?? `HTTP ${res.status}`,
      retryAfterS: Number.isFinite(retry) && retry > 0 ? retry : null };
  } catch (err) {
    const detail = err?.name === "AbortError" ? `no answer within ${timeoutMs / 1000} s` : `network error: ${err?.message ?? err}`;
    return { ok: false, status: 0, detail, retryAfterS: null };
  } finally {
    clearTimeout(timer);
  }
}

export function realApi(fetchFn = globalThis.fetch) {
  return {
    history(window, sessionId) {
      const q = new URLSearchParams({ window });
      if (sessionId) q.set("session_id", sessionId);
      return request(`/api/history?${q}`, { fetchFn });
    },
    // D3 (M6 contract, PR #69): stored session + baseline; Calibrate waits ~6 s for 5 s upright (409 if none in 15 s).
    state() {
      return request("/api/state", { fetchFn });
    },
    calibrate() {
      return request("/api/calibrate", { method: "POST", fetchFn, timeoutMs: 25000 });
    },
    // D3: ends the current session (or, with an already ended session_id, only re-runs the coach: the Retry).
    endSession(sessionId = null) {
      return request("/api/end-session", { method: "POST", body: sessionId ? { session_id: sessionId } : {}, fetchFn,
        timeoutMs: 20000 });
    },
  };
}
