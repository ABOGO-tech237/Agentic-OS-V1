# Application du thème Braise. GNU GPL v3.
"""Charge la feuille CSS du paquet, sans Libadwaita."""

from __future__ import annotations

from pathlib import Path

_CSS_PATH: Path | None = None
_CSS_LOOKED_UP = False
_CSS_PROVIDER = None


def css_path() -> Path | None:
    global _CSS_PATH, _CSS_LOOKED_UP
    if _CSS_LOOKED_UP:
        return _CSS_PATH
    env = Path(__file__).resolve()
    extra = [
        env.parents[3] / "usr/share/agentic-chat/braise.css",
        Path("/usr/share/agentic-chat/braise.css"),
    ]
    repo = env
    for _ in range(8):
        repo = repo.parent
        extra.append(repo / "packaging/agentic-chat/tree/usr/share/agentic-chat/braise.css")
    for candidate in extra:
        if candidate.is_file():
            _CSS_PATH = candidate
            break
    _CSS_LOOKED_UP = True
    return _CSS_PATH


def apply_braise(display=None) -> None:
    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import Gdk, Gtk

    settings = Gtk.Settings.get_default()
    if settings is not None:
        settings.set_property("gtk-application-prefer-dark-theme", True)
        settings.set_property("gtk-font-name", "Inter 10")
    path = css_path()
    if path is None:
        return
    global _CSS_PROVIDER
    if _CSS_PROVIDER is None:
        _CSS_PROVIDER = Gtk.CssProvider()
        _CSS_PROVIDER.load_from_path(str(path))
    target = display or Gdk.Display.get_default()
    if target is None:
        return
    Gtk.StyleContext.add_provider_for_display(
        target,
        _CSS_PROVIDER,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )
