#!/usr/bin/env python3
# Un résultat de thread doit arriver malgré une animation continue. GNU GPL v3.
"""Vérifie ui_invoke sous un spinner qui redessine sans arrêt."""

from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHAT = REPO / "packaging/agentic-chat/tree/usr/libexec/agentic-chat"
sys.path.insert(0, str(CHAT))


class UiInvokeTests(unittest.TestCase):
    def test_thread_result_arrives_under_200ms_during_animation(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import GLib, Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check():
            self.skipTest("affichage GTK indisponible")
        from agentic_chat.ui_idle import ui_invoke

        win = Gtk.Window()
        spinner = Gtk.Spinner()
        spinner.start()
        # Le spinner reste animé pendant la remise, comme pendant la sonde.
        win.set_child(spinner)
        win.present()
        arrived = threading.Event()
        started = time.monotonic()

        def worker() -> None:
            ui_invoke(arrived.set)

        threading.Thread(target=worker, daemon=True).start()
        deadline = started + 0.2
        context = GLib.MainContext.default()
        while time.monotonic() < deadline and not arrived.is_set():
            context.iteration(False)
            time.sleep(0.005)
        elapsed = time.monotonic() - started
        spinner.stop()
        win.destroy()
        self.assertTrue(arrived.is_set(), "le résultat du thread n'est pas arrivé")
        self.assertLess(elapsed, 0.2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
