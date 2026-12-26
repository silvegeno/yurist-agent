"""SQLite схема, исходные данные и снимок дел."""

import json
import sqlite3
from pathlib import Path
from typing import Any

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  client TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('Открыта','Закрыта')),
  days_without_contact INTEGER NOT NULL CHECK (days_without_contact >= 0),
  next_step TEXT,
  priority TEXT NOT NULL CHECK (priority IN ('Обычный','Высокий')),
  hearing_at TEXT
);
CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES cases(id), text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('manual','schedule')),
  schedule_id INTEGER, prompt TEXT NOT NULL, status TEXT NOT NULL, outcome TEXT, error TEXT,
  messages_json TEXT NOT NULL, budget_json TEXT NOT NULL, progress_json TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tool_log (
  id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id), seq INTEGER NOT NULL,
  ts TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('model','tool','event')),
  name TEXT NOT NULL, args_json TEXT, result_json TEXT, ok INTEGER NOT NULL DEFAULT 1,
  duration_ms INTEGER
);
CREATE TABLE IF NOT EXISTS plans (
  id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id), version INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL, payload_json TEXT NOT NULL, snapshot_json TEXT NOT NULL,
  sandbox_ok INTEGER NOT NULL DEFAULT 0, sandbox_report_json TEXT,
  created_at TEXT NOT NULL, decided_at TEXT
);
CREATE TABLE IF NOT EXISTS questions (
  id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id), text TEXT NOT NULL,
  options_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', answer TEXT,
  created_at TEXT NOT NULL, answered_at TEXT
);
CREATE TABLE IF NOT EXISTS schedule (
  id INTEGER PRIMARY KEY, run_at TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'pending', run_id INTEGER, created_at TEXT NOT NULL,
  started_at TEXT, finished_at TEXT, error TEXT
);
CREATE TABLE IF NOT EXISTS applied_ops (
  plan_id INTEGER NOT NULL, case_id INTEGER NOT NULL, field TEXT NOT NULL,
  old_value TEXT, new_value TEXT, applied_at TEXT NOT NULL,
  PRIMARY KEY (plan_id, case_id, field)
);
CREATE TABLE IF NOT EXISTS verify_results (
  id INTEGER PRIMARY KEY, plan_id INTEGER NOT NULL REFERENCES plans(id), run_id INTEGER NOT NULL,
  ok INTEGER NOT NULL, report_json TEXT NOT NULL, created_at TEXT NOT NULL
);
"""
HARNESS_TABLES = ("tool_log", "questions", "verify_results", "applied_ops", "plans", "runs", "schedule")


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    db_path = Path(path) if path is not None else config.DB_PATH
    if str(db_path) != ":memory:":
        db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    create_schema(conn)
    if conn.execute("SELECT 1 FROM cases LIMIT 1").fetchone() is None:
        reset_dataset(conn)
    return conn


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def _seed_path() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / "seed.json"


def _load_seed(path: str | Path | None = None) -> list[dict[str, Any]]:
    return json.loads(Path(path or _seed_path()).read_text(encoding="utf-8"))["cases"]


def reset_dataset(conn: sqlite3.Connection) -> None:
    create_schema(conn)
    for table in HARNESS_TABLES:
        conn.execute(f'DELETE FROM "{table}"')
    conn.execute("DELETE FROM notes")
    conn.execute("DELETE FROM cases")
    conn.execute("DELETE FROM settings")
    for case in _load_seed():
        conn.execute(
            "INSERT INTO cases (id,name,client,status,days_without_contact,next_step,priority,hearing_at) VALUES (?,?,?,?,?,?,?,?)",
            tuple(case[k] for k in ("id", "name", "client", "status", "days_without_contact", "next_step", "priority", "hearing_at")),
        )
        for note in case["notes"]:
            conn.execute("INSERT INTO notes (case_id,text) VALUES (?,?)", (case["id"], note))
    conn.execute("INSERT INTO settings (key,value) VALUES ('model_calls_limit','10')")
    conn.commit()


def snapshot_cases(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    columns = ("id", "name", "client", "status", "days_without_contact", "next_step", "priority", "hearing_at")
    rows = conn.execute("SELECT id,name,client,status,days_without_contact,next_step,priority,hearing_at FROM cases ORDER BY id").fetchall()
    return [{column: row[column] for column in columns} for row in rows]
