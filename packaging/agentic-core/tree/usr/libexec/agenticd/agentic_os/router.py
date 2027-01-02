# Routeur multi-modèles par rôle. GNU GPL v3.
"""Essaie les fournisseurs dans l'ordre du profil, avec repli."""

from __future__ import annotations

from collections.abc import Iterator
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

    def _has_image(self, payload: dict[str, Any]) -> bool:
        for item in payload.get("attachments") or []:
            if not isinstance(item, dict):
                continue
            mime = str(item.get("mime") or "")
            if mime.startswith("image/") or item.get("image_b64"):
                return True
        for message in payload.get("messages") or []:
            if not isinstance(message, dict):
                continue
            content = message.get("content")
            if isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and part.get("type") in {"image_url", "image"}:
                        return True
            text = content if isinstance(content, str) else str(content)
            if "[Capture d'écran jointe" in text:
                return True
        return False

    def _guard_external(self, profile: str, provider: str, payload: dict[str, Any], tried_local: bool) -> None:
        attachments = payload.get("attachments") or []
        history_has_file = False
        for message in payload.get("messages") or []:
            content = message.get("content") if isinstance(message, dict) else ""
            text = content if isinstance(content, str) else str(content)
            if "--- " in text or "[Capture d'écran jointe" in text:
                history_has_file = True
                break
        allowed = bool(payload.get("allow_external_fallback"))
        if (
            profile == "hybrid"
            and provider != "local"
            and self._has_image(payload)
            and not allowed
        ):
            raise AgenticError(
                "L'image serait envoyée à "
                f"{provider}. Autorisez cet envoi externe pour continuer.",
                code="repli_externe",
            )
        if (
            profile == "hybrid"
            and tried_local
            and provider != "local"
            and (attachments or history_has_file)
            and not allowed
        ):
            raise AgenticError(
                "Le modèle local a échoué. Le fichier joint serait envoyé à "
                f"{provider}. Autorisez ce repli pour continuer.",
                code="repli_externe",
            )

    def complete(self, role: str, profile: str, payload: dict[str, Any]) -> dict[str, Any]:
        errors: list[str] = []
        last: AgenticError | None = None
        tried_local = False
        should_stop = payload.get("_should_stop")
        for provider in self.chain(role, profile):
            if callable(should_stop) and should_stop():
                raise AgenticError("Envoi arrêté.", code="annule")
            self._guard_external(profile, provider, payload, tried_local)
            if provider == "local":
                tried_local = True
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

    def stream(self, role: str, profile: str, payload: dict[str, Any]) -> Iterator[tuple[str, Any]]:
        errors: list[str] = []
        last: AgenticError | None = None
        tried_local = False
        should_stop = payload.get("_should_stop")
        for provider in self.chain(role, profile):
            if callable(should_stop) and should_stop():
                raise AgenticError("Envoi arrêté.", code="annule")
            self._guard_external(profile, provider, payload, tried_local)
            if provider == "local":
                tried_local = True
            spec = self.config["providers"][provider]
            adapter = get_adapter(str(spec["adapter"]))
            yield ("status", {"provider": provider, "label": f"Routage vers {provider}…"})
            collected: list[str] = []
            try:
                for piece in adapter.stream(provider, spec, payload, self.store):
                    collected.append(piece)
                    yield ("delta", piece)
                content = "".join(collected)
                yield (
                    "done",
                    {
                        "provider": provider,
                        "adapter": adapter.name,
                        "model": payload.get("model") or spec.get("model"),
                        "content": content,
                        "role": role,
                        "profile": profile,
                    },
                )
                return
            except AgenticError as exc:
                last = exc
                errors.append(exc.message)
                yield ("status", {"provider": provider, "label": exc.message})
                continue
        if last is not None and len(errors) == 1:
            raise last
        raise all_failed_error(role, errors)
