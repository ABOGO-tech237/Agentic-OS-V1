# Serveur HTTP Unix et loopback. GNU GPL v3.
"""API locale d'agenticd pour les futurs clients."""

from __future__ import annotations

import json
import os
import secrets
import socket
import socketserver
import stat
import struct
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import VERSION
from .config import load_config
from .errors import AgenticError
from .paths import data_dir, db_path, socket_path, token_path
from .profiles import ProfileManager, open_controller
from .redact import redact_obj, redact_text
from .router import Router
from .secrets import SecretStore, open_store, status_payload
from .store import Store

SO_PEERCRED = getattr(socket, "SO_PEERCRED", 17)


def ensure_token(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode != 0o600:
            raise AgenticError(
                "Le jeton loopback n'est pas en mode 0600.",
                code="jeton",
                status=500,
            )
        return path.read_text(encoding="utf-8").strip()
    token = secrets.token_hex(32)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(token + "\n")
    return token


def peer_uid(conn: socket.socket) -> int | None:
    try:
        creds = conn.getsockopt(socket.SOL_SOCKET, SO_PEERCRED, struct.calcsize("3i"))
        _pid, uid, _gid = struct.unpack("3i", creds)
        return int(uid)
    except OSError:
        return None


class App:
    def __init__(
        self,
        config: dict[str, Any] | None = None,
        store: Store | None = None,
        secrets_store: SecretStore | None = None,
        profiles: ProfileManager | None = None,
    ) -> None:
        self.config = config or load_config()
        data_dir().mkdir(parents=True, exist_ok=True)
        self.db = store or Store(db_path())
        self.secrets = secrets_store or open_store()
        default_profile = str(self.config["daemon"]["profile"])
        self.profiles = profiles or ProfileManager(self.db, open_controller(), default_profile)
        self.router = Router(self.config, self.secrets)
        self.token = ensure_token(token_path())
        self._lock = threading.Lock()
        self._worker_stop = threading.Event()
        self._worker = threading.Thread(target=self._work_loop, name="agenticd-tasks", daemon=True)

    def start_worker(self) -> None:
        if not self._worker.is_alive():
            self._worker.start()

    def stop_worker(self) -> None:
        self._worker_stop.set()

    def apply_startup_profile(self) -> None:
        try:
            self.profiles.apply()
        except AgenticError:
            # En CI ou hors session systemd, le profil reste enregistré.
            if os.environ.get("AGENTICD_SYSTEMD", "1") != "0":
                raise

    def health(self) -> dict[str, Any]:
        return {"ok": True, "service": "agenticd", "version": VERSION}

    def status(self) -> dict[str, Any]:
        info = self.profiles.status()
        return {
            "ok": True,
            "version": VERSION,
            "profile": info["profile"],
            "local_server": info["local_server"],
            "socket": str(socket_path()),
            "loopback": (
                f"{self.config['daemon']['loopback_host']}:"
                f"{self.config['daemon']['loopback_port']}"
            ),
            "conversations": len(self.db.list_conversations()),
            "tasks": len(self.db.list_tasks()),
        }

    def handle(self, method: str, path: str, body: dict[str, Any] | None) -> tuple[int, dict[str, Any]]:
        try:
            return self._dispatch(method, path, body or {})
        except AgenticError as exc:
            return exc.status, {"ok": False, "error": exc.message, "code": exc.code}
        except Exception:
            return 500, {"ok": False, "error": "Erreur interne du daemon.", "code": "interne"}

    def _dispatch(self, method: str, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        parsed = urlparse(path)
        route = parsed.path.rstrip("/") or "/"
        if method == "GET" and route == "/health":
            return 200, self.health()
        if method == "GET" and route == "/v1/status":
            return 200, self.status()
        if method == "GET" and route == "/v1/profile":
            return 200, {"ok": True, **self.profiles.status()}
        if method == "PUT" and route == "/v1/profile":
            profile = self.profiles.apply(str(body.get("profile") or ""))
            return 200, {"ok": True, **self.profiles.status(), "profile": profile}
        if method == "GET" and route == "/v1/conversations":
            return 200, {"ok": True, "conversations": self.db.list_conversations()}
        if method == "POST" and route == "/v1/conversations":
            conv = self.db.create_conversation(str(body.get("title") or "Conversation"))
            return 201, {"ok": True, "conversation": conv}
        if route.startswith("/v1/conversations/"):
            return self._conversation(method, route, body)
        if method == "POST" and route == "/v1/chat":
            return 200, {"ok": True, "reply": self._chat(body)}
        if method == "GET" and route == "/v1/tasks":
            return 200, {"ok": True, "tasks": self.db.list_tasks()}
        if method == "POST" and route == "/v1/tasks":
            kind = str(body.get("kind") or "chat")
            task = self.db.enqueue_task(kind, body.get("payload") or body)
            return 201, {"ok": True, "task": task}
        if method == "GET" and route.startswith("/v1/tasks/"):
            tid = route.split("/")[-1]
            return 200, {"ok": True, "task": self.db.get_task(tid)}
        if route.startswith("/v1/secrets/"):
            return self._secrets(method, route, body)
        raise AgenticError("Route inconnue.", code="route", status=404)

    def _conversation(self, method: str, route: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        parts = route.split("/")
        if len(parts) < 4:
            raise AgenticError("Route inconnue.", code="route", status=404)
        cid = parts[3]
        if method == "GET" and len(parts) == 4:
            return 200, {"ok": True, "conversation": self.db.get_conversation(cid)}
        if method == "POST" and len(parts) == 5 and parts[4] == "messages":
            msg = self.db.add_message(cid, str(body.get("role") or "user"), str(body.get("content") or ""))
            return 201, {"ok": True, "message": msg}
        raise AgenticError("Route inconnue.", code="route", status=404)

    def _chat(self, body: dict[str, Any]) -> dict[str, Any]:
        role = str(body.get("role") or "chat")
        messages = body.get("messages")
        if not messages and body.get("prompt"):
            messages = [{"role": "user", "content": str(body["prompt"])}]
        payload = {
            "messages": messages,
            "model": body.get("model"),
            "max_tokens": body.get("max_tokens"),
            "temperature": body.get("temperature", 0.2),
        }
        reply = self.router.complete(role, self.profiles.profile, payload)
        cid = body.get("conversation_id")
        if cid:
            if body.get("prompt"):
                self.db.add_message(str(cid), "user", str(body["prompt"]))
            self.db.add_message(str(cid), "assistant", str(reply.get("content") or ""))
        return redact_obj(reply)

    def _secrets(self, method: str, route: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        parts = route.split("/")
        provider = parts[3] if len(parts) > 3 else ""
        action = parts[4] if len(parts) > 4 else ""
        if method == "PUT" and not action:
            key = str(body.get("key") or "")
            self.secrets.set_key(provider, key)
            return 200, {"ok": True, **status_payload(self.secrets, provider)}
        if method == "DELETE" and not action:
            deleted = self.secrets.delete_key(provider)
            return 200, {"ok": True, "provider": provider, "deleted": deleted}
        if method == "GET" and action in {"", "status"}:
            return 200, {"ok": True, **status_payload(self.secrets, provider)}
        if method == "POST" and action == "verify":
            present = self.secrets.has_key(provider)
            if not present:
                raise AgenticError(
                    f"Aucune clé API n'est enregistrée pour le fournisseur {provider}.",
                    code="cle_absente",
                    status=404,
                )
            return 200, {"ok": True, "provider": provider, "present": True, "verified": True}
        raise AgenticError("Route inconnue.", code="route", status=404)

    def _work_loop(self) -> None:
        while not self._worker_stop.is_set():
            with self._lock:
                task = self.db.next_queued()
            if task is None:
                self._worker_stop.wait(0.05)
                continue
            try:
                payload = task["payload"]
                if task["kind"] != "chat":
                    raise AgenticError(
                        f"Type de tâche non pris en charge : {task['kind']}.",
                        code="tache",
                    )
                result = self._chat(payload)
                self.db.finish_task(task["id"], result, None)
            except AgenticError as exc:
                self.db.finish_task(task["id"], None, exc.message)
            except Exception:
                self.db.finish_task(task["id"], None, "Erreur interne pendant la tâche.")


class Handler(BaseHTTPRequestHandler):
    server: "DaemonServer"

    def log_message(self, fmt: str, *args: object) -> None:
        message = redact_text(fmt % args)
        sys.stderr.write(f"agenticd: {message}\n")

    def _read_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > 1_000_000:
            raise AgenticError("Corps de requête trop grand.", code="requete", status=413)
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise AgenticError("JSON illisible.", code="requete") from exc
        if not isinstance(data, dict):
            raise AgenticError("Le corps JSON doit être un objet.", code="requete")
        return data

    def _authorized(self) -> bool:
        if getattr(self.server, "unix", False):
            uid = peer_uid(self.connection)
            return uid is None or uid == os.getuid()
        if self.path.split("?", 1)[0].rstrip("/") == "/health":
            return True
        header = self.headers.get("Authorization") or ""
        expected = f"Bearer {self.server.app.token}"
        return header == expected

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        blob = json.dumps(redact_obj(payload), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(blob)))
        self.end_headers()
        self.wfile.write(blob)

    def _handle(self) -> None:
        try:
            if not self._authorized():
                self._send(401, {"ok": False, "error": "Jeton loopback manquant ou invalide.", "code": "auth"})
                return
            body = self._read_body() if self.command in {"POST", "PUT"} else {}
            status, payload = self.server.app.handle(self.command, self.path, body)
            self._send(status, payload)
        except AgenticError as exc:
            self._send(exc.status, {"ok": False, "error": exc.message, "code": exc.code})

    def do_GET(self) -> None:  # noqa: N802
        self._handle()

    def do_POST(self) -> None:  # noqa: N802
        self._handle()

    def do_PUT(self) -> None:  # noqa: N802
        self._handle()

    def do_DELETE(self) -> None:  # noqa: N802
        self._handle()


class UnixHTTPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    address_family = socket.AF_UNIX
    daemon_threads = True
    allow_reuse_address = True
    unix = True

    def __init__(self, path: str, app: App) -> None:
        self.app = app
        self.unix_path = path
        if os.path.exists(path):
            os.unlink(path)
        super().__init__(path, Handler)
        os.chmod(path, 0o600)

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        self.server_name = "localhost"
        self.server_port = 0

    def server_close(self) -> None:
        super().server_close()
        try:
            os.unlink(self.unix_path)
        except FileNotFoundError:
            pass


class LoopbackHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    unix = False

    def __init__(self, host: str, port: int, app: App) -> None:
        if host != "127.0.0.1":
            raise AgenticError("L'écoute loopback n'admet que 127.0.0.1.", code="config")
        self.app = app
        super().__init__((host, port), Handler)


class DaemonServer:
    unix = False
    app: App


def serve(config_path: Path | None = None) -> None:
    app = App(config=load_config(config_path) if config_path else None)
    app.apply_startup_profile()
    app.start_worker()
    sock = socket_path()
    sock.parent.mkdir(parents=True, exist_ok=True)
    unix = UnixHTTPServer(str(sock), app)
    host = str(app.config["daemon"]["loopback_host"])
    port = int(app.config["daemon"]["loopback_port"])
    loop = None
    if os.environ.get("AGENTICD_LOOPBACK", "1") != "0":
        loop = LoopbackHTTPServer(host, port, app)
    threads = [
        threading.Thread(target=unix.serve_forever, name="agenticd-unix", daemon=True),
    ]
    if loop is not None:
        threads.append(threading.Thread(target=loop.serve_forever, name="agenticd-loop", daemon=True))
    for thread in threads:
        thread.start()
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        app.stop_worker()
        unix.shutdown()
        unix.server_close()
        if loop is not None:
            loop.shutdown()
            loop.server_close()
        app.db.close()
