#!/usr/bin/env python3
# Tests de comportement des correctifs bdeb10f. GNU GPL v3.
"""Chaque cas doit échouer sur l'ancien comportement et passer après correctif."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

REPO = Path(__file__).resolve().parents[1]
CORE = REPO / "packaging/agentic-core/tree/usr/libexec/agenticd"
CHAT = REPO / "packaging/agentic-chat/tree/usr/libexec/agentic-chat"
OFFICE = REPO / "packaging/agentic-office/extension/pythonpath"
CONFIG = REPO / "packaging/agentic-core/tree/etc/agenticd/config.toml"
MERGE = REPO / "packaging/agentic-office/tree/usr/libexec/agentic-office/merge-lo-profile"
MIGRATE = REPO / "packaging/agentic-office/tree/usr/libexec/agentic-office/migrate-lo-profile"
OVERLAY = REPO / "packaging/agentic-office/tree/usr/share/agentic-office/registrymodifications.xcu"
LAYER = REPO / "packaging/agentic-office/tree/usr/lib/libreoffice/share/registry/data/zz-agentic-office.xcu"
sys.path.insert(0, str(CORE))
sys.path.insert(0, str(CHAT))
sys.path.insert(0, str(OFFICE))

from agentic_os.computer.actions import X11Actor  # noqa: E402
from agentic_os.computer.autonomy import (  # noqa: E402
    AutonomyController,
    canonical_shortcut,
    classify,
    normalize_action,
    x11_shortcut,
)
from agentic_os.computer.engine import ComputerEngine  # noqa: E402
from agentic_os.config import load_config, save_user_overlay  # noqa: E402
from agentic_os.daemon import App  # noqa: E402
from agentic_os.errors import AgenticError  # noqa: E402
from agentic_os.profiles import MemoryServiceController, ProfileManager  # noqa: E402
from agentic_os.secrets import MemorySecretStore  # noqa: E402
from agentic_os.store import Store  # noqa: E402
from agentic_chat.controllers import ConversationController  # noqa: E402
from agentic_office.runtime import _Prefetched, _complete_job, _snapshot  # noqa: E402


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
        for key, value in self.old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class ProfileTests(unittest.TestCase):
    def test_merge_writes_valid_xml_without_duplicate_xmlns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "registrymodifications.xcu"
            subprocess.check_call([sys.executable, str(MERGE), str(OVERLAY), str(target)])
            text = target.read_text(encoding="utf-8")
            ET.parse(target)
            opening = next(line for line in text.splitlines() if "<oor:items" in line)
            self.assertEqual(opening.count("xmlns:oor="), 1)
            self.assertIn("xmlns:xs=", opening)
            subprocess.check_call(
                ["xmllint", "--noout", str(target)]
            )

    def test_migrate_repairs_broken_profile_and_canonical_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config"
            target = config / "libreoffice/4/user/registrymodifications.xcu"
            target.parent.mkdir(parents=True)
            target.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<oor:items xmlns:oor="http://openoffice.org/2001/registry" '
                'xmlns:oor="http://openoffice.org/2001/registry" '
                'xmlns:xs="http://www.w3.org/2001/XMLSchema">\n'
                '<item oor:path="/org.openoffice.Office.UI.ToolbarMode/Applications/'
                "org.openoffice.Office.UI.ToolbarMode:Application['Writer']/Modes/"
                "org.openoffice.Office.UI.ToolbarMode:ModeEntry['Tabbed']\">"
                '<prop oor:name="HasMenubar" oor:op="fuse"><value>true</value></prop></item>\n'
                '<item oor:path="/org.openoffice.Office.UI.ToolbarMode/Applications/'
                "org.openoffice.Office.UI.ToolbarMode:Application['Writer']\">"
                '<prop oor:name="Active" oor:op="fuse"><value>notebookbar.ui</value></prop></item>\n'
                "</oor:items>\n",
                encoding="utf-8",
            )
            env = dict(os.environ, XDG_CONFIG_HOME=str(config), AGENTIC_OFFICE_LAYER=str(LAYER))
            proc = subprocess.run(
                [sys.executable, str(MIGRATE)],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            text = target.read_text(encoding="utf-8")
            ET.fromstring(text)
            self.assertNotIn("HasMenubar", text)
            self.assertNotIn('oor:name="Active"', text)
            marker = config / "agentic-office/profile-migrated"
            self.assertEqual(marker.read_text(encoding="utf-8").strip(), "braise-v2.5.1")


class ComputerUseTests(unittest.TestCase):
    def test_keysyms_and_system_shortcuts(self) -> None:
        self.assertEqual(x11_shortcut("enter"), "Return")
        self.assertEqual(x11_shortcut("esc"), "Escape")
        self.assertEqual(x11_shortcut("del"), "Delete")
        self.assertEqual(x11_shortcut("ctrl+alt+Del"), "Control_L+Alt_L+Delete")
        self.assertEqual(x11_shortcut("Alt_L+F4"), "Alt_L+F4")
        with self.assertRaises(AgenticError):
            x11_shortcut("ctrl+notakey")
        self.assertEqual(classify({"type": "key", "keys": "Alt_L+F4"}), "destructive")
        self.assertEqual(classify({"type": "key", "keys": "ctrl+alt+Del"}), "destructive")
        ctrl = AutonomyController("autonome_borne")
        blocked = ctrl.decide(normalize_action({"type": "key", "keys": "Alt_L+F4"}), 1)
        self.assertFalse(blocked["execute"])

    def test_xdotool_noop_is_not_success(self) -> None:
        class FakeProc:
            returncode = 0
            stdout = ""
            stderr = "No such key name 'f4'. Ignoring it.\n"

        class FakeRunner:
            def run(self, cmd, timeout=8.0, **kwargs):
                return FakeProc()

            def kill_all(self) -> None:
                return None

        actor = X11Actor(runner=FakeRunner())  # type: ignore[arg-type]
        with EnvGuard(AGENTICD_COMPUTER=""):
            os.environ.pop("AGENTICD_COMPUTER", None)
            with self.assertRaises(AgenticError):
                actor._xdotool(["key", "--", "f4"])


class OverlayAndApprovalTests(unittest.TestCase):
    def test_invalid_overlays_fall_back_to_system(self) -> None:
        cases = {
            "roles": "roles = 3\n",
            "port": '[daemon]\nloopback_port = "abc"\n',
            "toml": "[[[not toml",
            "provider": '[roles.office]\nlocal = ["inexistant"]\n',
            "empty": "[roles.office]\nlocal = []\n",
            "providers": 'providers = "oops"\n',
        }
        for name, blob in cases.items():
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    user = root / "config" / "agenticd"
                    user.mkdir(parents=True)
                    (user / "config.toml").write_text(blob, encoding="utf-8")
                    with EnvGuard(XDG_CONFIG_HOME=str(root / "config"), AGENTICD_CONFIG=str(CONFIG)):
                        data = load_config()
                    self.assertEqual(data["daemon"]["profile"], "local")
                    self.assertTrue(data["roles"]["office"]["local"])

    def test_save_user_overlay_escapes_newline_and_is_atomic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with EnvGuard(XDG_CONFIG_HOME=str(Path(tmp) / "config"), AGENTICD_CONFIG=str(CONFIG)):
                path = save_user_overlay({"daemon": {"note": "ligne1\nligne2"}})
                text = path.read_text(encoding="utf-8")
                self.assertIn("\\n", text)
                loaded = load_config()
                self.assertEqual(loaded["daemon"]["profile"], "local")

    def test_decide_human_requires_active_secret(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Store(Path(tmp) / "a.sqlite")
            engine = ComputerEngine(
                store=db,
                complete=lambda role, payload: {"content": "{}"},
                profile_getter=lambda: "local",
            )
            approval = db.create_approval("test", "detail", None)
            with self.assertRaises(AgenticError) as ctx:
                engine.decide_human(approval["id"], "allow", "")
            self.assertEqual(ctx.exception.status, 403)
            engine._approval_secrets[approval["id"]] = "secret-ok"
            with self.assertRaises(AgenticError):
                engine.decide_human(approval["id"], "allow", "wrong")
            decided = engine.decide_human(approval["id"], "allow", "secret-ok")
            self.assertEqual(decided["status"], "allowed")
            db.close()

    def test_loopback_disabled_by_default(self) -> None:
        source = (CORE / "agentic_os/daemon.py").read_text(encoding="utf-8")
        self.assertIn('AGENTICD_LOOPBACK", "0"', source)
        service = (
            REPO / "packaging/agentic-core/tree/usr/lib/systemd/user/agenticd.service"
        ).read_text(encoding="utf-8")
        self.assertIn("ConditionUser=!@system", service)


class ChatHistoryAndImageTests(unittest.TestCase):
    def test_image_attachment_persists_as_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Store(root / "db.sqlite")
            profiles = ProfileManager(db, MemoryServiceController(True), "local")
            app = App(
                config=load_config(CONFIG),
                store=db,
                secrets_store=MemorySecretStore(),
                profiles=profiles,
            )
            app.router.complete = lambda role, profile, payload: {  # type: ignore[method-assign]
                "content": "vu",
                "provider": "local",
            }
            conv = db.create_conversation("img")
            reply = app._chat(
                {
                    "prompt": "regarde",
                    "conversation_id": conv["id"],
                    "attachments": [
                        {
                            "name": "shot.png",
                            "mime": "image/png",
                            "image_b64": "aaaa",
                        }
                    ],
                }
            )
            self.assertIn("ne lit pas les images", reply["content"])
            stored = db.get_conversation(conv["id"])
            self.assertEqual(len(stored["messages"]), 2)
            self.assertEqual(stored["messages"][0]["role"], "user")
            self.assertIsInstance(stored["messages"][0]["content"], str)
            self.assertIn("ne lit pas les images", stored["messages"][1]["content"])
            db.close()

    def test_second_turn_sends_history(self) -> None:
        seen: list[dict] = []

        class Client:
            def __init__(self) -> None:
                self.messages: list[dict] = []

            def list_conversations(self, query: str = "") -> list:
                return []

            def create_conversation(self, title: str = "Conversation") -> dict:
                return {"id": "c1", "title": title}

            def get_conversation(self, cid: str) -> dict:
                return {"id": cid, "messages": list(self.messages)}

            def stream_chat(self, body: dict):
                seen.append(body)
                self.messages.append({"role": "user", "content": body.get("prompt")})
                self.messages.append({"role": "assistant", "content": "ok"})
                yield {"type": "done", "reply": {"content": "ok"}}

            def list_actions(self, conversation_id: str | None = None) -> list:
                return []

            def list_approvals(self, status: str | None = "pending") -> list:
                return []

        conv = ConversationController(Client())  # type: ignore[arg-type]
        conv.send("bonjour")
        conv.send("et ensuite ?")
        self.assertGreaterEqual(len(seen[1].get("messages") or []), 3)
        roles = [item["role"] for item in seen[1]["messages"]]
        self.assertEqual(roles[0], "user")
        self.assertIn("assistant", roles)


class OfficeRuntimeTests(unittest.TestCase):
    def test_complete_job_does_not_need_main_thread_sleep(self) -> None:
        class Slow:
            def complete(self, prompt: str, system: str = "") -> str:
                time.sleep(0.05)
                return "corrigé"

        started = time.time()
        flag = {"main": False}

        def marker() -> None:
            flag["main"] = True

        thread = threading.Thread(
            target=lambda: _complete_job(
                {"source": "texte", "system_key": "DOCS_PROOFREAD"},
                Slow(),
            )
        )
        thread.start()
        marker()
        thread.join(1)
        self.assertTrue(flag["main"])
        self.assertLess(time.time() - started, 1.0)
        self.assertEqual(_Prefetched("ok").complete("x"), "ok")

    def test_runtime_uses_worker_and_async_callback(self) -> None:
        source = (OFFICE / "agentic_office/runtime.py").read_text(encoding="utf-8")
        self.assertIn("threading.Thread", source)
        self.assertIn("AsyncCallback", source)
        self.assertIn("Génération en cours", source)
        sidebar = (OFFICE / "agentic_office/sidebar.py").read_text(encoding="utf-8")
        self.assertIn("on_status", sidebar)

    def test_apparmor_and_indicator_strings(self) -> None:
        postinst = (REPO / "packaging/agentic-office/debian/postinst").read_text(encoding="utf-8")
        self.assertIn("/etc/apparmor.d/local/libreoffice-soffice", postinst)
        self.assertIn("libreoffice-soffice.bin", postinst)
        self.assertNotIn("/etc/apparmor.d/local/usr.lib.libreoffice.program.soffice.bin", postinst)
        indicator = (
            REPO / "packaging/agentic-core/tree/usr/libexec/agenticd/cu-indicator.py"
        ).read_text(encoding="utf-8")
        self.assertIn("Ctrl+Alt+Échap", indicator)
        self.assertIn("border-radius: 8px", indicator)
        self.assertIn("get_rgba_visual", indicator)
        self.assertIn("l’écran", indicator)
        self.assertIn("set_keep_above", indicator)
        self.assertIn("set_skip_taskbar_hint", indicator)


if __name__ == "__main__":
    unittest.main(verbosity=2)
