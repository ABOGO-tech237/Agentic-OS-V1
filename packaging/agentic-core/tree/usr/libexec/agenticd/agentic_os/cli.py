# Interface en ligne de commande. GNU GPL v3.
"""agenticd, agentic-router, agentic-secret."""

from __future__ import annotations

import argparse
import getpass
import http.client
import json
import os
import socket
import sys
from pathlib import Path

from . import VERSION
from .daemon import serve
from .errors import AgenticError
from .paths import loopback_port, socket_path, token_path
from .config import load_config
from .key_bindings import (
    forget_binding,
    forget_presence,
    record_presence,
    remember_binding,
    remember_official_binding,
)
from .secrets import open_store, status_payload


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path: str) -> None:
        super().__init__("localhost")
        self.unix_path = path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(self.unix_path)
        self.sock = sock


def api(method: str, path: str, body: dict | None = None) -> dict:
    payload = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    sock = socket_path()
    if not sock.exists():
        raise AgenticError(
            "Le daemon agenticd n'est pas joignable. "
            "Vérifiez que le service utilisateur agenticd est démarré.",
            code="daemon",
            status=503,
        )
    conn: http.client.HTTPConnection = UnixHTTPConnection(str(sock))
    try:
        conn.connect()
    except OSError as exc:
        raise AgenticError(
            "Le daemon agenticd n'est pas joignable. "
            "Vérifiez que le service utilisateur agenticd est démarré.",
            code="daemon",
            status=503,
        ) from exc
    conn.request(method, path, body=payload, headers=headers)
    response = conn.getresponse()
    data = json.loads(response.read().decode("utf-8") or "{}")
    conn.close()
    if response.status >= 400:
        raise AgenticError(str(data.get("error") or "Erreur du daemon."), status=response.status)
    return data


def cmd_secret(args: argparse.Namespace) -> int:
    store = open_store()
    if args.secret_cmd == "set":
        secret = args.key
        if not secret:
            secret = getpass.getpass("Clé API : ")
        store.set_key(args.provider, secret)
        record_presence(args.provider, True)
        try:
            spec = (load_config().get("providers") or {}).get(args.provider) or {}
            base = str(spec.get("base_url") or "")
        except AgenticError:
            base = ""
        if base:
            remember_binding(args.provider, base)
        else:
            remember_official_binding(args.provider)
        print(f"Clé enregistrée pour {args.provider}.")
        return 0
    if args.secret_cmd == "status":
        info = status_payload(store, args.provider)
        print("présente" if info["present"] else "absente")
        return 0 if info["present"] else 1
    if args.secret_cmd == "delete":
        deleted = store.delete_key(args.provider)
        forget_presence(args.provider)
        forget_binding(args.provider)
        print("supprimée" if deleted else "absente")
        return 0
    if args.secret_cmd == "verify":
        if store.has_key(args.provider):
            print("vérifiée")
            return 0
        print("absente")
        return 1
    raise AgenticError("Commande de coffre-fort inconnue.")


def cmd_router(args: argparse.Namespace) -> int:
    body = {
        "role": args.role,
        "prompt": args.prompt,
        "max_tokens": args.max_tokens,
    }
    data = api("POST", "/v1/chat", body)
    reply = data.get("reply") or {}
    print(reply.get("content") or "")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agenticd")
    parser.add_argument("--version", action="store_true")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("serve")
    sub.add_parser("status")
    sub.add_parser("health")
    sub.add_parser("computer-stop")

    profile = sub.add_parser("profile")
    profile.add_argument("action", choices=["get", "set"])
    profile.add_argument("value", nargs="?")

    router = sub.add_parser("router")
    router.add_argument("--role", default="chat")
    router.add_argument("--max-tokens", type=int, default=256)
    router.add_argument("prompt")

    secret = sub.add_parser("secret")
    secret.add_argument("secret_cmd", choices=["set", "status", "delete", "verify"])
    secret.add_argument("provider")
    secret.add_argument("--key", default="")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.version:
            print(f"agenticd {VERSION}")
            return 0
        if args.cmd == "serve":
            serve()
            return 0
        if args.cmd == "health":
            print(json.dumps(api("GET", "/health"), ensure_ascii=False))
            return 0
        if args.cmd == "computer-stop":
            print(json.dumps(api("POST", "/v1/computer/stop", {"reason": "Ctrl+Alt+Esc"}), ensure_ascii=False))
            return 0
        if args.cmd == "status":
            print(json.dumps(api("GET", "/v1/status"), ensure_ascii=False, indent=2))
            return 0
        if args.cmd == "profile":
            if args.action == "get":
                print(json.dumps(api("GET", "/v1/profile"), ensure_ascii=False))
                return 0
            if not args.value:
                raise AgenticError("Indiquez le profil : api, local ou hybrid.")
            print(json.dumps(api("PUT", "/v1/profile", {"profile": args.value}), ensure_ascii=False))
            return 0
        if args.cmd == "router":
            return cmd_router(args)
        if args.cmd == "secret":
            return cmd_secret(args)
        if args.version:
            print(f"agenticd {VERSION}")
            return 0
        parser.print_help()
        return 2
    except AgenticError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    except FileNotFoundError:
        print("Le daemon agenticd n'est pas joignable.", file=sys.stderr)
        return 1
