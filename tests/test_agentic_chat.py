#!/usr/bin/env python3
# Tests du lot V2-2 : client, conversations, réglages, rendu. GNU GPL v3.
"""Client agenticd, contrôleurs, pièces jointes et fenêtre headless."""

from __future__ import annotations

import json
import os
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
        self.roles = {
            "chat": {"provider": "local", "model": "emperor-ia", "chain": ["local"]},
            "vision": {"provider": "local", "model": "emperor-ia", "chain": ["local"]},
            "office": {"provider": "local", "model": "emperor-ia", "chain": ["local"]},
            "code": {"provider": "local", "model": "emperor-ia", "chain": ["local"]},
        }
        self.n = 0

    def health(self) -> dict:
        return {"ok": True}

    def list_conversations(self, query: str = "") -> list[dict]:
        items = list(self.conversations.values())
        if query:
            items = [c for c in items if query.lower() in c["title"].lower()]
        return [{"id": c["id"], "title": c["title"]} for c in items]

    def create_conversation(self, title: str = "Conversation") -> dict:
        self.n += 1
        cid = f"c{self.n}"
        conv = {"id": cid, "title": title, "messages": []}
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

    def request(self, method: str, path: str, body: dict | None = None) -> dict:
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

    def test_text_attachment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "note.md"
            path.write_text("bonjour", encoding="utf-8")
            item = load_attachment(path)
            self.assertEqual(item["kind"], "text")
            self.assertIn("bonjour", item["text"])

    def test_rejects_binary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "blob.bin"
            path.write_bytes(b"\x00\x01")
            with self.assertRaises(ChatError):
                load_attachment(path)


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
    def test_window_builds_offscreen(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Adw, Gdk, Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 / Libadwaita indisponibles")
        if not Gtk.init_check() or Gdk.Display.get_default() is None:
            self.skipTest("affichage GTK indisponible")
        Adw.init()
        from agentic_chat.theme import apply_braise
        from agentic_chat.window import ChatWindow

        apply_braise()
        app = Adw.Application(application_id="org.agentic.Chat.Test")
        app.register(None)
        client = FakeClient()
        win = ChatWindow(app, ConversationController(client), SettingsController(client))
        self.assertEqual(win.get_title(), "Agentic Chat")
        win.conversations.create("Headless")
        win.refresh_all()
        self.assertGreaterEqual(len(win.conversations.conversations), 1)
        win.destroy()


if __name__ == "__main__":
    unittest.main(verbosity=2)
