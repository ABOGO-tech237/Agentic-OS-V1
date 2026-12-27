# Chemins XDG d'agenticd. GNU GPL v3.
"""Socket, jeton loopback et base SQLite."""

from __future__ import annotations

import os
from pathlib import Path


def runtime_dir() -> Path:
    env = os.environ.get("AGENTICD_RUNTIME_DIR") or os.environ.get("XDG_RUNTIME_DIR")
    if env:
        return Path(env)
    return Path(f"/run/user/{os.getuid()}")


def data_dir() -> Path:
    env = os.environ.get("AGENTICD_DATA_DIR")
    if env:
        return Path(env)
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local/share"
    return base / "agenticd"


def socket_path() -> Path:
    env = os.environ.get("AGENTICD_SOCKET")
    if env:
        return Path(env)
    return runtime_dir() / "agenticd.sock"


def token_path() -> Path:
    return data_dir() / "loopback.token"


def port_path() -> Path:
    return runtime_dir() / "agenticd.port"


def loopback_port(default: int = 8090) -> int:
    env = os.environ.get("AGENTICD_PORT")
    if env:
        return int(env)
    path = port_path()
    if path.is_file():
        try:
            value = int(path.read_text(encoding="utf-8").strip())
        except ValueError:
            return default
        if 1 <= value <= 65535:
            return value
    return default


def db_path() -> Path:
    return data_dir() / "agenticd.sqlite"
