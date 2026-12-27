# Erreurs du client de bureau. GNU GPL v3.
"""Messages déjà rédigés en français."""

from __future__ import annotations


class ChatError(Exception):
    """Erreur montrée dans l'interface, sans secret."""

    def __init__(self, message: str, code: str = "erreur") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def daemon_unreachable() -> ChatError:
    return ChatError(
        "Le daemon agenticd n'est pas joignable. "
        "Vérifiez que le service utilisateur agenticd est démarré.",
        code="daemon",
    )


def network_error() -> ChatError:
    return ChatError(
        "La connexion au daemon a échoué. Réessayez dans un instant.",
        code="reseau",
    )
