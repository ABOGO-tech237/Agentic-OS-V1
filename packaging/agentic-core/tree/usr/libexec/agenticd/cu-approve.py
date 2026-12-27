#!/usr/bin/python3
# Fenêtre de validation Computer Use, hors de portée de l'agent. GNU GPL v3.
"""Lit la demande sur stdin et renvoie la décision avec le secret à usage unique."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agentic_os.cli import api  # noqa: E402


def main() -> int:
    payload = json.loads(sys.stdin.read() or "{}")
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
    except Exception:
        api(
            "POST",
            f"/v1/approvals/{payload.get('id')}",
            {"decision": "deny", "confirm": payload.get("confirm")},
        )
        return 1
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
    dialog.add_button("Autoriser", Gtk.ResponseType.YES)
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
