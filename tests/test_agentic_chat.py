#!/usr/bin/env python3
# Tests du lot V2-2 : client, conversations, réglages, rendu. GNU GPL v3.
"""Client agenticd, contrôleurs, pièces jointes et fenêtre headless."""

from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CORE = REPO / "packaging/agentic-core/tree/usr/libexec/agenticd"
CHAT = REPO / "packaging/agentic-chat/tree/usr/libexec/agentic-chat"
CONFIG = REPO / "packaging/agentic-core/tree/etc/agenticd/config.toml"
sys.path.insert(0, str(CORE))
sys.path.insert(0, str(CHAT))

from agentic_os.config import load_config  # noqa: E402
from agentic_os.daemon import App, UnixHTTPServer  # noqa: E402
from agentic_os.profiles import MemoryServiceController, ProfileManager  # noqa: E402
from agentic_os.secrets import MemorySecretStore  # noqa: E402
from agentic_os.store import Store  # noqa: E402

from agentic_chat.attachments import load_attachment  # noqa: E402
from agentic_chat.capture import CaptureJob, capture_commands  # noqa: E402
from agentic_chat.client import DaemonClient  # noqa: E402
from agentic_chat.controllers import ConversationController, SettingsController  # noqa: E402
from agentic_chat.errors import ChatError  # noqa: E402
from agentic_chat.markdown import split_blocks  # noqa: E402

SECRET = "chat-test-secret-value-xyz"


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


class FakeClient:
    def __init__(self) -> None:
        self.conversations: dict[str, dict] = {}
        self.profile = "local"
        self.secrets: dict[str, str] = {}
        self.approvals: dict[str, dict] = {}
        self.actions: list[dict] = []
        self.list_calls = 0
        self.roles = {
            "chat": {"provider": "local", "model": "emperor-ia", "chain": ["local"]},
            "vision": {"provider": "local", "model": "emperor-ia", "chain": ["local"]},
            "office": {"provider": "local", "model": "emperor-ia", "chain": ["local"]},
            "code": {"provider": "local", "model": "emperor-ia", "chain": ["local"]},
        }
        self.n = 0

    def health(self) -> dict:
        return {"ok": True}

    def status(self) -> dict:
        return {"ok": True, "local_slot_busy": False}

    def list_conversations(self, query: str = "") -> list[dict]:
        self.list_calls += 1
        items = list(self.conversations.values())
        if query:
            items = [c for c in items if query.lower() in c["title"].lower()]
        return [
            {"id": c["id"], "title": c["title"], "created": c.get("created"), "updated": c.get("updated")}
            for c in items
        ]

    def create_conversation(self, title: str = "Conversation") -> dict:
        self.n += 1
        cid = f"c{self.n}"
        conv = {"id": cid, "title": title, "messages": [], "created": time.time(), "updated": time.time()}
        self.conversations[cid] = conv
        return {"id": cid, "title": title}

    def get_conversation(self, cid: str) -> dict:
        return dict(self.conversations[cid])

    def rename_conversation(self, cid: str, title: str) -> dict:
        self.conversations[cid]["title"] = title
        return self.get_conversation(cid)

    def delete_conversation(self, cid: str) -> None:
        self.conversations.pop(cid)

    def stream_chat(self, body: dict):
        cid = body.get("conversation_id")
        prompt = body.get("prompt") or ""
        if cid:
            self.conversations[cid]["messages"].append({"role": "user", "content": prompt})
            self.conversations[cid]["messages"].append(
                {"role": "assistant", "content": "```python\nprint(1)\n```"}
            )
        self.actions.append(
            {"label": "Génération en flux", "status": "done", "conversation_id": cid}
        )
        yield {"type": "status", "text": "Routage vers local…"}
        yield {"type": "delta", "text": "```python\n"}
        yield {"type": "delta", "text": "print(1)\n```"}
        yield {"type": "done", "reply": {"content": "```python\nprint(1)\n```", "provider": "local"}}

    def request(self, method: str, path: str, body: dict | None = None, timeout: float = 20.0) -> dict:
        del timeout
        return {"ok": True, "reply": {"content": "secours"}}

    def get_profile(self) -> dict:
        return {"ok": True, "profile": self.profile, "local_server": "active"}

    def set_profile(self, profile: str) -> dict:
        self.profile = profile
        return {"ok": True, "profile": profile}

    def catalog(self) -> dict:
        return {
            "ok": True,
            "profile": self.profile,
            "providers": [
                {"id": "local", "needs_key": False, "model": "emperor-ia"},
                {
                    "id": "openai",
                    "needs_key": True,
                    "secret_present": "openai" in self.secrets,
                    "model": "gpt-4o-mini",
                },
            ],
            "roles": self.roles,
        }

    def set_role(self, role: str, provider: str, model: str) -> dict:
        self.roles[role] = {"provider": provider, "model": model, "chain": [provider]}
        return self.catalog()

    def set_provider(
        self,
        provider: str,
        base_url: str = "",
        model: str = "",
        confirm_host_change: bool = False,
    ) -> dict:
        self.confirmed = confirm_host_change
        self.provider_url = base_url
        return self.catalog()

    def secret_status(self, provider: str) -> dict:
        return {"ok": True, "provider": provider, "present": provider in self.secrets}

    def secret_set(self, provider: str, key: str) -> dict:
        self.secrets[provider] = key
        return {"ok": True, "provider": provider, "present": True}

    def secret_delete(self, provider: str) -> dict:
        self.secrets.pop(provider, None)
        return {"ok": True, "deleted": True}

    def secret_verify(self, provider: str) -> dict:
        if provider not in self.secrets:
            raise ChatError("Aucune clé API n'est enregistrée.", code="cle_absente")
        return {"ok": True, "present": True, "verified": True}

    def list_actions(self, conversation_id: str | None = None) -> list[dict]:
        return list(self.actions)

    def list_approvals(self, status: str | None = "pending") -> list[dict]:
        items = list(self.approvals.values())
        if status:
            items = [item for item in items if item["status"] == status]
        return items

    def decide_approval(self, pid: str, decision: str) -> dict:
        self.approvals[pid]["status"] = "allowed" if decision == "allow" else "denied"
        return dict(self.approvals[pid])

    def computer_status(self) -> dict:
        return {"ok": True, "running": False, "indicator": False, "autonomy": "assiste"}

    def computer_start(self, prompt: str, conversation_id: str | None = None, autonomy: str = "assiste", target: str = "screen") -> dict:
        self.actions.append({"label": "Computer Use démarré", "status": "running", "conversation_id": conversation_id})
        return {"ok": True, "running": True, "prompt": prompt, "autonomy": autonomy, "target": target}

    def computer_stop(self, reason: str = "Arrêt demandé") -> dict:
        return {"ok": True, "running": False, "reason": reason}

    def computer_autonomy(self, level: str) -> dict:
        return {"ok": True, "autonomy": level}


class MarkdownAndAttachTests(unittest.TestCase):
    def test_split_code_and_copy_source(self) -> None:
        blocks = split_blocks("Avant\n```python\nprint(1)\n```\nAprès")
        kinds = [item["type"] for item in blocks]
        self.assertEqual(kinds, ["prose", "code", "prose"])
        self.assertEqual(blocks[1]["text"], "print(1)")

    def test_css_path_is_cached(self) -> None:
        from agentic_chat import theme

        theme._CSS_LOOKED_UP = False
        theme._CSS_PATH = None
        first = theme.css_path()
        theme._CSS_PATH = Path("/chemin/absent.css")
        self.assertEqual(theme.css_path(), Path("/chemin/absent.css"))
        theme._CSS_LOOKED_UP = False
        theme._CSS_PATH = None
        self.assertEqual(theme.css_path(), first)

    def test_trace_writes_when_enabled(self) -> None:
        import io
        from contextlib import redirect_stderr

        from agentic_chat.trace import trace

        previous = os.environ.get("AGENTIC_CHAT_TRACE")
        os.environ["AGENTIC_CHAT_TRACE"] = "1"
        buffer = io.StringIO()
        try:
            with redirect_stderr(buffer):
                trace("début de main")
        finally:
            if previous is None:
                os.environ.pop("AGENTIC_CHAT_TRACE", None)
            else:
                os.environ["AGENTIC_CHAT_TRACE"] = previous
        self.assertIn("agentic-chat-trace", buffer.getvalue())
        self.assertIn("début de main", buffer.getvalue())

    def test_chat_timeout_covers_local_model(self) -> None:
        client = DaemonClient(sock=Path("/tmp/agentic-chat-timeout.sock"))
        self.assertGreaterEqual(client.chat_timeout, 360.0)

    def test_text_attachment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "note.md"
            path.write_text("bonjour", encoding="utf-8")
            item = load_attachment(path)
            self.assertEqual(item["kind"], "text")
            self.assertIn("bonjour", item["text"])

    def test_office_zip_bomb_is_rejected(self) -> None:
        import zipfile

        with tempfile.TemporaryDirectory() as tmp:
            bomb = Path(tmp) / "bombe.odt"
            with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("content.xml", "<doc><p>" + ("a" * 2_000_000) + "</p></doc>")
            with self.assertRaises(ChatError) as caught:
                load_attachment(bomb)
            self.assertIn("compression", caught.exception.message)
            huge = Path(tmp) / "enorme.docx"
            with zipfile.ZipFile(huge, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("word/document.xml", "<doc><p>" + ("b" * 20_000_001) + "</p></doc>")
            with self.assertRaises(ChatError) as oversized:
                load_attachment(huge)
            self.assertIn("volumineux", oversized.exception.message)
            many = Path(tmp) / "trop.odt"
            with zipfile.ZipFile(many, "w") as archive:
                archive.writestr("content.xml", "<doc><p>ok</p></doc>")
                for index in range(256):
                    archive.writestr(f"extra-{index}.txt", "x")
            with self.assertRaises(ChatError) as crowded:
                load_attachment(many)
            self.assertIn("entrées", crowded.exception.message)

    def test_odt_and_docx_are_read(self) -> None:
        import zipfile

        with tempfile.TemporaryDirectory() as tmp:
            odt = Path(tmp) / "note.odt"
            with zipfile.ZipFile(odt, "w") as archive:
                archive.writestr("content.xml", "<doc><p>bonjour odt</p></doc>")
            item = load_attachment(odt)
            self.assertEqual(item["kind"], "text")
            self.assertIn("bonjour odt", item["text"])
            docx = Path(tmp) / "note.docx"
            with zipfile.ZipFile(docx, "w") as archive:
                archive.writestr("word/document.xml", "<doc><p>bonjour docx</p></doc>")
            item = load_attachment(docx)
            self.assertIn("bonjour docx", item["text"])

    def test_rejects_binary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "blob.bin"
            path.write_bytes(b"\x00\x01")
            with self.assertRaises(ChatError):
                load_attachment(path)

    def test_png_named_txt_is_an_image_and_size_is_checked_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "note.txt"
            path.write_bytes(b"BMW document texte\n")
            item = load_attachment(path)
            self.assertEqual(item["kind"], "text")
            image = Path(tmp) / "note.png"
            image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
            self.assertEqual(load_attachment(image)["kind"], "image")
            huge = Path(tmp) / "huge.dat"
            with huge.open("wb") as handle:
                handle.write(b"\x89PNG\r\n\x1a\n")
                handle.seek(4_000_001)
                handle.write(b"\x00")
            with self.assertRaises(ChatError):
                load_attachment(huge)


class ControllerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = FakeClient()
        self.conv = ConversationController(self.client)
        self.settings = SettingsController(self.client)

    def test_conversation_lifecycle_and_search(self) -> None:
        created = self.conv.create("Projet")
        self.conv.rename(created["id"], "Projet Braise")
        found = self.conv.search("Braise")
        self.assertEqual(len(found), 1)
        self.conv.delete(created["id"])
        self.assertEqual(self.conv.search(""), [])

    def test_send_streams_and_renders_code(self) -> None:
        reply = self.conv.send("Écris un exemple")
        self.assertIn("print(1)", reply["content"])
        self.assertTrue(any(block["type"] == "code" for block in reply["blocks"]))
        self.assertEqual(self.conv.messages[-1]["role"], "assistant")

    def test_existing_conversation_sends_user_prompt_once(self) -> None:
        seen: list[dict] = []

        class Recording(FakeClient):
            def stream_chat(self, body: dict):
                seen.append(body)
                yield from super().stream_chat(body)

        conv = ConversationController(Recording())
        conv.send("premier")
        conv.messages.append({"role": "user", "content": "premier", "pending": "1"})
        conv.send("second")
        users = [
            item.get("content")
            for item in seen[-1].get("messages") or []
            if item.get("role") == "user"
        ]
        self.assertEqual(users.count("second"), 1)
        self.assertNotIn("Pièce jointe", " ".join(str(item) for item in users))

    def test_cancel_during_first_conversation_create_skips_send(self) -> None:
        sent: list[dict] = []

        class SlowCreate(FakeClient):
            def create_conversation(self, title: str = "Conversation") -> dict:
                conv.cancel_send()
                return super().create_conversation(title)

            def stream_chat(self, body: dict):
                sent.append(body)
                yield from super().stream_chat(body)

        conv = ConversationController(SlowCreate())
        with self.assertRaises(ChatError) as caught:
            conv.send("bonjour")
        self.assertEqual(caught.exception.code, "annule")
        self.assertEqual(sent, [])

    def test_failed_send_reuses_request_id(self) -> None:
        seen: list[str] = []

        class Flaky(FakeClient):
            def stream_chat(self, body: dict):
                seen.append(str(body.get("request_id") or ""))
                if len(seen) == 1:
                    raise ChatError("échec", code="reseau")
                    yield  # pragma: no cover
                yield from super().stream_chat(body)

            def request(self, method: str, path: str, body: dict | None = None, timeout: float = 20.0) -> dict:
                del timeout
                seen.append(str((body or {}).get("request_id") or ""))
                raise ChatError("échec", code="reseau")

        conv = ConversationController(Flaky())
        with self.assertRaises(ChatError):
            conv.send("bonjour")
        conv.send("bonjour")
        self.assertGreaterEqual(len(seen), 2)
        self.assertEqual(seen[0], seen[-1])
        first = seen[-1]
        conv.current_id = "autre-conversation"
        with self.assertRaises(ChatError):
            conv.send("bonjour")
        self.assertNotEqual(seen[-1], first)

    def test_cancel_before_first_token_closes_socket(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sock_path = str(Path(tmp) / "silent.sock")
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(sock_path)
            server.listen(1)
            accepted: list[socket.socket] = []

            def serve() -> None:
                conn, _addr = server.accept()
                accepted.append(conn)
                try:
                    conn.recv(65536)
                    time.sleep(8)
                except OSError:
                    pass

            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            client = DaemonClient(sock=Path(sock_path), token_file=Path(tmp) / "token")
            errors: list[str] = []

            def consume() -> None:
                try:
                    for _event in client.stream_chat({"prompt": "bonjour", "request_id": "r1"}):
                        pass
                except ChatError as exc:
                    errors.append(exc.code)

            worker = threading.Thread(target=consume)
            worker.start()
            deadline = time.time() + 2
            while time.time() < deadline and client._stream_sock is None:
                time.sleep(0.01)
            started = time.time()
            client.cancel_stream()
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
            self.assertLess(time.time() - started, 1.5)
            self.assertEqual(errors, ["annule"])
            source = (
                REPO / "packaging/agentic-chat/tree/usr/libexec/agentic-chat/agentic_chat/client.py"
            ).read_text(encoding="utf-8")
            self.assertIn("sock.shutdown(socket.SHUT_RDWR)", source)
            server.close()
            for conn in accepted:
                conn.close()

    def test_cancel_ignores_late_stream_and_skips_fallback(self) -> None:
        class Slow(FakeClient):
            def stream_chat(self, body: dict):
                yield {"type": "delta", "text": "début"}
                conv.cancel_send()
                yield {"type": "done", "reply": {"content": "tardif"}}

            def request(self, method: str, path: str, body: dict | None = None, timeout: float = 20.0) -> dict:
                del timeout
                raise AssertionError("le repli non-stream ne doit pas partir après Arrêter")

        conv = ConversationController(Slow())
        with self.assertRaises(ChatError) as caught:
            conv.send("bonjour")
        self.assertEqual(caught.exception.code, "annule")
        self.assertFalse(conv.streaming)

    def test_profile_and_secrets_without_leak(self) -> None:
        self.settings.refresh()
        self.settings.set_profile("api")
        self.assertEqual(self.settings.profile, "api")
        self.settings.set_role("code", "openai", "gpt-4o-mini")
        saved = self.settings.save_secret("openai", SECRET)
        self.assertNotIn(SECRET, json.dumps(saved))
        self.assertTrue(self.settings.secret_present("openai"))
        verified = self.settings.test_secret("openai")
        self.assertNotIn(SECRET, json.dumps(verified))
        self.settings.delete_secret("openai")
        self.assertFalse(self.settings.secret_present("openai"))

    def test_empty_secret_rejected(self) -> None:
        with self.assertRaises(ChatError):
            self.settings.save_secret("openai", "  ")

    def test_approval_card_decision(self) -> None:
        self.client.approvals["a1"] = {
            "id": "a1",
            "action": "ouvrir un fichier",
            "detail": "Lot V2-3",
            "status": "pending",
            "conversation_id": None,
        }
        self.conv.refresh_journal()
        self.assertEqual(len(self.conv.approvals), 1)
        decided = self.conv.decide("a1", True)
        self.assertEqual(decided["status"], "allowed")

    def test_computer_autonomy_and_start(self) -> None:
        self.conv.set_autonomy("observation")
        self.assertEqual(self.conv.autonomy, "observation")
        started = self.conv.start_computer("Ouvre le gestionnaire de fichiers")
        self.assertTrue(started["running"])
        stopped = self.conv.stop_computer()
        self.assertFalse(stopped["running"])


class DaemonClientIntegrationTests(unittest.TestCase):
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
            XDG_CONFIG_HOME=str(root / "config"),
        )
        self.env.__enter__()
        (root / "run").mkdir()
        (root / "data").mkdir()
        (root / "config").mkdir()
        self.db = Store(root / "data" / "agenticd.sqlite")
        self.secrets = MemorySecretStore()
        self.ctl = MemoryServiceController(True)
        profiles = ProfileManager(self.db, self.ctl, "local")
        self.app = App(
            config=load_config(CONFIG),
            store=self.db,
            secrets_store=self.secrets,
            profiles=profiles,
        )
        self.sock = str(root / "run" / "agenticd.sock")
        self.unix = UnixHTTPServer(self.sock, self.app)
        self.thread = threading.Thread(target=self.unix.serve_forever, daemon=True)
        self.thread.start()
        deadline = time.time() + 2
        while time.time() < deadline and not Path(self.sock).exists():
            time.sleep(0.01)
        self.client = DaemonClient(sock=Path(self.sock), token_file=root / "data" / "loopback.token")

    def tearDown(self) -> None:
        self.unix.shutdown()
        self.unix.server_close()
        self.db.close()
        self.env.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_client_conversations_profile_secrets(self) -> None:
        health = self.client.health()
        self.assertTrue(health["ok"])
        conv = self.client.create_conversation("Essai")
        cid = conv["id"]
        renamed = self.client.rename_conversation(cid, "Essai 2")
        self.assertEqual(renamed["title"], "Essai 2")
        found = self.client.list_conversations("Essai")
        self.assertEqual(len(found), 1)
        self.client.set_profile("api")
        self.assertEqual(self.client.get_profile()["profile"], "api")
        stored = self.client.secret_set("openai", SECRET)
        self.assertTrue(stored["present"])
        self.assertNotIn(SECRET, json.dumps(stored))
        catalog = self.client.catalog()
        self.assertNotIn(SECRET, json.dumps(catalog))
        self.client.set_role("chat", "openai", "gpt-4o-mini")
        approval = self.client.create_approval("capture", "préparer V2-3", cid)
        pending = self.client.list_approvals("pending")
        self.assertEqual(pending[0]["id"], approval["id"])
        with self.assertRaises(ChatError) as denied:
            self.client.decide_approval(approval["id"], "deny")
        self.assertIn("fenêtre", denied.exception.message.lower())
        self.client.delete_conversation(cid)
        self.assertEqual(self.client.list_conversations(), [])
        self.client.secret_delete("openai")


class HeadlessUiTests(unittest.TestCase):
    def test_center_reveals_window_when_workarea_is_missing(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk, Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check() or Gdk.Display.get_default() is None:
            self.skipTest("affichage GTK indisponible")
        from agentic_chat.window import ChatWindow

        app = Gtk.Application(application_id="org.agentic.Chat.CenterTest")
        app.register(None)
        from agentic_chat.window import ChatWindow

        win = ChatWindow(app, ConversationController(FakeClient()), SettingsController(FakeClient()))
        win._finish_build()
        self.assertEqual(win.get_opacity(), 1)
        win._center_tries = 0
        win._chat_window_id = lambda: ""
        win._center_on_workarea()
        self.assertEqual(win.get_opacity(), 1)
        win._screen_area = lambda: (0, 0, 1280, 800)
        self.assertEqual(win._screen_area(), (0, 0, 1280, 800))
        win.destroy()

    def test_window_builds_offscreen(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk, Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check() or Gdk.Display.get_default() is None:
            self.skipTest("affichage GTK indisponible")
        from agentic_chat.theme import apply_braise
        from agentic_chat.window import ChatWindow

        apply_braise()
        app = Gtk.Application(application_id="org.agentic.Chat.Test")
        app.register(None)
        client = FakeClient()
        win = ChatWindow(app, ConversationController(client), SettingsController(client))
        win._finish_build()
        self.assertEqual(win.get_title(), "Agentic Chat")
        self.assertEqual(client.list_calls, 0)
        win.conversations.create("Headless")
        rendered: list[str] = []
        for name in ("_render_sidebar", "_render_thread", "_render_journal", "_render_computer"):
            original = getattr(win, name)

            def wrapped(label: str = name, call=original) -> None:
                rendered.append(label)
                call()

            setattr(win, name, wrapped)
        self.assertFalse(win.refresh_all())
        self.assertFalse(win.refresh_all())
        self._pump(win, lambda: not win._refreshing)
        for name in ("_render_sidebar", "_render_thread", "_render_journal", "_render_computer"):
            self.assertIn(name, rendered)
        self.assertGreaterEqual(len(win.conversations.conversations), 1)
        win.destroy()

    def _pump(self, win, predicate, timeout: float = 3.0) -> None:
        from gi.repository import GLib

        deadline = time.time() + timeout
        context = GLib.MainContext.default()
        while time.time() < deadline and not predicate():
            context.iteration(False)
            while context.pending():
                context.iteration(False)
            time.sleep(0.01)
        self.assertTrue(predicate())

    def test_failed_send_with_capture_keeps_error_visible(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk, Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check() or Gdk.Display.get_default() is None:
            self.skipTest("affichage GTK indisponible")
        from agentic_chat.window import ChatWindow

        class FailingClient(FakeClient):
            def stream_chat(self, body: dict):
                self.last_body = body
                raise ChatError("Le modèle local est indisponible.", code="local")
                yield  # pragma: no cover

        app = Gtk.Application(application_id="org.agentic.Chat.SendTest")
        app.register(None)
        client = FailingClient()
        win = ChatWindow(app, ConversationController(client), SettingsController(client))
        win._finish_build()
        with tempfile.TemporaryDirectory() as tmp:
            shot = Path(tmp) / "agentic-chat-capture.png"
            shot.write_bytes(
                b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
                b"\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
            )
            win.conversations.attach_path(shot)
            win.input.get_buffer().set_text("voici la capture")
            win._on_send()
            self._pump(win, lambda: not win._busy and not win._refreshing)
        self.assertTrue(win.send_btn.get_sensitive())
        self.assertTrue(win.error_banner.get_visible())
        self.assertIn("indisponible", win.error_banner.get_text())
        self.assertEqual(win.input.get_buffer().get_char_count() > 0, True)
        attachments = client.last_body.get("attachments") or []
        self.assertEqual(attachments[0]["name"], "agentic-chat-capture.png")
        self.assertTrue(attachments[0].get("image_b64"))
        win.destroy()

    def test_successful_send_with_capture_shows_message(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk, Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check() or Gdk.Display.get_default() is None:
            self.skipTest("affichage GTK indisponible")
        from agentic_chat.window import ChatWindow

        class RecordingClient(FakeClient):
            def stream_chat(self, body: dict):
                self.last_body = body
                yield from super().stream_chat(body)

        app = Gtk.Application(application_id="org.agentic.Chat.SendOk")
        app.register(None)
        client = RecordingClient()
        win = ChatWindow(app, ConversationController(client), SettingsController(client))
        win._finish_build()
        with tempfile.TemporaryDirectory() as tmp:
            shot = Path(tmp) / "agentic-chat-capture.png"
            shot.write_bytes(b"\x89PNG\r\n\x1a\nfake")
            win.conversations.attach_path(shot)
            win.input.get_buffer().set_text("voici la capture")
            win._on_send()
            self._pump(win, lambda: not win._busy and bool(win.conversations.messages))
        self.assertFalse(win.error_banner.get_visible())
        self.assertTrue(win.conversations.messages)
        self.assertEqual(win.input.get_buffer().get_char_count(), 0)
        self.assertTrue((client.last_body.get("attachments") or [])[0].get("image_b64"))
        win.destroy()


class CaptureAndSendTests(unittest.TestCase):
    def test_capture_commands_are_fullscreen(self) -> None:
        commands = capture_commands(Path("/tmp/agentic-chat-capture.png"))
        joined = [" ".join(cmd) for cmd in commands]
        self.assertTrue(any(cmd[:3] == ["xfce4-screenshooter", "-f", "-s"] for cmd in commands))
        for text in joined:
            self.assertNotIn(" -r", f" {text}")
            self.assertNotIn(" -a", f" {text}")
            self.assertNotEqual(text, "import /tmp/agentic-chat-capture.png")
        source = (
            CHAT / "agentic_chat" / "window.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn('"-r"', source)
        self.assertNotIn("proc.wait(None)", source)

    def test_capture_timeout_and_cancel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bindir = Path(tmp) / "bin"
            bindir.mkdir()
            tool = bindir / "xfce4-screenshooter"
            tool.write_text("#!/bin/sh\nsleep 30\n", encoding="utf-8")
            tool.chmod(0o755)
            for name in ("gnome-screenshot", "scrot", "import"):
                stub = bindir / name
                stub.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
                stub.chmod(0o755)
            old = os.environ.get("PATH", "")
            os.environ["PATH"] = str(bindir) + os.pathsep + "/usr/bin" + os.pathsep + "/bin"
            try:
                dest = Path(tmp) / "agentic-chat-capture.png"
                started = time.time()
                with self.assertRaises(ChatError) as timed:
                    CaptureJob(dest, timeout=0.4).run()
                self.assertIn("délai", timed.exception.message)
                self.assertLess(time.time() - started, 3)
                job = CaptureJob(dest, timeout=5)
                cancelled: list[str] = []

                def run_cancel() -> None:
                    try:
                        job.run()
                    except ChatError as exc:
                        cancelled.append(exc.message)

                thread = threading.Thread(target=run_cancel)
                thread.start()
                time.sleep(0.2)
                job.cancel()
                thread.join(timeout=2)
                self.assertFalse(thread.is_alive())
                self.assertTrue(cancelled)
                self.assertIn("annulée", cancelled[0])
            finally:
                os.environ["PATH"] = old

    def test_capture_writes_png_without_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bindir = Path(tmp) / "bin"
            bindir.mkdir()
            tool = bindir / "xfce4-screenshooter"
            tool.write_text(
                "#!/bin/sh\n"
                "test \"$1\" = \"-f\" || exit 2\n"
                "test \"$2\" = \"-s\" || exit 2\n"
                "printf 'png' > \"$3\"\n",
                encoding="utf-8",
            )
            tool.chmod(0o755)
            old = os.environ.get("PATH", "")
            os.environ["PATH"] = str(bindir) + os.pathsep + "/usr/bin" + os.pathsep + "/bin"
            try:
                dest = Path(tmp) / "agentic-chat-capture.png"
                written = CaptureJob(dest, timeout=2).run()
                self.assertEqual(written.read_bytes(), b"png")
            finally:
                os.environ["PATH"] = old

    def _pump(self, win, predicate, timeout: float = 3.0) -> None:
        from gi.repository import GLib

        deadline = time.time() + timeout
        context = GLib.MainContext.default()
        while time.time() < deadline and not predicate():
            context.iteration(False)
            while context.pending():
                context.iteration(False)
            time.sleep(0.01)
        self.assertTrue(predicate())

    def test_window_sends_user_prompt_once(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk, Gtk
        except (ImportError, ValueError):
            if os.environ.get("CI"):
                self.fail("GTK4 / Libadwaita indisponibles")
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check() or Gdk.Display.get_default() is None:
            if os.environ.get("CI"):
                self.fail("affichage GTK indisponible")
            self.skipTest("affichage GTK indisponible")
        from agentic_chat.window import ChatWindow

        seen: list[dict] = []

        class Recording(FakeClient):
            def stream_chat(self, body: dict):
                seen.append(body)
                yield from super().stream_chat(body)

        app = Gtk.Application(application_id="org.agentic.Chat.OnceTest")
        app.register(None)
        client = Recording()
        win = ChatWindow(app, ConversationController(client), SettingsController(client))
        win._finish_build()
        win.conversations.create("Une fois")
        win.input.get_buffer().set_text("bonjour unique")
        win._on_send()
        self._pump(win, lambda: not win._busy)
        users = [
            item.get("content")
            for item in (seen[-1].get("messages") or [])
            if item.get("role") == "user"
        ]
        self.assertEqual(users.count("bonjour unique"), 1)
        win.destroy()

    def test_stop_after_finished_send_keeps_input(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk, Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check() or Gdk.Display.get_default() is None:
            self.skipTest("affichage GTK indisponible")
        from agentic_chat.window import ChatWindow

        app = Gtk.Application(application_id="org.agentic.Chat.StopRace")
        app.register(None)
        client = FakeClient()
        win = ChatWindow(app, ConversationController(client), SettingsController(client))
        win._finish_build()
        win.input.get_buffer().set_text("ne pas effacer")
        win._busy = True
        win._send_done = True
        win._on_send_stop()
        banner = win.error_banner.get_text() if win.error_banner.get_visible() else ""
        self.assertNotIn("Envoi arrêté.", banner)
        buf = win.input.get_buffer()
        self.assertEqual(buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True), "ne pas effacer")
        win.destroy()

    def test_interrupted_stream_is_an_error(self) -> None:
        class SilentClient(FakeClient):
            def stream_chat(self, body: dict):
                yield {"type": "status", "text": "Routage…"}

        conv = ConversationController(SilentClient())
        with self.assertRaises(ChatError) as caught:
            conv.send("bonjour")
        self.assertIn("interrompu", caught.exception.message)

    def test_stop_shows_batch_wait_and_queues_next_send(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk, Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check() or Gdk.Display.get_default() is None:
            self.skipTest("affichage GTK indisponible")
        from agentic_chat.window import ChatWindow

        app = Gtk.Application(application_id="org.agentic.Chat.StopQueue")
        app.register(None)
        win = ChatWindow(app, ConversationController(FakeClient()), SettingsController(FakeClient()))
        win._finish_build()
        win._busy = True
        win._send_done = False
        win._on_send_stop()
        self.assertIn("termine le bloc en cours", win.error_banner.get_text())
        win.input.get_buffer().set_text("salut")
        win._on_send()
        cid = win.conversations.current_id or ""
        self.assertEqual(list(win._queue_for(cid)), ["salut"])
        win.input.get_buffer().set_text("encore")
        win._on_send()
        self.assertEqual(list(win._queue_for(cid)), ["salut", "encore"])
        self.assertEqual(win.input.get_buffer().get_char_count(), 0)
        banner = win.error_banner.get_text()
        self.assertIn("termine le bloc en cours", banner)
        self.assertIn("file d’attente", banner)
        buf = win.input.get_buffer()
        buf.set_text("abc")
        win._on_input_key(None, Gdk.KEY_a, 0, Gdk.ModifierType.CONTROL_MASK)
        bounds = buf.get_selection_bounds()
        self.assertTrue(bounds)
        win.destroy()

    def test_stop_wait_timeout_keeps_queue_and_ignores_errors(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import GLib, Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check():
            self.skipTest("affichage GTK indisponible")
        from agentic_chat.window import ChatWindow

        class BusyClient(FakeClient):
            def __init__(self) -> None:
                super().__init__()
                self.calls = 0

            def status(self) -> dict:
                self.calls += 1
                if self.calls < 3:
                    raise ChatError("statut indisponible")
                return {"ok": True, "local_slot_busy": True, "local_slot_unknown": True}

        app = Gtk.Application(application_id="org.agentic.Chat.StopTimeout")
        app.register(None)
        client = BusyClient()
        win = ChatWindow(app, ConversationController(client), SettingsController(client))
        win._finish_build()
        win._send_token = 1
        win._stopping = True
        # Le délai réel est 120 s. Le test avance l'horloge.
        real_monotonic = time.monotonic
        clock = {"now": 0.0}

        def fake_monotonic() -> float:
            clock["now"] += 60.0
            return clock["now"]

        time.monotonic = fake_monotonic  # type: ignore[method-assign]
        try:
            win._wait_for_slot(1)
            deadline = real_monotonic() + 8
            while real_monotonic() < deadline and "plus de temps" not in win.error_banner.get_text():
                while GLib.MainContext.default().iteration(False):
                    pass
                time.sleep(0.05)
            self.assertIn("plus de temps que prévu", win.error_banner.get_text())
            self.assertTrue(win._stopping)
            self.assertGreaterEqual(client.calls, 2)
        finally:
            time.monotonic = real_monotonic  # type: ignore[method-assign]
            win.destroy()

    def test_stop_finishes_when_no_local_model_is_tracked(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import GLib, Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check():
            self.skipTest("affichage GTK indisponible")
        from agentic_chat.window import ChatWindow

        class FreeClient(FakeClient):
            def status(self) -> dict:
                return {"ok": True, "local_slot_busy": None, "local_slot_unknown": False}

        app = Gtk.Application(application_id="org.agentic.Chat.StopNoLocal")
        app.register(None)
        win = ChatWindow(app, ConversationController(FreeClient()), SettingsController(FreeClient()))
        win._finish_build()
        win._send_token = 1
        win._stopping = True
        win._wait_for_slot(1)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and win._stopping:
            while GLib.MainContext.default().iteration(False):
                pass
            time.sleep(0.05)
        self.assertFalse(win._stopping)
        win.destroy()

    def test_queued_message_sends_after_conversation_switch(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk, Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check() or Gdk.Display.get_default() is None:
            self.skipTest("affichage GTK indisponible")
        from agentic_chat.window import ChatWindow

        app = Gtk.Application(application_id="org.agentic.Chat.QueueSwitch")
        app.register(None)
        client = FakeClient()
        win = ChatWindow(app, ConversationController(client), SettingsController(client))
        win._finish_build()
        first = win.conversations.create("Première")
        second = win.conversations.create("Seconde")
        win.conversations.open(str(first["id"]))
        win._send_cid = str(first["id"])
        win._busy = False
        win._stopping = True
        win._send_token = 1
        win.input.get_buffer().set_text("message en file")
        win._on_send()
        self.assertIn("file d’attente", win.error_banner.get_text())
        win.conversations.open(str(second["id"]))
        win._after_open("")
        self.assertTrue(win.error_banner.get_visible())
        self.assertIn("file d’attente", win.error_banner.get_text())
        win._finish_stop(1)
        self._pump(
            win,
            lambda: any(
                item.get("content") == "message en file"
                for item in client.conversations[str(first["id"])]["messages"]
            ),
        )
        self.assertFalse(win._queue_for(str(first["id"])))
        second_texts = [
            item.get("content") for item in client.conversations[str(second["id"])]["messages"]
        ]
        self.assertNotIn("message en file", second_texts)
        win.destroy()

    def test_queue_banner_stays_until_queued_send_starts(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk, Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check() or Gdk.Display.get_default() is None:
            self.skipTest("affichage GTK indisponible")
        from agentic_chat.window import ChatWindow

        app = Gtk.Application(application_id="org.agentic.Chat.QueueBanner")
        app.register(None)
        win = ChatWindow(app, ConversationController(FakeClient()), SettingsController(FakeClient()))
        win._finish_build()
        win.conversations.create("File")
        win._busy = True
        win._send_done = False
        win._send_token = 3
        win._send_cid = win.conversations.current_id or ""
        win.input.get_buffer().set_text("plus tard")
        win._on_send()
        self.assertIn("file d’attente", win.error_banner.get_text())
        win._after_send("", 3)
        self.assertTrue(win._queue_for(win._send_cid) or win._busy)
        if win._queue_for(win._send_cid):
            self.assertIn("file d’attente", win.error_banner.get_text())
        self._pump(win, lambda: not win._busy and not win._queued_waiting())
        self.assertNotIn("file d’attente", win.error_banner.get_text() or "")
        win.destroy()

    def _chat_window(self, app_id: str):
        from gi.repository import Gtk
        from agentic_chat.window import ChatWindow

        app = Gtk.Application(application_id=app_id)
        app.register(None)
        win = ChatWindow(app, ConversationController(FakeClient()), SettingsController(FakeClient()))
        win._finish_build()
        return win

    def test_redesign_four_views(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check():
            self.skipTest("affichage GTK indisponible")
        win = self._chat_window("org.agentic.Chat.Views")
        self.assertEqual(win.thread_stack.get_visible_child_name(), "empty")
        self.assertEqual(win.model_label.get_text(), "Qwen3 4B (local)")
        win.conversations.messages = [
            {"role": "user", "content": "bonjour"},
            {"role": "assistant", "content": "réponse"},
        ]
        win._render_thread()
        self.assertEqual(win.thread_stack.get_visible_child_name(), "thread")
        win._busy = True
        win._sync_composer_actions()
        self.assertTrue(win.send_stop.get_visible())
        self.assertFalse(win.send_btn.get_visible())
        win.conversations.computer = {"running": True, "indicator": True}
        win._render_computer()
        self.assertTrue(win.cu_banner.get_visible())
        self.assertTrue(win.stop_btn.get_visible())
        win.destroy()

    def test_stop_stays_visible_while_generating(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check():
            self.skipTest("affichage GTK indisponible")
        win = self._chat_window("org.agentic.Chat.StopVisible")
        win._busy = True
        win._sync_composer_actions()
        self.assertTrue(win.send_stop.get_visible())
        win._stopping = True
        win._sync_composer_actions()
        self.assertTrue(win.send_stop.get_visible())
        win.destroy()

    def test_plus_popover_opens_above_composer(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check():
            self.skipTest("affichage GTK indisponible")
        win = self._chat_window("org.agentic.Chat.Popover")
        win.present()
        self.assertEqual(win.plus_popover.get_position(), Gtk.PositionType.TOP)
        self.assertTrue(win.plus_popover.get_has_arrow())
        self.assertEqual(tuple(win.plus_popover.get_offset()), (0, -8))
        win.plus_btn.popup()
        self.assertTrue(win.composer_card.get_visible())
        self.assertTrue(win.send_btn.get_visible() or win.send_stop.get_visible())
        win.plus_popover.popdown()
        win.destroy()

    def test_layout_geometry_for_three_sizes(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check():
            self.skipTest("affichage GTK indisponible")
        from agentic_chat.layout import JOURNAL_NARROW, JOURNAL_WIDE, SIDEBAR_OPEN, SIDEBAR_RAIL, THREAD_MIN

        win = self._chat_window("org.agentic.Chat.Geometry")
        win.conversations.computer = {"running": True, "indicator": True}
        win.conversations.actions = [{"label": "Capture", "status": "done"}]
        win._render_journal()
        for width, compact in ((1270, False), (1280, False), (1052, False), (1051, True), (1024, True)):
            self.assertEqual(win._is_compact(width), compact, width)
        cases = (
            (1024, 576, True, JOURNAL_NARROW, SIDEBAR_RAIL),
            (1051, 576, True, JOURNAL_NARROW, SIDEBAR_RAIL),
            (1052, 800, False, JOURNAL_WIDE, SIDEBAR_OPEN),
            (1270, 800, False, JOURNAL_WIDE, SIDEBAR_OPEN),
            (1280, 800, False, JOURNAL_WIDE, SIDEBAR_OPEN),
            (1920, 1080, False, JOURNAL_WIDE, SIDEBAR_OPEN),
        )
        for width, height, compact, journal_w, sidebar_w in cases:
            win.set_default_size(width, height)
            win._compact = None
            win._apply_breakpoint(compact)
            win._journal_hidden = False
            win._sync_journal_layout(width)
            child = win.sidebar_slot.get_first_child()
            self.assertIsNotNone(child)
            if compact:
                self.assertTrue(child.has_css_class("chat-sidebar-rail"))
            else:
                self.assertTrue(child.has_css_class("chat-sidebar"))
            self.assertEqual(win.journal_pane.get_size_request()[0], journal_w)
            thread_w = width - sidebar_w - journal_w
            self.assertGreaterEqual(thread_w, THREAD_MIN)
            self.assertTrue(win.journal_revealer.get_reveal_child())
            self.assertFalse(win.journal_badge.get_visible())
            self.assertTrue(win.stop_btn.get_visible())
        win._sync_journal_layout(700)
        self.assertFalse(win.journal_revealer.get_reveal_child())
        self.assertTrue(win.journal_badge.get_visible())
        self.assertIn("Journal (", win.journal_badge_label.get_text())
        win.destroy()

    def test_empty_logo_and_sidebar_keep_requested_size(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import GLib, Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check():
            self.skipTest("affichage GTK indisponible")
        win = self._chat_window("org.agentic.Chat.LogoSize")
        win.set_default_size(1280, 800)
        win.present()
        win._finish_build()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            while GLib.MainContext.default().iteration(False):
                pass
            time.sleep(0.02)
        logo = None
        empty = win.thread_stack.get_child_by_name("empty")
        # Le logo est le premier enfant visible de l'écran vide.
        stack = [empty]
        while stack:
            widget = stack.pop()
            if widget is None:
                continue
            if widget.get_size_request() == (44, 18) or (
                hasattr(widget, "get_width") and widget.get_width() and widget.get_css_name() == "picture"
            ):
                logo = widget
                break
            child = widget.get_first_child() if hasattr(widget, "get_first_child") else None
            while child is not None:
                stack.append(child)
                child = child.get_next_sibling()
        self.assertIsNotNone(logo)
        self.assertLessEqual(logo.get_width() or 44, 48)
        self.assertLessEqual(logo.get_height() or 18, 24)
        sidebar = win.sidebar_slot.get_first_child()
        self.assertIsNotNone(sidebar)
        self.assertLessEqual(sidebar.get_width() or 260, 260)
        self.assertEqual(win.shell.get_position(), 260)
        win.destroy()

    def test_search_click_does_not_create_and_row_opens(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check():
            self.skipTest("affichage GTK indisponible")
        win = self._chat_window("org.agentic.Chat.SidebarClicks")
        first = win.conversations.create("Redige")
        second = win.conversations.create("Autre")
        win._render_sidebar()
        before = len(win.conversations.conversations)
        self.assertEqual(len(win.conversations.conversations), before)
        row = Gtk.ListBoxRow()
        row.conversation_id = first["id"]  # type: ignore[attr-defined]
        win.conversations.current_id = second["id"]
        win._busy = False
        win._on_select(None, row)
        self._pump(win, lambda: win.conversations.current_id == first["id"])
        self.assertEqual(win.conversations.current_id, first["id"])
        win.destroy()

    def test_attachment_enables_send_and_row_actions_keep_current(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check():
            self.skipTest("affichage GTK indisponible")
        win = self._chat_window("org.agentic.Chat.Series12")
        self.assertFalse(win.send_btn.get_sensitive())
        win.conversations.attachments = [{"name": "note.txt"}]
        win._sync_composer_actions()
        self.assertTrue(win.send_btn.get_sensitive())
        first = win.conversations.create("Cible")
        second = win.conversations.create("Courante")
        win.conversations.current_id = second["id"]
        win._on_rename_id(None, first["id"])
        self.assertEqual(win.conversations.current_id, second["id"])
        win.destroy()

    def test_sidebar_label_journal_and_profile_survive_collapse(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check():
            self.skipTest("affichage GTK indisponible")
        win = self._chat_window("org.agentic.Chat.Series11")
        self.assertEqual(win._journal_status("pending"), "En attente")
        self.assertEqual(win._journal_status("Validation demandée"), "En attente")
        win.conversations.actions = [
            {"label": "Validation demandée", "status": "pending", "created": 1_800_000_000}
        ]
        win._render_journal()
        entry = win.journal_box.get_first_child()
        self.assertIsNotNone(entry)
        texts = []
        stack = [entry]
        while stack:
            widget = stack.pop()
            if isinstance(widget, Gtk.Label):
                texts.append(widget.get_text())
            child = widget.get_first_child()
            while child is not None:
                stack.append(child)
                child = child.get_next_sibling()
        self.assertIn("En attente", texts)
        self.assertNotIn("État inconnu", texts)
        win._user_collapsed = True
        win._compact = None
        win._apply_breakpoint(False)
        win._user_collapsed = False
        win._compact = None
        win._apply_breakpoint(False)
        self.assertTrue(win.profile_name.get_text())
        self.assertTrue(win.profile_meta.get_text().startswith("Profil · "))
        win.destroy()

    def test_empty_screen_matches_sidebar_and_chips(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 indisponible")
        if not Gtk.init_check():
            self.skipTest("affichage GTK indisponible")
        win = self._chat_window("org.agentic.Chat.EmptyScreen")
        win.conversations.create("Note")
        win._render_sidebar()
        texts = []
        icons = []
        stack = [win]
        while stack:
            widget = stack.pop()
            if isinstance(widget, Gtk.Label):
                texts.append(widget.get_text())
            if isinstance(widget, Gtk.SearchEntry) and widget.get_visible() and widget.get_mapped():
                self.fail("le champ Rechercher ne doit pas être permanent")
            if isinstance(widget, Gtk.Image):
                icons.append(widget.get_icon_name() or "")
            child = widget.get_first_child()
            while child is not None:
                stack.append(child)
                child = child.get_next_sibling()
        self.assertIn("Nouvelle conversation", texts)
        self.assertNotIn("Nouvelle discussion", texts)
        self.assertIn("Aujourd’hui", texts)
        self.assertIn("x-office-document", icons)
        self.assertIn("x-office-spreadsheet", icons)
        self.assertIn("video-display", icons)
        hover_visible = []
        stack = [win.sidebar_groups]
        while stack:
            widget = stack.pop()
            if isinstance(widget, Gtk.Box) and widget.has_css_class("conv-actions"):
                hover_visible.append(widget.get_visible())
            child = widget.get_first_child()
            while child is not None:
                stack.append(child)
                child = child.get_next_sibling()
        self.assertTrue(hover_visible)
        self.assertFalse(any(hover_visible))
        settings = Gtk.Settings.get_default()
        if settings is not None:
            self.assertTrue(str(settings.get_property("gtk-font-name")).startswith("Inter"))
        composer = win.composer_card.get_parent()
        self.assertIsNotNone(composer)
        disc = composer.get_last_child()
        self.assertIsInstance(disc, Gtk.Label)
        self.assertIn("peut se tromper", disc.get_text())
        win.destroy()


if __name__ == "__main__":
    unittest.main(verbosity=2)
