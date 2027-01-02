# Persistance SQLite des sessions et des tâches. GNU GPL v3.
"""Conversations, messages et file de tâches."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
import time
import uuid
from functools import wraps
from pathlib import Path
from typing import Any, Callable, TypeVar

from .errors import AgenticError

F = TypeVar("F", bound=Callable[..., Any])


def _synchronized(method: F) -> F:
    @wraps(method)
    def wrapped(self: "Store", *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapped  # type: ignore[return-value]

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
CREATE TABLE IF NOT EXISTS actions (
  id TEXT PRIMARY KEY,
  conversation_id TEXT,
  kind TEXT NOT NULL,
  label TEXT NOT NULL,
  detail TEXT,
  status TEXT NOT NULL,
  created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS persisted_requests (
  conversation_id TEXT NOT NULL,
  request_id TEXT NOT NULL,
  created REAL NOT NULL,
  PRIMARY KEY (conversation_id, request_id)
);
CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY,
  conversation_id TEXT,
  action TEXT NOT NULL,
  detail TEXT NOT NULL,
  status TEXT NOT NULL,
  created REAL NOT NULL,
  decided REAL
);
"""


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.dedup_ok = True
        path.parent.mkdir(parents=True, exist_ok=True)
        # Une seule connexion est partagée par le worker, HTTP et Computer Use.
        self._lock = threading.RLock()
        try:
            self._reject_symlink(path.parent)
            if path.exists() or path.is_symlink():
                self._reject_symlink(path)
            else:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
                os.close(fd)
            os.chmod(path.parent, 0o700)
            self._conn = sqlite3.connect(str(path), check_same_thread=False, timeout=2.0)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.executescript(SCHEMA)
            self._conn.commit()
            self._protect_files()
        except (sqlite3.Error, OSError, AgenticError) as exc:
            print(f"agenticd: base SQLite inutilisable ({exc})", file=sys.stderr)
            self.dedup_ok = False
            self._conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def _reject_symlink(self, path: Path) -> None:
        """Ouvre sans suivre le lien. Un lien fait échouer l'ouverture."""
        flags = os.O_RDONLY | os.O_NOFOLLOW
        if path.is_dir() and not path.is_symlink():
            flags |= os.O_DIRECTORY
        fd = os.open(path, flags)
        os.close(fd)

    def _protect_files(self) -> None:
        for suffix in ("", "-wal", "-shm", "-journal"):
            candidate = Path(str(self.path) + suffix)
            if candidate.is_symlink():
                raise AgenticError("La base SQLite ne doit pas être un lien symbolique.", code="base")
            if candidate.is_file():
                self._reject_symlink(candidate)
                os.chmod(candidate, 0o600)

    @_synchronized
    def close(self) -> None:
        self._conn.close()

    @_synchronized
    def get_meta(self, key: str, default: str | None = None) -> str | None:
        row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        return str(row["value"])

    @_synchronized
    def set_meta(self, key: str, value: str) -> None:
        self._conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self._conn.commit()

    @_synchronized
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

    @_synchronized
    def list_conversations(self, query: str | None = None) -> list[dict[str, Any]]:
        needle = (query or "").strip()
        if needle:
            like = f"%{needle}%"
            rows = self._conn.execute(
                "SELECT DISTINCT c.id, c.title, c.created, c.updated "
                "FROM conversations c "
                "LEFT JOIN messages m ON m.conversation_id = c.id "
                "WHERE c.title LIKE ? OR m.content LIKE ? "
                "ORDER BY c.updated DESC",
                (like, like),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT id, title, created, updated FROM conversations ORDER BY updated DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    @_synchronized
    def rename_conversation(self, cid: str, title: str) -> dict[str, Any]:
        self.get_conversation(cid)
        label = title.strip() or "Conversation"
        now = time.time()
        self._conn.execute(
            "UPDATE conversations SET title = ?, updated = ? WHERE id = ?",
            (label, now, cid),
        )
        self._conn.commit()
        return self.get_conversation(cid)

    @_synchronized
    def delete_conversation(self, cid: str) -> None:
        self.get_conversation(cid)
        self._conn.execute("DELETE FROM messages WHERE conversation_id = ?", (cid,))
        self._conn.execute("DELETE FROM conversations WHERE id = ?", (cid,))
        self._conn.commit()

    @_synchronized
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

    @_synchronized
    def request_persisted(self, cid: str, request_id: str) -> bool:
        if not self.dedup_ok:
            return False
        try:
            row = self._conn.execute(
                "SELECT 1 FROM persisted_requests WHERE conversation_id = ? AND request_id = ?",
                (cid, request_id),
            ).fetchone()
        except sqlite3.Error as exc:
            print(f"agenticd: déduplication illisible ({exc})", file=sys.stderr)
            self.dedup_ok = False
            return False
        return row is not None

    @_synchronized
    def remember_request(self, cid: str, request_id: str) -> None:
        if not self.dedup_ok:
            return
        try:
            self._remember_request(cid, request_id)
        except sqlite3.Error as exc:
            print(f"agenticd: déduplication non enregistrée ({exc})", file=sys.stderr)
            self.dedup_ok = False

    def _remember_request(self, cid: str, request_id: str) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO persisted_requests(conversation_id, request_id, created) "
            "VALUES(?, ?, ?)",
            (cid, request_id, time.time()),
        )
        self._conn.execute(
            "DELETE FROM persisted_requests WHERE rowid NOT IN ("
            "SELECT rowid FROM persisted_requests ORDER BY created DESC LIMIT 256)"
        )
        self._conn.commit()

    @_synchronized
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

    @_synchronized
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

    @_synchronized
    def get_task(self, tid: str) -> dict[str, Any]:
        row = self._conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
        if row is None:
            raise AgenticError("Tâche introuvable.", code="tache", status=404)
        return self._task_dict(row)

    @_synchronized
    def list_tasks(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM tasks ORDER BY created DESC").fetchall()
        return [self._task_dict(row) for row in rows]

    @_synchronized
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
        claimed = self._task_dict(row)
        claimed["status"] = "running"
        claimed["updated"] = now
        return claimed

    @_synchronized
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

    @_synchronized
    def add_action(
        self,
        kind: str,
        label: str,
        detail: str = "",
        status: str = "running",
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        now = time.time()
        aid = str(uuid.uuid4())
        self._conn.execute(
            "INSERT INTO actions(id, conversation_id, kind, label, detail, status, created) "
            "VALUES(?, ?, ?, ?, ?, ?, ?)",
            (aid, conversation_id, kind, label, detail, status, now),
        )
        self._conn.commit()
        return {
            "id": aid,
            "conversation_id": conversation_id,
            "kind": kind,
            "label": label,
            "detail": detail,
            "status": status,
            "created": now,
        }

    @_synchronized
    def finish_action(self, aid: str, status: str, detail: str | None = None) -> None:
        if detail is None:
            self._conn.execute("UPDATE actions SET status = ? WHERE id = ?", (status, aid))
        else:
            self._conn.execute(
                "UPDATE actions SET status = ?, detail = ? WHERE id = ?",
                (status, detail, aid),
            )
        self._conn.commit()

    @_synchronized
    def list_actions(self, conversation_id: str | None = None, limit: int = 80) -> list[dict[str, Any]]:
        if conversation_id:
            rows = self._conn.execute(
                "SELECT * FROM actions WHERE conversation_id = ? "
                "ORDER BY created DESC LIMIT ?",
                (conversation_id, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM actions ORDER BY created DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    @_synchronized
    def create_approval(
        self,
        action: str,
        detail: str,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        now = time.time()
        pid = str(uuid.uuid4())
        self._conn.execute(
            "INSERT INTO approvals(id, conversation_id, action, detail, status, created) "
            "VALUES(?, ?, ?, ?, 'pending', ?)",
            (pid, conversation_id, action, detail, now),
        )
        self._conn.commit()
        return self.get_approval(pid)

    @_synchronized
    def get_approval(self, pid: str) -> dict[str, Any]:
        row = self._conn.execute("SELECT * FROM approvals WHERE id = ?", (pid,)).fetchone()
        if row is None:
            raise AgenticError("Demande de validation introuvable.", code="validation", status=404)
        return dict(row)

    @_synchronized
    def list_approvals(self, status: str | None = None) -> list[dict[str, Any]]:
        if status:
            rows = self._conn.execute(
                "SELECT * FROM approvals WHERE status = ? ORDER BY created DESC",
                (status,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM approvals ORDER BY created DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    @_synchronized
    def decide_approval(self, pid: str, decision: str) -> dict[str, Any]:
        current = self.get_approval(pid)
        if current["status"] != "pending":
            raise AgenticError("Cette demande a déjà été tranchée.", code="validation")
        if decision not in {"allow", "deny"}:
            raise AgenticError("Décision refusée : indiquez allow ou deny.", code="validation")
        status = "allowed" if decision == "allow" else "denied"
        now = time.time()
        self._conn.execute(
            "UPDATE approvals SET status = ?, decided = ? WHERE id = ?",
            (status, now, pid),
        )
        self._conn.commit()
        return self.get_approval(pid)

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
