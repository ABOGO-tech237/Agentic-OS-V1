# Erreurs Agentic Office, en français. GNU GPL v3.
"""Messages destinés à l’utilisateur, sans secret."""

from __future__ import annotations


SETTINGS_HINT = (
    "Ouvrez Agentic Chat, puis Réglages, pour choisir le profil "
    "(api, local ou hybrid) et enregistrer une clé API."
)


class OfficeError(Exception):
    """Erreur montrée dans Docs, Sheets ou Slides."""

    def __init__(self, message: str, code: str = "erreur") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def daemon_unreachable() -> OfficeError:
    return OfficeError(
        "Le daemon agenticd n’est pas joignable. "
        "Vérifiez que le service utilisateur agenticd est démarré. "
        + SETTINGS_HINT,
        code="daemon",
    )


def network_error() -> OfficeError:
    return OfficeError(
        "La connexion au daemon a échoué. Réessayez dans un instant.",
        code="reseau",
    )


def missing_key() -> OfficeError:
    return OfficeError(
        "Aucune clé API n’est enregistrée pour le rôle office. " + SETTINGS_HINT,
        code="cle_absente",
    )


def from_daemon(payload: dict) -> OfficeError:
    code = str(payload.get("code") or "daemon")
    message = str(payload.get("error") or "Erreur du daemon.")
    if code in {"cle_absente", "auth"}:
        if "Agentic Chat" not in message:
            message = message.rstrip(".") + ". " + SETTINGS_HINT
    if code == "daemon" and "agenticd" not in message:
        message = daemon_unreachable().message
    return OfficeError(message, code=code)


def empty_selection(kind: str) -> OfficeError:
    return OfficeError(
        f"Sélectionnez d’abord {kind} avant de lancer cette commande.",
        code="selection",
    )


def empty_prompt() -> OfficeError:
    return OfficeError("La consigne est vide.", code="consigne")
