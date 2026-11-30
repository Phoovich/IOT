// D1 real-time row: header badges (POD/DESK, session, connection), the live frame and the live cards.
// viewModel() is pure (no DOM), so tests run it in Node; RealtimeRow only renders its output.
// Every field of a /ws/live message may be null (no reading yet, no face, sensor missing): nothing here throws.

export const STALE_S = 15; // the backend's stale_after_s
export const FRAME_STALE_S = 5;
export const FRAME_REFRESH_MS = 1500; // the Pi uploads every 1.5 s
export const CARD_IDS = ["eyes", "slouch", "chair", "temp", "light", "fan", "dock"];

const num = (x) => typeof x === "number" && Number.isFinite(x);
const fix = (x, d) => (num(x) ? x.toFixed(d) : "—");
const signed = (x, d) => (num(x) ? `${x >= 0 ? "+" : ""}${x.toFixed(d)}` : "—");

function reading(msg, key) {
  const data = msg?.readings?.[key] ?? null;
  const age = num(data?.age_s) ? data.age_s : null;
  return { data, age, stale: data !== null && age !== null && age > STALE_S };
}

function card(id, title, value, detail, tone, src = { stale: false, age: null }) {
  return { id, title, value, detail, tone: src.stale ? "muted" : tone, stale: src.stale, age: src.age };
}

function waiting(id, title, what) {
  return card(id, title, "—", `waiting for ${what}`, "muted");
}

function link(state, name) {
  if (state === "online") return { text: `${name}_ONLINE`, tone: "ok" };
  if (state === "offline") return { text: `${name}_OFFLINE`, tone: "bad" };
  return { text: `${name} ?`, tone: "muted" };
}

const SESSION_TONE = { ACTIVE: "ok", PHONE_PAUSED: "warn", SESSION_PAUSED: "info", NO_DATA: "muted" };

/** One /ws/live message (M7 contract, PR #67) → what the row shows. */
export function viewModel(msg) {
  const vis = reading(msg, "vision_state");
  const pl = reading(msg, "posture_light");
  const env = reading(msg, "desk_env");
  const dock = reading(msg, "dock");
  const posture = msg?.posture_state ?? {};
  const cards = [];

  // Eyes: EAR / PERCLOS. ear is null with no face in frame (§1.3).
  // Dark desk: the backend does not trust the camera's drowsiness (§1.4 light gate; md LOW_LIGHT_UNRELIABLE).
  const dark = pl.data?.light_ok_int === 0 ? " · LOW_LIGHT_UNRELIABLE" : "";
  if (!vis.data) cards.push(waiting("eyes", "Eyes · EAR / PERCLOS", "the camera"));
  else if (vis.data.ear === null) {
    cards.push(card("eyes", "Eyes · EAR / PERCLOS", "no face", `PERCLOS ${fix(vis.data.perclos * 100, 0)}%`, "muted", vis));
  } else {
    const drowsy = vis.data.drowsy_int === 1;
    cards.push(card("eyes", "Eyes · EAR / PERCLOS", `${fix(vis.data.ear, 2)} / ${fix(vis.data.perclos * 100, 0)}%`,
      `${drowsy ? "DROWSY" : "awake"}${dark}`, dark ? "warn" : drowsy ? "bad" : "ok", vis));
  }

  // Slouch + dist_delta_cm (posture_state, §1.4b).
  if (!posture.calibrated) cards.push(card("slouch", "Slouch", "not calibrated", "sit upright and Calibrate", "muted"));
  else {
    const slouch = posture.slouch_int === 1;
    const delta = num(posture.dist_delta_cm) ? `dist_delta ${signed(posture.dist_delta_cm, 1)} cm` : "distance n/a";
    cards.push(card("slouch", "Slouch", posture.slouch_int === null || posture.slouch_int === undefined ? "—" :
      slouch ? "SLOUCH" : "upright", delta, slouch ? "bad" : "ok", env));
  }

  // Chair lean (posture_state.chair_lean_deg) + fidget (posture_light.motion_rms).
  if (!pl.data) cards.push(waiting("chair", "Chair lean · fidget", "the chair pod"));
  else {
    const rms = pl.data.motion_rms;
    const level = !num(rms) ? "" : rms > 0.1 ? " (restless)" : rms > 0.05 ? " (moving)" : " (calm)";
    cards.push(card("chair", "Chair lean · fidget",
      num(posture.chair_lean_deg) ? `${signed(posture.chair_lean_deg, 1)}°` : `tilt ${fix(pl.data.chair_tilt_deg, 1)}°`,
      `fidget ${fix(rms, 3)} g${level}`, num(rms) && rms > 0.1 ? "warn" : "ok", pl));
  }

  // Temperature (desk_env.temp_c; null = DS18B20 missing). HEAT above 30 °C (§1.4).
  if (!env.data) cards.push(waiting("temp", "Temperature", "the desk"));
  else if (!num(env.data.temp_c)) cards.push(card("temp", "Temperature", "sensor missing", "no reading from the DS18B20", "warn", env));
  else {
    const hot = env.data.temp_c > 30;
    cards.push(card("temp", "Temperature", `${fix(env.data.temp_c, 1)} °C`, hot ? "hot: fan HEAT above 30 °C" : "ok",
      hot ? "bad" : "ok", env));
  }

  // Light (posture_light.light_ok_int + ldr_raw). Dark = the camera's drowsiness is not trusted.
  if (!pl.data) cards.push(waiting("light", "Desk light", "the chair pod"));
  else {
    const ok = pl.data.light_ok_int === 1;
    cards.push(card("light", "Desk light", ok ? "OK" : "LOW_LIGHT", `ldr_raw ${pl.data.ldr_raw ?? "—"}`,
      ok ? "ok" : "warn", pl));
  }

  // Fan (last desk/fan/cmd decision).
  if (!msg?.fan) cards.push(waiting("fan", "Fan", "fusion"));
  else {
    const on = msg.fan.fan_on_int === 1;
    const reason = msg.fan.reason === "OFF" ? "no rule active" : msg.fan.reason ?? "";
    cards.push(card("fan", "Fan", on ? "ON" : "OFF", reason, on ? "info" : "muted"));
  }

  // Phone dock (desk/node/dock) + phone use (PHONE_PAUSED).
  const phone = msg?.phone ?? null;
  if (!dock.data && !phone) cards.push(waiting("dock", "Phone dock", "the dock"));
  else if (phone?.phone_distraction_int === 1) {
    const conf = num(phone.phone_conf) ? ` · conf ${phone.phone_conf.toFixed(2)}` : "";
    cards.push(card("dock", "Phone dock", "PHONE_PAUSED", `${phone.source ?? "?"}${conf}`, "bad"));
  } else {
    const docked = dock.data ? dock.data.phone_docked_int === 1 : phone?.docked;
    const verdict = phone?.last_verify ? ` · Gemini: ${phone.last_verify.object_seen}` : "";
    cards.push(card("dock", "Phone dock", docked === true ? "DOCKED" : docked === false ? "LIFTED" : "—",
      `phone_conf ${fix(phone?.phone_conf, 2)}${verdict}`, docked === false ? "warn" : "ok"));
  }

  const status = msg?.session?.status ?? "NO_DATA";
  return {
    session: { id: msg?.session?.session_id ?? null, status, tone: SESSION_TONE[status] ?? "muted" },
    pod: link(msg?.links?.node, "POD"),
    desk: link(msg?.links?.gw, "DESK"),
    cards,
    frame: msg?.frame ? { ageS: num(msg.frame.age_s) ? msg.frame.age_s : null,
      stale: num(msg.frame.age_s) && msg.frame.age_s > FRAME_STALE_S } : null,
  };
}

/** Connection status → header chip. */
export function offline(status) {
  return status?.state === "offline" || (status?.state === "connecting" && status.attempt > 0);
}

export function connectionChip(status, now = Date.now()) {
  const last = status?.lastMessageAt ? ` · last data ${Math.round((now - status.lastMessageAt) / 1000)} s ago` : "";
  if (status?.state === "connecting" && status.attempt > 0) return { text: `OFFLINE · reconnecting…${last}`, tone: "bad" };
  if (!status || status.state === "connecting") return { text: "CONNECTING…", tone: "muted" };
  if (status.state === "live") return { text: "LIVE", tone: "ok" };
  const retry = status.retryInMs ? ` · retry in ${Math.ceil(status.retryInMs / 1000)} s` : "";
  return { text: `OFFLINE${retry}${last}`, tone: "bad" };
}

const TONES = {
  ok: "bg-emerald-100 text-emerald-800 border-emerald-300",
  warn: "bg-amber-100 text-amber-900 border-amber-300",
  bad: "bg-rose-100 text-rose-800 border-rose-300",
  info: "bg-sky-100 text-sky-800 border-sky-300",
  muted: "bg-slate-100 text-slate-500 border-slate-200",
};
const ALL_TONES = Object.values(TONES).join(" ").split(" ");

function setTone(el, tone) {
  el.classList.remove(...ALL_TONES);
  el.classList.add(...(TONES[tone] ?? TONES.muted).split(" "));
}

/** Renders viewModel() into the #realtime section and the header chips of index.html. */
export class RealtimeRow {
  constructor(doc, { frameUrl, now = () => Date.now() }) {
    Object.assign(this, { doc, frameUrl, now });
    this.el = (id) => doc.getElementById(id);
    this.cards = this.el("cards");
    this.updates = 0;
    this.lastFrameAt = 0;
    this.frameLoading = false;
    this.connection = null;
    this.vm = null;
    for (const id of CARD_IDS) {
      const div = doc.createElement("div");
      div.dataset.card = id;
      div.className = "rounded-lg border p-3 transition-opacity";
      div.innerHTML = '<div class="text-xs uppercase tracking-wide opacity-70" data-f="title"></div>' +
        '<div class="text-xl font-semibold" data-f="value">—</div>' +
        '<div class="text-sm" data-f="detail"></div><div class="text-xs opacity-60" data-f="age"></div>';
      setTone(div, "muted");
      this.cards.appendChild(div);
    }
    this.setConnection({ state: "connecting" });
  }

  setConnection(status) {
    this.connection = status;
    const chip = connectionChip(status, this.now());
    const el = this.el("conn-status");
    el.textContent = chip.text;
    setTone(el, chip.tone);
    // Offline: keep the last values but grey them (row and header chips), so nobody reads them as live.
    for (const id of ["realtime", "session-status", "pod-status", "desk-status"]) {
      this.el(id).classList.toggle("opacity-40", offline(status));
    }
  }

  update(msg) {
    const vm = viewModel(msg);
    this.vm = vm;
    this.updates += 1;
    const chip = (id, { text, tone }) => {
      const el = this.el(id);
      el.textContent = text;
      setTone(el, tone);
    };
    chip("pod-status", vm.pod);
    chip("desk-status", vm.desk);
    chip("session-status", { text: vm.session.status, tone: vm.session.tone });
    this.el("session-id").textContent = vm.session.id ?? "";
    for (const c of vm.cards) {
      const div = this.cards.querySelector(`[data-card="${c.id}"]`);
      for (const f of ["title", "value", "detail"]) div.querySelector(`[data-f="${f}"]`).textContent = c[f];
      div.querySelector('[data-f="age"]').textContent = c.stale ? `stale: ${Math.round(c.age)} s old` : "";
      setTone(div, c.tone);
    }
    this.updateFrame(vm.frame, msg);
    if (this.connection?.state === "live") this.setConnection(this.connection); // refresh "last data" text
  }

  updateFrame(frame, msg) {
    const badge = this.el("frame-age");
    const empty = this.el("frame-empty");
    if (!frame) {
      badge.textContent = "no frame";
      empty.classList.remove("hidden");
      return;
    }
    badge.textContent = `frame ${frame.ageS === null ? "?" : frame.ageS.toFixed(1)} s old${frame.stale ? " · STALE" : ""}`;
    setTone(badge, frame.stale ? "bad" : "ok");
    const now = this.now();
    if (this.frameLoading || now - this.lastFrameAt < FRAME_REFRESH_MS) return;
    this.lastFrameAt = now;
    this.frameLoading = true;
    const next = new Image(); // load off-screen, then swap: no flicker
    next.onload = () => {
      this.el("live-frame").src = next.src;
      empty.classList.add("hidden");
      this.frameLoading = false;
      this.frames = (this.frames ?? 0) + 1;
    };
    next.onerror = () => {
      empty.classList.remove("hidden");
      this.frameLoading = false;
    };
    next.src = this.frameUrl(msg);
  }
}
