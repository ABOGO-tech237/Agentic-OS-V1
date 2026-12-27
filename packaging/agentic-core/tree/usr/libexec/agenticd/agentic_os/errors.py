# Messages d'erreur en français. GNU GPL v3.
"""Erreurs destinées à l'utilisateur, sans secret."""

from __future__ import annotations


class AgenticError(Exception):
    """Erreur montrée au client, déjà rédigée en français."""

    def __init__(self, message: str, code: str = "erreur", status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


def auth_error(provider: str) -> AgenticError:
    return AgenticError(
        f"Authentification refusée pour le fournisseur {provider}. "
        "Vérifiez la clé API dans le coffre-fort (agentic-secret).",
        code="auth",
        status=401,
    )


def quota_error(provider: str) -> AgenticError:
    return AgenticError(
        f"Quota dépassé pour le fournisseur {provider}. "
        "Réessayez plus tard ou changez de fournisseur.",
        code="quota",
        status=429,
    )


def network_error(provider: str) -> AgenticError:
    return AgenticError(
        f"Réseau indisponible pour le fournisseur {provider}. "
        "Vérifiez la connexion, ou passez au profil local.",
        code="reseau",
        status=503,
    )


def timeout_error(provider: str) -> AgenticError:
    if provider == "local":
        message = (
            "Le modèle local a dépassé le délai imparti. "
            "Sur processeur seul, une réponse peut prendre plusieurs minutes. "
            "Réessayez avec une consigne plus courte."
        )
    else:
        message = (
            f"Le fournisseur {provider} a dépassé le délai imparti. "
            "Réessayez dans un instant."
        )
    return AgenticError(message, code="delai", status=504)


def unavailable_error(provider: str) -> AgenticError:
    return AgenticError(
        f"Le fournisseur {provider} est temporairement indisponible.",
        code="indisponible",
        status=502,
    )


def missing_key_error(provider: str) -> AgenticError:
    return AgenticError(
        f"Aucune clé API n'est enregistrée pour le fournisseur {provider}. "
        "Enregistrez-la avec agentic-secret set.",
        code="cle_absente",
        status=401,
    )


def all_failed_error(role: str, details: list[str]) -> AgenticError:
    joined = " ".join(details) if details else "Aucun fournisseur n'a répondu."
    return AgenticError(
        f"Aucun fournisseur n'a pu traiter le rôle {role}. {joined}",
        code="routage",
        status=502,
    )
