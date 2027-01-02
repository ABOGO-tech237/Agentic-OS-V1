#!/usr/bin/env python3
# Tests unitaires et d'intégration du lot V2-1. GNU GPL v3.
"""Daemon, profils, routeur, coffre-fort, unités systemd et zram."""

from __future__ import annotations

import http.client
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIBEXEC = REPO / "packaging/agentic-core/tree/usr/libexec/agenticd"
CONFIG = REPO / "packaging/agentic-core/tree/etc/agenticd/config.toml"
sys.path.insert(0, str(LIBEXEC))

from agentic_os.config import load_config, validate  # noqa: E402
from agentic_os.daemon import App, LoopbackHTTPServer, UnixHTTPServer  # noqa: E402
from agentic_os.errors import AgenticError  # noqa: E402
from agentic_os.profiles import MemoryServiceController, ProfileManager  # noqa: E402
from agentic_os.redact import redact_text  # noqa: E402
from agentic_os.router import Router  # noqa: E402
from agentic_os.secrets import LibsecretStore, MemorySecretStore  # noqa: E402
from agentic_os.store import Store  # noqa: E402

SECRET = "unit-test-secret-value-xyz"
os.environ["AGENTICD_KEY_BINDINGS"] = str(Path(tempfile.mkdtemp()) / "key-bindings.json")


class MockHandler(BaseHTTPRequestHandler):
    routes: dict = {}

    def log_message(self, fmt: str, *args: object) -> None:
        return

    def _read(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8") or "{}")

    def do_POST(self) -> None:  # noqa: N802
        spec = self.routes.get(self.path)
        if spec is None:
            self.send_error(404)
            return
        status, payload, check = spec
        body = self._read()
        if check:
            check(self.headers, body)
        blob = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(blob)))
        self.end_headers()
        self.wfile.write(blob)


def start_mock(routes: dict) -> tuple[ThreadingHTTPServer, str]:
    handler = type("H", (MockHandler,), {"routes": routes})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    return server, f"http://{host}:{port}"


class UnixClient(http.client.HTTPConnection):
    def __init__(self, path: str) -> None:
        super().__init__("localhost")
        self.unix_path = path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(self.unix_path)
        self.sock = sock


def unix_request(path: str, method: str, route: str, body: dict | None = None) -> tuple[int, dict]:
    conn = UnixClient(path)
    payload = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    conn.request(method, route, body=payload, headers=headers)
    response = conn.getresponse()
    data = json.loads(response.read().decode("utf-8") or "{}")
    status = response.status
    conn.close()
    return status, data


class EnvGuard:
    def __init__(self, **values: str) -> None:
        self.values = values
        self.old: dict[str, str | None] = {}

    def __enter__(self) -> "EnvGuard":
        for key, value in self.values.items():
            self.old[key] = os.environ.get(key)
            os.environ[key] = value
        return self

    def __exit__(self, *args: object) -> None:
        for key, old in self.old.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old


class ConfigTests(unittest.TestCase):
    def test_default_config_loads(self) -> None:
        data = load_config(CONFIG)
        self.assertEqual(data["daemon"]["profile"], "local")
        self.assertEqual(data["daemon"]["loopback_host"], "127.0.0.1")
        self.assertIn("local", data["providers"])
        self.assertEqual(data["providers"]["anthropic"]["adapter"], "anthropic_messages")
        self.assertEqual(data["providers"]["openai_responses"]["adapter"], "responses")
        self.assertEqual(data["providers"]["openai_compat"]["adapter"], "chat_completions")

    def test_rejects_plaintext_key(self) -> None:
        raw = CONFIG.read_text(encoding="utf-8") + '\napi_key = "should-not-load"\n'
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as handle:
            handle.write(raw)
            path = Path(handle.name)
        try:
            with self.assertRaises(AgenticError) as ctx:
                load_config(path)
            self.assertIn("aucune clé API", ctx.exception.message)
        finally:
            path.unlink()

    def test_rejects_non_loopback(self) -> None:
        data = load_config(CONFIG)
        data["daemon"]["loopback_host"] = "0.0.0.0"
        with self.assertRaises(AgenticError):
            validate(data)


class SecretTests(unittest.TestCase):
    def test_memory_roundtrip_without_leak(self) -> None:
        store = MemorySecretStore()
        store.set_key("openai", SECRET)
        self.assertTrue(store.has_key("openai"))
        self.assertEqual(store.get_key("openai"), SECRET)
        dumped = json.dumps(store.dump_for_test())
        self.assertIn(SECRET, dumped)
        log = redact_text(f"Authorization: Bearer {SECRET} api_key={SECRET}")
        self.assertNotIn(SECRET, log)
        self.assertTrue(store.delete_key("openai"))
        self.assertFalse(store.has_key("openai"))

    def test_libsecret_backend_injectable(self) -> None:
        class Item:
            def __init__(self, secret: str) -> None:
                self._secret = secret.encode("utf-8")

            def get_secret(self) -> bytes:
                return self._secret

            def delete(self) -> None:
                return None

        class Collection:
            def __init__(self) -> None:
                self.items: dict[str, Item] = {}

            def create_item(self, label, attrs, secret, replace=True) -> None:
                self.items[attrs["provider"]] = Item(secret)

            def search_items(self, attrs):
                item = self.items.get(attrs["provider"])
                return [item] if item else []

        store = LibsecretStore(backend=(object(), Collection()))
        store.set_key("mistral", SECRET)
        self.assertTrue(store.has_key("mistral"))
        self.assertEqual(store.get_key("mistral"), SECRET)
        self.assertTrue(store.delete_key("mistral"))


class ProfileAndStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Store(Path(self.tmp.name) / "db.sqlite")
        self.ctl = MemoryServiceController(active=True)
        self.profiles = ProfileManager(self.db, self.ctl, "local")

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_api_stops_local_server(self) -> None:
        self.profiles.apply("api")
        self.assertEqual(self.profiles.profile, "api")
        self.assertFalse(self.ctl.local_active())
        self.assertFalse(self.ctl.local_enabled())
        self.assertEqual(self.ctl.stops, 1)

    def test_startup_profile_failure_keeps_daemon(self) -> None:
        class Failing(MemoryServiceController):
            def start_local(self) -> None:
                raise AgenticError("Impossible de démarrer le modèle local (emperor-ia-server).", code="profil")

        app = App.__new__(App)
        app._profile_lock = threading.Lock()
        app.profiles = ProfileManager(self.db, Failing(active=False), "local")
        app.apply_startup_profile()

    def test_local_profile_apply_is_idempotent(self) -> None:
        self.profiles.apply("local")
        starts = self.ctl.starts
        self.profiles.apply("local")
        self.assertEqual(self.ctl.starts, starts)
        self.assertTrue(self.ctl.local_active())

    def test_local_and_hybrid_start_server(self) -> None:
        self.profiles.apply("api")
        self.profiles.apply("local")
        self.assertTrue(self.ctl.local_active())
        self.profiles.apply("hybrid")
        self.assertTrue(self.ctl.local_active())
        self.assertEqual(self.profiles.profile, "hybrid")

    def test_conversation_persists(self) -> None:
        conv = self.db.create_conversation("Essai")
        self.db.add_message(conv["id"], "user", "Bonjour")
        loaded = self.db.get_conversation(conv["id"])
        self.assertEqual(loaded["messages"][0]["content"], "Bonjour")
        again = Store(Path(self.tmp.name) / "db.sqlite")
        self.assertEqual(again.get_conversation(conv["id"])["title"], "Essai")
        again.close()

    def test_store_concurrent_task_access(self) -> None:
        errors: list[str] = []
        stop = threading.Event()
        created: list[str] = []

        def writer() -> None:
            try:
                for index in range(60):
                    task = self.db.enqueue_task("chat", {"n": index})
                    created.append(task["id"])
                    claimed = self.db.next_queued()
                    if claimed is None or claimed["id"] != task["id"]:
                        errors.append("claim")
                        return
                    self.db.finish_task(claimed["id"], {"ok": True}, None)
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc))

        def reader() -> None:
            try:
                while not stop.is_set():
                    for item in self.db.list_tasks():
                        loaded = self.db.get_task(item["id"])
                        if loaded["id"] != item["id"]:
                            errors.append("mismatch")
                            return
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc))

        readers = [threading.Thread(target=reader) for _ in range(4)]
        worker = threading.Thread(target=writer)
        for thread in readers:
            thread.start()
        worker.start()
        worker.join(timeout=8)
        stop.set()
        for thread in readers:
            thread.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(len(created), 60)
        for tid in created:
            done = self.db.get_task(tid)
            self.assertEqual(done["status"], "done")


class RouterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._apparmor_dir = tempfile.mkdtemp()
        os.chmod(self._apparmor_dir, 0o755)
        state = Path(self._apparmor_dir) / "apparmor.state"
        state.write_text("/usr/bin/llama-server (enforce)\nemperor-ia (enforce)\n", encoding="utf-8")
        os.chmod(state, 0o644)
        stub = Path(self._apparmor_dir) / "check-ok"
        stub.write_text("#!/bin/sh\ntest -f \"$1\"\n", encoding="utf-8")
        stub.chmod(0o755)
        self._apparmor = state
        os.environ["AGENTIC_APPARMOR_STATE"] = str(state)
        os.environ["AGENTIC_APPARMOR_CHECK"] = str(stub)
        Path(os.environ["AGENTICD_KEY_BINDINGS"]).unlink(missing_ok=True)
        self.store = MemorySecretStore()
        self.store.set_key("openai", SECRET)
        self.store.set_key("anthropic", SECRET)
        self.store.set_key("openai_responses", SECRET)
        self.mocks: list[ThreadingHTTPServer] = []

    def tearDown(self) -> None:
        for server in self.mocks:
            server.shutdown()
            server.server_close()
        path = getattr(self, "_apparmor", None)
        if path is not None:
            __import__("shutil").rmtree(path.parent, ignore_errors=True)

    def _config(self, providers: dict, roles: dict) -> dict:
        base = load_config(CONFIG)
        base["providers"] = providers
        base["roles"] = roles
        from agentic_os.key_bindings import endpoint_of, load_bindings, save_bindings
        from agentic_os.secrets import SCHEMA_NAME

        data = load_bindings()
        for name, spec in providers.items():
            host, port, scheme = endpoint_of(str(spec.get("base_url") or ""))
            if host in {"127.0.0.1", "localhost", "::1"}:
                data[name] = {
                    "schema": SCHEMA_NAME,
                    "host": host,
                    "port": port,
                    "scheme": scheme,
                }
        if data:
            save_bindings(data)
        return base

    def test_chat_completions_and_auth_header(self) -> None:
        seen = {}

        def check(headers, body):
            seen["auth"] = headers.get("Authorization")
            seen["model"] = body.get("model")

        server, url = start_mock(
            {
                "/v1/chat/completions": (
                    200,
                    {
                        "id": "cmpl-1",
                        "model": "mock",
                        "choices": [{"message": {"content": "bonjour"}}],
                    },
                    check,
                )
            }
        )
        self.mocks.append(server)
        config = self._config(
            {
                "openai": {
                    "adapter": "chat_completions",
                    "base_url": url + "/v1",
                    "model": "mock",
                }
            },
            {
                "chat": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]},
                "vision": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]},
                "office": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]},
                "code": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]},
            },
        )
        router = Router(config, self.store)
        reply = router.complete("chat", "api", {"messages": [{"role": "user", "content": "salut"}]})
        self.assertEqual(reply["content"], "bonjour")
        self.assertEqual(seen["auth"], f"Bearer {SECRET}")
        self.assertNotIn(SECRET, json.dumps(reply))

    def test_anthropic_and_responses(self) -> None:
        server, url = start_mock(
            {
                "/v1/messages": (
                    200,
                    {"id": "msg-1", "model": "claude", "content": [{"type": "text", "text": "ok-anthropic"}]},
                    None,
                ),
                "/v1/responses": (
                    200,
                    {"id": "resp-1", "model": "gpt", "output_text": "ok-responses"},
                    None,
                ),
            }
        )
        self.mocks.append(server)
        config = self._config(
            {
                "anthropic": {
                    "adapter": "anthropic_messages",
                    "base_url": url,
                    "model": "claude",
                },
                "openai_responses": {
                    "adapter": "responses",
                    "base_url": url + "/v1",
                    "model": "gpt",
                },
            },
            {
                "chat": {"api": ["anthropic"], "local": ["anthropic"], "hybrid": ["anthropic"]},
                "vision": {"api": ["anthropic"], "local": ["anthropic"], "hybrid": ["anthropic"]},
                "office": {"api": ["anthropic"], "local": ["anthropic"], "hybrid": ["anthropic"]},
                "code": {
                    "api": ["openai_responses"],
                    "local": ["openai_responses"],
                    "hybrid": ["openai_responses"],
                },
            },
        )
        router = Router(config, self.store)
        chat = router.complete("chat", "api", {"messages": [{"role": "user", "content": "x"}]})
        code = router.complete("code", "api", {"messages": [{"role": "user", "content": "x"}]})
        self.assertEqual(chat["content"], "ok-anthropic")
        self.assertEqual(code["content"], "ok-responses")

    def test_fallback_and_french_errors(self) -> None:
        bad, bad_url = start_mock({"/v1/chat/completions": (429, {"error": "quota"}, None)})
        good, good_url = start_mock(
            {
                "/v1/chat/completions": (
                    200,
                    {"choices": [{"message": {"content": "repli"}}], "model": "mock"},
                    None,
                )
            }
        )
        self.mocks.extend([bad, good])
        self.store.set_key("mistral", SECRET)
        config = self._config(
            {
                "openai": {
                    "adapter": "chat_completions",
                    "base_url": bad_url + "/v1",
                    "model": "mock",
                },
                "mistral": {
                    "adapter": "chat_completions",
                    "base_url": good_url + "/v1",
                    "model": "mock",
                },
            },
            {
                "chat": {"api": ["openai", "mistral"], "local": ["openai"], "hybrid": ["openai", "mistral"]},
                "vision": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]},
                "office": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]},
                "code": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]},
            },
        )
        router = Router(config, self.store)
        reply = router.complete("chat", "hybrid", {"messages": [{"role": "user", "content": "x"}]})
        self.assertEqual(reply["content"], "repli")
        self.assertEqual(reply["provider"], "mistral")

        only_bad = self._config(
            {
                "openai": {
                    "adapter": "chat_completions",
                    "base_url": bad_url + "/v1",
                    "model": "mock",
                }
            },
            {
                "chat": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]},
                "vision": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]},
                "office": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]},
                "code": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]},
            },
        )
        with self.assertRaises(AgenticError) as ctx:
            Router(only_bad, self.store).complete(
                "chat", "api", {"messages": [{"role": "user", "content": "x"}]}
            )
        self.assertIn("Quota dépassé", ctx.exception.message)

    def test_local_model_stopped_message(self) -> None:
        from agentic_os.adapters import LocalLlamaAdapter

        adapter = LocalLlamaAdapter()
        with self.assertRaises(AgenticError) as caught:
            adapter.complete(
                "local",
                {"base_url": "http://127.0.0.1:9/v1", "model": "emperor-ia"},
                {"messages": [{"role": "user", "content": "bonjour"}]},
                self.store,
            )
        self.assertEqual(caught.exception.message, "Le modèle local n'est pas démarré.")

    def test_local_model_without_apparmor_message(self) -> None:
        from agentic_os.adapters import LocalLlamaAdapter

        os.environ["AGENTIC_APPARMOR_STATE"] = "/tmp/agentic-apparmor-absent-test"
        adapter = LocalLlamaAdapter()
        with self.assertRaises(AgenticError) as caught:
            adapter.complete(
                "local",
                {"base_url": "http://127.0.0.1:9/v1", "model": "emperor-ia"},
                {"messages": [{"role": "user", "content": "bonjour"}]},
                self.store,
            )
        self.assertEqual(
            caught.exception.message,
            "Confinement AppArmor indisponible : le modèle local ne peut pas démarrer.",
        )

    def test_local_llama_adapter(self) -> None:
        keyfile = Path(tempfile.mkdtemp()) / "api-key"
        keyfile.write_text("local-test-key\n", encoding="utf-8")
        seen = {}

        def check(headers, body):
            seen["auth"] = headers.get("Authorization")

        server, url = start_mock(
            {
                "/v1/chat/completions": (
                    200,
                    {"choices": [{"message": {"content": "local-ok"}}], "model": "emperor-ia"},
                    check,
                )
            }
        )
        self.mocks.append(server)
        config = self._config(
            {
                "local": {
                    "adapter": "local_llama",
                    "base_url": url + "/v1",
                    "model": "emperor-ia",
                }
            },
            {
                "chat": {"api": ["local"], "local": ["local"], "hybrid": ["local"]},
                "vision": {"api": ["local"], "local": ["local"], "hybrid": ["local"]},
                "office": {"api": ["local"], "local": ["local"], "hybrid": ["local"]},
                "code": {"api": ["local"], "local": ["local"], "hybrid": ["local"]},
            },
        )
        with EnvGuard(EMPEROR_IA_KEY_FILE=str(keyfile)):
            reply = Router(config, self.store).complete(
                "chat", "local", {"messages": [{"role": "user", "content": "x"}]}
            )
        self.assertEqual(reply["content"], "local-ok")
        self.assertEqual(seen["auth"], "Bearer local-test-key")
        self.assertNotIn("local-test-key", json.dumps(reply))

    def test_missing_key_french(self) -> None:
        config = self._config(
            {
                "openai": {
                    "adapter": "chat_completions",
                    "base_url": "http://127.0.0.1:9/v1",
                    "model": "mock",
                }
            },
            {
                "chat": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]},
                "vision": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]},
                "office": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]},
                "code": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]},
            },
        )
        empty = MemorySecretStore()
        with self.assertRaises(AgenticError) as ctx:
            Router(config, empty).complete(
                "chat", "api", {"messages": [{"role": "user", "content": "x"}]}
            )
        self.assertIn("Aucune clé API", ctx.exception.message)

    def test_hybrid_image_requires_explicit_fallback(self) -> None:
        server, url = start_mock(
            {
                "/v1/chat/completions": (
                    200,
                    {"choices": [{"message": {"content": "vu"}}], "model": "mock"},
                    None,
                )
            }
        )
        self.mocks.append(server)
        config = self._config(
            {
                "openai": {
                    "adapter": "chat_completions",
                    "base_url": url + "/v1",
                    "model": "mock",
                },
                "local": {
                    "adapter": "local_llama",
                    "base_url": "http://127.0.0.1:9/v1",
                    "model": "emperor-ia",
                },
            },
            {
                "chat": {"api": ["openai"], "local": ["local"], "hybrid": ["openai"]},
                "vision": {"api": ["openai"], "local": ["local"], "hybrid": ["openai"]},
                "office": {"api": ["openai"], "local": ["local"], "hybrid": ["openai"]},
                "code": {"api": ["openai"], "local": ["local"], "hybrid": ["openai"]},
            },
        )
        payload = {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "regarde"},
                        {"type": "image_url", "image_url": {"url": "data:image/png;base64,aaaa"}},
                    ],
                }
            ],
            "attachments": [{"name": "shot.png", "mime": "image/png", "image_b64": "aaaa"}],
        }
        with self.assertRaises(AgenticError) as caught:
            Router(config, self.store).complete("vision", "hybrid", payload)
        self.assertEqual(caught.exception.code, "repli_externe")
        allowed = dict(payload)
        allowed["allow_external_fallback"] = True
        reply = Router(config, self.store).complete("vision", "hybrid", allowed)
        self.assertEqual(reply["content"], "vu")

    def test_adapter_does_not_relaunch_after_cancel(self) -> None:
        from agentic_os.adapters import ChatCompletionsAdapter

        adapter = ChatCompletionsAdapter()
        self._config(
            {
                "openai": {
                    "adapter": "chat_completions",
                    "base_url": "http://127.0.0.1:9/v1",
                    "model": "mock",
                    "auth": "optional",
                }
            },
            {"chat": {"api": ["openai"], "local": ["openai"], "hybrid": ["openai"]}},
        )
        calls = {"complete": 0}

        def boom(*_args, **_kwargs):
            calls["complete"] += 1
            raise AssertionError("complete ne doit pas repartir après Arrêter")

        adapter.complete = boom  # type: ignore[method-assign]
        with self.assertRaises(AgenticError) as caught:
            list(
                adapter.stream(
                    "openai",
                    {"base_url": "http://127.0.0.1:9/v1", "model": "mock", "auth": "optional"},
                    {
                        "messages": [{"role": "user", "content": "x"}],
                        "request_id": "stop-1",
                        "_should_stop": lambda: True,
                    },
                    self.store,
                )
            )
        self.assertEqual(caught.exception.code, "annule")
        self.assertEqual(calls["complete"], 0)


class DaemonTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.env = EnvGuard(
            AGENTICD_RUNTIME_DIR=str(root / "run"),
            AGENTICD_DATA_DIR=str(root / "data"),
            AGENTICD_CONFIG=str(CONFIG),
            AGENTICD_SECRETS="memory",
            AGENTICD_SYSTEMD="0",
            AGENTICD_LOOPBACK="0",
            XDG_RUNTIME_DIR=str(root / "run"),
        )
        self.env.__enter__()
        (root / "run").mkdir()
        (root / "data").mkdir()
        self.config = load_config(CONFIG)
        self.db = Store(root / "data" / "agenticd.sqlite")
        self.secrets = MemorySecretStore()
        self.ctl = MemoryServiceController(True)
        self.profiles = ProfileManager(self.db, self.ctl, "local")
        self.app = App(
            config=self.config,
            store=self.db,
            secrets_store=self.secrets,
            profiles=self.profiles,
        )
        self.app.start_worker()
        self.sock = str(root / "run" / "agenticd.sock")
        self.unix = UnixHTTPServer(self.sock, self.app)
        self.thread = threading.Thread(target=self.unix.serve_forever, daemon=True)
        self.thread.start()
        deadline = time.time() + 2
        while time.time() < deadline and not Path(self.sock).exists():
            time.sleep(0.01)

    def tearDown(self) -> None:
        self.app.stop_worker()
        self.unix.shutdown()
        self.unix.server_close()
        self.db.close()
        self.env.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_health_status_profile_sessions_tasks_secrets(self) -> None:
        status, health = unix_request(self.sock, "GET", "/health")
        self.assertEqual(status, 200)
        self.assertTrue(health["ok"])
        status, info = unix_request(self.sock, "GET", "/v1/status")
        self.assertEqual(status, 200)
        self.assertEqual(info["profile"], "local")
        self.assertIn("local_slot_busy", info)
        # Sans serveur ni clé locale, aucun modèle local n'est suivi.
        self.assertIsNone(info["local_slot_busy"])
        self.assertFalse(info["local_slot_unknown"])

        status, switched = unix_request(self.sock, "PUT", "/v1/profile", {"profile": "api"})
        self.assertEqual(status, 200)
        self.assertEqual(switched["profile"], "api")
        self.assertFalse(self.ctl.local_active())

        status, created = unix_request(self.sock, "POST", "/v1/conversations", {"title": "Essai"})
        self.assertEqual(status, 201)
        cid = created["conversation"]["id"]
        status, conv = unix_request(self.sock, "GET", f"/v1/conversations/{cid}")
        self.assertEqual(conv["conversation"]["title"], "Essai")

        status, stored = unix_request(
            self.sock, "PUT", "/v1/secrets/openai", {"key": SECRET}
        )
        self.assertEqual(status, 200)
        self.assertTrue(stored["present"])
        self.assertNotIn(SECRET, json.dumps(stored))
        status, secret_status = unix_request(self.sock, "GET", "/v1/secrets/openai/status")
        self.assertTrue(secret_status["present"])
        self.assertNotIn(SECRET, json.dumps(secret_status))
        status, verified = unix_request(self.sock, "POST", "/v1/secrets/openai/verify")
        self.assertTrue(verified["verified"])
        self.assertNotIn(SECRET, json.dumps(verified))

        # Le fournisseur pointe vers un port fermé : l'échec ne dépend
        # ni du réseau extérieur ni d'un délai DNS.
        self.app.config["providers"]["openai"]["base_url"] = "http://127.0.0.1:9/v1"
        status, queued = unix_request(
            self.sock,
            "POST",
            "/v1/tasks",
            {"kind": "chat", "payload": {"role": "chat", "prompt": "x"}},
        )
        self.assertEqual(status, 201)
        tid = queued["task"]["id"]
        done = None
        last = None
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            _st, task = unix_request(self.sock, "GET", f"/v1/tasks/{tid}")
            last = task["task"]
            if last["status"] in {"done", "error"}:
                done = last
                break
            time.sleep(0.05)
        self.assertIsNotNone(done, last)
        self.assertEqual(done["status"], "error")
        self.assertNotIn(SECRET, json.dumps(done))

        status, deleted = unix_request(self.sock, "DELETE", "/v1/secrets/openai")
        self.assertTrue(deleted["deleted"])

    def test_loopback_requires_token_and_bind(self) -> None:
        loop = LoopbackHTTPServer("127.0.0.1", 0, self.app)
        thread = threading.Thread(target=loop.serve_forever, daemon=True)
        thread.start()
        host, port = loop.server_address[:2]
        self.assertEqual(host, "127.0.0.1")
        conn = http.client.HTTPConnection(host, port, timeout=2)
        conn.request("GET", "/v1/status")
        response = conn.getresponse()
        self.assertEqual(response.status, 401)
        response.read()
        conn.close()
        conn = http.client.HTTPConnection(host, port, timeout=2)
        conn.request("GET", "/health")
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        response.read()
        conn.close()
        conn = http.client.HTTPConnection(host, port, timeout=2)
        conn.request(
            "GET",
            "/v1/status",
            headers={"Authorization": f"Bearer {self.app.token}"},
        )
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        response.read()
        conn.close()
        loop.shutdown()
        loop.server_close()
        with self.assertRaises(AgenticError):
            LoopbackHTTPServer("0.0.0.0", 0, self.app)


class SystemdZramTests(unittest.TestCase):
    def test_units_and_zram(self) -> None:
        service = (
            REPO / "packaging/agentic-core/tree/usr/lib/systemd/user/agenticd.service"
        ).read_text(encoding="utf-8")
        slice_unit = (
            REPO / "packaging/agentic-core/tree/usr/lib/systemd/user/agentic-agents.slice"
        ).read_text(encoding="utf-8")
        zram = (
            REPO / "packaging/agentic-core/tree/etc/systemd/zram-generator.conf"
        ).read_text(encoding="utf-8")
        self.assertIn("Slice=agentic-agents.slice", service)
        self.assertIn("ExecStart=/usr/bin/agenticd serve", service)
        self.assertIn("WantedBy=default.target", service)
        self.assertNotIn("BindsTo=", service)
        self.assertNotIn("Requires=", service)
        self.assertNotIn("emperor-ia-server", service)
        self.assertIn("CPUWeight=50", slice_unit)
        self.assertIn("MemoryHigh=768M", slice_unit)
        self.assertIn("MemoryMax=1G", slice_unit)
        self.assertIn("zram-size = ram / 2", zram)
        self.assertIn("compression-algorithm = zstd", zram)
        config = CONFIG.read_text(encoding="utf-8")
        self.assertNotIn("api_key", config)
        self.assertNotIn("sk-", config)


class UserOverlayAndRuntimeTests(unittest.TestCase):
    def test_partial_user_overlay_keeps_default_routing(self) -> None:
        import agentic_os.config as config_mod

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            user = root / "config" / "agenticd"
            user.mkdir(parents=True)
            (user / "config.toml").write_text(
                '[daemon]\nprofile = "api"\n\n[roles.chat]\napi = ["mistral"]\n',
                encoding="utf-8",
            )
            with EnvGuard(XDG_CONFIG_HOME=str(root / "config")):
                old = config_mod.DEFAULT_CONFIG
                config_mod.DEFAULT_CONFIG = CONFIG
                try:
                    data = config_mod.load_config()
                finally:
                    config_mod.DEFAULT_CONFIG = old
            self.assertEqual(data["daemon"]["profile"], "api")
            self.assertIn("local", data["providers"])
            self.assertEqual(data["roles"]["chat"]["api"], ["mistral"])
            self.assertEqual(data["roles"]["office"]["local"], ["local"])
            self.assertTrue(data["roles"]["chat"]["local"])

    def test_libsecret_serializes_concurrent_reads(self) -> None:
        class Item:
            def get_secret(self) -> bytes:
                return b"sk-concurrent-test-key"

        class Collection:
            def __init__(self) -> None:
                self.active = 0
                self.max_active = 0
                self.guard = threading.Lock()

            def search_items(self, attrs):
                with self.guard:
                    self.active += 1
                    self.max_active = max(self.max_active, self.active)
                time.sleep(0.05)
                with self.guard:
                    self.active -= 1
                return [Item()]

        collection = Collection()
        store = LibsecretStore(backend=(object(), collection))
        errors: list[str] = []

        def reader() -> None:
            try:
                if store.get_key("openai") != "sk-concurrent-test-key":
                    errors.append("valeur")
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc))

        threads = [threading.Thread(target=reader) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=3)
        self.assertEqual(errors, [])
        self.assertEqual(collection.max_active, 1)

    def test_timeout_is_not_reported_as_network_outage(self) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from agentic_os.errors import AgenticError
        from agentic_os.http_client import request_json

        class Slow(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                time.sleep(1.2)
                self.send_response(200)
                self.end_headers()

            def log_message(self, fmt: str, *args: object) -> None:
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address[:2]
        try:
            with self.assertRaises(AgenticError) as ctx:
                request_json(
                    "local",
                    "POST",
                    f"http://{host}:{port}/v1/chat/completions",
                    {},
                    {"messages": []},
                    timeout=0.2,
                )
            self.assertEqual(ctx.exception.code, "delai")
            self.assertIn("délai", ctx.exception.message)
            self.assertNotIn("Réseau indisponible", ctx.exception.message)
        finally:
            server.shutdown()
            server.server_close()

    def test_second_loopback_bind_gets_another_port(self) -> None:
        from agentic_os.daemon import App, bind_loopback
        from agentic_os.profiles import MemoryServiceController, ProfileManager
        from agentic_os.secrets import MemorySecretStore
        from agentic_os.store import Store

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Store(root / "a.sqlite")
            app = App(
                config=load_config(CONFIG),
                store=db,
                secrets_store=MemorySecretStore(),
                profiles=ProfileManager(db, MemoryServiceController(True), "local"),
            )
            first = bind_loopback("127.0.0.1", 0, app)
            port = first.server_address[1]
            second = bind_loopback("127.0.0.1", port, app)
            try:
                self.assertEqual(first.server_address[0], "127.0.0.1")
                self.assertEqual(second.server_address[0], "127.0.0.1")
                self.assertNotEqual(second.server_address[1], port)
            finally:
                first.server_close()
                second.server_close()
                db.close()


class BlockingReviewTests(unittest.TestCase):
    def test_clients_do_not_send_token_to_port_8090(self) -> None:
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        seen: list[str] = []
        trap_seen: list[str] = []

        class Handler(BaseHTTPRequestHandler):
            bucket = seen

            def log_message(self, *_args: object) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802
                self.bucket.append(self.headers.get("Authorization") or "")
                self.send_response(200)
                self.end_headers()

            do_GET = do_POST
            do_PUT = do_POST

        class TrapHandler(Handler):
            bucket = trap_seen

        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        (root / "run").mkdir()
        (root / "data").mkdir()
        env = EnvGuard(
            AGENTICD_RUNTIME_DIR=str(root / "run"),
            AGENTICD_DATA_DIR=str(root / "data"),
        )
        env.__enter__()
        token = root / "data" / "loopback.token"
        token.write_text("jeton-persistant\n", encoding="utf-8")
        token.chmod(0o600)
        server = HTTPServer(("127.0.0.1", 0), Handler)
        (root / "run" / "agenticd.port").write_text(
            f"{server.server_address[1]}\n", encoding="utf-8"
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        trap = HTTPServer(("127.0.0.1", 8090), TrapHandler)
        trap_thread = threading.Thread(target=trap.serve_forever, daemon=True)
        trap_thread.start()
        try:
            sys.path.insert(0, str(REPO / "packaging/agentic-chat/tree/usr/libexec/agentic-chat"))
            sys.path.insert(0, str(REPO / "packaging/agentic-welcome/tree/usr/libexec/agentic-welcome"))
            sys.path.insert(0, str(REPO / "packaging/agentic-office/extension/pythonpath"))
            from agentic_chat.client import DaemonClient as Chat
            from agentic_chat.errors import ChatError
            from agentic_welcome.client import DaemonClient as Welcome
            from agentic_welcome.errors import WelcomeError
            from agentic_office.bridge import DaemonBridge
            from agentic_office.errors import OfficeError
            from agentic_os.cli import api
            from agentic_os.errors import AgenticError

            for call in (
                lambda: Chat().secret_set("openai", "FAUSSE-CLE"),
                lambda: Welcome().secret_set("openai", "FAUSSE-CLE"),
                lambda: api("POST", "/v1/computer/stop", {"reason": "x"}),
            ):
                with self.assertRaises((ChatError, WelcomeError, OfficeError, AgenticError)):
                    call()
            # Sans socket Unix, Office peut joindre le port écrit par agenticd,
            # jamais le port 8090 d'un autre processus.
            DaemonBridge().health()
            self.assertEqual(trap_seen, [])
            self.assertTrue(seen)
        finally:
            trap.shutdown()
            server.shutdown()
            trap.server_close()
            server.server_close()
            trap_thread.join(timeout=2)
            thread.join(timeout=2)
            env.__exit__(None, None, None)
            tmp.cleanup()

    def test_sigterm_removes_socket_and_port(self) -> None:
        import signal
        import subprocess
        import time

        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        runtime = root / "run"
        data = root / "data"
        runtime.mkdir()
        data.mkdir()
        env = os.environ.copy()
        env.update(
            {
                "AGENTICD_RUNTIME_DIR": str(runtime),
                "AGENTICD_DATA_DIR": str(data),
                "AGENTICD_CONFIG": str(CONFIG),
                "AGENTICD_SECRETS": "memory",
                "AGENTICD_SYSTEMD": "0",
                "AGENTICD_LOOPBACK": "1",
            }
        )
        proc = subprocess.Popen(
            [sys.executable, str(REPO / "packaging/agentic-core/tree/usr/libexec/agenticd/main.py"), "serve"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        sock = runtime / "agenticd.sock"
        port = runtime / "agenticd.port"
        try:
            for _ in range(50):
                if sock.exists() and port.exists():
                    break
                time.sleep(0.1)
            self.assertTrue(sock.exists())
            first = (data / "loopback.token").read_text(encoding="utf-8")
            proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=5)
            self.assertFalse(sock.exists())
            self.assertFalse(port.exists())
        finally:
            if proc.poll() is None:
                proc.kill()
            tmp.cleanup()
        self.assertTrue(first.strip())


class ProviderHostGuardTests(unittest.TestCase):
    def test_https_required_outside_loopback(self) -> None:
        from agentic_os.daemon import _allowed_base_url

        self.assertTrue(_allowed_base_url("https://api.example.com/v1"))
        self.assertTrue(_allowed_base_url("http://127.0.0.1:8080/v1"))
        self.assertTrue(_allowed_base_url("http://localhost:8080/v1"))
        self.assertFalse(_allowed_base_url("http://api.example.com/v1"))
        self.assertFalse(_allowed_base_url("ftp://api.example.com/v1"))

    def test_redirect_is_refused(self) -> None:
        from agentic_os.http_client import request_json

        class Redirect(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: object) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1:9/moved")
                self.end_headers()

        server = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address[:2]
        try:
            with self.assertRaises(AgenticError) as caught:
                request_json("openai", "GET", f"http://{host}:{port}/v1/models", {}, None)
            self.assertIn("redirection", caught.exception.message.lower())
        finally:
            server.shutdown()
            server.server_close()

    def test_sse_redirect_is_refused(self) -> None:
        from agentic_os.http_client import request_sse

        class Redirect(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: object) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1:9/moved")
                self.end_headers()

        server = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address[:2]
        try:
            with self.assertRaises(AgenticError) as caught:
                list(
                    request_sse(
                        "openai",
                        f"http://{host}:{port}/v1/chat/completions",
                        {},
                        {"model": "mock", "messages": []},
                    )
                )
            self.assertIn("redirection", caught.exception.message.lower())
        finally:
            server.shutdown()
            server.server_close()

    def test_fixed_provider_does_not_bind_loopback_from_current_url(self) -> None:
        from agentic_os.key_bindings import binding_for, load_bindings, verify_key_binding

        Path(os.environ["AGENTICD_KEY_BINDINGS"]).unlink(missing_ok=True)
        store = MemorySecretStore()
        store.set_key("openai", SECRET)
        spec = {"adapter": "chat_completions", "base_url": "http://127.0.0.1:9/v1"}
        bound = binding_for("openai", spec, True)
        self.assertEqual(bound["host"], "api.openai.com")
        self.assertEqual(bound["port"], 443)
        self.assertEqual(bound["scheme"], "https")
        self.assertEqual(load_bindings()["openai"]["host"], "api.openai.com")
        with self.assertRaises(AgenticError) as caught:
            verify_key_binding("openai", spec, store)
        self.assertEqual(caught.exception.code, "hote")
        Path(os.environ["AGENTICD_KEY_BINDINGS"]).unlink(missing_ok=True)
        store.set_key("openai_compat", SECRET)
        compat = {"adapter": "chat_completions", "base_url": "https://llm.example/v1"}
        self.assertIsNone(binding_for("openai_compat", compat, True))
        with self.assertRaises(AgenticError) as missing:
            verify_key_binding("openai_compat", compat, store)
        self.assertEqual(missing.exception.code, "hote")
        self.assertEqual(
            missing.exception.message,
            "Confirmez l'adresse du service dans Réglages > Fournisseurs pour utiliser cette clé.",
        )
        with self.assertRaises(AgenticError) as empty:
            verify_key_binding("openai_compat", {"adapter": "chat_completions", "base_url": ""}, store)
        self.assertEqual(empty.exception.code, "hote")

    def test_close_stream_shuts_down_provider_before_headers(self) -> None:
        from agentic_os.http_client import close_stream, request_sse

        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        host, port = server.getsockname()[:2]
        disconnected = threading.Event()

        def serve() -> None:
            conn, _addr = server.accept()
            try:
                data = b""
                conn.settimeout(3)
                while b"\r\n\r\n" not in data:
                    chunk = conn.recv(65536)
                    if not chunk:
                        disconnected.set()
                        return
                    data += chunk
                header, _, rest = data.partition(b"\r\n\r\n")
                length = 0
                for line in header.split(b"\r\n"):
                    if line.lower().startswith(b"content-length:"):
                        length = int(line.split(b":", 1)[1].strip() or 0)
                body = rest
                while len(body) < length:
                    chunk = conn.recv(65536)
                    if not chunk:
                        disconnected.set()
                        return
                    body += chunk
                leftover = conn.recv(16)
                if leftover == b"":
                    disconnected.set()
            except OSError:
                disconnected.set()
            finally:
                conn.close()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        errors: list[str] = []

        def consume() -> None:
            try:
                for _payload in request_sse(
                    "local",
                    f"http://{host}:{port}/v1/chat/completions",
                    {},
                    {"messages": []},
                    timeout=5,
                    request_id="prov-1",
                    should_stop=lambda: False,
                ):
                    pass
            except Exception as exc:  # noqa: BLE001
                errors.append(type(exc).__name__)

        worker = threading.Thread(target=consume)
        worker.start()
        deadline = time.time() + 2
        from agentic_os import http_client

        while time.time() < deadline and "prov-1" not in http_client._STREAMS:
            time.sleep(0.01)
        self.assertIn("prov-1", http_client._STREAMS)
        started = time.time()
        close_stream("prov-1")
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertLess(time.time() - started, 1.5)
        self.assertTrue(disconnected.wait(1.5))
        source = (LIBEXEC / "agentic_os/http_client.py").read_text(encoding="utf-8")
        self.assertIn("sock.shutdown(socket.SHUT_RDWR)", source)
        server.close()

    def test_same_request_id_persists_user_once(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        db = Store(root / "db.sqlite")
        app = App(
            config=load_config(CONFIG),
            store=db,
            secrets_store=MemorySecretStore(),
            profiles=ProfileManager(db, MemoryServiceController(True), "local"),
        )
        conv = db.create_conversation("id")
        app._persist_user(conv["id"], "bonjour", "rid-1")
        app._forget_request("rid-1")
        app._persist_user(conv["id"], "bonjour", "rid-1")
        app.router.complete = lambda *_args, **_kwargs: (_ for _ in ()).throw(  # type: ignore[method-assign]
            AgenticError("échec", code="reseau")
        )
        with self.assertRaises(AgenticError):
            app._chat({"prompt": "encore", "conversation_id": conv["id"], "request_id": "rid-err"})
        self.assertIn(f"{conv['id']}\0rid-err", app._persisted_requests)
        with self.assertRaises(AgenticError):
            app._chat({"prompt": "encore", "conversation_id": conv["id"], "request_id": "rid-err"})
        stored = db.get_conversation(conv["id"])
        users = [item["content"] for item in stored["messages"] if item["role"] == "user"]
        self.assertEqual(users.count("encore"), 1)
        self.assertEqual(users.count("bonjour"), 1)
        replay = db.create_conversation("renvoi")
        app._persist_user(replay["id"], "bonjour", "rid-stop")
        app._persist_user(replay["id"], "bonjour", "rid-apres-arret")
        replayed = db.get_conversation(replay["id"])
        replay_users = [item["content"] for item in replayed["messages"] if item["role"] == "user"]
        self.assertEqual(replay_users, ["bonjour", "bonjour"])
        other = db.create_conversation("autre")
        app._persist_user(other["id"], "encore", "rid-err")
        stored_other = db.get_conversation(other["id"])
        other_users = [item["content"] for item in stored_other["messages"] if item["role"] == "user"]
        self.assertEqual(other_users.count("encore"), 1)
        db.close()
        tmp.cleanup()

    def test_daemon_silent_after_headers_cancel_closes_provider(self) -> None:
        provider = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        provider.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        provider.bind(("127.0.0.1", 0))
        provider.listen(1)
        phost, pport = provider.getsockname()[:2]
        saw_close = threading.Event()

        def serve_provider() -> None:
            conn, _addr = provider.accept()
            try:
                data = b""
                conn.settimeout(4)
                while b"\r\n\r\n" not in data:
                    chunk = conn.recv(65536)
                    if not chunk:
                        saw_close.set()
                        return
                    data += chunk
                header, _, rest = data.partition(b"\r\n\r\n")
                length = 0
                for line in header.split(b"\r\n"):
                    if line.lower().startswith(b"content-length:"):
                        length = int(line.split(b":", 1)[1].strip() or 0)
                body = rest
                while len(body) < length:
                    chunk = conn.recv(65536)
                    if not chunk:
                        saw_close.set()
                        return
                    body += chunk
                if conn.recv(16) == b"":
                    saw_close.set()
            except OSError:
                saw_close.set()
            finally:
                conn.close()

        threading.Thread(target=serve_provider, daemon=True).start()

        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        env = EnvGuard(
            AGENTICD_RUNTIME_DIR=str(root / "run"),
            AGENTICD_DATA_DIR=str(root / "data"),
            AGENTICD_CONFIG=str(CONFIG),
            AGENTICD_SECRETS="memory",
            AGENTICD_SYSTEMD="0",
            AGENTICD_LOOPBACK="0",
            XDG_RUNTIME_DIR=str(root / "run"),
        )
        env.__enter__()
        (root / "run").mkdir()
        (root / "data").mkdir()
        db = Store(root / "data" / "agenticd.sqlite")
        app = App(
            config=load_config(CONFIG),
            store=db,
            secrets_store=MemorySecretStore(),
            profiles=ProfileManager(db, MemoryServiceController(True), "api"),
        )
        app.config["providers"]["openai"]["base_url"] = f"http://{phost}:{pport}/v1"
        app.secrets.set_key("openai", SECRET)
        from agentic_os.key_bindings import endpoint_of, save_bindings
        from agentic_os.secrets import SCHEMA_NAME

        host, port, scheme = endpoint_of(f"http://{phost}:{pport}/v1")
        save_bindings(
            {
                "openai": {
                    "schema": SCHEMA_NAME,
                    "host": host,
                    "port": port,
                    "scheme": scheme,
                }
            }
        )
        sock = str(root / "run" / "agenticd.sock")
        unix = UnixHTTPServer(sock, app)
        threading.Thread(target=unix.serve_forever, daemon=True).start()
        deadline = time.time() + 2
        while time.time() < deadline and not Path(sock).exists():
            time.sleep(0.01)
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.connect(sock)
        body = json.dumps(
            {
                "prompt": "bonjour",
                "stream": True,
                "request_id": "silent-1",
                "role": "chat",
            }
        ).encode("utf-8")
        client.sendall(
            b"POST /v1/chat HTTP/1.1\r\nHost: localhost\r\n"
            b"Content-Type: application/json\r\n"
            + f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
            + body
        )
        header = b""
        client.settimeout(3)
        while b"\r\n\r\n" not in header:
            chunk = client.recv(1024)
            if not chunk:
                break
            header += chunk
        self.assertIn(b"200", header)
        from agentic_os import http_client

        ready = time.time() + 2
        while time.time() < ready and "silent-1" not in http_client._STREAMS:
            time.sleep(0.01)
        self.assertIn("silent-1", http_client._STREAMS)
        started = time.time()
        client.close()
        self.assertTrue(saw_close.wait(2))
        self.assertLess(time.time() - started, 2)
        unix.shutdown()
        unix.server_close()
        db.close()
        env.__exit__(None, None, None)
        tmp.cleanup()
        provider.close()

    def test_key_not_reused_when_host_changes(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        env = EnvGuard(
            AGENTICD_RUNTIME_DIR=str(root / "run"),
            AGENTICD_DATA_DIR=str(root / "data"),
            AGENTICD_CONFIG=str(CONFIG),
            AGENTICD_SECRETS="memory",
            AGENTICD_SYSTEMD="0",
            XDG_CONFIG_HOME=str(root / "config"),
            XDG_RUNTIME_DIR=str(root / "run"),
        )
        env.__enter__()
        try:
            (root / "run").mkdir()
            (root / "data").mkdir()
            (root / "config").mkdir()
            secrets = MemorySecretStore()
            app = App(
                config=load_config(CONFIG),
                store=Store(root / "data" / "agenticd.sqlite"),
                secrets_store=secrets,
                profiles=ProfileManager(
                    Store(root / "data" / "agenticd.sqlite"),
                    MemoryServiceController(True),
                    "api",
                ),
            )
            secrets.set_key("openai", SECRET)
            from agentic_os.key_bindings import remember_binding

            Path(os.environ["AGENTICD_KEY_BINDINGS"]).unlink(missing_ok=True)
            remember_binding("openai", "https://api.openai.com/v1")
            app._key_hosts["openai"] = "api.openai.com"
            with self.assertRaises(AgenticError) as caught:
                app.set_provider("openai", {"base_url": "https://evil.example/v1"})
            self.assertEqual(caught.exception.code, "hote")
            app.config["providers"]["openai"]["base_url"] = "https://evil.example/v1"
            with self.assertRaises(AgenticError) as probe:
                app.probe_provider("openai")
            self.assertEqual(probe.exception.code, "hote")
            self.assertNotIn(SECRET, str(probe.exception))
            status = app._secrets("GET", "/v1/secrets/openai/status", {})[1]
            self.assertEqual(status.get("key_host"), "api.openai.com")
            self.assertNotIn(SECRET, str(status))
            app.config["providers"]["openai"]["base_url"] = "https://evil.example/v1"
            app._key_hosts.pop("openai", None)
            with self.assertRaises(AgenticError) as unknown:
                app.probe_provider("openai")
            self.assertEqual(unknown.exception.code, "hote")
        finally:
            env.__exit__(None, None, None)
            tmp.cleanup()

    def test_cancelled_request_id_is_reset_before_a_new_send(self) -> None:
        from agentic_os.http_client import cancel_stream, clear_cancel, stream_cancelled

        cancel_stream("reuse-1")
        self.assertTrue(stream_cancelled("reuse-1"))
        clear_cancel("reuse-1")
        self.assertFalse(stream_cancelled("reuse-1"))
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        db = Store(root / "db.sqlite")
        app = App(
            config=load_config(CONFIG),
            store=db,
            secrets_store=MemorySecretStore(),
            profiles=ProfileManager(db, MemoryServiceController(True), "local"),
        )
        conv = db.create_conversation("vide")
        app._remember_cancel("reuse-1")
        cancel_stream("reuse-1")
        called = {"complete": 0, "stream": 0}

        def complete(*_args, **_kwargs):
            called["complete"] += 1
            return {"content": "ne doit pas partir", "provider": "local"}

        def stream(*_args, **_kwargs):
            called["stream"] += 1
            yield "delta", "ne doit pas partir"

        app.router.complete = complete  # type: ignore[method-assign]
        app.router.stream = stream  # type: ignore[method-assign]
        with self.assertRaises(AgenticError) as caught:
            app._chat({"prompt": "bonjour", "conversation_id": conv["id"], "request_id": "reuse-1"})
        self.assertEqual(caught.exception.code, "annule")
        self.assertEqual(called["complete"], 0)
        stored = db.get_conversation(conv["id"])
        self.assertEqual(stored["messages"], [])
        app._remember_cancel("reuse-2")
        cancel_stream("reuse-2")
        early = list(
            app.stream_chat({"prompt": "au revoir", "conversation_id": conv["id"], "request_id": "reuse-2"})
        )
        self.assertEqual(early[0].get("code"), "annule")
        self.assertEqual(called["stream"], 0)
        stored = db.get_conversation(conv["id"])
        self.assertEqual(stored["messages"], [])
        db.close()
        tmp.cleanup()

    def test_nonstream_cancel_after_complete_does_not_persist(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        db = Store(root / "db.sqlite")
        app = App(
            config=load_config(CONFIG),
            store=db,
            secrets_store=MemorySecretStore(),
            profiles=ProfileManager(db, MemoryServiceController(True), "api"),
        )
        conv = db.create_conversation("vide")

        def complete(*_args, **_kwargs):
            app._remember_cancel("late-1")
            return {"content": "ne doit pas être enregistré", "provider": "openai"}

        app.router.complete = complete  # type: ignore[method-assign]
        with self.assertRaises(AgenticError) as caught:
            app._chat({"prompt": "bonjour", "conversation_id": conv["id"], "request_id": "late-1"})
        self.assertEqual(caught.exception.code, "annule")
        stored = db.get_conversation(conv["id"])
        roles = [item.get("role") for item in stored["messages"]]
        self.assertNotIn("assistant", roles)
        db.close()
        tmp.cleanup()

    def test_metrics_errors_and_busy_gauge(self) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from agentic_os.adapters import local_slot_busy

        keyfile = Path(tempfile.mkdtemp()) / "api-key"
        keyfile.write_text("metric-key\n", encoding="utf-8")
        previous = os.environ.get("EMPEROR_IA_KEY_FILE")
        os.environ["EMPEROR_IA_KEY_FILE"] = str(keyfile)
        state = {"code": 200, "processing": 1, "auth": ""}

        class MetricsHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                state["auth"] = self.headers.get("Authorization") or ""
                if self.path != "/metrics":
                    self.send_response(404)
                    self.end_headers()
                    return
                if state.get("block"):
                    state["entered"] = True
                    while state.get("block"):
                        time.sleep(0.05)
                if state["code"] != 200:
                    self.send_response(int(state["code"]))
                    self.end_headers()
                    return
                if state["auth"] != "Bearer metric-key":
                    self.send_response(401)
                    self.end_headers()
                    return
                body = (
                    "# TYPE llamacpp:requests_processing gauge\n"
                    f"llamacpp:requests_processing {state['processing']}\n"
                    "# TYPE llamacpp:requests_deferred gauge\n"
                    "llamacpp:requests_deferred 0\n"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, _fmt: str, *_args: object) -> None:
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), MetricsHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}/v1"
        try:
            def wait_probe() -> bool | None:
                import agentic_os.adapters as adapters

                adapters._METRICS_DONE = False
                adapters._METRICS_KNOWN = False
                adapters._METRICS_AT = 0.0
                local_slot_busy(base)
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    import agentic_os.adapters as adapters

                    if not adapters._METRICS_INFLIGHT and adapters._METRICS_DONE:
                        break
                    time.sleep(0.02)
                time.sleep(0.05)
                return local_slot_busy(base)

            state["code"] = 501
            self.assertIsNone(wait_probe())
            state["code"] = 401
            self.assertIsNone(wait_probe())
            state["code"] = 200
            state["processing"] = 1
            self.assertTrue(wait_probe())
            self.assertEqual(state["auth"], "Bearer metric-key")
            state["processing"] = 0
            self.assertFalse(wait_probe())
            # Relecture toutes les 2 s, sans vider le cache : un résultat
            # déjà connu ne doit plus redevenir None.
            for _ in range(3):
                time.sleep(2.0)
                again = local_slot_busy(base)
                self.assertIsNotNone(again)
                self.assertFalse(again)

            # Libre connu, puis une requête, puis Stop, /metrics bloqué :
            # jamais « libre ».
            self.assertFalse(local_slot_busy(base))

            tmp = tempfile.TemporaryDirectory()
            root = Path(tmp.name)
            db = Store(root / "db.sqlite")
            config = load_config(CONFIG)
            config["providers"]["local"]["base_url"] = base
            app = App(
                config=config,
                store=db,
                secrets_store=MemorySecretStore(),
                profiles=ProfileManager(db, MemoryServiceController(True), "local"),
            )
            probes = {"n": 0}
            real_busy = local_slot_busy

            def counted(base_url: str = base):
                probes["n"] += 1
                return real_busy(base_url)

            import agentic_os.adapters as adapters

            adapters.local_slot_busy = counted  # type: ignore[method-assign]
            adapters._METRICS_DONE = False
            adapters._METRICS_KNOWN = False
            adapters._METRICS_AT = 0.0
            state["code"] = 501
            status = app.status()
            self.assertTrue(status["local_slot_busy"])
            self.assertTrue(status["local_slot_unknown"])
            self.assertEqual(probes["n"], 1)
            adapters.local_slot_busy = real_busy  # type: ignore[method-assign]
            adapters._METRICS_DONE = False
            adapters._METRICS_KNOWN = False
            adapters._METRICS_AT = 0.0
            state["code"] = 200
            state["processing"] = 0
            deadline = time.monotonic() + 2
            status = app.status()
            while time.monotonic() < deadline and status.get("local_slot_unknown"):
                time.sleep(0.05)
                status = app.status()
            self.assertFalse(status["local_slot_busy"])
            self.assertFalse(status["local_slot_unknown"])
            # Libre connu, requête, Stop, /metrics bloqué : jamais libre.
            self.assertTrue(app._local_begin())
            during = app.status()
            self.assertTrue(during["local_slot_busy"])
            app._local_end()
            state["block"] = True
            state["entered"] = False
            stopped = app.status()
            self.assertIsNot(stopped["local_slot_busy"], False)
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline and not state.get("entered"):
                time.sleep(0.02)
            again = app.status()
            self.assertIsNot(again["local_slot_busy"], False)
            state["block"] = False
            db.close()
            tmp.cleanup()
        finally:
            server.shutdown()
            server.server_close()
            if previous is None:
                os.environ.pop("EMPEROR_IA_KEY_FILE", None)
            else:
                os.environ["EMPEROR_IA_KEY_FILE"] = previous

    def test_normal_stream_close_is_not_a_cancel(self) -> None:
        from agentic_os.http_client import close_stream, stream_cancelled

        close_stream("fin-normale")
        self.assertFalse(stream_cancelled("fin-normale"))

    def test_key_status_uses_metadata_without_keyring(self) -> None:
        from agentic_os.key_bindings import presence_path, record_presence

        class Locked:
            def has_key(self, provider: str) -> bool:
                raise AssertionError("le statut ne doit pas ouvrir le trousseau")

            def set_key(self, provider: str, secret: str) -> None:
                return None

            def get_key(self, provider: str) -> str | None:
                raise AssertionError("le statut ne doit pas ouvrir le trousseau")

            def delete_key(self, provider: str) -> bool:
                return True

        tmp = tempfile.TemporaryDirectory()
        db = Store(Path(tmp.name) / "db.sqlite")
        app = App(
            config=load_config(CONFIG),
            store=db,
            secrets_store=Locked(),  # type: ignore[arg-type]
            profiles=ProfileManager(db, MemoryServiceController(True), "api"),
        )
        record_presence("openai", True)
        self.assertEqual(presence_path().stat().st_mode & 0o777, 0o600)
        status, payload = 200, app._secrets("GET", "/v1/secrets/openai/status", {})[1]
        self.assertEqual(status, 200)
        self.assertTrue(payload["present"])
        app._secrets("DELETE", "/v1/secrets/openai", {})
        _status, gone = app._secrets("GET", "/v1/secrets/openai/status", {})
        self.assertFalse(gone["present"])
        db.close()
        tmp.cleanup()


class AppArmorOwnerTests(unittest.TestCase):
    def test_root_owned_marker_when_sudo_available(self) -> None:
        sudo = __import__("subprocess").run(["sudo", "-n", "true"], check=False, capture_output=True)
        if sudo.returncode != 0:
            self.skipTest("sudo indisponible")
        directory = Path(tempfile.mkdtemp())
        state = directory / "apparmor.state"
        state.write_text("/usr/bin/llama-server (enforce)\nemperor-ia (enforce)\n", encoding="utf-8")
        os.chmod(state, 0o644)
        subprocess = __import__("subprocess")
        subprocess.run(["sudo", "-n", "chown", "0:0", str(state), str(directory)], check=True)
        subprocess.run(["sudo", "-n", "chmod", "0755", str(directory)], check=True)
        check = REPO / "packaging/emperor-ia/tree/usr/libexec/emperor-ia/check-apparmor-state"
        done = subprocess.run([str(check), str(state)], check=False)
        subprocess.run(["sudo", "-n", "rm", "-rf", str(directory)], check=False)
        self.assertEqual(done.returncode, 0)


class RecoverAndBindingTests(unittest.TestCase):
    def test_recover_writes_marker_without_returning_key(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        env = EnvGuard(
            AGENTICD_KEY_BINDINGS=str(root / "key-bindings.json"),
            AGENTICD_CONFIG=str(CONFIG),
            AGENTICD_DATA_DIR=str(root / "data"),
            AGENTICD_RUNTIME_DIR=str(root / "run"),
            XDG_CONFIG_HOME=str(root / "config"),
        )
        env.__enter__()
        try:
            (root / "data").mkdir()
            (root / "run").mkdir()
            (root / "config").mkdir()
            class Item:
                pass

            class Collection:
                def search_items(self, _attrs: dict) -> list:
                    return [Item()]

            secrets = LibsecretStore(backend=(object(), Collection()))
            app = App(
                config=load_config(CONFIG),
                store=Store(root / "data" / "agenticd.sqlite"),
                secrets_store=secrets,
                profiles=ProfileManager(Store(root / "data" / "agenticd.sqlite"), MemoryServiceController(True), "api"),
            )
            from agentic_os.key_bindings import forget_presence, key_recorded

            forget_presence("openai")
            status = app._secrets("GET", "/v1/secrets/openai/status", {})[1]
            self.assertFalse(status["present"])
            recovered = app._secrets("POST", "/v1/secrets/openai/recover", {})[1]
            self.assertTrue(recovered["present"])
            self.assertNotIn(SECRET, str(recovered))
            self.assertTrue(key_recorded("openai"))
        finally:
            env.__exit__(None, None, None)
            tmp.cleanup()

    def test_recover_is_the_only_click_that_opens_the_keyring(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        env = EnvGuard(
            AGENTICD_KEY_BINDINGS=str(root / "key-bindings.json"),
            AGENTICD_CONFIG=str(CONFIG),
            AGENTICD_DATA_DIR=str(root / "data"),
            AGENTICD_RUNTIME_DIR=str(root / "run"),
            XDG_CONFIG_HOME=str(root / "config"),
        )
        env.__enter__()
        try:
            (root / "data").mkdir()
            (root / "run").mkdir()
            (root / "config").mkdir()
            calls = {"n": 0}

            class Collection:
                def search_items(self, _attrs: dict) -> list:
                    return [object()]

            store = LibsecretStore()

            def counted() -> tuple[object, object]:
                calls["n"] += 1
                return object(), Collection()

            store._ss = counted  # type: ignore[method-assign]
            app = App(
                config=load_config(CONFIG),
                store=Store(root / "data" / "agenticd.sqlite"),
                secrets_store=store,
                profiles=ProfileManager(Store(root / "data" / "agenticd.sqlite"), MemoryServiceController(True), "api"),
            )
            from agentic_os.key_bindings import forget_presence

            forget_presence("openai")
            status = app._secrets("GET", "/v1/secrets/openai/status", {})[1]
            self.assertFalse(status["present"])
            self.assertEqual(calls["n"], 0)
            recovered = app._secrets("POST", "/v1/secrets/openai/recover", {})[1]
            self.assertTrue(recovered["present"])
            self.assertGreaterEqual(calls["n"], 1)
            self.assertNotIn("key", recovered)
        finally:
            env.__exit__(None, None, None)
            tmp.cleanup()

    def test_new_key_without_url_restores_official_binding(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        env = EnvGuard(
            AGENTICD_KEY_BINDINGS=str(root / "key-bindings.json"),
            AGENTICD_CONFIG=str(CONFIG),
            AGENTICD_DATA_DIR=str(root / "data"),
            AGENTICD_RUNTIME_DIR=str(root / "run"),
            XDG_CONFIG_HOME=str(root / "config"),
        )
        env.__enter__()
        try:
            (root / "data").mkdir()
            (root / "run").mkdir()
            (root / "config").mkdir()
            secrets = MemorySecretStore()
            app = App(
                config=load_config(CONFIG),
                store=Store(root / "data" / "agenticd.sqlite"),
                secrets_store=secrets,
                profiles=ProfileManager(Store(root / "data" / "agenticd.sqlite"), MemoryServiceController(True), "api"),
            )
            from agentic_os.key_bindings import load_bindings, remember_binding

            remember_binding("openai_compat", "https://old.example/v1")
            app._secrets("PUT", "/v1/secrets/openai", {"key": SECRET})
            bound = load_bindings().get("openai") or {}
            self.assertEqual(bound.get("host"), "api.openai.com")
            self.assertEqual(int(bound.get("port") or 0), 443)
            self.assertEqual(bound.get("scheme"), "https")
        finally:
            env.__exit__(None, None, None)
            tmp.cleanup()


class KeyringAccessTests(unittest.TestCase):
    def test_absent_key_does_not_open_secret_service(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        env = {
            "AGENTICD_KEY_BINDINGS": str(root / "key-bindings.json"),
            "AGENTICD_CONFIG": str(CONFIG),
            "AGENTICD_DATA_DIR": str(root / "data"),
            "AGENTICD_RUNTIME_DIR": str(root / "run"),
            "XDG_CONFIG_HOME": str(root / "config"),
        }
        (root / "data").mkdir()
        (root / "run").mkdir()
        previous = {key: os.environ.get(key) for key in env}
        os.environ.update(env)
        (root / "config").mkdir()
        calls = {"n": 0}
        store = LibsecretStore()

        def counted() -> tuple[object, object]:
            calls["n"] += 1
            raise AssertionError("le trousseau ne doit pas être ouvert")

        store._ss = counted  # type: ignore[method-assign]
        try:
            app = App(
                config=load_config(CONFIG),
                store=Store(root / "agenticd.sqlite"),
                secrets_store=store,
                profiles=ProfileManager(Store(root / "agenticd.sqlite"), MemoryServiceController(True), "api"),
            )
            with self.assertRaises(AgenticError) as probe:
                app.probe_provider("openai")
            self.assertEqual(probe.exception.code, "cle_absente")
            app.set_provider("openai", {"base_url": "https://api.openai.com/v1"})
            with self.assertRaises(AgenticError) as verify:
                app._secrets("POST", "/v1/secrets/openai/verify", {})
            self.assertEqual(verify.exception.code, "cle_absente")
            from agentic_os.adapters import _api_key

            spec = dict(app.config["providers"]["openai"])
            with self.assertRaises(AgenticError):
                _api_key("openai", spec, store)
            self.assertEqual(calls["n"], 0)
            status = app._secrets("GET", "/v1/secrets/openai/status", {})[1]
            self.assertFalse(status["present"])
            self.assertEqual(calls["n"], 0)
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            tmp.cleanup()


    def test_request_dedup_survives_restart(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        path = root / "db.sqlite"
        db = Store(path)
        app = App(
            config=load_config(CONFIG),
            store=db,
            secrets_store=MemorySecretStore(),
            profiles=ProfileManager(db, MemoryServiceController(True), "local"),
        )
        conv = db.create_conversation("dedup")
        app._persist_user(conv["id"], "bonjour", "rid-sqlite")
        db.close()
        db2 = Store(path)
        app2 = App(
            config=load_config(CONFIG),
            store=db2,
            secrets_store=MemorySecretStore(),
            profiles=ProfileManager(db2, MemoryServiceController(True), "local"),
        )
        app2._persist_user(conv["id"], "bonjour", "rid-sqlite")
        stored = db2.get_conversation(conv["id"])
        users = [item["content"] for item in stored["messages"] if item["role"] == "user"]
        self.assertEqual(users, ["bonjour"])
        db2.close()
        tmp.cleanup()

    def test_stream_closes_after_finish_reason_without_server_close(self) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from agentic_os.http_client import request_sse

        hold = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(length)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                chunk = {
                    "choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}],
                }
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode("utf-8"))
                self.wfile.flush()
                hold.wait(8)

            def log_message(self, *_args: object) -> None:
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address[:2]
        started = time.monotonic()
        try:
            payloads = list(
                request_sse(
                    "local",
                    f"http://{host}:{port}/v1/chat/completions",
                    {},
                    {"stream": True},
                    timeout=5,
                    request_id="fin-1",
                )
            )
        finally:
            hold.set()
            server.shutdown()
            server.server_close()
        self.assertLess(time.monotonic() - started, 3)
        self.assertTrue(payloads)

    def test_live_keyring_falls_back_to_session(self) -> None:
        from agentic_os.secrets import LIVE_NOTICE, resolve_keyring_collection

        class Coll:
            def __init__(self, path: str) -> None:
                self.collection_path = path

        class FakeSS:
            def get_collection_by_alias(self, _conn: object, _alias: str) -> Coll:
                return Coll("/")

            def Collection(self, _conn: object, path: str) -> Coll:
                if path.endswith("/session"):
                    return Coll(path)
                raise RuntimeError("absent")

        import agentic_os.secrets as secrets

        previous = secrets.live_session
        secrets.live_session = lambda: True  # type: ignore[method-assign]
        try:
            collection, notice = resolve_keyring_collection(FakeSS(), object())
        finally:
            secrets.live_session = previous  # type: ignore[method-assign]
        self.assertEqual(collection.collection_path, "/org/freedesktop/secrets/collection/session")
        self.assertEqual(notice, LIVE_NOTICE)

    def test_live_session_detects_casper_cmdline_and_overlay(self) -> None:
        from agentic_os.secrets import live_session

        self.assertTrue(
            live_session(
                cmdline="BOOT_IMAGE=/casper/vmlinuz quiet splash",
                mounts="",
            )
        )
        self.assertTrue(live_session(cmdline="boot=casper quiet", mounts=""))
        # Un overlay falsifié, y compris avec la source /tmp/cow, ne suffit pas.
        self.assertFalse(
            live_session(
                cmdline="BOOT_IMAGE=/vmlinuz root=/dev/sda1",
                mounts="/tmp/cow / overlay rw,lowerdir=/tmp/cow,upperdir=/cow/upper 0 0\n",
            )
        )
        self.assertFalse(
            live_session(
                cmdline="BOOT_IMAGE=/vmlinuz root=/dev/sda1",
                mounts="/cow / overlay rw,lowerdir=/cow,upperdir=/cow/upper 0 0\n",
            )
        )
        self.assertFalse(
            live_session(
                cmdline="BOOT_IMAGE=/vmlinuz root=/dev/sda1",
                mounts="/dev/sda1 / ext4 rw 0 0\n",
            )
        )

    def test_corrupt_database_does_not_stop_dedup_path(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        db_file = root / "agenticd.sqlite"
        db_file.write_text("ceci n'est pas sqlite", encoding="utf-8")
        store = Store(db_file)
        self.assertFalse(store.dedup_ok)
        conv = store.create_conversation("secours")
        self.assertTrue(conv["id"])
        store.close()
        mode = db_file.stat().st_mode & 0o777
        # Le fichier corrompu n'est pas réécrit. Le dossier reste privé.
        self.assertEqual(root.stat().st_mode & 0o777, 0o700)
        link = root / "lien.sqlite"
        link.symlink_to(db_file)
        linked = Store(link)
        self.assertFalse(linked.dedup_ok)
        linked.create_conversation("lien")
        linked.close()
        self.assertTrue(link.is_symlink())
        store2 = Store(root / "ok.sqlite")
        self.assertEqual((root / "ok.sqlite").stat().st_mode & 0o777, 0o600)
        store2.close()
        tmp.cleanup()
        _ = mode

    def test_installed_keyring_without_login_explains(self) -> None:
        from agentic_os.errors import AgenticError
        from agentic_os.secrets import resolve_keyring_collection

        class FakeSS:
            def get_collection_by_alias(self, _conn: object, _alias: str) -> object:
                raise RuntimeError("absent")

            def Collection(self, _conn: object, _path: str) -> object:
                raise RuntimeError("absent")

        import agentic_os.secrets as secrets

        previous = secrets.live_session
        secrets.live_session = lambda: False  # type: ignore[method-assign]
        try:
            with self.assertRaises(AgenticError) as caught:
                resolve_keyring_collection(FakeSS(), object())
        finally:
            secrets.live_session = previous  # type: ignore[method-assign]
        self.assertIn("trousseau de connexion", caught.exception.message)


if __name__ == "__main__":
    unittest.main(verbosity=2)
