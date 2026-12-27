# Marqueur de premier démarrage. GNU GPL v3.
"""Le fichier ~/.config/agentic-os/onboarding-done n'est écrit qu'à la fin."""

from __future__ import annotations

import os
from pathlib import Path

MARKER_NAME = "onboarding-done"


def config_dir() -> Path:
    env = os.environ.get("AGENTIC_WELCOME_CONFIG")
    if env:
        return Path(env)
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "agentic-os"


def marker_path() -> Path:
    return config_dir() / MARKER_NAME


def is_done() -> bool:
    return marker_path().is_file()


def mark_done(profile: str) -> Path:
    path = marker_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"profile={profile}\n", encoding="utf-8")
    path.chmod(0o600)
    return path


def should_autostart() -> bool:
    return not is_done()
