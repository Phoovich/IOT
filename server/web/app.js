// FocusDesk dashboard. D1: live row over /ws/live; D2: history charts from /api/history; D3: buttons + coach card.
// Each row is its own module and section (see index.html); D2 and D3 add theirs here without touching D1.
//
//   http://<laptop>:8000/            live, from the backend (FastAPI serves this folder)
//   ...?mock=1                       mock /ws/live (js/mock.js), no backend needed; also from any static server
//   ...?mock=1&drop=20               mock backend goes down for 5 s every 20 s (offline state + reconnect)
//   ...?mock=1&history=empty|nulls|slow|fail|failonce   mock /api/history states (D2)
//   ...?mock=1&calib=409|fail&coach=slow|504|504once|429|503|502|nodata|endfail   mock controls + coach (D3)
import { realApi } from "./js/api.js";
import { ControlsRow } from "./js/controls.js";
import { HistoryRow } from "./js/history.js";
import { LiveConnection, liveUrl } from "./js/live.js";
import { MockServer, MockSocket, mockApi, mockFrame, withMockControls } from "./js/mock.js";
import { RealtimeRow } from "./js/realtime.js";

const params = new URLSearchParams(location.search);
const MOCK = params.has("mock") || params.get("source") === "mock";
const api = MOCK ? withMockControls(mockApi(params), params) : realApi();
let controls = null; // D3, started after D1: gets each /ws/live message for the last Gemini phone verdict

function startLive() {
  let createSocket, frameUrl;
  if (MOCK) {
    const server = new MockServer({ dropEveryS: Number(params.get("drop") || 0) });
    createSocket = () => new MockSocket(server);
    frameUrl = (msg) => mockFrame(server.elapsed(), msg?.mock?.scenario ?? "?");
    document.title = "FocusDesk (mock)";
  } else {
    createSocket = () => new WebSocket(liveUrl());
    frameUrl = (msg) => `${msg?.frame?.url ?? "/api/latest-frame.jpg"}?t=${Date.now()}`;
  }
  const row = new RealtimeRow(document, { frameUrl });
  const live = new LiveConnection({
    createSocket,
    onMessage: (msg) => {
      row.update(msg);
      controls?.updateLive(msg);
    },
    onStatus: (status) => row.setConnection(status),
  }).start();
  return { row, live, mock: MOCK };
}

function startHistory(live) {
  return new HistoryRow(document, api, { Chart: globalThis.Chart, currentSession: () => live.row.vm?.session?.id ?? null });
}

const live = startLive();
const history = startHistory(live);
controls = new ControlsRow(document, api, { onSessionChange: () => history.load({ quiet: true }) });
window.focusdesk = { ...live, history, controls, api }; // also read by tests/browser_check.js
