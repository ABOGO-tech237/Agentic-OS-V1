# Arbre d'accessibilité AT-SPI2. GNU GPL v3.
"""Collecte structurée des fenêtres, rôles, textes et boîtes."""

from __future__ import annotations

import json
import os
from typing import Any, Iterable

PASSWORD_ROLES = {
    "password text",
    "password-text",
    "password_text",
    "passwordtext",
}

MAX_NODES = 400
MAX_DEPTH = 12
MAX_TEXT = 240


def normalize_role(role: Any) -> str:
    text = str(role or "").strip().lower().replace("_", " ")
    text = text.replace("-", " ")
    return " ".join(text.split())


def is_password_role(role: Any) -> bool:
    normalized = normalize_role(role)
    compact = normalized.replace(" ", "")
    return normalized in PASSWORD_ROLES or compact in {"passwordtext", "password"}


def _bbox(raw: Any) -> list[int]:
    if isinstance(raw, dict):
        return [
            int(raw.get("x") or 0),
            int(raw.get("y") or 0),
            int(raw.get("width") or raw.get("w") or 0),
            int(raw.get("height") or raw.get("h") or 0),
        ]
    if isinstance(raw, (list, tuple)) and len(raw) >= 4:
        return [int(raw[0]), int(raw[1]), int(raw[2]), int(raw[3])]
    return [0, 0, 0, 0]


def parse_node(raw: Any, depth: int = 0, counter: list[int] | None = None) -> dict[str, Any]:
    if counter is None:
        counter = [0]
    if not isinstance(raw, dict):
        raise ValueError("nœud AT-SPI mal formé")
    counter[0] += 1
    role = str(raw.get("role") or raw.get("roleName") or "unknown")
    name = str(raw.get("name") or "")[:MAX_TEXT]
    text = str(raw.get("text") or raw.get("value") or "")[:MAX_TEXT]
    password = bool(raw.get("password")) or is_password_role(role)
    if password:
        text = ""
        if name:
            name = "[champ masqué]"
    node = {
        "role": role,
        "name": name,
        "text": text,
        "bbox": _bbox(raw.get("bbox") or raw.get("extents") or raw.get("bounds")),
        "password": password,
        "focused": bool(raw.get("focused")),
        "active": bool(raw.get("active")),
        "class": str(raw.get("class") or raw.get("wm_class") or "")[:MAX_TEXT],
        "children": [],
    }
    if raw.get("window_class") and depth == 0:
        node["window_class"] = str(raw.get("window_class") or "")[:MAX_TEXT]
    if depth >= MAX_DEPTH or counter[0] >= MAX_NODES:
        return node
    children = raw.get("children") or []
    if isinstance(children, list):
        for child in children:
            if counter[0] >= MAX_NODES:
                break
            try:
                node["children"].append(parse_node(child, depth + 1, counter))
            except ValueError:
                continue
    return node


def parse_tree(raw: Any) -> dict[str, Any]:
    if isinstance(raw, str):
        raw = json.loads(raw)
    if isinstance(raw, list):
        raw = {"role": "desktop", "name": "bureau", "children": raw}
    if not isinstance(raw, dict):
        raise ValueError("arbre AT-SPI mal formé")
    tree = parse_node(raw)
    tree["windows"] = list_windows(tree)
    tree["password_boxes"] = password_boxes(tree)
    tree["node_count"] = count_nodes(tree)
    return tree


def walk(node: dict[str, Any]) -> Iterable[dict[str, Any]]:
    yield node
    for child in node.get("children") or []:
        if isinstance(child, dict):
            yield from walk(child)


def count_nodes(tree: dict[str, Any]) -> int:
    return sum(1 for _ in walk(tree))


def list_windows(tree: dict[str, Any]) -> list[dict[str, Any]]:
    windows = []
    for node in walk(tree):
        role = normalize_role(node.get("role"))
        if role in {"frame", "window", "dialog", "alert", "file chooser"}:
            windows.append(
                {
                    "role": node.get("role"),
                    "name": node.get("name"),
                    "bbox": node.get("bbox"),
                }
            )
    return windows


def password_boxes(tree: dict[str, Any]) -> list[list[int]]:
    boxes = []
    for node in walk(tree):
        if node.get("password") or is_password_role(node.get("role")):
            box = _bbox(node.get("bbox"))
            if box[2] > 0 and box[3] > 0:
                boxes.append(box)
    return boxes


def summarize_tree(tree: dict[str, Any], limit: int = 80) -> str:
    lines: list[str] = []
    for node in walk(tree):
        if len(lines) >= limit:
            lines.append("…")
            break
        role = node.get("role") or "unknown"
        name = node.get("name") or ""
        text = node.get("text") or ""
        bbox = node.get("bbox") or [0, 0, 0, 0]
        if node.get("password"):
            lines.append(f"{role} [champ masqué] {bbox}")
            continue
        label = name or text
        if not label and normalize_role(role) in {"filler", "panel", "section", "unknown"}:
            continue
        extra = f" « {label} »" if label else ""
        lines.append(f"{role}{extra} {bbox}")
    return "\n".join(lines)


def _safe_extents(accessible: Any) -> list[int]:
    try:
        component = accessible.get_component_iface()
        if component is None:
            return [0, 0, 0, 0]
        extents = component.get_extents(0)
        return [int(extents.x), int(extents.y), int(extents.width), int(extents.height)]
    except Exception:
        return [0, 0, 0, 0]


def _safe_text(accessible: Any) -> str:
    try:
        text_iface = accessible.get_text_iface()
        if text_iface is None:
            return ""
        count = int(text_iface.get_character_count())
        if count <= 0:
            return ""
        return str(text_iface.get_text(0, min(count, MAX_TEXT)))
    except Exception:
        return ""


def _role_name(accessible: Any) -> str:
    try:
        return str(accessible.get_role_name() or "unknown")
    except Exception:
        try:
            return str(accessible.get_role())
        except Exception:
            return "unknown"


def collect_live(max_nodes: int = MAX_NODES) -> dict[str, Any]:
    """Lit l'arbre AT-SPI2 réel. Échoue proprement hors session."""
    try:
        import gi

        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi
    except Exception as exc:
        raise RuntimeError("AT-SPI2 indisponible") from exc

    Atspi.init()
    desktop = Atspi.get_desktop(0)
    counter = [0]

    def convert(accessible: Any, depth: int) -> dict[str, Any]:
        counter[0] += 1
        role = _role_name(accessible)
        password = is_password_role(role)
        name = ""
        try:
            name = str(accessible.get_name() or "")[:MAX_TEXT]
        except Exception:
            name = ""
        text = "" if password else _safe_text(accessible)
        if password:
            name = "[champ masqué]"
        focused = False
        active = False
        try:
            states = accessible.get_state_set()
            focused = bool(states.contains(Atspi.StateType.FOCUSED))
            active = bool(states.contains(Atspi.StateType.ACTIVE))
        except Exception:
            focused = False
            active = False
        node = {
            "role": role,
            "name": name,
            "text": text,
            "bbox": _safe_extents(accessible),
            "password": password,
            "focused": focused,
            "active": active,
            "children": [],
        }
        if depth >= MAX_DEPTH or counter[0] >= max_nodes:
            return node
        try:
            child_count = int(accessible.get_child_count())
        except Exception:
            child_count = 0
        for index in range(max(0, child_count)):
            if counter[0] >= max_nodes:
                break
            try:
                child = accessible.get_child_at_index(index)
            except Exception:
                continue
            if child is None:
                continue
            node["children"].append(convert(child, depth + 1))
        return node

    tree = convert(desktop, 0)
    parsed = parse_tree(tree)
    parsed["window_class"] = _active_window_class()
    return parsed


def _active_window_class() -> str:
    if os.environ.get("AGENTICD_COMPUTER") == "mock":
        return ""
    try:
        import subprocess

        proc = subprocess.run(  # noqa: S603
            ["xdotool", "getactivewindow"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
            env={**os.environ, "LC_ALL": "C", "LANGUAGE": ""},
        )
        window_id = (proc.stdout or "").strip()
        if proc.returncode != 0 or not window_id:
            return ""
        klass = ""
        listed = subprocess.run(  # noqa: S603
            ["wmctrl", "-lx"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
            env={**os.environ, "LC_ALL": "C", "LANGUAGE": ""},
        )
        if listed.returncode == 0:
            try:
                wanted_id = int(str(window_id), 0)
            except ValueError:
                wanted_id = -1
            for line in (listed.stdout or "").splitlines():
                parts = line.split(None, 4)
                try:
                    listed_id = int(parts[0], 16) if parts else -2
                except ValueError:
                    listed_id = -2
                if len(parts) >= 3 and wanted_id >= 0 and listed_id == wanted_id:
                    return parts[2][:MAX_TEXT]
        prop = subprocess.run(  # noqa: S603
            ["xprop", "-id", window_id, "WM_CLASS"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
            env={**os.environ, "LC_ALL": "C", "LANGUAGE": ""},
        )
        raw = (prop.stdout or "").strip()
        if "=" in raw:
            return raw.split("=", 1)[1].replace('"', " ").strip()[:MAX_TEXT]
    except Exception:
        return ""
    return ""


def load_tree(source: Any | None = None) -> dict[str, Any]:
    env_tree = os.environ.get("AGENTICD_ATSPI_TREE")
    if source is None and env_tree:
        source = env_tree
    if source is not None:
        if isinstance(source, (dict, list)):
            return parse_tree(source)
        path_or_json = str(source)
        if path_or_json.strip().startswith("{") or path_or_json.strip().startswith("["):
            return parse_tree(path_or_json)
        with open(path_or_json, encoding="utf-8") as handle:
            return parse_tree(json.load(handle))
    try:
        return collect_live()
    except Exception:
        empty = parse_tree({"role": "desktop", "name": "bureau", "children": []})
        empty["unavailable"] = True
        return empty
