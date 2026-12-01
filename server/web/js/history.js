// D2 historical row: chart A (perclos + temp_c, fan / phone bands) and chart B (dist_delta_cm + head_pitch_deg,
// slouch band) for 1h / 24h / 7d from /api/history (M7 contract, PR #67), with Chart.js 4 + the annotation plugin
// already loaded by index.html. The x axis is linear in ms with formatted ticks, so no date adapter is needed.
// Pure helpers first (tested in Node), then the DOM row.

export const WINDOWS = ["1h", "24h", "7d"];
export const SPAN_MS = { "1h": 3600e3, "24h": 86400e3, "7d": 7 * 86400e3 };
export const EVERY_MS = { "1m": 60e3, "10m": 600e3, "1h": 3600e3 };
export const REFRESH_MS = 60e3;
const BAND_FIELDS = ["fan_on_int", "phone_distraction_int", "slouch_int"];

const num = (x) => typeof x === "number" && Number.isFinite(x);

/** [{t, v}] → Chart.js [{x: ms, y}], time-sorted; v null stays a gap, and so does a jump longer than 1.5 steps. */
export function toPoints(points, everyMs) {
  const rows = (points ?? [])
    .map((p) => ({ x: Date.parse(p?.t), y: num(p?.v) ? p.v : null }))
    .filter((p) => Number.isFinite(p.x))
    .sort((a, b) => a.x - b.x);
  const out = [];
  for (const p of rows) {
    const prev = out.at(-1);
    if (prev && p.x - prev.x > everyMs * 1.5) out.push({ x: prev.x + everyMs, y: null }); // break the line
    out.push(p);
  }
  return out;
}

/** Runs of v >= 0.5 → [{xMin, xMax}]; each point covers one aggregation step. */
export function bands(points, everyMs) {
  const out = [];
  for (const p of toPoints(points, everyMs)) {
    if (!(p.y >= 0.5)) continue;
    const last = out.at(-1);
    if (last && p.x - last.xMax <= everyMs * 0.5) last.xMax = p.x + everyMs;
    else out.push({ xMin: p.x, xMax: p.x + everyMs });
  }
  return out;
}

const pad = (n) => String(n).padStart(2, "0");
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

/** Axis tick in the viewer's local time: HH:MM for 1h / 24h, "Mon 14:00" for 7d. */
export function formatTick(ms, window) {
  const d = new Date(ms);
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  return window === "7d" ? `${DAYS[d.getDay()]} ${hm}` : hm;
}

/** /api/history body → what the two charts draw, plus counts for the status line. */
export function historyView(body, window, now = Date.now()) {
  const everyMs = EVERY_MS[body?.every] ?? EVERY_MS[{ "1h": "1m", "24h": "10m", "7d": "1h" }[window]];
  const s = body?.series ?? {};
  const line = (f) => toPoints(s[f], everyMs);
  const view = {
    window, everyMs, xMin: now - SPAN_MS[window], xMax: now,
    a: { perclos: line("perclos"), temp_c: line("temp_c"), fan: bands(s.fan_on_int, everyMs),
      phone: bands(s.phone_distraction_int, everyMs) },
    b: { dist_delta_cm: line("dist_delta_cm"), head_pitch_deg: line("head_pitch_deg"),
      slouch: bands(s.slouch_int, everyMs) },
  };
  const real = (pts) => pts.filter((p) => p.y !== null).length;
  view.counts = { a: real(view.a.perclos) + real(view.a.temp_c), b: real(view.b.dist_delta_cm) + real(view.b.head_pitch_deg),
    bands: BAND_FIELDS.reduce((n, f) => n + (s[f]?.length ?? 0), 0) };
  return view;
}

/** Error text for a failed /api/history call. */
export function historyError(res) {
  if (res.status === 0) return `Backend unreachable (${res.detail})`;
  if (res.status === 503) return `InfluxDB unavailable: ${res.detail}`;
  return `History failed (${res.status}): ${res.detail}`;
}

// ---------------------------------------------------------------- DOM

const BAND_COLORS = { fan: "rgba(14,165,233,0.16)", phone: "rgba(244,63,94,0.18)", slouch: "rgba(245,158,11,0.20)" };

function boxes(list, kind) {
  return Object.fromEntries(list.map((b, i) => [`${kind}${i}`, {
    type: "box", xMin: b.xMin, xMax: b.xMax, backgroundColor: BAND_COLORS[kind], borderWidth: 0,
    drawTime: "beforeDatasetsDraw",
  }]));
}

function lineDataset(label, data, color, axis) {
  return { label, data, yAxisID: axis, borderColor: color, backgroundColor: color, borderWidth: 2, pointRadius: 0,
    pointHoverRadius: 3, tension: 0.25, spanGaps: false };
}

export class HistoryRow {
  constructor(doc, api, { Chart, currentSession = () => null, now = () => Date.now() }) {
    Object.assign(this, { doc, api, Chart, currentSession, now });
    this.el = (id) => doc.getElementById(id);
    this.window = "1h";
    this.session = "";
    this.seq = 0;
    this.loads = 0;
    this.charts = {};
    const plugin = globalThis["chartjs-plugin-annotation"];
    if (Chart && plugin) Chart.register(plugin);
    const picker = this.el("window-picker");
    for (const w of WINDOWS) {
      const b = doc.createElement("button");
      b.textContent = w;
      b.dataset.window = w;
      b.className = "px-3 py-1 rounded border text-sm";
      b.addEventListener("click", () => this.select(w));
      picker.appendChild(b);
    }
    this.el("history-session").addEventListener("change", (e) => {
      this.session = e.target.value;
      this.load();
    });
    this.el("history-retry").addEventListener("click", () => this.load());
    this.timer = setInterval(() => this.load({ quiet: true }), REFRESH_MS);
    this.select("1h");
  }

  select(window) {
    this.window = window;
    for (const b of this.el("window-picker").children) {
      const on = b.dataset.window === window;
      b.classList.toggle("bg-slate-800", on);
      b.classList.toggle("text-white", on);
    }
    this.load();
  }

  sessionId() {
    if (this.session === "current") return this.currentSession();
    return this.session || null;
  }

  async load({ quiet = false } = {}) {
    const seq = ++this.seq; // only the newest request may draw
    const window = this.window;
    if (!quiet) {
      this.el("history-status").textContent = `loading ${window}…`;
      this.el("history-charts").classList.add("opacity-50");
    }
    const res = await this.api.history(window, this.sessionId());
    if (seq !== this.seq) return;
    this.loads += 1;
    this.el("history-charts").classList.remove("opacity-50");
    const err = this.el("history-error");
    if (!res.ok) {
      this.el("history-error-text").textContent = historyError(res);
      err.classList.remove("hidden");
      this.el("history-status").textContent = `${window}: failed`;
      this.lastError = res;
      if (!this.view) this.overlay("history unavailable"); // nothing drawn yet: say why the cards are empty
      return;
    }
    err.classList.add("hidden");
    this.lastError = null;
    this.overlay("no data in this window");
    const view = historyView(res.data, window, this.now());
    this.view = view;
    this.draw(view);
    const when = new Date(this.now());
    this.el("history-status").textContent =
      `${window} · every ${res.data?.every ?? "?"} · ${view.counts.a + view.counts.b} points · updated ${when.toLocaleTimeString()}`;
  }

  overlay(text) {
    for (const id of ["a", "b"]) {
      const el = this.el(`chart-${id}-empty`);
      el.textContent = text;
      if (text === "history unavailable") el.classList.remove("hidden");
    }
  }

  draw(view) {
    const x = { type: "linear", min: view.xMin, max: view.xMax,
      ticks: { maxTicksLimit: 8, callback: (v) => formatTick(v, view.window) } };
    const tooltip = { callbacks: { title: (items) => new Date(items[0].parsed.x).toLocaleString() } };
    this.chart("a", {
      datasets: [lineDataset("PERCLOS", view.a.perclos, "#7c3aed", "y"), lineDataset("temp °C", view.a.temp_c, "#ea580c", "y1")],
      scales: { x, y: { min: 0, max: 1, title: { display: true, text: "PERCLOS" } },
        y1: { position: "right", suggestedMin: 20, suggestedMax: 40, grid: { drawOnChartArea: false },
          title: { display: true, text: "temp °C" } } },
      annotations: { ...boxes(view.a.fan, "fan"), ...boxes(view.a.phone, "phone") },
      tooltip, empty: view.counts.a === 0,
    });
    this.chart("b", {
      datasets: [lineDataset("dist_delta_cm", view.b.dist_delta_cm, "#0f766e", "y"),
        lineDataset("head_pitch_deg", view.b.head_pitch_deg, "#2563eb", "y1")],
      scales: { x, y: { suggestedMin: -5, suggestedMax: 20, title: { display: true, text: "dist_delta cm" } },
        y1: { position: "right", suggestedMin: 0, suggestedMax: 45, grid: { drawOnChartArea: false },
          title: { display: true, text: "head pitch °" } } },
      annotations: boxes(view.b.slouch, "slouch"),
      tooltip, empty: view.counts.b === 0,
    });
  }

  chart(id, { datasets, scales, annotations, tooltip, empty }) {
    this.el(`chart-${id}-empty`).classList.toggle("hidden", !empty);
    const options = { responsive: true, maintainAspectRatio: false, animation: false, parsing: false,
      interaction: { mode: "nearest", axis: "x", intersect: false }, scales,
      plugins: { legend: { labels: { boxWidth: 12 } }, annotation: { annotations }, tooltip } };
    if (!this.Chart) return; // Node tests: nothing to draw
    if (this.charts[id]) {
      this.charts[id].data.datasets = datasets;
      this.charts[id].options = options;
      this.charts[id].update("none");
      return;
    }
    this.charts[id] = new this.Chart(this.el(`chart-${id}`), { type: "line", data: { datasets }, options });
  }
}
