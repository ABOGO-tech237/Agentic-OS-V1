# Client HTTP minimal pour les adaptateurs. GNU GPL v3.
"""Appels JSON. Les en-têtes d'authentification ne sont jamais journalisés."""

from __future__ import annotations

import http.client
import json
import socket
import ssl
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import urlparse

from .errors import (
    AgenticError,
    auth_error,
    network_error,
    quota_error,
    timeout_error,
    unavailable_error,
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        raise AgenticError(
            "Le fournisseur a renvoyé une redirection, refusée.",
            code="reseau",
            status=502,
        )


_STREAMS: dict[str, dict[str, Any]] = {}
_PENDING_CANCEL: set[str] = set()
_STREAMS_LOCK = threading.Lock()


def _shutdown_sock(sock: Any) -> None:
    if sock is None:
        return
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    try:
        sock.close()
    except (OSError, AttributeError):
        pass


def clear_cancel(request_id: str) -> None:
    """Oublie une annulation terminée, pour qu'un nouvel envoi puisse repartir."""
    if not request_id:
        return
    with _STREAMS_LOCK:
        _PENDING_CANCEL.discard(request_id)


def stream_cancelled(request_id: str) -> bool:
    if not request_id:
        return False
    with _STREAMS_LOCK:
        return request_id in _PENDING_CANCEL


def _close_quietly(closer: Any) -> None:
    if closer is None:
        return
    close = getattr(closer, "close", None)
    if close is None:
        return
    try:
        close()
    except (OSError, AttributeError, ValueError):
        pass


def _live_sock(conn: Any, response: Any = None, fallback: Any = None) -> Any:
    sock = getattr(conn, "sock", None) if conn is not None else None
    if sock is not None:
        return sock
    if fallback is not None:
        return fallback
    fp = getattr(response, "fp", None)
    raw = getattr(fp, "raw", None)
    return getattr(raw, "_sock", None)


def close_stream(request_id: str) -> None:
    """Ferme le flux. Ne marque pas la requête comme annulée."""
    if not request_id:
        return
    with _STREAMS_LOCK:
        item = _STREAMS.pop(request_id, None)
    if item is None:
        return
    sock = item.get("sock")
    if sock is None:
        sock = _live_sock(item.get("conn"), item.get("response"))
    _shutdown_sock(sock)
    _close_quietly(item.get("response"))
    _close_quietly(item.get("conn"))


def cancel_stream(request_id: str) -> None:
    """Annulation demandée par l'utilisateur : le prochain essai ne doit pas reprendre ce flux."""
    if not request_id:
        return
    with _STREAMS_LOCK:
        _PENDING_CANCEL.add(request_id)
        if len(_PENDING_CANCEL) > 256:
            extra = list(_PENDING_CANCEL)[:-128]
            for item_id in extra:
                _PENDING_CANCEL.discard(item_id)
    close_stream(request_id)


def _register_stream(request_id: str, conn: Any, sock: Any, response: Any = None) -> None:
    if not request_id:
        return
    kept_sock = sock
    with _STREAMS_LOCK:
        previous = _STREAMS.get(request_id) or {}
        kept_sock = sock if sock is not None else previous.get("sock")
        if request_id in _PENDING_CANCEL:
            cancelled = True
        else:
            cancelled = False
            _STREAMS[request_id] = {
                "conn": conn,
                "sock": kept_sock,
                "response": response if response is not None else previous.get("response"),
            }
    if cancelled:
        _shutdown_sock(kept_sock)
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass


def _connect(url: str, timeout: float) -> tuple[http.client.HTTPConnection, Any]:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise AgenticError(
            "L'adresse du fournisseur est invalide.",
            code="reseau",
            status=502,
        )
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if parsed.scheme == "https":
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(
            parsed.hostname,
            port,
            timeout=timeout,
            context=ssl.create_default_context(),
        )
    else:
        conn = http.client.HTTPConnection(parsed.hostname, port, timeout=timeout)
    conn.connect()
    return conn, parsed


def _request_target(parsed: Any) -> str:
    path = parsed.path or "/"
    if parsed.query:
        return f"{path}?{parsed.query}"
    return path


def _raise_http(provider: str, status: int) -> None:
    if status in {401, 403}:
        raise auth_error(provider)
    if status == 429:
        raise quota_error(provider)
    if status >= 500:
        raise unavailable_error(provider)
    raise AgenticError(
        f"Le fournisseur {provider} a refusé la requête (HTTP {status}).",
        code="http",
        status=502,
    )


def _is_timeout(exc: BaseException) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    reason = getattr(exc, "reason", None)
    if isinstance(reason, TimeoutError):
        return True
    text = str(reason or exc).lower()
    return "timed out" in text or "timeout" in text


def request_json(
    provider: str,
    method: str,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any] | None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    req_headers = {"Accept": "application/json", **headers}
    if data is not None:
        req_headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8") or "{}"
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise AgenticError(
                    f"Réponse inattendue du fournisseur {provider}.",
                    code="reponse",
                    status=502,
                )
            return parsed
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403}:
            raise auth_error(provider) from exc
        if exc.code == 429:
            raise quota_error(provider) from exc
        if exc.code >= 500:
            raise unavailable_error(provider) from exc
        raise AgenticError(
            f"Le fournisseur {provider} a refusé la requête (HTTP {exc.code}).",
            code="http",
            status=502,
        ) from exc
    except urllib.error.URLError as exc:
        if _is_timeout(exc):
            raise timeout_error(provider) from exc
        raise network_error(provider) from exc
    except TimeoutError as exc:
        raise timeout_error(provider) from exc
    except json.JSONDecodeError as exc:
        raise AgenticError(
            f"Réponse JSON illisible du fournisseur {provider}.",
            code="reponse",
            status=502,
        ) from exc


def request_sse(
    provider: str,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    timeout: float = 120.0,
    request_id: str = "",
    should_stop: Callable[[], bool] | None = None,
) -> Iterator[str]:
    """Lit un flux SSE et produit chaque charge utile `data:`."""
    data = json.dumps(body).encode("utf-8")
    req_headers = {
        "Accept": "text/event-stream",
        "Content-Type": "application/json",
        **headers,
    }
    conn: http.client.HTTPConnection | None = None
    response = None
    try:
        conn, parsed = _connect(url, timeout)
        _register_stream(request_id, conn, _live_sock(conn))
        if (should_stop and should_stop()) or stream_cancelled(request_id):
            return
        conn.request("POST", _request_target(parsed), body=data, headers=req_headers)
        response = conn.getresponse()
        _register_stream(request_id, conn, _live_sock(conn, response), response)
        if 300 <= response.status < 400:
            raise AgenticError(
                "Le fournisseur a renvoyé une redirection, refusée.",
                code="reseau",
                status=502,
            )
        if response.status >= 400:
            response.read()
            _raise_http(provider, response.status)
        while True:
            if should_stop and should_stop():
                break
            try:
                raw = response.readline()
            except AttributeError:
                # close_stream a pu fermer le descripteur pendant la lecture.
                if stream_cancelled(request_id) or (should_stop and should_stop()):
                    return
                break
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").strip()
            if not line or line.startswith(":"):
                continue
            if line.startswith("data:"):
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                yield payload
                # llama peut journaliser 200 puis garder la connexion
                # ouverte. Le dernier morceau porte finish_reason.
                try:
                    chunk = json.loads(payload)
                    reason = ((chunk.get("choices") or [{}])[0] or {}).get("finish_reason")
                except (json.JSONDecodeError, AttributeError, IndexError, TypeError):
                    reason = None
                if reason:
                    break
    except AgenticError:
        raise
    except TimeoutError as exc:
        if should_stop and should_stop():
            return
        raise timeout_error(provider) from exc
    except (OSError, http.client.HTTPException, ValueError) as exc:
        if should_stop and should_stop():
            return
        if _is_timeout(exc):
            raise timeout_error(provider) from exc
        raise network_error(provider) from exc
    finally:
        if request_id:
            close_stream(request_id)
        else:
            if response is not None:
                try:
                    response.close()
                except OSError:
                    pass
            if conn is not None:
                try:
                    conn.close()
                except OSError:
                    pass
