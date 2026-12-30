# Liaison durable des clés API. GNU GPL v3.
"""Hôte, port et schéma liés à une clé, sans jamais écrire la clé."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .errors import AgenticError
from .secrets import SCHEMA_NAME

FIXED_HOSTS = {
    "openai": ("api.openai.com", 443, "https"),
    "xai": ("api.x.ai", 443, "https"),
    "openrouter": ("openrouter.ai", 443, "https"),
    "mistral": ("api.mistral.ai", 443, "https"),
    "anthropic": ("api.anthropic.com", 443, "https"),
    "openai_responses": ("api.openai.com", 443, "https"),
    "ollama": ("127.0.0.1", 11434, "http"),
}


def bindings_path() -> Path:
    env = os.environ.get("AGENTICD_KEY_BINDINGS")
    if env:
        return Path(env)
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "agenticd" / "key-bindings.json"


def endpoint_of(base_url: str) -> tuple[str, int, str]:
    parsed = urlparse(base_url or "")
    scheme = (parsed.scheme or "https").lower()
    host = (parsed.hostname or "").lower()
    if parsed.port:
        port = int(parsed.port)
    elif scheme == "http":
        port = 80
    else:
        port = 443
    return host, port, scheme


def load_bindings() -> dict[str, dict[str, Any]]:
    path = bindings_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    clean: dict[str, dict[str, Any]] = {}
    for provider, item in data.items():
        if not isinstance(item, dict):
            continue
        host = str(item.get("host") or "").strip().lower()
        if not host:
            continue
        clean[str(provider)] = {
            "schema": str(item.get("schema") or SCHEMA_NAME),
            "host": host,
            "port": int(item.get("port") or 443),
            "scheme": str(item.get("scheme") or "https"),
        }
    return clean


def save_bindings(data: dict[str, dict[str, Any]]) -> None:
    path = bindings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(path)
    path.chmod(0o600)


def remember_binding(provider: str, base_url: str) -> dict[str, Any]:
    host, port, scheme = endpoint_of(base_url)
    data = load_bindings()
    data[provider] = {
        "schema": SCHEMA_NAME,
        "host": host,
        "port": port,
        "scheme": scheme,
    }
    save_bindings(data)
    return data[provider]


def forget_binding(provider: str) -> None:
    data = load_bindings()
    if provider in data:
        data.pop(provider, None)
        save_bindings(data)


def binding_for(provider: str, spec: dict[str, Any], has_key: bool) -> dict[str, Any] | None:
    """Retourne la liaison connue. Une clé ancienne à hôte fixe est liée à son hôte par défaut."""
    stored = load_bindings().get(provider)
    if stored:
        return stored
    if not has_key:
        return None
    if provider == "openai_compat":
        return None
    current_host, current_port, current_scheme = endpoint_of(str(spec.get("base_url") or ""))
    if current_host in {"127.0.0.1", "localhost", "::1"}:
        return remember_binding(provider, str(spec.get("base_url") or ""))
    default = FIXED_HOSTS.get(provider)
    if default is None:
        host, port, scheme = endpoint_of(str(spec.get("base_url") or ""))
        if not host:
            return None
        default = (host, port, scheme)
    host, port, scheme = default
    remembered = {
        "schema": SCHEMA_NAME,
        "host": host,
        "port": port,
        "scheme": scheme,
    }
    data = load_bindings()
    data[provider] = remembered
    save_bindings(data)
    return remembered


def verify_key_binding(provider: str, spec: dict[str, Any], store: Any) -> None:
    """Refuse d'envoyer une clé vers un autre hôte, un autre port ou un autre schéma."""
    if str(spec.get("adapter") or "") == "local_llama":
        return
    try:
        has_key = bool(store.has_key(provider))
    except AgenticError:
        raise
    if not has_key:
        return
    host, port, scheme = endpoint_of(str(spec.get("base_url") or ""))
    bound = binding_for(provider, spec, True)
    if bound is None:
        raise AgenticError(
            "L'hôte du fournisseur a changé. Confirmez avant de réutiliser la clé.",
            code="hote",
        )
    if (
        str(bound.get("host") or "") != host
        or int(bound.get("port") or 0) != port
        or str(bound.get("scheme") or "") != scheme
        or str(bound.get("schema") or "") != SCHEMA_NAME
    ):
        raise AgenticError(
            "L'hôte du fournisseur a changé. La clé du trousseau n'est pas réutilisée sans confirmation.",
            code="hote",
        )
