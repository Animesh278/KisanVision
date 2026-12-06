"""
Case store (rebuild Phase 5; extended in Phase 7). SQLite via the standard library.

A case holds the server-computed facts of one analysis (decision, top-k, scores, versions), the farmer's
context, the evidence chunk ids and the assessment. Follow-up questions read the facts from here, never from
the client. Images are not stored.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    case_id      TEXT PRIMARY KEY,
    created_at   TEXT NOT NULL,
    facts        TEXT NOT NULL,
    context      TEXT NOT NULL,
    evidence_ids TEXT NOT NULL DEFAULT '[]',
    assessment   TEXT
);
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id    TEXT NOT NULL REFERENCES cases(case_id),
    role       TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content    TEXT NOT NULL,
    payload    TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_case ON messages(case_id, id);
"""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


class CaseStore:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        self._db.commit()

    def close(self):
        with self._lock:
            self._db.close()

    def create(self, facts: dict, context: dict, evidence_ids: list | None = None,
               assessment: dict | None = None) -> tuple[str, str]:
        case_id, created = uuid.uuid4().hex, _now()
        with self._lock:
            self._db.execute("INSERT INTO cases VALUES (?, ?, ?, ?, ?, ?)",
                             (case_id, created, json.dumps(facts), json.dumps(context),
                              json.dumps(evidence_ids or []), json.dumps(assessment) if assessment else None))
            self._db.commit()
        return case_id, created

    def get(self, case_id: str) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM cases WHERE case_id = ?", (case_id,)).fetchone()
        if r is None:
            return None
        return {"case_id": r["case_id"], "created_at": r["created_at"], "facts": json.loads(r["facts"]),
                "context": json.loads(r["context"]), "evidence_ids": json.loads(r["evidence_ids"]),
                "assessment": json.loads(r["assessment"]) if r["assessment"] else None}

    def add_message(self, case_id: str, role: str, content: str, payload: dict | None = None) -> str:
        created = _now()
        with self._lock:
            self._db.execute("INSERT INTO messages (case_id, role, content, payload, created_at) VALUES (?, ?, ?, ?, ?)",
                             (case_id, role, content, json.dumps(payload) if payload else None, created))
            self._db.commit()
        return created

    def messages(self, case_id: str, last: int | None = None) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT role, content, payload, created_at FROM messages WHERE case_id = ? "
                                    "ORDER BY id", (case_id,)).fetchall()
        out = [{"role": r["role"], "content": r["content"], "created_at": r["created_at"],
                "payload": json.loads(r["payload"]) if r["payload"] else None} for r in rows]
        return out[-last:] if last else out
