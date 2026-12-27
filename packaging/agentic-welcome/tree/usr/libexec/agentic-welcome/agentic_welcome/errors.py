# Erreurs de l'assistant de premier démarrage. GNU GPL v3.
"""Messages déjà rédigés en français, sans secret."""

from __future__ import annotations


class WelcomeError(Exception):
    """Erreur montrée dans l'interface, sans secret."""

    def __init__(self, message: str, code: str = "erreur") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def daemon_unreachable() -> WelcomeError:
    return WelcomeError(
        "Le daemon agenticd n'est pas joignable. "
        "Vérifiez que le service utilisateur agenticd est démarré.",
        code="daemon",
    )


def network_error() -> WelcomeError:
    return WelcomeError(
        "La connexion au daemon a échoué. Réessayez dans un instant.",
        code="reseau",
    )
