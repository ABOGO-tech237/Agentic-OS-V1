#!/usr/bin/env python3
# Capture Xvfb de l'écran de premier démarrage. GNU GPL v3.
"""Affiche l'assistant puis écrit une capture PNG."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WELCOME = REPO / "packaging/agentic-welcome/tree/usr/libexec/agentic-welcome"
sys.path.insert(0, str(WELCOME))


class FakeClient:
    def health(self):
        return {"ok": True}

    def get_profile(self):
        return {"ok": True, "profile": "local", "local_server": "active"}

    def set_profile(self, profile: str):
        return {"ok": True, "profile": profile}

    def catalog(self):
        return {"ok": True}

    def set_role(self, role: str, provider: str, model: str):
        return {"ok": True}

    def set_provider(self, provider: str, base_url: str = "", model: str = ""):
        return {"ok": True}

    def secret_status(self, provider: str):
        return {"ok": True, "present": False}

    def secret_set(self, provider: str, key: str):
        return {"ok": True, "present": True}

    def secret_probe(self, provider: str):
        return {"ok": True, "verified": True, "reachable": True}


def main() -> int:
    dest = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/agentic-welcome.png")
    dest.parent.mkdir(parents=True, exist_ok=True)
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, GLib, Gtk

    if not Gtk.init_check():
        print("affichage GTK indisponible", file=sys.stderr)
        return 1
    Adw.init()
    from agentic_welcome.controller import WelcomeController
    from agentic_welcome.theme import apply_braise
    from agentic_welcome.window import WelcomeWindow

    apply_braise()
    app = Adw.Application(application_id="org.agentic.Welcome.Capture")
    app.register(None)
    win = WelcomeWindow(app, WelcomeController(FakeClient()))
    win.show_page("profil")
    win.present()
    context = GLib.MainContext.default()
    deadline = time.time() + 1.5
    while time.time() < deadline:
        while context.pending():
            context.iteration(False)
        time.sleep(0.05)
    # Laisse le compositeur Xvfb peindre la fenêtre.
    time.sleep(0.4)
    import subprocess

    if subprocess.call(["scrot", "-o", str(dest)]) != 0:
        print("scrot a échoué", file=sys.stderr)
        return 1
    win.destroy()
    print(dest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
