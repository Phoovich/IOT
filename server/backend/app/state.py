"""SQLite session state (M6). Survives `docker compose restart backend`.

One row (id = 1): the current session_id and its Calibrate baseline (plan §1.4b: dist_baseline_cm, pitch_neutral,
chair_tilt_neutral, ear_baseline). The session_id is made once and reused after every restart; Calibrate keeps it
and replaces the baseline; End Session (D3) starts a new one with start_session(). The file is SETTINGS.sqlite_path
(/data/state.db on the backend-data volume in Compose).
"""

import sqlite3
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .slouch import Baseline

if TYPE_CHECKING:
    from .fusion import Fusion

SCHEMA = """
CREATE TABLE IF NOT EXISTS session (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    session_id TEXT,
    ear_baseline REAL,
    pitch_neutral REAL,
    dist_baseline_cm REAL,
    chair_tilt_neutral REAL,
    updated_at TEXT
);
"""
COLUMNS = ("session_id", "ear_baseline", "pitch_neutral", "dist_baseline_cm", "chair_tilt_neutral", "updated_at")


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.executescript(SCHEMA)
    return conn


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class SessionState:
    session_id: str
    ear_baseline: float | None = None
    pitch_neutral: float | None = None
    dist_baseline_cm: float | None = None
    chair_tilt_neutral: float | None = None
    updated_at: str | None = None

    @property
    def baseline(self) -> Baseline | None:
        """The stored Calibrate baseline, or None before the first one (distance and head pitch are required)."""
        if self.dist_baseline_cm is None or self.pitch_neutral is None:
            return None
        return Baseline(dist_baseline_cm=self.dist_baseline_cm, pitch_neutral=self.pitch_neutral,
                        chair_tilt_neutral=self.chair_tilt_neutral, ear_baseline=self.ear_baseline)

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "calibrated": self.baseline is not None}


class StateStore:
    def __init__(self, path: str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._conn = connect(path)
        self._lock = threading.Lock()

    def load(self) -> SessionState | None:
        with self._lock:
            row = self._conn.execute(f"SELECT {', '.join(COLUMNS)} FROM session WHERE id = 1").fetchone()
        if row is None or row[0] is None:
            return None
        return SessionState(*row)

    def start_session(self, session_id: str) -> SessionState:
        """A new session with no baseline (first start, and End Session in D3)."""
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO session (id, session_id, ear_baseline, pitch_neutral, dist_baseline_cm, "
                "chair_tilt_neutral, updated_at) VALUES (1, ?, NULL, NULL, NULL, NULL, ?)", (session_id, _now()))
        return self.load()

    def ensure_session(self, new_session_id: Callable[[], str]) -> SessionState:
        """The stored session after a restart, or a new one on the very first start."""
        return self.load() or self.start_session(new_session_id())

    def save_baseline(self, baseline: Baseline) -> SessionState:
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE session SET ear_baseline = ?, pitch_neutral = ?, dist_baseline_cm = ?, chair_tilt_neutral = ?, "
                "updated_at = ? WHERE id = 1",
                (baseline.ear_baseline, baseline.pitch_neutral, baseline.dist_baseline_cm, baseline.chair_tilt_neutral,
                 _now()))
            if cur.rowcount != 1:
                raise RuntimeError("no session row: call ensure_session() first")
        return self.load()

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def attach(store: StateStore, fusion: "Fusion") -> SessionState | None:
    """Give fusion the stored baseline (no 5 s auto-calibration after a restart) and store every new one."""
    saved = store.load()
    if saved is not None and saved.baseline is not None:
        fusion.calibrate(saved.baseline, source="sqlite")
    fusion.on_baseline = lambda baseline, source: store.save_baseline(baseline)
    return saved
