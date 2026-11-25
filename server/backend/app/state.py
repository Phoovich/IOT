"""SQLite session state (M6). Survives `docker compose restart backend`."""

import sqlite3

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


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.executescript(SCHEMA)
    return conn
