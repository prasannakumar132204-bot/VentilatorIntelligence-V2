"""SQLite persistence for V2 VentilatorIntelligence.

Every reading, state transition, event and notification is stored.
Readings carry `source` and `is_synthetic` so emulator data and hardware data
can never be mixed up in storage, graphs, analysis or alerts.

V2 adds a second database file (ventilator_intelligence_v2.db) that is
completely independent of the V1 database, enabling side-by-side operation.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import Any, Optional

from .parameters import PARAM_KEYS

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    is_synthetic INTEGER NOT NULL,
    mode TEXT NOT NULL,
    started_at REAL NOT NULL,
    ended_at REAL,
    end_reason TEXT,
    baseline_json TEXT,
    baseline_established_at REAL
);
CREATE TABLE IF NOT EXISTS readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    is_synthetic INTEGER NOT NULL,
    session_id INTEGER,
    mode TEXT,
    ts REAL,
    received_at REAL NOT NULL,
    {", ".join(f"{k} REAL" for k in PARAM_KEYS)},
    quality TEXT NOT NULL,
    quality_notes TEXT,
    abnormal_json TEXT,
    injected_fault TEXT,
    calibrated INTEGER,
    reported_source TEXT,
    reported_state TEXT,
    reported_alarm TEXT
);
CREATE INDEX IF NOT EXISTS idx_readings_source_ts ON readings(source, ts);
CREATE TABLE IF NOT EXISTS state_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    is_synthetic INTEGER NOT NULL,
    session_id INTEGER,
    ts REAL NOT NULL,
    from_state TEXT,
    to_state TEXT NOT NULL,
    reason TEXT,
    reading_id INTEGER
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    is_synthetic INTEGER NOT NULL,
    session_id INTEGER,
    kind TEXT NOT NULL,
    state TEXT NOT NULL,
    status TEXT NOT NULL,
    title TEXT NOT NULL,
    opened_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    closed_at REAL,
    onset_ts REAL,
    end_ts REAL,
    first_reading_id INTEGER,
    last_reading_id INTEGER,
    evidence_json TEXT,
    explanation_json TEXT,
    possible_causes TEXT,
    recommended_inspection TEXT,
    resolution TEXT,
    acknowledged_by TEXT,
    acknowledged_at REAL,
    ack_note TEXT
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER,
    source TEXT NOT NULL,
    is_synthetic INTEGER NOT NULL,
    created_at REAL NOT NULL,
    level TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    email_status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS calibration (
    source TEXT PRIMARY KEY,
    state_json TEXT NOT NULL,
    updated_at REAL NOT NULL
);
"""


class Database:
    def __init__(self, path: str = ":memory:"):
        self.path = path
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(_SCHEMA)
        self._migrate()
        self.conn.commit()

    def _migrate(self) -> None:
        """Add columns introduced after an earlier V2 database was created.

        Existing V2 databases are upgraded in place; no data is dropped and the
        V1 database is never touched.
        """
        additions = {
            "readings": {
                **{key: "REAL" for key in PARAM_KEYS},
                "calibrated": "INTEGER",
                "reported_source": "TEXT",
                "reported_state": "TEXT",
                "reported_alarm": "TEXT",
            },
            "events": {
                "possible_causes": "TEXT",
                "recommended_inspection": "TEXT",
            },
        }
        for table, columns in additions.items():
            existing = {
                row["name"]
                for row in self.conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            for name, ddl in columns.items():
                if name not in existing:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")

    # ------------------------------------------------------------------ helpers
    def _exec(self, sql: str, params: tuple | list = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def _all(self, sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def _one(self, sql: str, params: tuple | list = ()) -> Optional[dict[str, Any]]:
        rows = self._all(sql, params)
        return rows[0] if rows else None

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    # ------------------------------------------------------------------ sessions
    def create_session(self, source: str, is_synthetic: bool, mode: str, started_at: float) -> int:
        cur = self._exec("INSERT INTO sessions(source,is_synthetic,mode,started_at) VALUES (?,?,?,?)",
                         (source, int(is_synthetic), mode, started_at))
        return int(cur.lastrowid)

    def end_session(self, session_id: int, ended_at: float, reason: str) -> None:
        self._exec("UPDATE sessions SET ended_at=?, end_reason=? WHERE id=? AND ended_at IS NULL",
                   (ended_at, reason, session_id))

    def set_baseline(self, session_id: int, baseline: dict, ts: float) -> None:
        self._exec("UPDATE sessions SET baseline_json=?, baseline_established_at=? WHERE id=?",
                   (json.dumps(baseline), ts, session_id))

    def get_session(self, session_id: int) -> Optional[dict]:
        row = self._one("SELECT * FROM sessions WHERE id=?", (session_id,))
        if row and row.get("baseline_json"):
            row["baseline"] = json.loads(row["baseline_json"])
        return row

    # ------------------------------------------------------------------ readings
    def insert_reading(self, source: str, is_synthetic: bool, session_id: Optional[int],
                       mode: Optional[str], ts: Optional[float], values: dict,
                       quality: str, notes: list[str],
                       injected_fault: Optional[str] = None,
                       calibrated: Optional[bool] = None,
                       reported_source: Optional[str] = None,
                       reported_state: Optional[str] = None,
                       reported_alarm: Optional[str] = None) -> int:
        cols = ["source", "is_synthetic", "session_id", "mode", "ts", "received_at", *PARAM_KEYS,
                "quality", "quality_notes", "injected_fault", "calibrated",
                "reported_source", "reported_state", "reported_alarm"]
        vals = [source, int(is_synthetic), session_id, mode, ts, time.time(),
                *[values.get(k) for k in PARAM_KEYS], quality, "; ".join(notes) or None,
                injected_fault, None if calibrated is None else int(bool(calibrated)),
                reported_source, reported_state, reported_alarm]
        cur = self._exec(f"INSERT INTO readings({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
        return int(cur.lastrowid)

    def set_reading_abnormal(self, reading_id: int, abnormal: dict) -> None:
        self._exec("UPDATE readings SET abnormal_json=? WHERE id=?", (json.dumps(abnormal), reading_id))

    def get_readings(self, source: Optional[str] = None, since_ts: Optional[float] = None,
                     limit: int = 600, first_id: Optional[int] = None, last_id: Optional[int] = None) -> list[dict]:
        where, params = [], []
        if source:
            where.append("source=?"); params.append(source)
        if since_ts is not None:
            where.append("ts>=?"); params.append(since_ts)
        if first_id is not None:
            where.append("id>=?"); params.append(first_id)
        if last_id is not None:
            where.append("id<=?"); params.append(last_id)
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        rows = self._all(f"SELECT * FROM (SELECT * FROM readings {clause} ORDER BY id DESC LIMIT ?) ORDER BY id ASC",
                         [*params, limit])
        for r in rows:
            r["abnormal"] = json.loads(r["abnormal_json"]) if r.get("abnormal_json") else {}
            r.pop("abnormal_json", None)
            r["is_synthetic"] = bool(r["is_synthetic"])
            r["is_hardware"] = r["source"] == "hardware"
            r["is_emulator"] = r["source"] == "openvent"
            r["calibrated"] = None if r.get("calibrated") is None else bool(r["calibrated"])
        return rows

    def count_readings(self, source: Optional[str] = None) -> int:
        if source:
            row = self._one("SELECT COUNT(*) AS n FROM readings WHERE source=?", (source,))
        else:
            row = self._one("SELECT COUNT(*) AS n FROM readings")
        return int(row["n"]) if row else 0

    def get_reading(self, reading_id: int) -> Optional[dict]:
        rows = self.get_readings(first_id=reading_id, last_id=reading_id, limit=1)
        return rows[0] if rows else None

    # ------------------------------------------------------------------ state log
    def log_state(self, source: str, is_synthetic: bool, session_id: Optional[int], ts: float,
                  from_state: Optional[str], to_state: str, reason: str, reading_id: Optional[int]) -> None:
        self._exec("INSERT INTO state_log(source,is_synthetic,session_id,ts,from_state,to_state,reason,reading_id) "
                   "VALUES (?,?,?,?,?,?,?,?)",
                   (source, int(is_synthetic), session_id, ts, from_state, to_state, reason, reading_id))

    def get_state_log(self, source: Optional[str] = None, limit: int = 200) -> list[dict]:
        if source:
            return self._all("SELECT * FROM (SELECT * FROM state_log WHERE source=? ORDER BY id DESC LIMIT ?) ORDER BY id",
                             (source, limit))
        return self._all("SELECT * FROM (SELECT * FROM state_log ORDER BY id DESC LIMIT ?) ORDER BY id", (limit,))

    # ------------------------------------------------------------------ events
    def create_event(self, **kw: Any) -> int:
        kw.setdefault("opened_at", time.time())
        kw.setdefault("updated_at", kw["opened_at"])
        for k in ("evidence", "explanation"):
            if k in kw:
                kw[f"{k}_json"] = json.dumps(kw.pop(k))
        kw["is_synthetic"] = int(kw["is_synthetic"])
        cols = list(kw.keys())
        cur = self._exec(f"INSERT INTO events({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                         [kw[c] for c in cols])
        return int(cur.lastrowid)

    def update_event(self, event_id: int, **kw: Any) -> None:
        kw["updated_at"] = time.time()
        for k in ("evidence", "explanation"):
            if k in kw:
                kw[f"{k}_json"] = json.dumps(kw.pop(k))
        sets = ", ".join(f"{c}=?" for c in kw)
        self._exec(f"UPDATE events SET {sets} WHERE id=?", [*kw.values(), event_id])

    @staticmethod
    def _decode_event(row: dict) -> dict:
        row["evidence"] = json.loads(row.pop("evidence_json") or "null")
        row["explanation"] = json.loads(row.pop("explanation_json") or "null")
        row["is_synthetic"] = bool(row["is_synthetic"])
        return row

    def get_event(self, event_id: int) -> Optional[dict]:
        row = self._one("SELECT * FROM events WHERE id=?", (event_id,))
        return self._decode_event(row) if row else None

    def get_events(self, source: Optional[str] = None, active_only: bool = False, limit: int = 200) -> list[dict]:
        where, params = [], []
        if source:
            where.append("source=?"); params.append(source)
        if active_only:
            where.append("closed_at IS NULL")
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        rows = self._all(f"SELECT * FROM events {clause} ORDER BY id DESC LIMIT ?", [*params, limit])
        return [self._decode_event(r) for r in rows]

    def acknowledge_event(self, event_id: int, by: str, note: str) -> bool:
        cur = self._exec("UPDATE events SET acknowledged_by=?, acknowledged_at=?, ack_note=?, status='ACKNOWLEDGED', updated_at=? "
                         "WHERE id=? AND acknowledged_at IS NULL",
                         (by, time.time(), note, time.time(), event_id))
        return cur.rowcount > 0

    # ------------------------------------------------------------------ notifications
    def create_notification(self, event_id: Optional[int], source: str, is_synthetic: bool, level: str,
                            title: str, body: str, email_status: str) -> int:
        cur = self._exec("INSERT INTO notifications(event_id,source,is_synthetic,created_at,level,title,body,email_status) "
                         "VALUES (?,?,?,?,?,?,?,?)",
                         (event_id, source, int(is_synthetic), time.time(), level, title, body, email_status))
        return int(cur.lastrowid)

    def update_notification_email(self, notification_id: int, status: str) -> None:
        self._exec("UPDATE notifications SET email_status=? WHERE id=?", (status, notification_id))

    def get_notifications(self, since_id: int = 0, limit: int = 100) -> list[dict]:
        rows = self._all("SELECT * FROM (SELECT * FROM notifications WHERE id>? ORDER BY id DESC LIMIT ?) ORDER BY id",
                         (since_id, limit))
        for r in rows:
            r["is_synthetic"] = bool(r["is_synthetic"])
        return rows

    # ------------------------------------------------------------------ calibration
    def save_calibration(self, source: str, state: dict) -> None:
        """Persist calibration so it survives a backend restart."""
        self._exec("INSERT INTO calibration(source,state_json,updated_at) VALUES (?,?,?) "
                   "ON CONFLICT(source) DO UPDATE SET state_json=excluded.state_json, "
                   "updated_at=excluded.updated_at",
                   (source, json.dumps(state), time.time()))

    def load_calibration(self, source: str) -> Optional[dict]:
        row = self._one("SELECT state_json FROM calibration WHERE source=?", (source,))
        if not row:
            return None
        try:
            state = json.loads(row["state_json"])
        except (TypeError, ValueError):
            return None
        return state if isinstance(state, dict) else None

    # ------------------------------------------------------------------ data quality
    def quality_summary(self, source: str) -> dict:
        counts = {"valid": 0, "partial": 0, "invalid": 0}
        for row in self._all("SELECT quality, COUNT(*) AS n FROM readings WHERE source=? GROUP BY quality",
                             (source,)):
            if row["quality"] in counts:
                counts[row["quality"]] = int(row["n"])
        latest = self._one("SELECT quality, quality_notes, ts, received_at FROM readings "
                           "WHERE source=? ORDER BY id DESC LIMIT 1", (source,))
        return {"counts": counts, "latest": latest}