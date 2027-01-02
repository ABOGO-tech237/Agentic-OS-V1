# Client HTTP d'agenticd pour l'assistant. GNU GPL v3.
"""Parle au socket Unix, sinon à la boucle locale avec le jeton."""

from __future__ import annotations

import http.client
import json
import os
import socket
from pathlib import Path
from typing import Any

from .errors import WelcomeError, daemon_unreachable, network_error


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
    def __init__(self, path: str, timeout: float = 30.0) -> None:
        super().__init__("localhost", timeout=timeout)
        self.unix_path = path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self.unix_path)
        self.sock = sock


class DaemonClient:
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

    def _connect(self, timeout: float = 30.0) -> tuple[http.client.HTTPConnection, dict[str, str]]:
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
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        payload = None if body is None else json.dumps(body).encode("utf-8")
        try:
            conn, headers = self._connect(timeout)
            conn.request(method, path, body=payload, headers=headers)
            response = conn.getresponse()
            raw = response.read().decode("utf-8") or "{}"
            status = response.status
            conn.close()
        except WelcomeError:
            raise
        except (OSError, http.client.HTTPException) as exc:
            raise network_error() from exc
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise WelcomeError("Réponse illisible du daemon.", code="reponse") from exc
        if not isinstance(data, dict):
            raise WelcomeError("Réponse inattendue du daemon.", code="reponse")
        if status >= 400 or data.get("ok") is False:
            raise WelcomeError(
                str(data.get("error") or "Erreur du daemon."),
                code=str(data.get("code") or "daemon"),
            )
        return data

    def health(self) -> dict[str, Any]:
        return self.request("GET", "/health")

    def get_profile(self) -> dict[str, Any]:
        return self.request("GET", "/v1/profile")

    def set_profile(self, profile: str) -> dict[str, Any]:
        return self.request("PUT", "/v1/profile", {"profile": profile})

    def catalog(self) -> dict[str, Any]:
        return self.request("GET", "/v1/catalog")

    def set_role(self, role: str, provider: str, model: str) -> dict[str, Any]:
        return self.request("PUT", f"/v1/roles/{role}", {"provider": provider, "model": model})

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

    def secret_status(self, provider: str) -> dict[str, Any]:
        return self.request("GET", f"/v1/secrets/{provider}/status")

    def secret_recover(self, provider: str) -> dict[str, Any]:
        return self.request("POST", f"/v1/secrets/{provider}/recover")

    def secret_set(self, provider: str, key: str) -> dict[str, Any]:
        return self.request("PUT", f"/v1/secrets/{provider}", {"key": key})

    def secret_probe(self, provider: str, key: str = "") -> dict[str, Any]:
        body = {"key": key} if key else {}
        return self.request("POST", f"/v1/secrets/{provider}/probe", body, timeout=20.0)
