# Remise des résultats de threads vers la boucle GTK. GNU GPL v3.
"""Un résultat de thread passe en PRIORITY_DEFAULT, jamais en DEFAULT_IDLE."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402


def ui_invoke(callback: Callable[..., Any], *args: Any) -> None:
    """Planifie callback en PRIORITY_DEFAULT, avant le redessin idle."""

    def run() -> bool:
        callback(*args)
        return False

    # idle_add met toujours la source en file. invoke_full peut exécuter
    # le rappel sur le thread appelant si le contexte n'a pas de propriétaire,
    # et l'interface se met alors à jour hors du thread principal.
    GLib.idle_add(run, priority=GLib.PRIORITY_DEFAULT)


def software_rendering() -> bool:
    renderer = (os.environ.get("GSK_RENDERER") or "").strip().lower()
    if renderer == "cairo":
        return True
    if (os.environ.get("LIBGL_ALWAYS_SOFTWARE") or "").strip() == "1":
        return True
    if (os.environ.get("GALLIUM_DRIVER") or "").strip().lower() == "llvmpipe":
        return True
    return False


def animations_allowed() -> bool:
    if software_rendering():
        return False
    settings = Gtk.Settings.get_default()
    if settings is None:
        return True
    try:
        return bool(settings.get_property("gtk-enable-animations"))
    except Exception:  # noqa: BLE001
        return True


def limit_continuous_animation() -> None:
    """Coupe les animations continues quand le rendu logiciel les rend trop chères."""
    if animations_allowed():
        return
    settings = Gtk.Settings.get_default()
    if settings is not None:
        settings.set_property("gtk-enable-animations", False)
