#!/usr/bin/python3
# Fenêtre de validation Computer Use, hors de portée de l'agent. GNU GPL v3.
"""Lit la demande sur stdin et renvoie la décision avec le secret à usage unique."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agentic_os.cli import api  # noqa: E402

CSS = b"""
window, dialog, messagedialog {
  background-color: #141418;
  color: #ECECF1;
}
.dialog-action-area, .dialog-vbox {
  background-color: #1C1C22;
}
button {
  background-color: #2A2A33;
  color: #ECECF1;
  border: none;
}
button.suggested-action {
  background-color: #FF2A35;
  color: #141418;
  font-weight: bold;
}
button.suggested-action:hover {
  background-color: #FF4550;
  color: #141418;
}
"""


def main() -> int:
    payload = json.loads(sys.stdin.read() or "{}")
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk, Gdk
    except Exception:
        api(
            "POST",
            f"/v1/approvals/{payload.get('id')}",
            {"decision": "deny", "confirm": payload.get("confirm")},
        )
        return 1
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    screen = Gdk.Screen.get_default()
    if screen is not None:
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
    dialog = Gtk.MessageDialog(
        modal=True,
        message_type=Gtk.MessageType.QUESTION,
        buttons=Gtk.ButtonsType.NONE,
        text="Computer Use demande une validation",
    )
    dialog.format_secondary_text(
        f"{payload.get('action') or 'Action'}\n{payload.get('detail') or ''}"
    )
    dialog.add_button("Refuser", Gtk.ResponseType.NO)
    allow = dialog.add_button("Autoriser", Gtk.ResponseType.YES)
    allow.get_style_context().add_class("suggested-action")
    dialog.set_keep_above(True)
    response = dialog.run()
    dialog.destroy()
    decision = "allow" if response == Gtk.ResponseType.YES else "deny"
    api(
        "POST",
        f"/v1/approvals/{payload.get('id')}",
        {"decision": decision, "confirm": payload.get("confirm")},
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
