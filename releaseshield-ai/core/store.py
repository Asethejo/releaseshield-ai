"""SQLite persistence: releases, approvals, audit trail, simulated flags, traffic metrics, key-value state."""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .config import load_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS releases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    feature_name TEXT NOT NULL,
    flag_key TEXT NOT NULL UNIQUE,
    description TEXT,
    owner TEXT,
    risk_score INTEGER,
    risk_level TEXT,
    report_json TEXT,
    stages_json TEXT,
    narrative TEXT,
    status TEXT NOT NULL,
    stage_index INTEGER NOT NULL DEFAULT -1,
    rollout_percent INTEGER NOT NULL DEFAULT 0,
    created_at REAL,
    updated_at REAL
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    release_id INTEGER,
    flag_key TEXT NOT NULL,
    kind TEXT NOT NULL,
    target_percent INTEGER,
    status TEXT NOT NULL,
    reason TEXT,
    requested_by TEXT,
    decided_by TEXT,
    decision_comment TEXT,
    created_at REAL,
    decided_at REAL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL,
    actor TEXT,
    action TEXT,
    flag_key TEXT,
    detail TEXT,
    flagsmith_call TEXT
);
CREATE TABLE IF NOT EXISTS flags (
    flag_key TEXT PRIMARY KEY,
    description TEXT,
    enabled INTEGER NOT NULL DEFAULT 0,
    rollout INTEGER NOT NULL DEFAULT 0,
    updated_at REAL
);
CREATE TABLE IF NOT EXISTS metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL,
    requests INTEGER,
    errors INTEGER,
    p95_ms REAL,
    flag_requests TEXT,
    flag_errors TEXT
);
CREATE TABLE IF NOT EXISTS kv (
    k TEXT PRIMARY KEY,
    v TEXT
);
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    flag_key TEXT NOT NULL,
    headline TEXT,
    suspect_reason TEXT,
    detected_at REAL NOT NULL,
    proposed_at REAL,
    approved_at REAL,
    mitigated_at REAL,
    status TEXT NOT NULL DEFAULT 'open'
);
"""

TABLES = ["releases", "approvals", "audit", "flags", "metrics", "kv", "incidents"]


class Store:
    def __init__(self, db_path: str | None = None):
        self.path = db_path or load_settings().db_path
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path, check_same_thread=False, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def q(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._conn() as conn:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]

    def x(self, sql: str, params: tuple = ()) -> int:
        with self._conn() as conn:
            return conn.execute(sql, params).lastrowid

    # key-value state (used for injected incidents)
    def kv_get(self, key: str) -> str | None:
        rows = self.q("SELECT v FROM kv WHERE k=?", (key,))
        return rows[0]["v"] if rows else None

    def kv_set(self, key: str, value: str) -> None:
        self.x(
            "INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
            (key, str(value)),
        )

    def audit(self, actor: str, action: str, flag_key: str, detail: str = "", flagsmith_call: str = "") -> None:
        self.x(
            "INSERT INTO audit (ts, actor, action, flag_key, detail, flagsmith_call) VALUES (?,?,?,?,?,?)",
            (time.time(), actor, action, flag_key, detail, flagsmith_call),
        )

    def audit_rows(self) -> list[dict]:
        return self.q("SELECT * FROM audit ORDER BY id DESC")

    def recent_metrics(self, limit: int) -> list[dict]:
        rows = self.q("SELECT * FROM metrics ORDER BY id DESC LIMIT ?", (limit,))
        return list(reversed(rows))  # oldest first

    def reset(self) -> None:
        with self._conn() as conn:
            for table in TABLES:
                conn.execute(f"DELETE FROM {table}")
