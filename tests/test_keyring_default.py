#!/usr/bin/env python3
# Intégration du coffre avec un vrai gnome-keyring-daemon. GNU GPL v3.
"""Enregistre une clé dans login alors que session est listée avant login."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIBEXEC = REPO / "packaging/agentic-core/tree/usr/libexec/agenticd"
sys.path.insert(0, str(LIBEXEC))

SECRET = "integration-keyring-secret-value"


def _require(cmd: str) -> None:
    from shutil import which

    if which(cmd) is None:
        raise SystemExit(f"{cmd} absent")


def _start_keyring(env: dict[str, str]) -> None:
    started = subprocess.run(
        ["gnome-keyring-daemon", "--daemonize", "--unlock", "--components=secrets"],
        input="\n",
        text=True,
        env=env,
        capture_output=True,
        check=False,
        timeout=8,
    )
    if started.returncode != 0:
        raise SystemExit(f"gnome-keyring-daemon a échoué : {started.stderr}")
    deadline = time.time() + 20
    last = ""
    while time.time() < deadline:
        try:
            import secretstorage

            conn = secretstorage.dbus_init()
            alias = secretstorage.get_collection_by_alias(conn, "default")
            if str(alias.collection_path).rstrip("/").endswith("/login"):
                return
        except Exception as exc:  # noqa: BLE001
            last = str(exc)
        time.sleep(0.1)
    raise SystemExit(f"gnome-keyring-daemon n'a pas publié l'alias default : {last}")


def _stop_keyring() -> None:
    subprocess.run(
        ["gnome-keyring-daemon", "--quit"],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=5,
    )
    time.sleep(0.2)


def _ensure_session_before_login() -> list[str]:
    import secretstorage
    from secretstorage.collection import get_all_collections

    conn = secretstorage.dbus_init()
    session = "/org/freedesktop/secrets/collection/session"
    login = "/org/freedesktop/secrets/collection/login"
    # Ouvrir session avant de relire la liste : elle doit pouvoir
    # apparaître avant login, comme dans la reproduction.
    try:
        secretstorage.Collection(conn, session)
    except Exception:
        pass
    paths = [str(item.collection_path) for item in get_all_collections(conn)]
    if session not in paths:
        raise SystemExit(f"collection session absente : {paths}")
    if login not in paths:
        raise SystemExit(f"collection login absente : {paths}")
    alias = secretstorage.get_collection_by_alias(conn, "default")
    alias_path = str(alias.collection_path).rstrip("/")
    if alias_path != login:
        raise SystemExit(f"alias default inattendu : {alias_path}")
    return paths


def main() -> int:
    if os.environ.get("AGENTIC_KEYRING_INNER") != "1":
        _require("dbus-run-session")
        _require("gnome-keyring-daemon")
        env = os.environ.copy()
        env["AGENTIC_KEYRING_INNER"] = "1"
        done = subprocess.run(
            ["dbus-run-session", "--", sys.executable, str(Path(__file__).resolve())],
            env=env,
            check=False,
        )
        return int(done.returncode)

    try:
        import secretstorage
    except ImportError:
        print("SKIP secretstorage absent")
        return 0
    from agentic_os.secrets import LibsecretStore

    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    home = root / "home"
    runtime = root / "run"
    data = root / "data"
    home.mkdir()
    runtime.mkdir()
    data.mkdir()
    os.chmod(runtime, 0o700)
    os.environ["HOME"] = str(home)
    os.environ["XDG_DATA_HOME"] = str(data)
    os.environ["XDG_RUNTIME_DIR"] = str(runtime)
    os.environ["AGENTICD_KEY_BINDINGS"] = str(root / "key-bindings.json")
    env = os.environ.copy()
    _start_keyring(env)
    try:
        paths = _ensure_session_before_login()
        store = LibsecretStore()
        store.set_key("openai", SECRET)
        from agentic_os.key_bindings import record_presence

        record_presence("openai", True)
        from agentic_os.key_bindings import arm_presence_baseline

        arm_presence_baseline()
        conn = secretstorage.dbus_init()
        login = secretstorage.get_collection_by_alias(conn, "default")
        found = list(login.search_items({"xdg:schema": "org.agentic.os.api", "provider": "openai"}))
        if not found:
            raise SystemExit(f"la clé n'est pas dans login : {paths}")
        session_path = "/org/freedesktop/secrets/collection/session"
        try:
            session = secretstorage.Collection(conn, session_path)
            leaked = list(session.search_items({"xdg:schema": "org.agentic.os.api", "provider": "openai"}))
        except Exception:
            leaked = []
        if leaked:
            raise SystemExit("la clé a été enregistrée dans la collection session")
    finally:
        _stop_keyring()

    _start_keyring(env)
    try:
        from agentic_os.key_bindings import arm_presence_baseline

        arm_presence_baseline()
        store = LibsecretStore()
        value = store.get_key("openai")
        if value != SECRET:
            raise SystemExit("la clé n'a pas été relue après redémarrage du trousseau")
    finally:
        _stop_keyring()
        tmp.cleanup()
    print("test_keyring_default ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
