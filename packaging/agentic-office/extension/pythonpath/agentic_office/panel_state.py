# État visuel du panneau Agentic IA pendant une génération. GNU GPL v3.
"""Couleurs et activation des boutons, indépendantes d'UNO."""

from __future__ import annotations

COLOR_SURFACE = 0x2A2A33
COLOR_MUTED = 0x9A9AA3
COLOR_ACCENT = 0xFF2A35
COLOR_ON_ACCENT = 0x141418


def busy_controls(busy: bool) -> dict[str, int | bool]:
    if busy:
        return {
            "enabled": False,
            "primary_bg": COLOR_SURFACE,
            "primary_fg": COLOR_MUTED,
        }
    return {
        "enabled": True,
        "primary_bg": COLOR_ACCENT,
        "primary_fg": COLOR_ON_ACCENT,
    }
