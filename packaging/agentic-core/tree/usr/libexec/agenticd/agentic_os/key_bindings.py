# Liaison durable des clés API. GNU GPL v3.
"""Hôte, port et schéma liés à une clé, sans jamais écrire la clé."""

from __future__ import annotations

import json
import os
import tempfile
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


def presence_path() -> Path:
    return bindings_path().with_name("key-presence.json")


def load_presence() -> dict[str, bool]:
    path = presence_path()
    if path.is_symlink() or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if isinstance(data, list):
        return {str(item): True for item in data if isinstance(item, str) and item}
    if not isinstance(data, dict):
        return {}
    clean: dict[str, bool] = {}
    for provider, flag in data.items():
        if isinstance(provider, str) and provider and isinstance(flag, bool):
            clean[provider] = flag
    return clean


def save_presence(names: dict[str, bool]) -> None:
    path = presence_path()
    directory = path.parent
    if directory.is_symlink() or path.is_symlink():
        raise AgenticError("Le fichier de présence des clés est un lien.", code="hote")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory.chmod(0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=".key-presence-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(names, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    path.chmod(0o600)


def record_presence(provider: str, present: bool = True) -> None:
    names = load_presence()
    names[provider] = bool(present)
    save_presence(names)


def forget_presence(provider: str) -> None:
    record_presence(provider, False)


def presence_known(provider: str) -> bool:
    return provider in load_presence()


def key_recorded(provider: str) -> bool:
    return bool(load_presence().get(provider))


# Inode et horodatage du fichier de présence, notés en mémoire par le daemon.
_presence_stamp: tuple[int, int] | None = None
_session_unlock: set[str] = set()


def presence_stamp() -> tuple[int, int] | None:
    path = presence_path()
    try:
        info = path.stat()
    except OSError:
        return None
    return (int(info.st_ino), int(info.st_mtime_ns))


def arm_presence_baseline() -> None:
    """Note l'inode et l'horodatage du fichier écrit, ou déjà présent au démarrage."""
    global _presence_stamp
    _presence_stamp = presence_stamp()


def unlock_keyring_session(provider: str) -> None:
    _session_unlock.add(provider)


def allow_keyring_read(provider: str) -> bool:
    """Lecture du trousseau seulement si la présence est fiable pour ce daemon."""
    if not key_recorded(provider):
        return False
    if provider in _session_unlock:
        return True
    stamp = presence_stamp()
    return stamp is not None and stamp == _presence_stamp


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
    directory = path.parent
    if directory.is_symlink() or path.is_symlink():
        raise AgenticError("Le fichier de liaison des clés est un lien.", code="hote")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.is_symlink() or not directory.is_dir():
        raise AgenticError("Le dossier de liaison des clés est inutilisable.", code="hote")
    directory.chmod(0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=".key-bindings-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    if path.is_symlink():
        raise AgenticError("Le fichier de liaison des clés est un lien.", code="hote")
    path.chmod(0o600)


def remember_binding(provider: str, base_url: str) -> dict[str, Any]:
    host, port, scheme = endpoint_of(base_url)
    official = FIXED_HOSTS.get(provider)
    if official is not None and (host, port, scheme) != official:
        raise AgenticError(
            "Un fournisseur à hôte fixe reste lié à son hôte officiel.",
            code="hote",
        )
    data = load_bindings()
    data[provider] = {
        "schema": SCHEMA_NAME,
        "host": host,
        "port": port,
        "scheme": scheme,
    }
    save_bindings(data)
    return data[provider]


def remember_official_binding(provider: str) -> dict[str, Any]:
    official = FIXED_HOSTS.get(provider)
    if official is None:
        forget_binding(provider)
        return {}
    host, port, scheme = official
    default_port = 443 if scheme == "https" else 80
    base = f"{scheme}://{host}" if port == default_port else f"{scheme}://{host}:{port}"
    return remember_binding(provider, base)


def forget_binding(provider: str) -> None:
    data = load_bindings()
    if provider in data:
        data.pop(provider, None)
        save_bindings(data)


def binding_for(provider: str, spec: dict[str, Any], has_key: bool) -> dict[str, Any] | None:
    """Retourne la liaison connue. Ne la reconstruit jamais depuis l'URL courante."""
    del spec
    stored = load_bindings().get(provider)
    if stored:
        return stored
    if not has_key:
        return None
    official = FIXED_HOSTS.get(provider)
    if official is None:
        return None
    host, port, scheme = official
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
        if provider == "openai_compat":
            raise AgenticError(
                "Confirmez l'adresse du service dans Réglages > Fournisseurs pour utiliser cette clé.",
                code="hote",
            )
        raise AgenticError(
            f"L'hôte du fournisseur a changé. Confirmez avant de réutiliser la clé ({scheme}://{host}:{port}).",
            code="hote",
        )
    if (
        str(bound.get("host") or "") != host
        or int(bound.get("port") or 0) != port
        or str(bound.get("scheme") or "") != scheme
        or str(bound.get("schema") or "") != SCHEMA_NAME
    ):
        raise AgenticError(
            f"L'hôte du fournisseur a changé. La clé du trousseau n'est pas réutilisée sans confirmation ({scheme}://{host}:{port}).",
            code="hote",
        )
