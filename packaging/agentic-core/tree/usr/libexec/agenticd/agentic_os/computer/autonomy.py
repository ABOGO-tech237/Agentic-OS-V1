# Contrôle des trois niveaux d'autonomie. GNU GPL v3.
"""observation, assiste, autonome_borne et garde-fous."""

from __future__ import annotations

import re
from typing import Any

from ..errors import AgenticError

AUTONOMY_LEVELS = ("observation", "assiste", "autonome_borne")
DEFAULT_AUTONOMY = "assiste"
DEFAULT_MAX_STEPS = 12

READ_ONLY = {"observe", "screenshot", "wait", "done", "explain"}
SAFE = {"click", "double_click", "move", "scroll", "type", "key", "focus_window"}
SENSITIVE = {"right_click", "drag", "clipboard_read", "clipboard_write"}

DESTRUCTIVE_RE = re.compile(
    r"(?i)("
    r"\brm\s+-rf\b|\bmkfs\b|\bdd\s+if=|\bshutdown\b|\breboot\b|\bpoweroff\b|"
    r"\bsudo\b|\bpkexec\b|\bapt(-get)?\s+(remove|purge|install)\b|"
    r"\buserdel\b|\bchmod\s+777\b|>\s*/dev/sd|:\(\)\s*\{|"
    r"\bformat\b|\bdelete\b|\bsupprimer\b|\beffacer\b"
    r")"
)

SYSTEM_KEYS = {
    "ctrl+alt+delete",
    "ctrl+alt+backspace",
    "super+l",
    "alt+f4",
}


def normalize_autonomy(value: str | None) -> str:
    raw = (value or DEFAULT_AUTONOMY).strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "assisté": "assiste",
        "assistee": "assiste",
        "assisted": "assiste",
        "autonome": "autonome_borne",
        "bounded": "autonome_borne",
        "observe": "observation",
        "readonly": "observation",
        "lecture": "observation",
    }
    raw = aliases.get(raw, raw)
    if raw not in AUTONOMY_LEVELS:
        raise AgenticError(
            "Niveau d'autonomie inconnu. Choisissez observation, assiste ou autonome_borne.",
            code="autonomie",
        )
    return raw


def action_blob(action: dict[str, Any]) -> str:
    parts = [
        str(action.get("type") or ""),
        str(action.get("text") or ""),
        str(action.get("keys") or ""),
        str(action.get("title") or ""),
        str(action.get("detail") or ""),
        str(action.get("command") or ""),
    ]
    return " ".join(parts)


def classify(action: dict[str, Any], password_target: bool = False) -> str:
    kind = str(action.get("type") or "")
    blob = action_blob(action)
    keys = str(action.get("keys") or "").lower().replace(" ", "")
    if kind in READ_ONLY:
        return "read"
    if DESTRUCTIVE_RE.search(blob) or keys in SYSTEM_KEYS:
        return "destructive"
    if password_target or kind in SENSITIVE:
        return "sensitive"
    if kind in SAFE:
        return "safe"
    return "sensitive"


class AutonomyController:
    def __init__(
        self,
        level: str = DEFAULT_AUTONOMY,
        max_steps: int = DEFAULT_MAX_STEPS,
    ) -> None:
        self.level = normalize_autonomy(level)
        self.max_steps = max(1, min(40, int(max_steps)))

    def set_level(self, level: str) -> str:
        self.level = normalize_autonomy(level)
        return self.level

    def decide(
        self,
        action: dict[str, Any],
        step: int,
        password_target: bool = False,
    ) -> dict[str, Any]:
        kind = str(action.get("type") or "")
        risk = classify(action, password_target=password_target)
        if step > self.max_steps:
            return {
                "allow": False,
                "execute": False,
                "approval": False,
                "reason": f"Plafond de {self.max_steps} étapes atteint.",
                "risk": risk,
            }
        if kind in READ_ONLY or risk == "read":
            return {
                "allow": True,
                "execute": kind not in {"done", "explain"},
                "approval": False,
                "reason": "observation",
                "risk": risk,
            }
        if self.level == "observation":
            return {
                "allow": False,
                "execute": False,
                "approval": False,
                "reason": "Le mode observation n'exécute aucune action.",
                "risk": risk,
            }
        if risk == "destructive":
            if self.level == "autonome_borne":
                return {
                    "allow": False,
                    "execute": False,
                    "approval": False,
                    "reason": "Action destructrice ou système bloquée par les garde-fous.",
                    "risk": risk,
                }
            return {
                "allow": True,
                "execute": False,
                "approval": True,
                "reason": "Action destructrice : validation requise.",
                "risk": risk,
            }
        if risk == "sensitive" and self.level in {"assiste", "autonome_borne"}:
            return {
                "allow": True,
                "execute": False,
                "approval": True,
                "reason": "Action sensible : validation requise.",
                "risk": risk,
            }
        return {
            "allow": True,
            "execute": True,
            "approval": False,
            "reason": "autorisé",
            "risk": risk,
        }
