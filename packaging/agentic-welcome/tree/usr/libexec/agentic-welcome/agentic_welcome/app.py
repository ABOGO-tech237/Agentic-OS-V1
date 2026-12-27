# Application GTK de l'assistant de premier démarrage. GNU GPL v3.
"""Ne s'ouvre en autostart que si le marqueur est absent."""

from __future__ import annotations

import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio  # noqa: E402

from . import APP_ID, VERSION
from .client import DaemonClient
from .controller import WelcomeController
from .onboarding import should_autostart
from .theme import apply_braise
from .window import WelcomeWindow


class WelcomeApplication(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.window: WelcomeWindow | None = None
        self.controller = WelcomeController(DaemonClient())
        self.add_main_option(
            "autostart",
            ord("a"),
            0,
            0,
            "Ne s'ouvre que si l'accueil n'est pas terminé",
            None,
        )
        self.add_main_option("version", ord("v"), 0, 0, "Affiche la version", None)

    def do_startup(self) -> None:  # noqa: N802
        Adw.Application.do_startup(self)
        apply_braise()

    def do_activate(self) -> None:  # noqa: N802
        if self.window is None:
            self.window = WelcomeWindow(self, self.controller)
        self.window.present()

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:  # noqa: N802
        options = command_line.get_options_dict()
        if options.contains("version"):
            command_line.print_literal(f"agentic-welcome {VERSION}\n")
            return 0
        if options.contains("autostart") and not should_autostart():
            return 0
        self.activate()
        return 0


def main(argv: list[str] | None = None) -> int:
    app = WelcomeApplication()
    return int(app.run(argv if argv is not None else sys.argv))
