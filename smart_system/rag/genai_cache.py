"""
Persistent cache of Gemini replies and of daily-quota cooldowns (rebuild Phase 7, quota saving).

The free tier allows 20 generate requests per day per model, so the same prompt is never sent twice:

- Replies are stored under sha256(system prompt, prompt, schema name, temperature) and the model that produced them.
  The prompt holds the facts, the farmer's text and the full text of every evidence passage, so a hit means the
  model would have been asked exactly the same thing. A change to the prompt template, the evidence (new knowledge
  base) or the case changes the key. The stored reply is the raw model JSON: the server validates it again on every
  use (citations and the chemical / dose checks are re-applied), so a cached reply gets the same checks as a fresh one.
- A daily-quota cooldown (model, blocked-until time) is stored too, so a restarted server does not spend a request
  just to learn the quota is still used up.
- Entries older than `max_age_days` are ignored; max_age_days <= 0 disables the reply cache.

One SQLite file (default .tmp/genai_cache.sqlite3, regenerable); a connection per call, so it is safe from the API's
worker threads.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS replies (key TEXT NOT NULL, model TEXT NOT NULL, schema TEXT NOT NULL,
                                    reply TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY (key, model));
CREATE TABLE IF NOT EXISTS quota (model TEXT PRIMARY KEY, blocked_until REAL NOT NULL);
"""


def prompt_key(system: str, prompt: str, schema_name: str, temperature: float) -> str:
    blob = json.dumps([system, prompt, schema_name, temperature], ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class GenAICache:
    def __init__(self, path: str | Path, max_age_days: float = 30.0):
        self.path = Path(path)
        self.max_age_s = max_age_days * 86400.0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(SCHEMA)

    def _db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=5.0)

    # ---------------------------------------------------------------- replies
    def get(self, key: str, model: str) -> str | None:
        if self.max_age_s <= 0:
            return None
        with self._db() as db:
            row = db.execute("SELECT reply, created FROM replies WHERE key = ? AND model = ?", (key, model)).fetchone()
        if not row or time.time() - row[1] > self.max_age_s:
            return None
        return row[0]

    def put(self, key: str, model: str, schema_name: str, reply: str) -> None:
        if self.max_age_s <= 0:
            return
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO replies VALUES (?, ?, ?, ?, ?)",
                       (key, model, schema_name, reply, time.time()))

    def count(self) -> int:
        with self._db() as db:
            return db.execute("SELECT COUNT(*) FROM replies").fetchone()[0]

    # ---------------------------------------------------------------- daily-quota cooldowns
    def blocked_until(self, model: str) -> float:
        with self._db() as db:
            row = db.execute("SELECT blocked_until FROM quota WHERE model = ?", (model,)).fetchone()
        return row[0] if row else 0.0

    def block(self, model: str, until: float) -> None:
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO quota VALUES (?, ?)", (model, until))
