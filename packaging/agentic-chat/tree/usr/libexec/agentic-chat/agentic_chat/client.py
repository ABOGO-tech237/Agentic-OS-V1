# Client HTTP d'agenticd. GNU GPL v3.
"""Parle au socket Unix, sinon à la boucle locale avec le jeton."""

from __future__ import annotations

import http.client
import json
import os
import socket
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .errors import ChatError, daemon_unreachable, network_error


def runtime_dir() -> Path:
    env = os.environ.get("AGENTICD_RUNTIME_DIR") or os.environ.get("XDG_RUNTIME_DIR")
    if env:
        return Path(env)
    return Path(f"/run/user/{os.getuid()}")


def data_dir() -> Path:
    env = os.environ.get("AGENTICD_DATA_DIR")
    if env:
        return Path(env)
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local/share"
    return base / "agenticd"


def socket_path() -> Path:
    env = os.environ.get("AGENTICD_SOCKET")
    if env:
        return Path(env)
    return runtime_dir() / "agenticd.sock"


def token_path() -> Path:
    return data_dir() / "loopback.token"


def loopback_port(default: int = 8090) -> int:
    env = os.environ.get("AGENTICD_PORT")
    if env:
        return int(env)
    path = runtime_dir() / "agenticd.port"
    if path.is_file():
        try:
            value = int(path.read_text(encoding="utf-8").strip())
        except ValueError:
            return default
        if 1 <= value <= 65535:
            return value
    return default


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float = 360.0) -> None:
        super().__init__("localhost", timeout=timeout)
        self.unix_path = path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self.unix_path)
        self.sock = sock


class DaemonClient:
    """Client synchrone, injectable pour les tests."""

    def __init__(
        self,
        sock: Path | None = None,
        token_file: Path | None = None,
        host: str = "127.0.0.1",
        port: int | None = None,
    ) -> None:
        self.sock = sock or socket_path()
        self.token_file = token_file or token_path()
        self.host = host
        self.port = int(port or loopback_port())
        self._stream_conn: http.client.HTTPConnection | None = None
        self._stream_sock: socket.socket | None = None
        # Le modèle local dispose de 300 s. Le client attend 360 s
        # d'inactivité, pour couvrir le chargement et le premier jeton.
        self.chat_timeout = 360.0
        self._cancelled = False

    def reset_cancel(self) -> None:
        self._cancelled = False

    def cancel_stream(self) -> None:
        self._cancelled = True
        # Après getresponse(), http.client met conn.sock à None. Le socket
        # capturé à la connexion reste le seul moyen de couper l'attente.
        sock = self._stream_sock
        conn = self._stream_conn
        self._stream_sock = None
        self._stream_conn = None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        if conn is None:
            return
        try:
            conn.close()
        except OSError:
            pass

    def cancel_chat(self, request_id: str) -> dict[str, Any]:
        return self.request("POST", "/v1/chat/cancel", {"request_id": request_id})

    def _connect(self, timeout: float = 20.0) -> tuple[http.client.HTTPConnection, dict[str, str]]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if not self.sock.exists():
            raise daemon_unreachable()
        conn = UnixHTTPConnection(str(self.sock), timeout=timeout)
        try:
            conn.connect()
        except OSError as exc:
            raise daemon_unreachable() from exc
        return conn, headers

    def request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        timeout: float = 20.0,
    ) -> dict[str, Any]:
        payload = None if body is None else json.dumps(body).encode("utf-8")
        try:
            conn, headers = self._connect(timeout)
            conn.request(method, path, body=payload, headers=headers)
            response = conn.getresponse()
            raw = response.read().decode("utf-8") or "{}"
            status = response.status
            conn.close()
        except ChatError:
            raise
        except TimeoutError as exc:
            raise ChatError(
                "Le daemon a dépassé le délai imparti. Réessayez dans un instant.",
                code="delai",
            ) from exc
        except (OSError, http.client.HTTPException) as exc:
            raise network_error() from exc
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ChatError("Réponse illisible du daemon.", code="reponse") from exc
        if not isinstance(data, dict):
            raise ChatError("Réponse inattendue du daemon.", code="reponse")
        if status >= 400 or data.get("ok") is False:
            raise ChatError(
                str(data.get("error") or "Erreur du daemon."),
                code=str(data.get("code") or "daemon"),
            )
        return data

    def stream_chat(self, body: dict[str, Any]) -> Iterator[dict[str, Any]]:
        payload = json.dumps({**body, "stream": True}).encode("utf-8")
        try:
            conn, headers = self._connect(timeout=self.chat_timeout)
            self._stream_conn = conn
            self._stream_sock = conn.sock
            if self._cancelled:
                raise ChatError("Envoi arrêté.", code="annule")
            headers["Accept"] = "text/event-stream"
            conn.request("POST", "/v1/chat", body=payload, headers=headers)
            response = conn.getresponse()
            if response.status >= 400:
                raw = response.read().decode("utf-8") or "{}"
                conn.close()
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    data = {}
                raise ChatError(
                    str(data.get("error") or "Erreur du daemon."),
                    code=str(data.get("code") or "daemon"),
                )
            while True:
                if self._cancelled:
                    raise ChatError("Envoi arrêté.", code="annule")
                line = response.readline()
                if self._cancelled:
                    raise ChatError("Envoi arrêté.", code="annule")
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").strip()
                if not text.startswith("data:"):
                    continue
                blob = text[5:].strip()
                if not blob:
                    continue
                try:
                    event = json.loads(blob)
                except json.JSONDecodeError:
                    continue
                if isinstance(event, dict):
                    yield event
            conn.close()
        except ChatError:
            raise
        except TimeoutError as exc:
            raise ChatError(
                "La génération a dépassé le délai. Réessayez ou arrêtez l’envoi.",
                code="delai",
            ) from exc
        except (OSError, http.client.HTTPException) as exc:
            if self._cancelled:
                raise ChatError("Envoi arrêté.", code="annule") from exc
            raise ChatError(
                "L’envoi a été interrompu. Réessayez.",
                code="reseau",
            ) from exc
        finally:
            self._stream_conn = None
            self._stream_sock = None

    def health(self) -> dict[str, Any]:
        return self.request("GET", "/health")

    def status(self) -> dict[str, Any]:
        return self.request("GET", "/v1/status")

    def get_profile(self) -> dict[str, Any]:
        return self.request("GET", "/v1/profile")

    def set_profile(self, profile: str) -> dict[str, Any]:
        return self.request("PUT", "/v1/profile", {"profile": profile})

    def list_conversations(self, query: str = "") -> list[dict[str, Any]]:
        path = "/v1/conversations"
        if query.strip():
            path += "?q=" + quote(query.strip())
        data = self.request("GET", path)
        return list(data.get("conversations") or [])

    def create_conversation(self, title: str = "Conversation") -> dict[str, Any]:
        data = self.request("POST", "/v1/conversations", {"title": title})
        return dict(data.get("conversation") or {})

    def get_conversation(self, cid: str) -> dict[str, Any]:
        data = self.request("GET", f"/v1/conversations/{cid}")
        return dict(data.get("conversation") or {})

    def rename_conversation(self, cid: str, title: str) -> dict[str, Any]:
        data = self.request("PUT", f"/v1/conversations/{cid}", {"title": title})
        return dict(data.get("conversation") or {})

    def delete_conversation(self, cid: str) -> None:
        self.request("DELETE", f"/v1/conversations/{cid}")

    def catalog(self) -> dict[str, Any]:
        return self.request("GET", "/v1/catalog")

    def set_provider(
        self,
        provider: str,
        base_url: str = "",
        model: str = "",
        confirm_host_change: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        if confirm_host_change:
            body["confirm_host_change"] = True
        return self.request("PUT", f"/v1/providers/{provider}", body)

    def set_role(self, role: str, provider: str, model: str) -> dict[str, Any]:
        return self.request(
            "PUT",
            f"/v1/roles/{role}",
            {"provider": provider, "model": model},
        )

    def secret_status(self, provider: str) -> dict[str, Any]:
        return self.request("GET", f"/v1/secrets/{provider}/status")

    def secret_recover(self, provider: str) -> dict[str, Any]:
        return self.request("POST", f"/v1/secrets/{provider}/recover")

    def secret_set(self, provider: str, key: str) -> dict[str, Any]:
        return self.request("PUT", f"/v1/secrets/{provider}", {"key": key})

    def secret_delete(self, provider: str) -> dict[str, Any]:
        return self.request("DELETE", f"/v1/secrets/{provider}")

    def secret_verify(self, provider: str) -> dict[str, Any]:
        return self.request("POST", f"/v1/secrets/{provider}/verify")

    def list_actions(self, conversation_id: str | None = None) -> list[dict[str, Any]]:
        path = "/v1/actions"
        if conversation_id:
            path += "?conversation_id=" + quote(conversation_id)
        data = self.request("GET", path)
        return list(data.get("actions") or [])

    def list_approvals(self, status: str | None = "pending") -> list[dict[str, Any]]:
        path = "/v1/approvals"
        if status:
            path += "?status=" + quote(status)
        data = self.request("GET", path)
        return list(data.get("approvals") or [])

    def create_approval(
        self,
        action: str,
        detail: str,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        data = self.request(
            "POST",
            "/v1/approvals",
            {"action": action, "detail": detail, "conversation_id": conversation_id},
        )
        return dict(data.get("approval") or {})

    def decide_approval(self, pid: str, decision: str) -> dict[str, Any]:
        data = self.request("POST", f"/v1/approvals/{pid}", {"decision": decision})
        return dict(data.get("approval") or {})

    def computer_status(self) -> dict[str, Any]:
        return self.request("GET", "/v1/computer/status")

    def computer_observe(self, target: str = "screen") -> dict[str, Any]:
        data = self.request("POST", "/v1/computer/observe", {"target": target}, timeout=60.0)
        return dict(data.get("observation") or {})

    def computer_start(
        self,
        prompt: str,
        conversation_id: str | None = None,
        autonomy: str = "assiste",
        target: str = "screen",
    ) -> dict[str, Any]:
        return self.request(
            "POST",
            "/v1/computer/start",
            {
                "prompt": prompt,
                "conversation_id": conversation_id,
                "autonomy": autonomy,
                "target": target,
            },
        )

    def computer_stop(self, reason: str = "Arrêt demandé") -> dict[str, Any]:
        return self.request("POST", "/v1/computer/stop", {"reason": reason})

    def computer_autonomy(self, level: str) -> dict[str, Any]:
        return self.request("PUT", "/v1/computer/autonomy", {"autonomy": level})
