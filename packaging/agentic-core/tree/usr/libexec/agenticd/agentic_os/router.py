# Routeur multi-modèles par rôle. GNU GPL v3.
"""Essaie les fournisseurs dans l'ordre du profil, avec repli."""

from __future__ import annotations

from typing import Any

from .adapters import get_adapter
from .config import ROLES
from .errors import AgenticError, all_failed_error
from .secrets import SecretStore


class Router:
    def __init__(self, config: dict[str, Any], store: SecretStore) -> None:
        self.config = config
        self.store = store

    def chain(self, role: str, profile: str) -> list[str]:
        if role not in ROLES:
            raise AgenticError(
                f"Rôle inconnu : {role}. Rôles admis : chat, vision, office, code.",
                code="role",
            )
        return list(self.config["roles"][role][profile])

    def complete(self, role: str, profile: str, payload: dict[str, Any]) -> dict[str, Any]:
        errors: list[str] = []
        last: AgenticError | None = None
        for provider in self.chain(role, profile):
            spec = self.config["providers"][provider]
            adapter = get_adapter(str(spec["adapter"]))
            try:
                result = adapter.complete(provider, spec, payload, self.store)
                result["role"] = role
                result["profile"] = profile
                return result
            except AgenticError as exc:
                last = exc
                errors.append(exc.message)
                continue
        if last is not None and len(errors) == 1:
            raise last
        raise all_failed_error(role, errors)
