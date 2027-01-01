# Coffre-fort des clés API. GNU GPL v3.
"""Stockage des clés : libsecret, ou mémoire pour les tests."""

from __future__ import annotations

import os
import threading
from pathlib import Path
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
        self.last_notice = ""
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
            collection, notice = resolve_keyring_collection(secretstorage, connection)
            self.last_notice = notice
        except AgenticError:
            raise
        except Exception as exc:  # noqa: BLE001 — message français, sans secret
            raise AgenticError(
                "Le trousseau par défaut est indisponible. "
                "Déverrouillez votre trousseau permanent, puis réessayez.",
                code="coffre",
                status=503,
            ) from exc
        if collection.is_locked():
            raise AgenticError(
                "Le trousseau est verrouillé. "
                "Déverrouillez le trousseau, puis réessayez.",
                code="coffre",
                status=503,
            )
        self._backend = (secretstorage, collection)
        return self._backend

    def _attrs(self, provider: str) -> dict[str, str]:
        return {"xdg:schema": SCHEMA_NAME, "provider": provider}

    def _bounded(self, action, message: str):
        """Exécute l'appel D-Bus hors du fil appelant, sans garder le verrou."""
        result: dict[str, Any] = {}

        def run() -> None:
            try:
                result["value"] = action()
            except Exception as exc:  # noqa: BLE001
                result["error"] = exc

        worker = threading.Thread(target=run, name="agenticd-secret", daemon=True)
        worker.start()
        worker.join(8.0)
        if worker.is_alive():
            raise AgenticError(message, code="coffre", status=503)
        error = result.get("error")
        if isinstance(error, AgenticError):
            raise error
        if error is not None:
            raise AgenticError(
                "Le trousseau par défaut est indisponible.",
                code="coffre",
                status=503,
            ) from error
        return result.get("value")

    def set_key(self, provider: str, secret: str) -> None:
        name = normalize_provider(provider)
        if not secret or not secret.strip():
            raise AgenticError("La clé API est vide.", code="cle")
        value = secret.strip()

        def write() -> None:
            with self._lock:
                _secretstorage, collection = self._ss()
                collection.create_item(
                    f"Agentic OS — {name}",
                    self._attrs(name),
                    value,
                    replace=True,
                )

        self._bounded(
            write,
            "Le trousseau ne répond pas. L'enregistrement n'attend pas le mot de passe du trousseau.",
        )

    def get_key(self, provider: str) -> str | None:
        name = normalize_provider(provider)
        # Sans métadonnée de présence fiable, le Secret Service n'est pas ouvert.
        if self._backend is None:
            from .key_bindings import allow_keyring_read

            if not allow_keyring_read(name):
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
                "Le trousseau par défaut est indisponible.",
                code="coffre",
                status=503,
            ) from error
        value = result.get("value")
        return str(value) if value else None

    def delete_key(self, provider: str) -> bool:
        name = normalize_provider(provider)

        def remove() -> bool:
            with self._lock:
                _secretstorage, collection = self._ss()
                found = False
                for item in collection.search_items(self._attrs(name)):
                    item.delete()
                    found = True
                return found

        return bool(
            self._bounded(
                remove,
                "Le trousseau ne répond pas. La suppression n'attend pas le mot de passe du trousseau.",
            )
        )

    def has_key(self, provider: str) -> bool:
        return self.get_key(provider) is not None

    def probe_presence(self, provider: str) -> bool:
        """Cherche l'entrée sans lire la valeur. Réservé au clic explicite."""
        name = normalize_provider(provider)
        result: dict[str, Any] = {}

        def read() -> None:
            try:
                with self._lock:
                    _secretstorage, collection = self._ss()
                    for _item in collection.search_items(self._attrs(name)):
                        result["present"] = True
                        return
                    result["present"] = False
            except Exception as exc:  # noqa: BLE001
                result["error"] = exc

        worker = threading.Thread(target=read, name="agenticd-probe", daemon=True)
        worker.start()
        worker.join(8.0)
        if worker.is_alive():
            raise AgenticError(
                "Le trousseau ne répond pas. La recherche de clé n'attend pas le mot de passe du trousseau.",
                code="coffre",
                status=503,
            )
        error = result.get("error")
        if isinstance(error, AgenticError):
            raise error
        if error is not None:
            raise AgenticError(
                "Le trousseau par défaut est indisponible.",
                code="coffre",
                status=503,
            ) from error
        return bool(result.get("present"))


SESSION_PATH = "/org/freedesktop/secrets/collection/session"
LOGIN_PATH = "/org/freedesktop/secrets/collection/login"
LIVE_NOTICE = "Clé gardée jusqu’à l’extinction (session live)"
INSTALLED_NO_LOGIN = (
    "Le trousseau de connexion est absent. "
    "Ouvrez Mots de passe et clés, créez ou déverrouillez le trousseau « login », puis réessayez."
)


def _root_owned_file(path: Path) -> bool:
    """Vrai si le fichier existe, n'est pas un lien, et appartient à root."""
    try:
        if path.is_symlink() or not path.is_file():
            return False
        return path.stat().st_uid == 0
    except OSError:
        return False


def live_session(
    cmdline: str | None = None,
    mounts: str | None = None,
) -> bool:
    """Session live Casper : la clé ne survit pas à l'extinction.

    Les montages ne sont pas un signal : un overlay sur / se falsifie
    dans un espace de noms utilisateur. Seuls la ligne de commande et
    /run/casper-md5check.json, s'il appartient à root, sont retenus.
    """
    del mounts
    if _root_owned_file(Path("/run/casper-md5check.json")):
        return True
    if cmdline is None:
        try:
            cmdline = Path("/proc/cmdline").read_text(encoding="utf-8")
        except OSError:
            cmdline = ""
    words = cmdline.split()
    return "boot=casper" in words or any(word.startswith("BOOT_IMAGE=/casper/") for word in words)


def _collection_path(collection: object) -> str:
    return str(getattr(collection, "collection_path", "") or "").rstrip("/")


def _open_named(secretstorage: object, connection: object, path: str) -> object | None:
    try:
        collection = secretstorage.Collection(connection, path)  # type: ignore[attr-defined]
    except Exception:
        return None
    if collection is None or _collection_path(collection) != path:
        return None
    return collection


def resolve_keyring_collection(secretstorage: object, connection: object) -> tuple[object, str]:
    """Choisit login, sinon session en live. N'ouvre le trousseau que sur action."""
    alias = None
    try:
        alias = secretstorage.get_collection_by_alias(connection, "default")  # type: ignore[attr-defined]
    except Exception:
        alias = None
    path = _collection_path(alias) if alias is not None else ""
    if alias is not None and path and path not in {"/", SESSION_PATH}:
        return alias, ""
    login = _open_named(secretstorage, connection, LOGIN_PATH)
    if login is not None:
        return login, ""
    if live_session():
        session = _open_named(secretstorage, connection, SESSION_PATH)
        if session is None and alias is not None and path == SESSION_PATH:
            session = alias
        if session is not None:
            return session, LIVE_NOTICE
    raise AgenticError(INSTALLED_NO_LOGIN, code="coffre", status=503)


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
