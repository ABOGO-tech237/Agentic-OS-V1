# Client HTTP minimal pour les adaptateurs. GNU GPL v3.
"""Appels JSON. Les en-têtes d'authentification ne sont jamais journalisés."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from typing import Any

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


_STREAMS: dict[str, Any] = {}
_STREAMS_LOCK = threading.Lock()


def close_stream(request_id: str) -> None:
    with _STREAMS_LOCK:
        response = _STREAMS.pop(request_id, None)
    if response is None:
        return
    try:
        response.close()
    except OSError:
        pass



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
    request = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    response = None
    try:
        response = urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout)
        if request_id:
            with _STREAMS_LOCK:
                _STREAMS[request_id] = response
        while True:
            if should_stop and should_stop():
                break
            raw = response.readline()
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
        if should_stop and should_stop():
            return
        if _is_timeout(exc):
            raise timeout_error(provider) from exc
        raise network_error(provider) from exc
    except TimeoutError as exc:
        raise timeout_error(provider) from exc
    except (OSError, ValueError):
        if should_stop and should_stop():
            return
        raise
    finally:
        if request_id:
            close_stream(request_id)
        elif response is not None:
            try:
                response.close()
            except OSError:
                pass
