// FocusDesk dashboard. D1: live row over /ws/live; D2: history charts from /api/history; D3: buttons + coach card.
// Each row is its own module and section (see index.html); D2 and D3 add theirs here without touching D1.
//
//   http://<laptop>:8000/            live, from the backend (FastAPI serves this folder)
//   ...?mock=1                       mock /ws/live (js/mock.js), no backend needed; also from any static server
//   ...?mock=1&drop=20               mock backend goes down for 5 s every 20 s (offline state + reconnect)
import { LiveConnection, liveUrl } from "./js/live.js";
import { MockServer, MockSocket, mockFrame } from "./js/mock.js";
import { RealtimeRow } from "./js/realtime.js";

const params = new URLSearchParams(location.search);
const MOCK = params.has("mock") || params.get("source") === "mock";
const WINDOWS = ["1h", "24h", "7d"];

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
    onMessage: (msg) => row.update(msg),
    onStatus: (status) => row.setConnection(status),
  }).start();
  return { row, live, mock: MOCK };
}

async function loadHistory(window) {
  // TODO(D2)
}

window.focusdesk = startLive(); // also read by tests/browser_check.mjs
