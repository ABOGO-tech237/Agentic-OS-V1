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
    "ctrl+alt+t",
    "alt+f2",
    "super+t",
    "super+d",
    "alt+tab",
    "alt+f3",
    *(f"ctrl+alt+f{n}" for n in range(1, 13)),
}
PASTE_KEYS = {
    "ctrl+v",
    "ctrl+shift+v",
    "shift+insert",
    "ctrl+shift+insert",
    "ctrl+c",
    "ctrl+x",
    "ctrl+insert",
}
MOD_ORDER = ("ctrl", "alt", "shift", "super")
MOD_ALIASES = {
    "control": "ctrl",
    "ctrl": "ctrl",
    "control_l": "ctrl",
    "control_r": "ctrl",
    "ctrl_l": "ctrl",
    "ctrl_r": "ctrl",
    "alt": "alt",
    "alt_l": "alt",
    "alt_r": "alt",
    "shift": "shift",
    "shift_l": "shift",
    "shift_r": "shift",
    "super": "super",
    "super_l": "super",
    "super_r": "super",
    "meta": "super",
}
MOD_X11 = {
    "ctrl": "Control_L",
    "alt": "Alt_L",
    "shift": "Shift_L",
    "super": "Super_L",
}
KEY_ALIASES = {
    "return": "Return",
    "enter": "Return",
    "tab": "Tab",
    "escape": "Escape",
    "esc": "Escape",
    "delete": "Delete",
    "del": "Delete",
    "backspace": "BackSpace",
    "insert": "Insert",
    "home": "Home",
    "end": "End",
    "prior": "Prior",
    "page_up": "Prior",
    "pageup": "Prior",
    "next": "Next",
    "page_down": "Next",
    "pagedown": "Next",
    "left": "Left",
    "right": "Right",
    "up": "Up",
    "down": "Down",
    "space": "space",
    "plus": "plus",
    "minus": "minus",
}
for _n in range(1, 13):
    KEY_ALIASES[f"f{_n}"] = f"F{_n}"
ALLOWED_FIELDS = {
    "type",
    "x",
    "y",
    "x1",
    "y1",
    "x2",
    "y2",
    "text",
    "keys",
    "title",
    "name",
    "window_id",
    "direction",
    "amount",
    "summary",
}
SENSITIVE_WINDOW_RE = re.compile(
    r"(?i)(terminal|xfce4-terminal|xterm|konsole|keepass|bitwarden|seahorse|"
    r"mots de passe|password|polkit|pkexec|authentification|authentication|"
    r"synaptic|gparted|users-admin|software-properties|"
    r"xfce4-appfinder|appfinder|whisker|exécuter|executer|run dialog|run command|"
    r"liste des applications|application finder|run program)"
)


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


def canonical_shortcut(raw: str) -> str:
    parts = [part.strip().lower() for part in str(raw or "").replace(" ", "").split("+") if part.strip()]
    mods: list[str] = []
    keys: list[str] = []
    for part in parts:
        alias = MOD_ALIASES.get(part)
        if alias:
            if alias not in mods:
                mods.append(alias)
        elif part in KEY_ALIASES:
            mapped = KEY_ALIASES[part]
            keys.append("backspace" if mapped == "BackSpace" else mapped.lower())
        else:
            keys.append(part)
    ordered = [mod for mod in MOD_ORDER if mod in mods]
    return "+".join(ordered + keys)


def x11_shortcut(raw: str) -> str:
    """Convertit un raccourci vers les keysyms X reconnus par xdotool."""
    parts = [part.strip() for part in str(raw or "").replace(" ", "").split("+") if part.strip()]
    if not parts:
        raise AgenticError("Aucun raccourci n'est indiqué.", code="action")
    mods: list[str] = []
    keys: list[str] = []
    for part in parts:
        lowered = part.lower()
        alias = MOD_ALIASES.get(lowered)
        if alias:
            xmod = MOD_X11[alias]
            if xmod not in mods:
                mods.append(xmod)
            continue
        if lowered in KEY_ALIASES:
            keys.append(KEY_ALIASES[lowered])
            continue
        if len(part) == 1 and (part.isalnum() or part in {"+", "-", ".", ",", "/"}):
            keys.append(part.lower() if part.isalpha() else part)
            continue
        raise AgenticError(f"Touche inconnue : {part}.", code="action")
    if not keys:
        raise AgenticError("Raccourci incomplet.", code="action")
    ordered_mods = [MOD_X11[mod] for mod in MOD_ORDER if MOD_X11[mod] in mods]
    return "+".join(ordered_mods + keys)


def normalize_action(action: dict[str, Any]) -> dict[str, Any]:
    """Garde uniquement les champs autorisés et convertit le raccourci en keysyms X."""
    clean = {key: action[key] for key in ALLOWED_FIELDS if key in action}
    kind = str(clean.get("type") or action.get("type") or "").strip()
    raw_keys = action.get("keys") or action.get("key") or clean.get("keys") or ""
    if kind == "key" and raw_keys:
        clean["keys"] = x11_shortcut(str(raw_keys))
    elif kind != "key":
        clean.pop("keys", None)
    clean.pop("key", None)
    clean["type"] = kind
    return clean


def action_blob(action: dict[str, Any]) -> str:
    parts = [
        str(action.get("type") or ""),
        str(action.get("text") or ""),
        str(action.get("keys") or action.get("key") or ""),
        str(action.get("title") or ""),
        str(action.get("detail") or ""),
        str(action.get("command") or ""),
    ]
    return " ".join(parts)


def classify(
    action: dict[str, Any],
    password_target: bool = False,
    sensitive_context: bool = False,
) -> str:
    kind = str(action.get("type") or "")
    blob = action_blob(action)
    raw_keys = str(action.get("keys") or action.get("key") or "")
    keys = canonical_shortcut(raw_keys)
    if raw_keys:
        try:
            keys = canonical_shortcut(x11_shortcut(raw_keys))
        except AgenticError:
            keys = canonical_shortcut(raw_keys)
    if kind in READ_ONLY:
        return "read"
    if DESTRUCTIVE_RE.search(blob) or keys in SYSTEM_KEYS:
        return "destructive"
    typed = str(action.get("text") or "")
    if sensitive_context and (
        keys == "return" or "\n" in typed or "\r" in typed
    ):
        return "sensitive"
    if password_target or sensitive_context or kind in SENSITIVE or keys in PASTE_KEYS:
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
        sensitive_context: bool = False,
    ) -> dict[str, Any]:
        kind = str(action.get("type") or "")
        risk = classify(
            action,
            password_target=password_target,
            sensitive_context=sensitive_context,
        )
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
