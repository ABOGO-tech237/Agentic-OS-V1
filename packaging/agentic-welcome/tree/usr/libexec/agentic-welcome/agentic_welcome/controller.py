# Contrôleur de l'assistant, sans GTK. GNU GPL v3.
"""Choix du profil, coffre-fort et marqueur de fin, sans jamais renvoyer une clé."""

from __future__ import annotations

import threading
from typing import Any, Protocol
from urllib.parse import urlparse

from .errors import WelcomeError
from .onboarding import is_done, mark_done

PROFILES = ("api", "local", "hybrid")
PROFILE_LABELS = {
    "api": "Clé API externe",
    "local": "Modèle local hors ligne",
    "hybrid": "Mode hybride",
}
PROFILE_HELP = {
    "api": "Pour la fluidité et les modèles de pointe. Le modèle local est arrêté.",
    "local": "Garde Qwen3 intégré, sans compte ni connexion Internet.",
    "hybrid": "L’API traite les tâches exigeantes et la vision. Le modèle local prend le relais hors ligne.",
}
PROVIDERS = (
    ("openai", "OpenAI"),
    ("anthropic", "Anthropic"),
    ("xai", "xAI / Grok"),
    ("openrouter", "OpenRouter"),
    ("mistral", "Mistral"),
    ("openai_compat", "Service compatible OpenAI"),
)
PROVIDER_MODELS = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-sonnet-4-5",
    "xai": "grok-4",
    "openrouter": "openai/gpt-4o-mini",
    "mistral": "mistral-small-latest",
    "openai_compat": "gpt-4o-mini",
}
ROLES = ("chat", "vision", "office", "code")


class DaemonAPI(Protocol):
    def health(self) -> dict[str, Any]: ...
    def get_profile(self) -> dict[str, Any]: ...
    def set_profile(self, profile: str) -> dict[str, Any]: ...
    def catalog(self) -> dict[str, Any]: ...
    def set_role(self, role: str, provider: str, model: str) -> dict[str, Any]: ...
    def set_provider(
        self,
        provider: str,
        base_url: str = "",
        model: str = "",
        confirm_host_change: bool = False,
    ) -> dict[str, Any]: ...
    def secret_status(self, provider: str) -> dict[str, Any]: ...
    def secret_set(self, provider: str, key: str) -> dict[str, Any]: ...
    def secret_probe(self, provider: str) -> dict[str, Any]: ...


class WelcomeController:
    def __init__(self, client: DaemonAPI) -> None:
        self.client = client
        self.profile = "api"
        self.provider = "openai"
        self.endpoint = ""
        self.model = PROVIDER_MODELS["openai"]
        self.status = ""
        self.applied = False
        self.finished = False
        self.secret_present = False
        self.host_confirmed = False
        self._saved_providers: set[str] = set()
        self._apply_lock = threading.Lock()
        self.refresh_secret()

    def refresh_secret(self) -> None:
        # Le statut du service ne lit pas le trousseau.
        try:
            status = self.client.secret_status(self.provider)
        except WelcomeError as exc:
            self.secret_present = self.provider in self._saved_providers
            if exc.code == "coffre":
                self.status = exc.message
            return
        except Exception:  # noqa: BLE001
            self.secret_present = self.provider in self._saved_providers
            return
        self.secret_present = bool(status.get("present"))
        if not self.secret_present and self._config_mentions_key():
            self.status = "Une clé semble déjà enregistrée : utilisez Retrouver"

    def _config_mentions_key(self) -> bool:
        """Lit seulement la config utilisateur. N'ouvre jamais le trousseau."""
        import os
        from pathlib import Path

        import json

        roots = []
        xdg = os.environ.get("XDG_CONFIG_HOME")
        roots.append(Path(xdg) / "agenticd" if xdg else Path.home() / ".config" / "agenticd")
        for root in roots:
            bindings = root / "key-bindings.json"
            try:
                if not bindings.is_symlink() and bindings.is_file():
                    data = json.loads(bindings.read_text(encoding="utf-8"))
                    if isinstance(data, dict) and any(
                        isinstance(item, dict) and str(item.get("host") or "").strip()
                        for item in data.values()
                    ):
                        return True
            except (OSError, json.JSONDecodeError):
                pass
            config = root / "config.toml"
            try:
                if config.is_symlink() or not config.is_file():
                    continue
                text = config.read_text(encoding="utf-8")
            except OSError:
                continue
            if "agentic-secret" in text:
                return True
        return False

    def provider_label(self) -> str:
        """Nom affiché du fournisseur (jamais son identifiant interne)."""
        for provider_id, label in PROVIDERS:
            if provider_id == self.provider:
                return label
        return self.provider

    def needs_api(self) -> bool:
        return self.profile in {"api", "hybrid"}

    def choose_profile(self, profile: str) -> str:
        if profile not in PROFILES:
            raise WelcomeError(
                "Profil inconnu. Choisissez api, local ou hybrid.",
                code="profil",
            )
        self.profile = profile
        self.applied = False
        return self.profile

    def choose_provider(self, provider: str) -> str:
        known = {item[0] for item in PROVIDERS}
        if provider not in known:
            raise WelcomeError("Fournisseur inconnu.", code="fournisseur")
        self.provider = provider
        self.model = PROVIDER_MODELS.get(provider, self.model)
        self.refresh_secret()
        return self.provider

    def key_binding(self) -> tuple[bool, str, int, str, bool]:
        """Présence de la clé et liaison schéma, hôte et port, sans lire la clé."""
        status = self.client.secret_status(self.provider)
        present = bool(status.get("present"))
        host = str(status.get("key_host") or "").strip().lower()
        scheme = str(status.get("key_scheme") or "").strip().lower()
        try:
            port = int(status.get("key_port") or 0)
        except (TypeError, ValueError):
            port = 0
        known = bool(status.get("key_host_known")) and bool(host) and bool(scheme) and port > 0
        return present, host, port, scheme, known

    def host_change_needs_confirm(self, base_url: str) -> bool:
        parsed = urlparse(base_url)
        chosen = (parsed.hostname or "").lower()
        if not chosen:
            return False
        scheme = (parsed.scheme or "https").lower()
        port = parsed.port or (80 if scheme == "http" else 443)
        try:
            present, previous, previous_port, previous_scheme, known = self.key_binding()
        except WelcomeError:
            return True
        if not present:
            return False
        if not known:
            return True
        return (previous, previous_port, previous_scheme) != (chosen, port, scheme)

    def apply_endpoint(self, confirm_host_change: bool = False) -> None:
        if self.provider != "openai_compat" or not self.endpoint:
            return
        if self.host_change_needs_confirm(self.endpoint) and not confirm_host_change:
            parsed = urlparse(self.endpoint)
            scheme = parsed.scheme or "https"
            host = parsed.hostname or self.endpoint
            port = parsed.port or (443 if scheme == "https" else 80)
            raise WelcomeError(
                f"La clé sera envoyée à {scheme}://{host}:{port}. Continuer ?",
                code="hote",
            )
        self.client.set_provider(
            self.provider,
            base_url=self.endpoint,
            model=self.model,
            confirm_host_change=confirm_host_change,
        )
        if confirm_host_change:
            self.host_confirmed = True

    def set_endpoint(self, url: str) -> str:
        text = (url or "").strip()
        if text and not text.startswith("http://") and not text.startswith("https://"):
            raise WelcomeError(
                "L’adresse du service compatible OpenAI doit commencer par http:// ou https://.",
                code="config",
            )
        self.endpoint = text.rstrip("/")
        return self.endpoint

    def recover_key(self) -> dict[str, Any]:
        result = self.client.secret_recover(self.provider)
        if "key" in result:
            raise WelcomeError("Le coffre-fort a renvoyé une donnée sensible.", code="coffre")
        self.secret_present = bool(result.get("present"))
        if self.secret_present:
            self.status = f"Clé retrouvée pour {self.provider_label()}."
        else:
            self.status = "Aucune clé déjà enregistrée pour ce fournisseur."
        return result

    def save_key(self, key: str) -> dict[str, Any]:
        secret = (key or "").strip()
        if not secret:
            raise WelcomeError("La clé API est vide.", code="cle")
        result = self.client.secret_set(self.provider, secret)
        dumped = str(result)
        if "key" in result or secret in dumped:
            raise WelcomeError("Le coffre-fort a renvoyé une donnée sensible.", code="coffre")
        self.secret_present = bool(result.get("present"))
        if self.secret_present:
            self._saved_providers.add(self.provider)
        notice = str(result.get("notice") or "")
        self.status = notice or f"Clé enregistrée pour {self.provider_label()}."
        return result

    def test_connection(self, key: str = "") -> dict[str, Any]:
        if self.provider == "openai_compat" and self.endpoint:
            self.apply_endpoint()
        typed = (key or "").strip()
        # Un clic explicite sur Tester avec le champ vide interroge le démon.
        # Le démon ne lit le trousseau que si key-presence indique une clé.
        if not typed and not self.secret_present:
            self.refresh_secret()
        # La clé saisie sert au test sans passer par le trousseau.
        try:
            from .trace import trace

            trace("appel de la sonde")
            result = self.client.secret_probe(self.provider, typed)
            trace("retour de la sonde")
        except WelcomeError as exc:
            from .trace import trace

            trace("retour de la sonde")
            if exc.code == "auth" or "401" in exc.message:
                raise WelcomeError("Clé refusée par le fournisseur (401).", code="auth") from exc
            raise
        dumped = str(result)
        if "key" in result:
            raise WelcomeError("Le test a renvoyé une donnée sensible.", code="coffre")
        _ = dumped
        if not result.get("reachable") and not result.get("verified"):
            raise WelcomeError("La connexion au fournisseur a échoué.", code="reseau")
        if not typed:
            self.secret_present = True
            self._saved_providers.add(self.provider)
        self.status = f"Connexion réussie avec {self.provider_label()}."
        return result

    def apply(self) -> dict[str, Any]:
        with self._apply_lock:
            return self._apply_locked()

    def _apply_locked(self) -> dict[str, Any]:
        if self.applied:
            return {"ok": True, "profile": self.profile}
        if self.needs_api():
            if self.provider == "openai_compat":
                if not self.endpoint:
                    raise WelcomeError(
                        "Indiquez l’adresse du service compatible OpenAI.",
                        code="config",
                    )
                self.apply_endpoint()
            self.refresh_secret()
            present = self.secret_present
            if not present:
                raise WelcomeError(
                    "Enregistrez une clé API avant d’activer ce profil.",
                    code="cle_absente",
                )
            for role in ROLES:
                self.client.set_role(role, self.provider, self.model)
        data = self.client.set_profile(self.profile)
        self.applied = True
        self.status = f"Profil actif : {PROFILE_LABELS[self.profile]}."
        return data

    def finish(self) -> str:
        if not self.applied:
            self.apply()
        mark_done(self.profile)
        self.finished = True
        return self.profile

    def already_done(self) -> bool:
        return is_done()
