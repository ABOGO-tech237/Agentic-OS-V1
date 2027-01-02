# Icônes et logo d’Agentic Chat. GNU GPL v3.
"""Papirus-Dark quand le thème est présent, sinon le nom d’icône GTK."""

from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402


def icon_image(name: str, size: int = 16) -> Gtk.Image:
    image = Gtk.Image.new_from_icon_name(name)
    image.set_pixel_size(size)
    return image


def icon_button(name: str, tooltip: str, css: str = "icon-btn", size: int = 16) -> Gtk.Button:
    button = Gtk.Button()
    button.add_css_class(css)
    button.set_child(icon_image(name, size))
    button.set_tooltip_text(tooltip)
    button.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
    return button


def logo_path() -> Path | None:
    here = Path(__file__).resolve()
    candidates = [
        Path("/usr/share/agentic-chat/agentic-os-symbole.svg"),
        Path("/usr/share/agentic-welcome/agentic-os-symbole.png"),
        Path("/usr/share/agentic-os/symbole.png"),
        here.parents[3] / "usr/share/agentic-chat/agentic-os-symbole.svg",
    ]
    repo = here
    for _ in range(8):
        repo = repo.parent
        candidates.append(repo / "packaging/agentic-chat/tree/usr/share/agentic-chat/agentic-os-symbole.svg")
        candidates.append(repo / "packaging/agentic-welcome/tree/usr/share/agentic-welcome/agentic-os-symbole.png")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def logo_picture(width: int, height: int) -> Gtk.Widget:
    path = logo_path()
    if path is None:
        fallback = Gtk.Label(label="∞")
        fallback.set_size_request(width, height)
        fallback.set_halign(Gtk.Align.CENTER)
        fallback.set_valign(Gtk.Align.CENTER)
        fallback.set_hexpand(False)
        fallback.set_vexpand(False)
        return fallback
    picture = Gtk.Picture()
    try:
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import Gdk, GdkPixbuf

        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), width, height, True)
        picture.set_paintable(Gdk.Texture.new_for_pixbuf(pixbuf))
    except Exception:
        picture.set_filename(str(path))
    picture.set_can_shrink(True)
    picture.set_content_fit(Gtk.ContentFit.CONTAIN)
    picture.set_size_request(width, height)
    picture.set_halign(Gtk.Align.CENTER)
    picture.set_valign(Gtk.Align.CENTER)
    picture.set_hexpand(False)
    picture.set_vexpand(False)
    picture.set_can_target(False)
    # La taille naturelle du SVG ne doit pas élargir l'écran vide.
    picture.set_overflow(Gtk.Overflow.HIDDEN)
    return picture
