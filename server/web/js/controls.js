// D3 controls + coach card: Calibrate (POST /api/calibrate, M6) with the stored baseline (GET /api/state), and End
// Session (POST /api/end-session) → Gemini coach text, with loading / error / retry states. Pure helpers first
// (tested in Node), then the DOM. The dashboard never calls /api/verify-phone: by design (C4/M7) only the Pi sends
// privacy crops there; the card shows the newest verdict from /ws/live instead.

export const CALIBRATE_MS = 6000; // what /api/calibrate takes with someone sitting upright (5 s + one tick)
export const CONFIRM_MS = 4000; // End Session asks for a second click within this time
export const COACH_BUDGET_S = 10; // D3 check: coach text within 10 s

const num = (x) => typeof x === "number" && Number.isFinite(x);
const fix = (x, d, unit = "") => (num(x) ? `${x.toFixed(d)}${unit}` : "—");

/** /api/state (or a /api/calibrate 200) → the baseline panel. */
export function baselineView(state) {
  if (!state) return { session: "—", calibrated: false, lines: [], updated: "" };
  return {
    session: state.session_id ?? "—",
    calibrated: Boolean(state.calibrated),
    lines: [["distance", fix(state.dist_baseline_cm, 1, " cm")], ["head pitch", fix(state.pitch_neutral, 1, "°")],
      ["chair tilt", fix(state.chair_tilt_neutral, 1, "°")], ["eyes open (EAR)", fix(state.ear_baseline, 3)]],
    updated: state.updated_at ?? "",
  };
}

/** A /api/calibrate result → status line. A 409 keeps the old baseline on screen. */
export function calibrateResult(res) {
  if (res.ok) return { tone: "ok", text: "Calibrated: new baseline stored.", keepOld: false };
  if (res.status === 409) {
    return { tone: "warn", keepOld: true,
      text: "Sit upright and still in your chair, then try again. No steady 5 s of seated readings arrived; the previous baseline is kept." };
  }
  if (res.status === 0) return { tone: "bad", text: `Backend unreachable (${res.detail}).`, keepOld: true };
  return { tone: "bad", text: `Calibrate failed (${res.status}): ${res.detail}`, keepOld: true };
}

export function statsLines(stats) {
  if (!stats) return [];
  return [
    `${fix(stats.duration_min, 0)} min`,
    `${num(stats.drowsy_count) ? stats.drowsy_count : "—"} drowsy episode${stats.drowsy_count === 1 ? "" : "s"}`,
    `${fix(stats.slouch_pct, 1)} % slouched`,
    `fidget ${fix(stats.mean_motion_rms, 3, " g")}`,
    num(stats.mean_temp_c) ? `${stats.mean_temp_c.toFixed(1)} °C` : "temp n/a",
  ];
}

const COACH_ERRORS = {
  409: { title: "Nothing to coach", retry: false },
  429: { title: "Gemini is busy or out of quota", retry: true },
  502: { title: "Gemini answered with an error", retry: true },
  503: { title: "No Gemini key on the backend", retry: true },
  504: { title: "Gemini did not answer in time", retry: true },
};

/** An /api/end-session result → the coach card. retry.sessionId = what Retry sends (the ended session, or null). */
export function coachView(res) {
  if (!res.ok) {
    return { state: "failed", tone: "bad", title: "Could not end the session",
      text: res.status === 0 ? `Backend unreachable (${res.detail}). Nothing was ended.` : `${res.status}: ${res.detail}. Nothing was ended.`,
      stats: [], retry: { allowed: true, waitS: res.retryAfterS ?? 0, sessionId: null, label: "Try again" } };
  }
  const d = res.data ?? {};
  const head = d.ended ? `Session ${d.session_id} ended; new session ${d.new_session_id}.` : `Session ${d.session_id}, asked again.`;
  if (typeof d.coaching_summary === "string" && d.coaching_summary.trim()) {
    return { state: "text", tone: "ok", title: "Coach (Gemini)", text: d.coaching_summary, note: head,
      stats: statsLines(d.stats), retry: { allowed: false, waitS: 0, sessionId: d.session_id, label: "Retry" } };
  }
  const err = d.coach_error ?? { status: 502, detail: "no coaching text and no error", retry_after_s: null };
  const kind = COACH_ERRORS[err.status] ?? { title: `Coach error ${err.status}`, retry: true };
  const hint = err.status === 503 ? " Set GEMINI_API_KEY in .env and restart the backend." : "";
  return { state: "error", tone: err.status === 409 ? "muted" : "warn", title: kind.title, text: `${err.detail}.${hint}`,
    note: head, stats: statsLines(d.stats),
    retry: { allowed: kind.retry, waitS: err.retry_after_s ?? 0, sessionId: d.session_id, label: "Retry" } };
}

/** /ws/live phone.last_verify → one read-only line (the Pi's privacy-crop checks). */
export function phoneVerdictLine(msg) {
  const v = msg?.phone?.last_verify;
  if (!v) return "No Gemini phone check yet (the Pi asks only when YOLO is unsure, 0.30–0.60).";
  const ago = num(v.age_s) ? `${Math.round(v.age_s)} s ago` : "";
  return `Last Gemini phone check: ${v.object_seen} → ${v.using_phone_int ? "phone in use" : "not a phone"} ` +
    `(${v.latency_ms} ms, ${ago}). Sent by the Pi as a privacy crop.`;
}

// ---------------------------------------------------------------- DOM

const TONES = {
  ok: "bg-emerald-50 text-emerald-800 border-emerald-300", warn: "bg-amber-50 text-amber-900 border-amber-300",
  bad: "bg-rose-50 text-rose-800 border-rose-300", muted: "bg-slate-50 text-slate-600 border-slate-200",
  info: "bg-sky-50 text-sky-800 border-sky-300",
};
const ALL = Object.values(TONES).join(" ").split(" ");

function tone(el, t) {
  el.classList.remove(...ALL);
  el.classList.add(...(TONES[t] ?? TONES.muted).split(" "));
}

export class ControlsRow {
  constructor(doc, api, { now = () => Date.now(), onSessionChange = () => {} } = {}) {
    Object.assign(this, { doc, api, now, onSessionChange });
    this.el = (id) => doc.getElementById(id);
    this.calibrating = false;
    this.ending = false;
    this.confirmUntil = 0;
    this.retry = null;
    this.el("btn-calibrate").addEventListener("click", () => this.calibrate());
    this.el("btn-end").addEventListener("click", () => this.endClicked());
    this.el("coach-retry").addEventListener("click", () => this.endSession(this.retry?.sessionId ?? null));
    this.tick = setInterval(() => this.everySecond(), 250);
    this.refreshState();
  }

  async refreshState() {
    const res = await this.api.state();
    if (res.ok) this.renderBaseline(res.data);
    else this.status("bad", `Session state unavailable (${res.status || "no answer"}): ${res.detail}`);
  }

  renderBaseline(state) {
    const v = baselineView(state);
    this.baseline = v;
    this.el("baseline-session").textContent = v.session;
    this.el("baseline-state").textContent = v.calibrated ? `calibrated ${v.updated.replace("T", " ").replace("Z", " UTC")}` :
      "not calibrated yet: sit upright and press Calibrate";
    tone(this.el("baseline-state"), v.calibrated ? "ok" : "warn");
    this.el("baseline-values").innerHTML = "";
    for (const [k, val] of v.lines) {
      const row = this.doc.createElement("div");
      row.innerHTML = '<span class="text-slate-500"></span> <span class="font-semibold"></span>';
      row.children[0].textContent = k;
      row.children[1].textContent = val;
      this.el("baseline-values").appendChild(row);
    }
  }

  status(t, text) {
    const el = this.el("calib-status");
    el.textContent = text;
    el.classList.toggle("hidden", !text);
    tone(el, t);
  }

  async calibrate() {
    if (this.calibrating) return;
    this.calibrating = true;
    const btn = this.el("btn-calibrate");
    btn.disabled = true;
    btn.textContent = "Calibrating…";
    this.calibStarted = this.now();
    this.el("calib-progress").classList.remove("hidden");
    this.status("info", "Sit upright and still for 5 s…");
    const res = await this.api.calibrate();
    this.calibrating = false;
    this.el("calib-progress").classList.add("hidden");
    btn.disabled = false;
    btn.textContent = "5s Calibrate";
    const r = calibrateResult(res);
    this.status(r.tone, r.text);
    this.lastCalibrate = res;
    if (res.ok) this.renderBaseline(res.data);
  }

  endClicked() {
    if (this.ending) return;
    if (this.now() > this.confirmUntil) { // first click: ask once more, ending starts a new session
      this.confirmUntil = this.now() + CONFIRM_MS;
      this.el("btn-end").textContent = "Click again to end the session";
      return;
    }
    this.confirmUntil = 0;
    this.endSession(null);
  }

  async endSession(sessionId) {
    if (this.ending) return;
    this.ending = true;
    this.endStarted = this.now();
    this.el("btn-end").disabled = true;
    this.el("btn-end").textContent = "Ending…";
    this.renderCoach({ state: "loading", tone: "info", title: "Asking Gemini…",
      text: sessionId ? `Asking the coach again for ${sessionId}.` : "Ending the session and asking the Gemini coach.",
      stats: [], retry: { allowed: false, waitS: 0, sessionId } });
    const res = await this.api.endSession(sessionId);
    this.ending = false;
    this.el("btn-end").disabled = false;
    this.el("btn-end").textContent = "End Session";
    const view = coachView(res);
    view.tookS = (this.now() - this.endStarted) / 1000;
    this.lastCoach = { res, view };
    this.renderCoach(view);
    if (res.ok && res.data?.ended) {
      this.refreshState();
      this.onSessionChange(res.data.new_session_id);
    }
  }

  renderCoach(view) {
    this.coach = view;
    const card = this.el("coach");
    tone(card, view.tone);
    this.el("coach-title").textContent = view.title;
    this.el("coach-text").textContent = view.text;
    this.el("coach-note").textContent = [view.note, view.tookS ? `answered in ${view.tookS.toFixed(1)} s` : ""]
      .filter(Boolean).join(" · ");
    this.el("coach-stats").textContent = view.stats.join(" · ");
    this.el("coach-spinner").classList.toggle("hidden", view.state !== "loading");
    this.retry = view.retry?.allowed ? { ...view.retry, until: this.now() + (view.retry.waitS || 0) * 1000 } : null;
    this.everySecond();
  }

  everySecond() {
    const retryBtn = this.el("coach-retry");
    if (this.retry) {
      const wait = Math.ceil((this.retry.until - this.now()) / 1000);
      retryBtn.classList.remove("hidden");
      retryBtn.disabled = this.ending || wait > 0;
      retryBtn.textContent = wait > 0 ? `${this.retry.label} in ${wait} s` : this.retry.label;
    } else {
      retryBtn.classList.add("hidden");
    }
    if (this.ending) {
      const s = (this.now() - this.endStarted) / 1000;
      this.el("coach-note").textContent = `${s.toFixed(0)} s of up to ${COACH_BUDGET_S} s`;
    }
    if (this.calibrating) {
      const pct = Math.min(100, ((this.now() - this.calibStarted) / CALIBRATE_MS) * 100);
      this.el("calib-bar").style.width = `${pct}%`;
    }
    if (this.confirmUntil && this.now() > this.confirmUntil && !this.ending) {
      this.confirmUntil = 0;
      this.el("btn-end").textContent = "End Session";
    }
  }

  updateLive(msg) {
    this.el("coach-phone").textContent = phoneVerdictLine(msg);
  }
}
