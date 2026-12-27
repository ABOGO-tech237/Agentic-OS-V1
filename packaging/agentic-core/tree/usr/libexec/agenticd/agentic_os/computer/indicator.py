# Indicateur visuel Computer Use. GNU GPL v3.
"""Cadre Braise tant que l'agent contrôle l'écran."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path

from ..paths import runtime_dir

INDICATOR_SCRIPT = Path(__file__).resolve().parents[2] / "cu-indicator.py"


def flag_path() -> Path:
    return runtime_dir() / "agenticd-cu.active"


def pid_path() -> Path:
    return runtime_dir() / "agenticd-cu-indicator.pid"


def show_indicator() -> None:
    runtime_dir().mkdir(parents=True, exist_ok=True)
    flag_path().write_text("1\n", encoding="utf-8")
    try:
        flag_path().chmod(0o600)
    except OSError:
        pass
    if os.environ.get("AGENTICD_INDICATOR", "1") == "0":
        return
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        return
    script = INDICATOR_SCRIPT
    if not script.is_file():
        return
    proc = subprocess.Popen(
        [sys.executable, str(script)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    pid_path().write_text(str(proc.pid) + "\n", encoding="utf-8")


def hide_indicator() -> None:
    try:
        flag_path().unlink()
    except FileNotFoundError:
        pass
    pid = None
    try:
        pid = int(pid_path().read_text(encoding="utf-8").strip())
    except (FileNotFoundError, ValueError):
        pid = None
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    try:
        pid_path().unlink()
    except FileNotFoundError:
        pass


def indicator_active() -> bool:
    return flag_path().is_file()
