#!/usr/bin/python3
# Cadre Braise pendant le Computer Use. GNU GPL v3.
"""Bandeau discret, fermé dès que le fichier d'état disparaît."""

from __future__ import annotations

import os
import sys
from pathlib import Path

FLAG_CANDIDATES = []


def flag_path() -> Path:
    env = os.environ.get("AGENTICD_RUNTIME_DIR") or os.environ.get("XDG_RUNTIME_DIR")
    if env:
        return Path(env) / "agenticd-cu.active"
    return Path(f"/run/user/{os.getuid()}") / "agenticd-cu.active"


def main() -> int:
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk, GLib, Gdk
    except Exception:
        return 0

    flag = flag_path()
    if not Gtk.init_check():
        return 0

    win = Gtk.Window(title="Agentic OS — contrôle de l'écran")
    win.set_decorated(False)
    win.set_default_size(420, 36)
    try:
        win.set_focusable(False)
    except Exception:
        pass
    css = Gtk.CssProvider()
    css.load_from_data(
        b"""
        window { background-color: #141418; }
        .braise-bar {
          background-color: #1C1C22;
          color: #ececf1;
          border: 2px solid #FF2A35;
          padding: 6px 12px;
          font-weight: 700;
        }
        """
    )
    display = Gdk.Display.get_default()
    if display is not None:
        Gtk.StyleContext.add_provider_for_display(
            display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
    label = Gtk.Label(label="Agent en contrôle de l'écran  ·  Ctrl+Alt+Esc pour arrêter")
    label.add_css_class("braise-bar")
    win.set_child(label)

    def tick() -> bool:
        if not flag.is_file():
            win.close()
            loop.quit()
            return False
        return True

    loop = GLib.MainLoop()
    win.connect("close-request", lambda *_: loop.quit() or False)
    win.present()
    GLib.timeout_add(120, tick)
    try:
        loop.run()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
