# Persistance SQLite des sessions et des tâches. GNU GPL v3.
"""Conversations, messages et file de tâches."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from .errors import AgenticError

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS conversations (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  created REAL NOT NULL,
  updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
  id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  created REAL NOT NULL,
  FOREIGN KEY(conversation_id) REFERENCES conversations(id)
);
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  status TEXT NOT NULL,
  payload TEXT NOT NULL,
  result TEXT,
  error TEXT,
  created REAL NOT NULL,
  updated REAL NOT NULL
);
"""


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        return str(row["value"])

    def set_meta(self, key: str, value: str) -> None:
        self._conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self._conn.commit()

    def create_conversation(self, title: str) -> dict[str, Any]:
        now = time.time()
        cid = str(uuid.uuid4())
        label = title.strip() or "Conversation"
        self._conn.execute(
            "INSERT INTO conversations(id, title, created, updated) VALUES(?, ?, ?, ?)",
            (cid, label, now, now),
        )
        self._conn.commit()
        return {"id": cid, "title": label, "created": now, "updated": now}

    def list_conversations(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT id, title, created, updated FROM conversations ORDER BY updated DESC"
        ).fetchall()
        return [dict(row) for row in rows]

    def get_conversation(self, cid: str) -> dict[str, Any]:
        row = self._conn.execute(
            "SELECT id, title, created, updated FROM conversations WHERE id = ?",
            (cid,),
        ).fetchone()
        if row is None:
            raise AgenticError("Conversation introuvable.", code="session", status=404)
        messages = self._conn.execute(
            "SELECT id, role, content, created FROM messages "
            "WHERE conversation_id = ? ORDER BY created ASC",
            (cid,),
        ).fetchall()
        data = dict(row)
        data["messages"] = [dict(item) for item in messages]
        return data

    def add_message(self, cid: str, role: str, content: str) -> dict[str, Any]:
        self.get_conversation(cid)
        if role not in {"user", "assistant", "system"}:
            raise AgenticError("Rôle de message refusé.", code="session")
        now = time.time()
        mid = str(uuid.uuid4())
        self._conn.execute(
            "INSERT INTO messages(id, conversation_id, role, content, created) "
            "VALUES(?, ?, ?, ?, ?)",
            (mid, cid, role, content, now),
        )
        self._conn.execute(
            "UPDATE conversations SET updated = ? WHERE id = ?",
            (now, cid),
        )
        self._conn.commit()
        return {"id": mid, "conversation_id": cid, "role": role, "content": content, "created": now}

    def enqueue_task(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        tid = str(uuid.uuid4())
        self._conn.execute(
            "INSERT INTO tasks(id, kind, status, payload, created, updated) "
            "VALUES(?, ?, 'queued', ?, ?, ?)",
            (tid, kind, json.dumps(payload, ensure_ascii=False), now, now),
        )
        self._conn.commit()
        return self.get_task(tid)

    def get_task(self, tid: str) -> dict[str, Any]:
        row = self._conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
        if row is None:
            raise AgenticError("Tâche introuvable.", code="tache", status=404)
        return self._task_dict(row)

    def list_tasks(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM tasks ORDER BY created DESC").fetchall()
        return [self._task_dict(row) for row in rows]

    def next_queued(self) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM tasks WHERE status = 'queued' ORDER BY created ASC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        now = time.time()
        self._conn.execute(
            "UPDATE tasks SET status = 'running', updated = ? WHERE id = ?",
            (now, row["id"]),
        )
        self._conn.commit()
        return self.get_task(str(row["id"]))

    def finish_task(self, tid: str, result: dict[str, Any] | None, error: str | None) -> None:
        now = time.time()
        status = "error" if error else "done"
        self._conn.execute(
            "UPDATE tasks SET status = ?, result = ?, error = ?, updated = ? WHERE id = ?",
            (
                status,
                json.dumps(result, ensure_ascii=False) if result is not None else None,
                error,
                now,
                tid,
            ),
        )
        self._conn.commit()

    def _task_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        payload = json.loads(row["payload"])
        result = json.loads(row["result"]) if row["result"] else None
        return {
            "id": row["id"],
            "kind": row["kind"],
            "status": row["status"],
            "payload": payload,
            "result": result,
            "error": row["error"],
            "created": row["created"],
            "updated": row["updated"],
        }
