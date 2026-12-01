// D1 browser check (evidence tool, not part of `node --test`): opens the dashboard in headless Chrome through the
// DevTools protocol (Node >= 22 has WebSocket and fetch built in, so nothing to install), reads every chip and card
// once a second, takes screenshots, and reports how often each value changed.
//
//   node tests/browser_check.js --url "http://localhost:8099/?mock=1" --seconds 60 --shots 4,16,28 --out ../../tmp
//   node tests/browser_check.js --url http://localhost:8000/ --seconds 40 --shots 8,20,35 --out ...
//   --chrome <path>   default: Chrome or Edge in their usual Windows / macOS / Linux places
//   --height 1000     window height (the history row needs ~1700)
//   --steps f.json    [{"t": 6, "js": "document.querySelector('[data-window=\"24h\"]').click()"}, ...]: run at second t
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const args = Object.fromEntries(process.argv.slice(2).reduce((acc, a, i, all) =>
  a.startsWith("--") ? [...acc, [a.slice(2), all[i + 1]]] : acc, []));
const url = args.url ?? "http://localhost:8000/";
const seconds = Number(args.seconds ?? 30);
const shots = (args.shots ?? "").split(",").filter(Boolean).map(Number);
const out = args.out ?? ".";
const port = Number(args.port ?? 9333);
const height = Number(args.height ?? 1000);
const steps = args.steps ? JSON.parse(readFileSync(args.steps, "utf8")) : [];
const CHROMES = [
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome", "/usr/bin/chromium",
];
const chrome = args.chrome ?? CHROMES.find((p) => existsSync(p));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
mkdirSync(out, { recursive: true });

const proc = spawn(chrome, ["--headless=new", `--remote-debugging-port=${port}`, `--window-size=1280,${height}`,
  `--user-data-dir=${mkdtempSync(join(tmpdir(), "d1-chrome-"))}`, "--no-first-run", "about:blank"], { stdio: "ignore" });

let target;
for (let i = 0; i < 50 && !target; i++) {
  try {
    target = (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find((t) => t.type === "page");
  } catch { await sleep(200); }
}
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener("open", r, { once: true }));
let seq = 0;
const pending = new Map();
ws.addEventListener("message", (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m.result ?? { error: m.error }); pending.delete(m.id); }
});
const cdp = (method, params = {}) => new Promise((r) => { pending.set(++seq, r); ws.send(JSON.stringify({ id: seq, method, params })); });

const READ = `(() => {
  const t = (id) => document.getElementById(id)?.textContent.trim();
  const cards = {};
  for (const el of document.querySelectorAll("[data-card]")) {
    cards[el.dataset.card] = [...el.querySelectorAll("[data-f]")].map((f) => f.textContent).filter(Boolean).slice(1).join(" | ");
  }
  const img = document.getElementById("live-frame");
  return JSON.stringify({ conn: t("conn-status"), session: t("session-status"), pod: t("pod-status"),
    desk: t("desk-status"), frame: t("frame-age"), frameSrc: (img?.src || "").slice(0, 40),
    framesLoaded: window.focusdesk?.row?.frames ?? 0, updates: window.focusdesk?.row?.updates ?? 0,
    greyed: document.getElementById("realtime")?.classList.contains("opacity-40"),
    hist: t("history-status"), histErr: document.getElementById("history-error")?.classList.contains("hidden") === false
      ? t("history-error-text") : "", histWin: window.focusdesk?.history?.window,
    histCounts: window.focusdesk?.history?.view?.counts ?? null,
    calib: t("calib-status"), baseline: t("baseline-state"), baselineValues: t("baseline-values"),
    coach: [t("coach-title"), t("coach-text"), t("coach-note")].filter(Boolean).join(" | "),
    retry: document.getElementById("coach-retry")?.classList.contains("hidden") ? "" :
      (document.getElementById("coach-retry").disabled ? "[disabled] " : "") + t("coach-retry"), ...cards });
})()`;

await cdp("Page.enable");
await cdp("Page.navigate", { url });
const samples = [];
const t0 = Date.now();
for (let s = 1; s <= seconds; s++) {
  await sleep(t0 + s * 1000 - Date.now());
  for (const step of steps.filter((x) => x.t === s)) {
    const done = await cdp("Runtime.evaluate", { expression: step.js, awaitPromise: true });
    console.log(`  step t=${s}s: ${step.js.slice(0, 90)}${done.exceptionDetails ? " -> EXCEPTION" : ""}`);
    await sleep(step.wait ?? 0);
  }
  const r = await cdp("Runtime.evaluate", { expression: READ, returnByValue: true });
  const v = r.result?.value ? JSON.parse(r.result.value) : { error: JSON.stringify(r) };
  samples.push({ t: s, at: new Date().toISOString(), ...v });
  console.log(`${new Date().toISOString().slice(11, 19)}Z t=${String(s).padStart(3)}s ${v.conn} | ${v.session} | ${v.pod} ${v.desk} | updates ${v.updates} | eyes ${v.eyes} | dock ${v.dock}` +
    (v.hist !== undefined ? ` || history ${v.hist}${v.histErr ? ` ERROR: ${v.histErr}` : ""} counts ${JSON.stringify(v.histCounts)}` : "") +
    (v.coach !== undefined ? ` || calib ${v.calib || "-"} | baseline ${v.baseline} ${v.baselineValues} | coach ${v.coach}${v.retry ? ` | retry: ${v.retry}` : ""}` : ""));
  if (shots.includes(s)) {
    const shot = await cdp("Page.captureScreenshot", { format: "png", captureBeyondViewport: true });
    const file = join(out, `d1_t${String(s).padStart(3, "0")}s.png`);
    writeFileSync(file, Buffer.from(shot.data, "base64"));
    console.log(`  screenshot ${file}`);
  }
}
writeFileSync(join(out, "d1_samples.json"), JSON.stringify(samples, null, 2));
const fields = ["conn", "session", "pod", "desk", "frame", "eyes", "slouch", "chair", "temp", "light", "fan", "dock"];
console.log("\ndistinct values per field over the run (each must change for the 'updates' check):");
for (const f of fields) {
  const seen = new Set(samples.map((x) => x[f]));
  console.log(`  ${f.padEnd(8)} ${String(seen.size).padStart(3)} distinct  e.g. ${[...seen].slice(0, 3).join("  //  ")}`);
}
const last = samples.at(-1);
console.log(`messages rendered ${last.updates}, frames loaded ${last.framesLoaded}, samples ${samples.length}`);
ws.close();
proc.kill();
process.exit(0);
