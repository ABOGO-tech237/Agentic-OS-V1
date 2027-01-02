# Profils d'exécution api / local / hybrid. GNU GPL v3.
"""Démarre ou arrête emperor-ia-server selon le profil."""

from __future__ import annotations

import os
import subprocess
from typing import Protocol

from .errors import AgenticError
from .store import Store

PROFILES = ("api", "local", "hybrid")
LOCAL_UNIT = "emperor-ia-server.service"


class ServiceController(Protocol):
    def start_local(self) -> None: ...
    def stop_local(self) -> None: ...
    def local_active(self) -> bool: ...
    def local_enabled(self) -> bool: ...


class SystemdUserController:
    def _run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["systemctl", "--user", *args],
            check=False,
            capture_output=True,
            text=True,
            env={**os.environ, "LC_ALL": "C", "LANGUAGE": ""},
        )

    def start_local(self) -> None:
        self._run(["enable", LOCAL_UNIT])
        result = self._run(["start", "--no-block", LOCAL_UNIT])
        if result.returncode != 0:
            raise AgenticError(
                "Impossible de démarrer le modèle local (emperor-ia-server).",
                code="profil",
                status=503,
            )

    def stop_local(self) -> None:
        result = self._run(["stop", LOCAL_UNIT])
        if result.returncode != 0:
            # Un service déjà arrêté n'est pas une erreur bloquante.
            active = self._run(["is-active", LOCAL_UNIT])
            if active.stdout.strip() == "active":
                raise AgenticError(
                    "Impossible d'arrêter le modèle local (emperor-ia-server).",
                    code="profil",
                    status=503,
                )
        # Désactive le démarrage automatique pour libérer la RAM au prochain login.
        self._run(["disable", LOCAL_UNIT])

    def local_active(self) -> bool:
        result = self._run(["is-active", LOCAL_UNIT])
        return result.stdout.strip() == "active"

    def local_enabled(self) -> bool:
        result = self._run(["is-enabled", LOCAL_UNIT])
        return result.stdout.strip() in {"enabled", "enabled-runtime", "static", "indirect"}


class MemoryServiceController:
    """Contrôleur injectable pour les tests, sans systemd."""

    def __init__(self, active: bool = True) -> None:
        self.active = active
        self.enabled = active
        self.starts = 0
        self.stops = 0

    def start_local(self) -> None:
        self.enabled = True
        self.active = True
        self.starts += 1

    def stop_local(self) -> None:
        self.active = False
        self.enabled = False
        self.stops += 1

    def local_active(self) -> bool:
        return self.active

    def local_enabled(self) -> bool:
        return self.enabled


def open_controller() -> ServiceController:
    if os.environ.get("AGENTICD_SYSTEMD", "1") == "0":
        return MemoryServiceController(active=True)
    return SystemdUserController()


class ProfileManager:
    def __init__(self, store: Store, controller: ServiceController, default: str) -> None:
        self.store = store
        self.controller = controller
        saved = store.get_meta("profile", default) or default
        if saved not in PROFILES:
            saved = default
        self.profile = saved

    def apply(self, profile: str | None = None) -> str:
        chosen = profile or self.profile
        if chosen not in PROFILES:
            raise AgenticError(
                f"Profil inconnu : {chosen}. Profils admis : api, local, hybrid.",
                code="profil",
            )
        already = chosen == self.profile
        if chosen == "api":
            if not (already and not self.controller.local_active()):
                self.controller.stop_local()
        elif not (already and self.controller.local_active()):
            self.controller.start_local()
        self.profile = chosen
        self.store.set_meta("profile", chosen)
        return chosen

    def status(self) -> dict[str, object]:
        enabled = True
        checker = getattr(self.controller, "local_enabled", None)
        if callable(checker):
            enabled = bool(checker())
        return {
            "profile": self.profile,
            "local_server": "active" if self.controller.local_active() else "inactive",
            "local_enabled": enabled,
        }
