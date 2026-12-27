# Client HTTP minimal pour les adaptateurs. GNU GPL v3.
"""Appels JSON. Les en-têtes d'authentification ne sont jamais journalisés."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from .errors import (
    AgenticError,
    auth_error,
    network_error,
    quota_error,
    unavailable_error,
)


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
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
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
        raise network_error(provider) from exc
    except TimeoutError as exc:
        raise network_error(provider) from exc
    except json.JSONDecodeError as exc:
        raise AgenticError(
            f"Réponse JSON illisible du fournisseur {provider}.",
            code="reponse",
            status=502,
        ) from exc
