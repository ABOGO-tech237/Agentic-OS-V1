# Lecture de la configuration TOML. GNU GPL v3.
"""Charge la configuration sans jamais accepter de clé API en clair."""

from __future__ import annotations

import os
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from .errors import AgenticError

FORBIDDEN_KEYS = {
    "api_key",
    "apikey",
    "secret",
    "token",
    "password",
    "authorization",
    "key",
}

DEFAULT_CONFIG = Path("/etc/agenticd/config.toml")
PROFILES = ("api", "local", "hybrid")
ROLES = ("chat", "vision", "office", "code")
ADAPTERS = ("chat_completions", "anthropic_messages", "responses", "local_llama")


def user_config_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "agenticd" / "config.toml"


def _walk_forbidden(node: Any, trail: str) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if str(key).lower() in FORBIDDEN_KEYS:
                raise AgenticError(
                    "La configuration ne doit contenir aucune clé API. "
                    f"Champ refusé : {trail + '.' if trail else ''}{key}.",
                    code="config",
                    status=500,
                )
            _walk_forbidden(value, f"{trail}.{key}" if trail else str(key))
    elif isinstance(node, list):
        for index, item in enumerate(node):
            _walk_forbidden(item, f"{trail}[{index}]")


def load_toml(path: Path) -> dict[str, Any]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise AgenticError(
            f"Fichier de configuration introuvable : {path}",
            code="config",
            status=500,
        ) from exc
    except tomllib.TOMLDecodeError as exc:
        raise AgenticError(
            f"Configuration TOML illisible : {path}",
            code="config",
            status=500,
        ) from exc
    _walk_forbidden(data, "")
    return data


def merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge(out[key], value)
        else:
            out[key] = value
    return out


def validate(data: dict[str, Any]) -> dict[str, Any]:
    daemon = data.get("daemon") or {}
    profile = daemon.get("profile", "local")
    if profile not in PROFILES:
        raise AgenticError(
            f"Profil inconnu : {profile}. Profils admis : api, local, hybrid.",
            code="profil",
        )
    host = daemon.get("loopback_host", "127.0.0.1")
    if host != "127.0.0.1":
        raise AgenticError(
            "L'écoute loopback n'admet que 127.0.0.1.",
            code="config",
            status=500,
        )
    try:
        port = int(daemon.get("loopback_port", 8090))
    except (TypeError, ValueError) as exc:
        raise AgenticError("Port loopback refusé.", code="config", status=500) from exc
    if port < 1 or port > 65535:
        raise AgenticError("Port loopback refusé.", code="config", status=500)
    providers = data.get("providers") or {}
    if not isinstance(providers, dict):
        raise AgenticError("La table des fournisseurs est invalide.", code="config", status=500)
    if not providers:
        raise AgenticError("Aucun fournisseur n'est configuré.", code="config", status=500)
    for name, spec in providers.items():
        if not isinstance(spec, dict):
            raise AgenticError(
                f"Le fournisseur {name} est invalide.",
                code="config",
                status=500,
            )
        adapter = spec.get("adapter")
        if adapter not in ADAPTERS:
            raise AgenticError(
                f"Adaptateur inconnu pour {name} : {adapter}.",
                code="config",
                status=500,
            )
        url = str(spec.get("base_url") or "")
        if not url.startswith("http://") and not url.startswith("https://"):
            raise AgenticError(
                f"URL de base refusée pour {name}.",
                code="config",
                status=500,
            )
    roles = data.get("roles") or {}
    if not isinstance(roles, dict):
        raise AgenticError("La table des rôles est invalide.", code="config", status=500)
    for role in ROLES:
        if role not in roles:
            raise AgenticError(
                f"Le rôle {role} n'a pas d'ordre de routage.",
                code="config",
                status=500,
            )
        if not isinstance(roles[role], dict):
            raise AgenticError(
                f"Le rôle {role} n'a pas d'ordre de routage.",
                code="config",
                status=500,
            )
        for profile_name in PROFILES:
            chain = roles[role].get(profile_name)
            if not isinstance(chain, list) or not chain:
                raise AgenticError(
                    f"Ordre de routage vide pour {role}/{profile_name}.",
                    code="config",
                    status=500,
                )
            for provider in chain:
                if provider not in providers:
                    raise AgenticError(
                        f"Fournisseur inconnu dans {role}/{profile_name} : {provider}.",
                        code="config",
                        status=500,
                    )
    data.setdefault("daemon", {})
    data["daemon"]["profile"] = profile
    data["daemon"]["loopback_host"] = host
    data["daemon"]["loopback_port"] = port
    return data


def _toml_escape(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return '"' + escaped + '"'


def dump_toml(data: dict[str, Any]) -> str:
    """Écrit une configuration TOML simple, sans aucune clé API."""
    _walk_forbidden(data, "")
    lines: list[str] = [
        "# Configuration utilisateur d'agenticd. Aucune clé API n'est écrite ici.",
        "",
    ]

    def emit_table(prefix: str, table: dict[str, Any]) -> None:
        scalars = {k: v for k, v in table.items() if not isinstance(v, dict)}
        nested = {k: v for k, v in table.items() if isinstance(v, dict)}
        if prefix:
            lines.append(f"[{prefix}]")
        for key, value in scalars.items():
            if isinstance(value, bool):
                rendered = "true" if value else "false"
            elif isinstance(value, int) and not isinstance(value, bool):
                rendered = str(value)
            elif isinstance(value, list):
                rendered = "[" + ", ".join(_toml_escape(str(item)) for item in value) + "]"
            else:
                rendered = _toml_escape(str(value))
            lines.append(f"{key} = {rendered}")
        if prefix or scalars:
            lines.append("")
        for key, value in nested.items():
            child = f"{prefix}.{key}" if prefix else str(key)
            emit_table(child, value)

    emit_table("", data)
    return "\n".join(lines).rstrip() + "\n"


def save_user_overlay(overlay: dict[str, Any]) -> Path:
    path = user_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    current: dict[str, Any] = {}
    if path.is_file():
        current = load_toml(path)
    merged = merge(current, overlay)
    _walk_forbidden(merged, "")
    payload = dump_toml(merged)
    fd, tmp_name = tempfile.mkstemp(prefix=".config.", suffix=".toml", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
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
    return path


def load_config(path: Path | None = None) -> dict[str, Any]:
    """Charge la config système, puis fusionne l'overlay utilisateur s'il existe.

    Un fichier ``~/.config/agenticd/config.toml`` partiel (profil, modèle d'un
    rôle) ne doit jamais remplacer `/etc/agenticd/config.toml` : les ordres de
    routage et les fournisseurs par défaut restent en place.
    """
    if path is not None:
        return validate(load_toml(path))
    env = os.environ.get("AGENTICD_CONFIG")
    base = Path(env) if env else DEFAULT_CONFIG
    data = load_toml(base)
    user = user_config_path()
    if user.is_file() and user.resolve() != base.resolve():
        try:
            overlay = load_toml(user)
            merged = merge(data, overlay)
            return validate(merged)
        except (AgenticError, AttributeError, TypeError, ValueError) as exc:
            sys.stderr.write(
                "agenticd: overlay utilisateur invalide, "
                f"repli sur la configuration système ({type(exc).__name__}: {exc})\n"
            )
    return validate(data)
