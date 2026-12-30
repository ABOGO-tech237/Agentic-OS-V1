# Contrôleur de l'assistant, sans GTK. GNU GPL v3.
"""Choix du profil, coffre-fort et marqueur de fin, sans jamais renvoyer une clé."""

from __future__ import annotations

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
    "hybrid": "L'API traite les tâches exigeantes et la vision. Le modèle local prend le relais hors ligne.",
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
        self.refresh_secret()

    def refresh_secret(self) -> None:
        try:
            status = self.client.secret_status(self.provider)
        except Exception:  # noqa: BLE001
            return
        self.secret_present = bool(status.get("present"))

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
        return self.provider

    def key_binding(self) -> tuple[bool, str, bool]:
        """Présence de la clé et hôte auquel elle est liée, sans lire la clé."""
        status = self.client.secret_status(self.provider)
        present = bool(status.get("present"))
        host = str(status.get("key_host") or "").strip().lower()
        known = bool(status.get("key_host_known")) and bool(host)
        return present, host, known

    def host_change_needs_confirm(self, base_url: str) -> bool:
        chosen = (urlparse(base_url).hostname or "").lower()
        if not chosen:
            return False
        try:
            present, previous, known = self.key_binding()
        except WelcomeError:
            return True
        if not present:
            return False
        if not known:
            return True
        return previous != chosen

    def apply_endpoint(self, confirm_host_change: bool = False) -> None:
        if self.provider != "openai_compat" or not self.endpoint:
            return
        if self.host_change_needs_confirm(self.endpoint) and not confirm_host_change:
            host = urlparse(self.endpoint).hostname or self.endpoint
            raise WelcomeError(
                f"La clé sera envoyée à {host}. Continuer ?",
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
                "L'adresse du service compatible OpenAI doit commencer par http:// ou https://.",
                code="config",
            )
        self.endpoint = text.rstrip("/")
        return self.endpoint

    def save_key(self, key: str) -> dict[str, Any]:
        secret = (key or "").strip()
        if not secret:
            raise WelcomeError("La clé API est vide.", code="cle")
        result = self.client.secret_set(self.provider, secret)
        dumped = str(result)
        if "key" in result or secret in dumped:
            raise WelcomeError("Le coffre-fort a renvoyé une donnée sensible.", code="coffre")
        self.secret_present = bool(result.get("present"))
        self.status = f"Clé enregistrée pour {self.provider_label()}."
        return result

    def test_connection(self, key: str = "") -> dict[str, Any]:
        if self.provider == "openai_compat" and self.endpoint:
            self.apply_endpoint()
        typed = (key or "").strip()
        # Sans clé saisie et sans clé déjà connue, ne pas ouvrir le trousseau.
        if not typed and not self.secret_present:
            raise WelcomeError("Saisissez une clé API", code="cle_absente")
        # La clé saisie sert au test sans passer par le trousseau.
        try:
            result = self.client.secret_probe(self.provider, typed)
        except WelcomeError as exc:
            if exc.code == "auth" or "401" in exc.message:
                raise WelcomeError("Clé refusée par le fournisseur (401).", code="auth") from exc
            raise
        dumped = str(result)
        if "key" in result:
            raise WelcomeError("Le test a renvoyé une donnée sensible.", code="coffre")
        _ = dumped
        if not result.get("reachable") and not result.get("verified"):
            raise WelcomeError("La connexion au fournisseur a échoué.", code="reseau")
        self.status = f"Connexion réussie avec {self.provider_label()}."
        return result

    def apply(self) -> dict[str, Any]:
        if self.needs_api():
            if self.provider == "openai_compat":
                if not self.endpoint:
                    raise WelcomeError(
                        "Indiquez l'adresse du service compatible OpenAI.",
                        code="config",
                    )
                self.apply_endpoint()
            present = self.secret_present
            if not present:
                try:
                    present = bool(self.client.secret_status(self.provider).get("present"))
                except WelcomeError:
                    present = False
            if not present:
                raise WelcomeError(
                    "Enregistrez une clé API avant d'activer ce profil.",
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
