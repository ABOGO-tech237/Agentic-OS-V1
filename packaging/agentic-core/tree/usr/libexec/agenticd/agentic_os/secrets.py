# Coffre-fort des clés API. GNU GPL v3.
"""Stockage des clés : libsecret, ou mémoire pour les tests."""

from __future__ import annotations

import os
import threading
from typing import Any, Protocol

from .errors import AgenticError, missing_key_error
from .redact import redact_text

SCHEMA_NAME = "org.agentic.os.api"
PROVIDER_RE_OK = set("abcdefghijklmnopqrstuvwxyz0123456789._-")


class SecretStore(Protocol):
    def set_key(self, provider: str, secret: str) -> None: ...
    def get_key(self, provider: str) -> str | None: ...
    def delete_key(self, provider: str) -> bool: ...
    def has_key(self, provider: str) -> bool: ...
    def probe_presence(self, provider: str) -> bool: ...


def normalize_provider(provider: str) -> str:
    name = (provider or "").strip().lower()
    if not name or any(ch not in PROVIDER_RE_OK for ch in name) or len(name) > 64:
        raise AgenticError(
            "Nom de fournisseur refusé.",
            code="fournisseur",
        )
    return name


class MemorySecretStore:
    """Backend injectable, sans trousseau, pour la CI."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def set_key(self, provider: str, secret: str) -> None:
        name = normalize_provider(provider)
        if not secret or not secret.strip():
            raise AgenticError("La clé API est vide.", code="cle")
        self._data[name] = secret.strip()

    def get_key(self, provider: str) -> str | None:
        return self._data.get(normalize_provider(provider))

    def delete_key(self, provider: str) -> bool:
        name = normalize_provider(provider)
        return self._data.pop(name, None) is not None

    def has_key(self, provider: str) -> bool:
        return self.get_key(provider) is not None

    def probe_presence(self, provider: str) -> bool:
        return self.has_key(provider)

    def dump_for_test(self) -> dict[str, str]:
        return dict(self._data)


class LibsecretStore:
    """Coffre-fort libsecret / Secret Service (GNOME Keyring)."""

    def __init__(self, backend: object | None = None) -> None:
        self._backend = backend
        # secretstorage / dbus-python ne sont pas sûrs si plusieurs fils
        # partagent la même connexion. agenticd sert en ThreadingHTTPServer.
        self._lock = threading.Lock()

    def _ss(self):
        if self._backend is not None:
            return self._backend
        try:
            import secretstorage
        except ImportError as exc:
            raise AgenticError(
                "Le module python3-secretstorage est absent. "
                "Le coffre-fort libsecret n'est pas disponible.",
                code="coffre",
                status=500,
            ) from exc
        try:
            connection = secretstorage.dbus_init()
            # ReadAlias ne crée rien. get_default_collection créerait
            # un trousseau vide si l'alias default est absent.
            alias = secretstorage.get_collection_by_alias(connection, "default")
            alias_path = str(getattr(alias, "collection_path", "") or "")
            session_path = "/org/freedesktop/secrets/collection/session"
            if not alias_path or alias_path.rstrip("/") == session_path:
                raise AgenticError(
                    "Le trousseau de session est absent. "
                    "Déverrouillez le trousseau de session, puis réessayez.",
                    code="coffre",
                    status=503,
                )
            collection = secretstorage.get_default_collection(connection)
            path = str(getattr(collection, "collection_path", "") or "")
            if path.rstrip("/") != alias_path.rstrip("/") or path.rstrip("/") == session_path:
                raise AgenticError(
                    "Le trousseau de session est absent. "
                    "Déverrouillez le trousseau de session, puis réessayez.",
                    code="coffre",
                    status=503,
                )
        except AgenticError:
            raise
        except Exception as exc:  # noqa: BLE001 — message français, sans secret
            raise AgenticError(
                "Le trousseau de session est indisponible. "
                "Déverrouillez le trousseau de session, puis réessayez.",
                code="coffre",
                status=503,
            ) from exc
        if collection.is_locked():
            raise AgenticError(
                "Le trousseau est verrouillé. "
                "Déverrouillez le trousseau de session, puis réessayez.",
                code="coffre",
                status=503,
            )
        self._backend = (secretstorage, collection)
        return self._backend

    def _attrs(self, provider: str) -> dict[str, str]:
        return {"xdg:schema": SCHEMA_NAME, "provider": provider}

    def set_key(self, provider: str, secret: str) -> None:
        name = normalize_provider(provider)
        if not secret or not secret.strip():
            raise AgenticError("La clé API est vide.", code="cle")
        with self._lock:
            secretstorage, collection = self._ss()
            collection.create_item(
                f"Agentic OS — {name}",
                self._attrs(name),
                secret.strip(),
                replace=True,
            )

    def get_key(self, provider: str) -> str | None:
        name = normalize_provider(provider)
        # Sans métadonnée de présence, le Secret Service n'est pas ouvert.
        if self._backend is None:
            from .key_bindings import key_recorded

            if not key_recorded(name):
                return None
        result: dict[str, Any] = {}

        def read() -> None:
            try:
                with self._lock:
                    _secretstorage, collection = self._ss()
                    for item in collection.search_items(self._attrs(name)):
                        value = item.get_secret()
                        if isinstance(value, bytes):
                            result["value"] = value.decode("utf-8")
                        else:
                            result["value"] = str(value)
                        return
                    result["value"] = None
            except Exception as exc:  # noqa: BLE001
                result["error"] = exc

        worker = threading.Thread(target=read, name="agenticd-secret", daemon=True)
        worker.start()
        worker.join(8.0)
        if worker.is_alive():
            raise AgenticError(
                "Le trousseau ne répond pas. Le test de connexion n'attend pas le mot de passe du trousseau.",
                code="coffre",
                status=503,
            )
        error = result.get("error")
        if isinstance(error, AgenticError):
            raise error
        if error is not None:
            raise AgenticError(
                "Le trousseau de session est indisponible.",
                code="coffre",
                status=503,
            ) from error
        value = result.get("value")
        return str(value) if value else None

    def delete_key(self, provider: str) -> bool:
        name = normalize_provider(provider)
        with self._lock:
            _secretstorage, collection = self._ss()
            found = False
            for item in collection.search_items(self._attrs(name)):
                item.delete()
                found = True
            return found

    def has_key(self, provider: str) -> bool:
        return self.get_key(provider) is not None

    def probe_presence(self, provider: str) -> bool:
        """Cherche l'entrée sans lire la valeur. Réservé au clic explicite."""
        name = normalize_provider(provider)
        with self._lock:
            _secretstorage, collection = self._ss()
            for _item in collection.search_items(self._attrs(name)):
                return True
        return False


def open_store(kind: str | None = None) -> SecretStore:
    chosen = (kind or os.environ.get("AGENTICD_SECRETS") or "libsecret").lower()
    if chosen == "memory":
        return MemorySecretStore()
    if chosen == "libsecret":
        return LibsecretStore()
    raise AgenticError(
        f"Backend de coffre-fort inconnu : {chosen}.",
        code="coffre",
        status=500,
    )


def require_key(store: SecretStore, provider: str) -> str:
    value = store.get_key(provider)
    if not value:
        raise missing_key_error(provider)
    return value


def status_payload(store: SecretStore, provider: str) -> dict[str, object]:
    name = normalize_provider(provider)
    present = store.has_key(name)
    return {"provider": name, "present": present}


def safe_log_fragment(text: str) -> str:
    return redact_text(text)
