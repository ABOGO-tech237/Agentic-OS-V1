#!/usr/bin/python3
# Cadre Braise pendant le Computer Use. GNU GPL v3.
"""Bandeau discret, fermé dès que le fichier d'état disparaît."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def flag_path() -> Path:
    env = os.environ.get("AGENTICD_RUNTIME_DIR") or os.environ.get("XDG_RUNTIME_DIR")
    if env:
        return Path(env) / "agenticd-cu.active"
    return Path(f"/run/user/{os.getuid()}") / "agenticd-cu.active"


def main() -> int:
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk, GLib, Gdk
    except Exception:
        return 0

    flag = flag_path()
    if not Gtk.init_check():
        return 0

    win = Gtk.Window(title="Agentic OS — contrôle de l'écran")
    win.set_decorated(False)
    win.set_default_size(460, 40)
    win.set_keep_above(True)
    win.set_skip_taskbar_hint(True)
    win.set_skip_pager_hint(True)
    win.set_accept_focus(False)
    win.set_focus_on_map(False)
    win.set_type_hint(Gdk.WindowTypeHint.NOTIFICATION)
    win.set_resizable(False)

    css = Gtk.CssProvider()
    css.load_from_data(
        b"""
        window { background-color: #141418; }
        .braise-bar {
          background-color: #1C1C22;
          color: #ececf1;
          border: 2px solid #FF2A35;
          border-radius: 8px;
          padding: 6px 12px;
          font-weight: 700;
        }
        """
    )
    screen = Gdk.Screen.get_default()
    if screen is not None:
        Gtk.StyleContext.add_provider_for_screen(
            screen, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
    label = Gtk.Label(label="Agent en contrôle de l'écran  ·  Ctrl+Alt+Échap pour arrêter")
    label.get_style_context().add_class("braise-bar")
    win.add(label)

    def place() -> None:
        display_w = 1920
        origin_x = 0
        origin_y = 0
        display = Gdk.Display.get_default()
        monitor = None
        if display is not None:
            monitor = display.get_primary_monitor()
            if monitor is None and display.get_n_monitors() > 0:
                monitor = display.get_monitor(0)
        if monitor is not None:
            geo = monitor.get_geometry()
            origin_x = int(geo.x)
            origin_y = int(geo.y)
            display_w = int(geo.width or 1920)
        elif screen is not None:
            display_w = int(screen.get_width() or 1920)
        width, height = win.get_size()
        if width < 100:
            width = 460
        x = origin_x + max(0, (display_w - width) // 2)
        y = origin_y + 40
        win.move(x, y)

    def tick() -> bool:
        if not flag.is_file():
            win.close()
            Gtk.main_quit()
            return False
        win.set_keep_above(True)
        place()
        return True

    win.connect("destroy", lambda *_: Gtk.main_quit())
    win.show_all()
    place()
    GLib.timeout_add(120, tick)
    try:
        Gtk.main()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
