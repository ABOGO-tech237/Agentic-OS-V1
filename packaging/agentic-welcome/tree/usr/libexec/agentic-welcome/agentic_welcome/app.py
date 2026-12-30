# Application GTK de l'assistant de premier démarrage. GNU GPL v3.
"""Ne s’ouvre en autostart que si le marqueur est absent."""

from __future__ import annotations

import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio  # noqa: E402

from . import APP_ID, VERSION
from .client import DaemonClient
from .controller import WelcomeController
from .onboarding import modal_dialog_open, should_autostart
from .theme import apply_braise
from .ui_idle import limit_continuous_animation
from .window import WelcomeWindow


class WelcomeApplication(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.window: WelcomeWindow | None = None
        self.controller = WelcomeController(DaemonClient())
        self._autostart = False
        self.add_main_option(
            "autostart",
            ord("a"),
            0,
            0,
            "Ne s’ouvre que si l’accueil n’est pas terminé",
            None,
        )
        self.add_main_option("version", ord("v"), 0, 0, "Affiche la version", None)

    def do_startup(self) -> None:  # noqa: N802
        Adw.Application.do_startup(self)
        apply_braise()
        limit_continuous_animation()

    def do_activate(self) -> None:  # noqa: N802
        if self._autostart and not should_autostart():
            return
        if self.window is None:
            self.window = WelcomeWindow(self, self.controller)
        # Une boîte modale déjà ouverte garde le focus. Le minuteur
        # revient toutes les 400 ms tant que la modale est ouverte.
        if self._autostart and modal_dialog_open():
            if not getattr(self, "_modal_wait", False):
                self._modal_wait = True
                self._modal_tries = 0
                from gi.repository import GLib

                GLib.timeout_add(400, self._present_after_modal)
            return
        self.window.present()

    def _present_after_modal(self) -> bool:
        if self.window is None:
            self._modal_wait = False
            return False
        self._modal_tries = getattr(self, "_modal_tries", 0) + 1
        # 300 essais de 400 ms : 120 s au plus, puis l'accueil s'affiche.
        if modal_dialog_open() and self._modal_tries < 300:
            return True
        self._modal_wait = False
        if modal_dialog_open():
            # Après 120 s, la modale garde le focus. L'accueil s'affiche
            # sans le demander.
            self.window.set_focus_on_map(False)
            self.window.set_visible(True)
            return False
        self.window.set_focus_on_map(True)
        self.window.present()
        return False

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:  # noqa: N802
        options = command_line.get_options_dict()
        arguments = list(command_line.get_arguments())
        if options.contains("version"):
            command_line.print_literal(f"agentic-welcome {VERSION}\n")
            return 0
        self._autostart = options.contains("autostart") or "--autostart" in arguments
        if self._autostart and not should_autostart():
            return 0
        self.activate()
        return 0


def main(argv: list[str] | None = None) -> int:
    app = WelcomeApplication()
    return int(app.run(argv if argv is not None else sys.argv))
