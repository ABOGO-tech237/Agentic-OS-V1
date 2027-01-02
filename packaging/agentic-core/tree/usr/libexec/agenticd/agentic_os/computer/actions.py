# Actions X11 standardisées. GNU GPL v3.
"""Clics, saisie UTF-8, raccourcis, fenêtres et presse-papiers contrôlé."""

from __future__ import annotations

import os
import re
import shutil
from typing import Any

from ..errors import AgenticError
from .runner import CommandRunner

ALLOWED_ACTIONS = {
    "click",
    "double_click",
    "right_click",
    "move",
    "drag",
    "scroll",
    "type",
    "key",
    "focus_window",
    "clipboard_read",
    "clipboard_write",
    "observe",
    "screenshot",
    "wait",
    "done",
}

CLIPBOARD_MAX = 4000


def _need(tool: str) -> None:
    if os.environ.get("AGENTICD_COMPUTER") == "mock":
        return
    if not shutil.which(tool):
        raise AgenticError(
            f"L'outil {tool} n'est pas installé.",
            code="outil",
            status=503,
        )


def _int(value: Any, name: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise AgenticError(f"Coordonnée {name} invalide.", code="action") from exc


class MockActor:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.clipboard = ""
        self.windows = ["Agentic Chat", "Fichiers"]
        self.focused = "Agentic Chat"

    def execute(self, action: dict[str, Any]) -> dict[str, Any]:
        kind = str(action.get("type") or "")
        self.calls.append(dict(action))
        if kind == "clipboard_write":
            self.clipboard = str(action.get("text") or "")[:CLIPBOARD_MAX]
            return {"ok": True, "type": kind, "length": len(self.clipboard)}
        if kind == "clipboard_read":
            return {"ok": True, "type": kind, "text": self.clipboard}
        if kind == "focus_window":
            title = str(action.get("title") or action.get("name") or "")
            self.focused = title or self.focused
            return {"ok": True, "type": kind, "title": self.focused}
        if kind in {"observe", "screenshot", "wait", "done"}:
            return {"ok": True, "type": kind}
        return {"ok": True, "type": kind, "executed": True}

    def kill_all(self) -> None:
        return None


class X11Actor:
    def __init__(self, runner: CommandRunner | None = None) -> None:
        self.runner = runner or CommandRunner()

    def kill_all(self) -> None:
        self.runner.kill_all()

    def _xdotool(self, args: list[str], timeout: float = 8.0) -> str:
        _need("xdotool")
        proc = self.runner.run(["xdotool", *args], timeout=timeout)
        err = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()
        if proc.returncode != 0 or "No such key name" in err or "Ignoring" in err:
            raise AgenticError(
                "L'action X11 a échoué : " + (err or "xdotool"),
                code="action",
            )
        return (proc.stdout or "").strip()

    def execute(self, action: dict[str, Any]) -> dict[str, Any]:
        kind = str(action.get("type") or "")
        if kind not in ALLOWED_ACTIONS:
            raise AgenticError(f"Action inconnue : {kind}.", code="action")
        if kind in {"observe", "screenshot", "wait", "done"}:
            return {"ok": True, "type": kind}
        if kind in {"click", "double_click", "right_click", "move"}:
            return self._pointer(kind, action)
        if kind == "drag":
            return self._drag(action)
        if kind == "scroll":
            return self._scroll(action)
        if kind == "type":
            return self._type(action)
        if kind == "key":
            return self._key(action)
        if kind == "focus_window":
            return self._focus(action)
        if kind == "clipboard_read":
            return self._clipboard_read()
        if kind == "clipboard_write":
            return self._clipboard_write(action)
        raise AgenticError(f"Action inconnue : {kind}.", code="action")

    def _pointer(self, kind: str, action: dict[str, Any]) -> dict[str, Any]:
        x = _int(action.get("x"), "x")
        y = _int(action.get("y"), "y")
        self._xdotool(["mousemove", str(x), str(y)])
        if kind == "move":
            return {"ok": True, "type": kind, "x": x, "y": y}
        button = "1"
        repeat = "1"
        if kind == "right_click":
            button = "3"
        if kind == "double_click":
            repeat = "2"
        self._xdotool(["click", "--repeat", repeat, "--delay", "80", button])
        return {"ok": True, "type": kind, "x": x, "y": y}

    def _drag(self, action: dict[str, Any]) -> dict[str, Any]:
        x1 = _int(action.get("x1", action.get("x")), "x1")
        y1 = _int(action.get("y1", action.get("y")), "y1")
        x2 = _int(action.get("x2"), "x2")
        y2 = _int(action.get("y2"), "y2")
        self._xdotool(["mousemove", str(x1), str(y1)])
        self._xdotool(["mousedown", "1"])
        self._xdotool(["mousemove", str(x2), str(y2)])
        self._xdotool(["mouseup", "1"])
        return {"ok": True, "type": "drag", "from": [x1, y1], "to": [x2, y2]}

    def _scroll(self, action: dict[str, Any]) -> dict[str, Any]:
        direction = str(action.get("direction") or "down").lower()
        amount = max(1, min(20, int(action.get("amount") or 3)))
        button = "5" if direction in {"down", "bas"} else "4"
        if direction in {"left", "gauche"}:
            button = "6"
        if direction in {"right", "droite"}:
            button = "7"
        if "x" in action and "y" in action:
            self._xdotool(["mousemove", str(_int(action.get("x"), "x")), str(_int(action.get("y"), "y"))])
        self._xdotool(["click", "--repeat", str(amount), "--delay", "40", button])
        return {"ok": True, "type": "scroll", "direction": direction, "amount": amount}

    def _type(self, action: dict[str, Any]) -> dict[str, Any]:
        text = str(action.get("text") or "")
        if not text:
            raise AgenticError("Le texte à saisir est vide.", code="action")
        if len(text) > 2000:
            raise AgenticError("Le texte à saisir est trop long.", code="action")
        env = os.environ.copy()
        env.setdefault("LANG", "fr_FR.UTF-8")
        env.setdefault("LC_ALL", env.get("LANG") or "C.UTF-8")
        _need("xdotool")
        proc = self.runner.run(
            ["xdotool", "type", "--clearmodifiers", "--delay", "12", "--", text],
            timeout=20,
            env=env,
        )
        if proc.returncode != 0:
            raise AgenticError("La saisie clavier a échoué.", code="action")
        return {"ok": True, "type": "type", "length": len(text)}

    def _key(self, action: dict[str, Any]) -> dict[str, Any]:
        from .autonomy import canonical_shortcut, x11_shortcut

        raw = str(action.get("keys") or action.get("key") or "").strip()
        if not raw:
            raise AgenticError("Aucun raccourci n'est indiqué.", code="action")
        keys = x11_shortcut(raw)
        if not re.fullmatch(r"[A-Za-z0-9_+]+", keys):
            raise AgenticError("Raccourci refusé.", code="action")
        lowered = canonical_shortcut(keys)
        if lowered in {"ctrl+alt+escape", "ctrl+alt+esc"}:
            raise AgenticError("Le raccourci d'arrêt d'urgence ne peut pas être injecté.", code="action")
        self._xdotool(["key", "--clearmodifiers", "--", keys])
        return {"ok": True, "type": "key", "keys": keys}

    def _focus(self, action: dict[str, Any]) -> dict[str, Any]:
        title = str(action.get("title") or action.get("name") or "").strip()
        wid = str(action.get("window_id") or "").strip()
        if wid:
            if shutil.which("wmctrl") and os.environ.get("AGENTICD_COMPUTER") != "mock":
                proc = self.runner.run(["wmctrl", "-i", "-a", wid])
                if proc.returncode == 0:
                    return {"ok": True, "type": "focus_window", "window_id": wid}
            self._xdotool(["windowactivate", wid])
            return {"ok": True, "type": "focus_window", "window_id": wid}
        if not title:
            raise AgenticError("Indiquez la fenêtre à activer.", code="action")
        if title.startswith("-") or "\n" in title or "\x00" in title:
            raise AgenticError("Titre de fenêtre refusé.", code="action")
        resolved = self._resolve_window_id(title)
        if not resolved:
            raise AgenticError("La fenêtre demandée est introuvable.", code="action")
        if shutil.which("wmctrl") and os.environ.get("AGENTICD_COMPUTER") != "mock":
            proc = self.runner.run(["wmctrl", "-i", "-a", resolved])
            if proc.returncode == 0:
                return {"ok": True, "type": "focus_window", "window_id": resolved, "title": title}
        self._xdotool(["windowactivate", resolved])
        return {"ok": True, "type": "focus_window", "window_id": resolved, "title": title}

    def _resolve_window_id(self, title: str) -> str:
        if not shutil.which("wmctrl"):
            return ""
        proc = self.runner.run(["wmctrl", "-l"])
        matches: list[str] = []
        wanted = " ".join(title.split()).casefold()
        for line in (proc.stdout or "").splitlines():
            parts = line.split(None, 3)
            if len(parts) < 4:
                continue
            if " ".join(parts[3].split()).casefold() == wanted:
                matches.append(parts[0])
        if len(matches) != 1:
            return ""
        return matches[0]

    def _clipboard_read(self) -> dict[str, Any]:
        _need("xclip")
        proc = self.runner.run(["xclip", "-selection", "clipboard", "-o"], timeout=4)
        text = proc.stdout or ""
        if len(text) > CLIPBOARD_MAX:
            text = text[:CLIPBOARD_MAX]
        return {"ok": True, "type": "clipboard_read", "text": text, "truncated": len(proc.stdout or "") > CLIPBOARD_MAX}

    def _clipboard_write(self, action: dict[str, Any]) -> dict[str, Any]:
        text = str(action.get("text") or "")
        if len(text) > CLIPBOARD_MAX:
            raise AgenticError("Le presse-papiers demandé est trop long.", code="action")
        _need("xclip")
        proc = self.runner.run(
            ["xclip", "-selection", "clipboard", "-i"],
            timeout=4,
            input_text=text,
            detach_stdio=True,
        )
        if proc.returncode != 0:
            raise AgenticError("L'écriture du presse-papiers a échoué.", code="action")
        return {"ok": True, "type": "clipboard_write", "length": len(text)}


def open_actor() -> MockActor | X11Actor:
    if os.environ.get("AGENTICD_COMPUTER") == "mock":
        return MockActor()
    return X11Actor()
