# Captures X11 ciblées et masquage. GNU GPL v3.
"""Écran complet ou fenêtre active, redimensionnés, champs secrets masqués."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..errors import AgenticError
from ..paths import runtime_dir
from .atspi import password_boxes
from .pngutil import load_image, mask_boxes, resize_rgba, save_png

DEFAULT_MAX_WIDTH = 1280
DEFAULT_MAX_HEIGHT = 800


def capture_dir() -> Path:
    path = runtime_dir() / "agenticd-cu"
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:
        pass
    return path


def _run(cmd: list[str], timeout: float = 8.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
        env={**os.environ, "LC_ALL": "C", "LANGUAGE": ""},
    )


def active_window_id() -> str | None:
    if not shutil.which("xdotool"):
        return None
    proc = _run(["xdotool", "getactivewindow"])
    wid = (proc.stdout or "").strip()
    return wid or None


def window_geometry(wid: str) -> tuple[int, int, int, int] | None:
    if shutil.which("xdotool"):
        proc = _run(["xdotool", "getwindowgeometry", "--shell", wid])
        values: dict[str, int] = {}
        for line in (proc.stdout or "").splitlines():
            if "=" in line:
                key, raw = line.split("=", 1)
                try:
                    values[key.strip()] = int(raw.strip())
                except ValueError:
                    continue
        if {"X", "Y", "WIDTH", "HEIGHT"} <= values.keys():
            return values["X"], values["Y"], values["WIDTH"], values["HEIGHT"]
    return None


def _capture_to(path: Path, window: str | None) -> None:
    errors: list[str] = []
    commands: list[list[str]] = []
    if window:
        if shutil.which("scrot"):
            commands.append(["scrot", "-o", "-u", str(path)])
        if shutil.which("import"):
            commands.append(["import", "-window", window, str(path)])
    else:
        if shutil.which("scrot"):
            commands.append(["scrot", "-o", str(path)])
        if shutil.which("import"):
            commands.append(["import", "-window", "root", str(path)])
    if not commands:
        raise AgenticError(
            "Aucun outil de capture X11 n'est disponible (scrot ou import).",
            code="capture",
            status=503,
        )
    for cmd in commands:
        try:
            proc = _run(cmd, timeout=10)
        except (OSError, subprocess.TimeoutExpired) as exc:
            errors.append(str(exc))
            continue
        if path.is_file() and path.stat().st_size > 0:
            return
        errors.append((proc.stderr or proc.stdout or "échec").strip())
    raise AgenticError(
        "La capture d'écran X11 a échoué. " + " ".join(errors[:2]),
        code="capture",
        status=503,
    )


def capture_screen(
    target: str = "screen",
    tree: dict[str, Any] | None = None,
    max_width: int = DEFAULT_MAX_WIDTH,
    max_height: int = DEFAULT_MAX_HEIGHT,
    dest: Path | None = None,
) -> dict[str, Any]:
    mock = os.environ.get("AGENTICD_CAPTURE_FILE")
    work = dest or (capture_dir() / "capture.png")
    origin = (0, 0)
    window_id = None
    if mock:
        src = Path(mock)
        if not src.is_file():
            raise AgenticError("Fichier de capture mock introuvable.", code="capture")
        work.write_bytes(src.read_bytes())
    else:
        if not os.environ.get("DISPLAY"):
            raise AgenticError(
                "Aucun affichage X11 (DISPLAY) n'est disponible.",
                code="capture",
                status=503,
            )
        window_id = active_window_id() if target == "window" else None
        raw_path = capture_dir() / "capture-raw.png"
        _capture_to(raw_path, window_id)
        if window_id:
            geom = window_geometry(window_id)
            if geom:
                origin = (geom[0], geom[1])
        work = raw_path if dest is None else dest
        if dest is not None:
            dest.write_bytes(raw_path.read_bytes())
            work = dest
        else:
            work = raw_path

    width, height, rgba = load_image(work)
    boxes = password_boxes(tree or {})
    masked = mask_boxes(width, height, rgba, [tuple(box) for box in boxes], origin=origin)
    new_w, new_h, resized = resize_rgba(width, height, masked, max_width, max_height)
    out = dest or (capture_dir() / "capture-masked.png")
    save_png(out, new_w, new_h, resized)
    scale_x = new_w / width if width else 1.0
    scale_y = new_h / height if height else 1.0
    return {
        "path": str(out),
        "target": target,
        "window_id": window_id,
        "width": new_w,
        "height": new_h,
        "source_width": width,
        "source_height": height,
        "scale_x": scale_x,
        "scale_y": scale_y,
        "masked_boxes": len(boxes),
        "origin": list(origin),
    }
