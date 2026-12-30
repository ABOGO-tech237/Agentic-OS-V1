# Application GTK unique, avec bascule Super+Espace. GNU GPL v3.
"""Point d’entrée graphique d’Agentic Chat."""

from __future__ import annotations

import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio  # noqa: E402

from .trace import trace

trace("Gtk init")

from . import APP_ID, VERSION
from .client import DaemonClient
from .controllers import ConversationController, SettingsController
from .theme import apply_braise
from .ui_idle import limit_continuous_animation, ui_invoke
from .window import ChatWindow


class ChatApplication(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.window: ChatWindow | None = None
        self.client = DaemonClient()
        self.conversations = ConversationController(self.client)
        self.settings = SettingsController(self.client)
        self.add_main_option(
            "toggle",
            ord("t"),
            0,
            0,
            "Affiche ou masque la fenêtre",
            None,
        )
        self.add_main_option(
            "version",
            ord("v"),
            0,
            0,
            "Affiche la version",
            None,
        )

    def do_startup(self) -> None:  # noqa: N802
        Adw.Application.do_startup(self)
        apply_braise()
        limit_continuous_animation()

    def do_activate(self) -> None:  # noqa: N802
        if self.window is None:
            self.window = ChatWindow(self, self.conversations, self.settings)
            trace("construction")
        self.window.present()
        trace("present")
        from gi.repository import GLib

        def after_build() -> bool:
            self.window._finish_build()
            self.window.refresh_all()
            return False

        ui_invoke(after_build)

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:  # noqa: N802
        options = command_line.get_options_dict()
        if options.contains("version"):
            command_line.print_literal(f"agentic-chat {VERSION}\n")
            return 0
        if options.contains("toggle") and self.window is not None:
            self.window.toggle_visible()
            return 0
        self.activate()
        return 0


def main(argv: list[str] | None = None) -> int:
    app = ChatApplication()
    return int(app.run(argv if argv is not None else sys.argv))
