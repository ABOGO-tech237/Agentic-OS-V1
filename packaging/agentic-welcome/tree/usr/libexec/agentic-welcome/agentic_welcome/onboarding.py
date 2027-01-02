# Marqueur de premier démarrage. GNU GPL v3.
"""Le fichier ~/.config/agentic-os/onboarding-done n’est écrit qu’à la fin."""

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


def modal_dialog_open() -> bool:
    """Vrai si une boîte de dialogue ou une fenêtre modale est visible."""
    import shutil
    import subprocess

    if not shutil.which("xprop"):
        return False
    try:
        root = subprocess.run(
            ["xprop", "-root", "_NET_CLIENT_LIST"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
            env={**os.environ, "LC_ALL": "C", "LANGUAGE": ""},
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    ids = []
    if "#" in (root.stdout or ""):
        ids = [part.strip() for part in root.stdout.split("#", 1)[1].split(",") if part.strip()]
    for wid in ids:
        try:
            info = subprocess.run(
                ["xprop", "-id", wid, "_NET_WM_WINDOW_TYPE", "_NET_WM_STATE"],
                check=False,
                capture_output=True,
                text=True,
                timeout=2,
                env={**os.environ, "LC_ALL": "C", "LANGUAGE": ""},
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        text = info.stdout or ""
        if "_NET_WM_WINDOW_TYPE_DIALOG" in text or "_NET_WM_STATE_MODAL" in text:
            return True
    return False
