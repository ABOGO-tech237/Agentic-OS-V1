# Pont HTTP vers agenticd. GNU GPL v3.
"""Parle au socket Unix, sinon à la boucle locale avec le jeton."""

from __future__ import annotations

import http.client
import json
import os
import socket
from pathlib import Path
import sys
from typing import Any, Protocol


def _log_bridge_error(exc: BaseException, sock: Path) -> None:
    errno = getattr(exc, "errno", None)
    sys.stderr.write(
        "agentic-office: "
        f"{type(exc).__name__} errno={errno} socket={sock}\n"
    )

from .errors import OfficeError, daemon_unreachable, from_daemon, network_error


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


class Completer(Protocol):
    def complete(self, prompt: str, system: str = "") -> str:
        ...


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float = 360.0) -> None:
        super().__init__("localhost", timeout=timeout)
        self.unix_path = path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self.unix_path)
        self.sock = sock


class DaemonBridge:
    """Client synchrone du rôle office, injectable pour les tests."""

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

    def _connect(self) -> tuple[http.client.HTTPConnection, dict[str, str]]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        unix_error: OSError | None = None
        if self.sock.exists():
            conn = UnixHTTPConnection(str(self.sock))
            try:
                conn.connect()
                return conn, headers
            except OSError as exc:
                unix_error = exc
                _log_bridge_error(exc, self.sock)
        # AppArmor peut refuser le socket Unix (chemin déconnecté).
        # La boucle locale déjà prévue pour Office prend le relais.
        try:
            token = self.token_file.read_text(encoding="utf-8").strip()
        except OSError:
            token = ""
        if not token:
            if unix_error is not None:
                raise daemon_unreachable() from unix_error
            raise daemon_unreachable()
        headers["Authorization"] = f"Bearer {token}"
        loop = http.client.HTTPConnection(self.host, self.port, timeout=360.0)
        try:
            loop.connect()
        except OSError as exc:
            raise daemon_unreachable() from exc
        return loop, headers

    def request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = None if body is None else json.dumps(body).encode("utf-8")
        try:
            conn, headers = self._connect()
            conn.request(method, path, body=payload, headers=headers)
            response = conn.getresponse()
            raw = response.read().decode("utf-8") or "{}"
            status = response.status
            conn.close()
        except OfficeError:
            raise
        except TimeoutError as exc:
            raise OfficeError(
                "Le daemon a dépassé le délai imparti. "
                "Le modèle local peut être lent sur processeur seul.",
                code="delai",
            ) from exc
        except (OSError, http.client.HTTPException) as exc:
            _log_bridge_error(exc, self.sock)
            if isinstance(exc, TimeoutError) or "timed out" in str(exc).lower():
                raise OfficeError(
                    "Le daemon a dépassé le délai imparti. "
                    "Le modèle local peut être lent sur processeur seul.",
                    code="delai",
                ) from exc
            if isinstance(exc, OSError):
                raise daemon_unreachable() from exc
            raise network_error() from exc
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise OfficeError("Réponse illisible du daemon.", code="reponse") from exc
        if not isinstance(data, dict):
            raise OfficeError("Réponse inattendue du daemon.", code="reponse")
        if status >= 400 or data.get("ok") is False:
            raise from_daemon(data)
        return data

    def health(self) -> dict[str, Any]:
        return self.request("GET", "/health")

    def complete(self, prompt: str, system: str = "") -> str:
        messages: list[dict[str, str]] = []
        if system.strip():
            messages.append({"role": "system", "content": system.strip()})
        messages.append({"role": "user", "content": prompt})
        data = self.request(
            "POST",
            "/v1/chat",
            {
                "role": "office",
                "messages": messages,
                "temperature": 0.2,
            },
        )
        reply = data.get("reply") or {}
        if isinstance(reply, dict):
            return str(reply.get("content") or "").strip()
        return str(reply).strip()


class MockCompleter:
    """Réponses déterministes pour les tests, sans daemon."""

    def __init__(self, mapping: dict[str, str] | None = None, default: str = "") -> None:
        self.mapping = mapping or {}
        self.default = default
        self.calls: list[tuple[str, str]] = []

    def complete(self, prompt: str, system: str = "") -> str:
        self.calls.append((prompt, system))
        for key, value in self.mapping.items():
            if key in prompt or key in system:
                return value
        return self.default or prompt
