// /ws/live connection with automatic reconnect (D1). Works with a real WebSocket or js/mock.js MockSocket:
// both are created by `createSocket()` and use the same onopen / onmessage / onclose / close() API.

export const STALL_MS = 3000; // the backend sends every 0.5 s; this long without a message counts as a dead link

/** Reconnect delay after `attempt` failed tries: 0.5 s, 1 s, 2 s, 4 s, 8 s, then 10 s. */
export function backoffDelay(attempt) {
  return Math.min(10000, 500 * 2 ** attempt);
}

export function liveUrl(loc = globalThis.location) {
  return `${loc.protocol === "https:" ? "wss" : "ws"}://${loc.host}/ws/live`;
}

/**
 * status: { state: "connecting" | "live" | "offline", attempt, retryInMs, lastMessageAt }
 * onMessage gets each parsed message; a message that is not JSON is counted and skipped.
 */
export class LiveConnection {
  constructor({ createSocket, onMessage, onStatus, now = () => Date.now(), timers = globalThis }) {
    Object.assign(this, { createSocket, onMessage, onStatus, now, timers });
    this.attempt = 0;
    this.bad = 0;
    this.lastMessageAt = null;
    this.socket = null;
    this.retryTimer = null;
    this.watchdog = null;
    this.stopped = false;
  }

  start() {
    this.stopped = false;
    this.connect();
    this.watchdog = this.timers.setInterval(() => this.checkStall(), 1000);
    return this;
  }

  stop() {
    this.stopped = true;
    this.timers.clearInterval(this.watchdog);
    this.timers.clearTimeout(this.retryTimer);
    if (this.socket) this.socket.close();
  }

  status(state, extra = {}) {
    this.state = state;
    this.onStatus?.({ state, attempt: this.attempt, lastMessageAt: this.lastMessageAt, ...extra });
  }

  connect() {
    this.status("connecting");
    let socket;
    try {
      socket = this.createSocket();
    } catch (err) {
      this.scheduleRetry();
      return;
    }
    this.socket = socket;
    this.openedAt = this.now();
    socket.onopen = () => {
      this.attempt = 0;
      this.status("live");
    };
    socket.onmessage = (event) => {
      let msg;
      try {
        msg = JSON.parse(event.data);
      } catch {
        this.bad += 1;
        return;
      }
      this.lastMessageAt = this.now();
      if (this.state !== "live") this.status("live");
      this.onMessage?.(msg);
    };
    socket.onerror = () => {}; // onclose follows
    socket.onclose = () => {
      if (this.socket !== socket) return; // an old socket we already replaced
      this.socket = null;
      if (!this.stopped) this.scheduleRetry();
    };
  }

  scheduleRetry() {
    const delay = backoffDelay(this.attempt);
    this.attempt += 1;
    this.status("offline", { retryInMs: delay });
    this.timers.clearTimeout(this.retryTimer);
    this.retryTimer = this.timers.setTimeout(() => this.connect(), delay);
  }

  /** A link that is open but silent (backend hung, Wi-Fi gone) is closed so the retry loop takes over. */
  checkStall() {
    if (this.state !== "live" || !this.socket) return;
    const since = this.lastMessageAt ?? this.openedAt;
    if (this.now() - since > STALL_MS) {
      const socket = this.socket;
      this.socket = null;
      socket.onclose = null;
      socket.close();
      this.scheduleRetry();
    }
  }
}
