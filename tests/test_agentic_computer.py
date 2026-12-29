#!/usr/bin/env python3
# Tests du lot V2-3 : Computer Use hybride. GNU GPL v3.
"""AT-SPI2, masquage, autonomie, arrêt d'urgence, boucle mock et Xvfb."""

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
CONFIG = REPO / "packaging/agentic-core/tree/etc/agenticd/config.toml"
sys.path.insert(0, str(CORE))

from agentic_os.computer.actions import MockActor  # noqa: E402
from agentic_os.computer.atspi import (  # noqa: E402
    is_password_role,
    parse_tree,
    password_boxes,
    summarize_tree,
)
from agentic_os.computer.autonomy import AutonomyController, classify  # noqa: E402
from agentic_os.computer.capture import capture_screen  # noqa: E402
from agentic_os.computer.engine import ComputerEngine, parse_action  # noqa: E402
from agentic_os.computer.indicator import flag_path, hide_indicator, indicator_active, show_indicator  # noqa: E402
from agentic_os.computer.pngutil import (  # noqa: E402
    MASK_RGB,
    encode_png,
    load_image,
    mask_boxes,
    pixel_at,
    save_png,
)
from agentic_os.config import load_config  # noqa: E402
from agentic_os.daemon import App, UnixHTTPServer  # noqa: E402
from agentic_os.errors import AgenticError  # noqa: E402
from agentic_os.profiles import MemoryServiceController, ProfileManager  # noqa: E402
from agentic_os.secrets import MemorySecretStore  # noqa: E402
from agentic_os.store import Store  # noqa: E402

TREE = {
    "role": "desktop",
    "name": "bureau",
    "bbox": [0, 0, 800, 600],
    "children": [
        {
            "role": "frame",
            "name": "Connexion",
            "active": True,
            "focused": True,
            "bbox": [40, 40, 320, 200],
            "children": [
                {
                    "role": "label",
                    "name": "Mot de passe",
                    "bbox": [50, 80, 120, 20],
                },
                {
                    "role": "password text",
                    "name": "secret-ne-doit-pas-fuir",
                    "text": "hunter2",
                    "bbox": [50, 110, 180, 28],
                },
                {
                    "role": "push button",
                    "name": "Valider",
                    "bbox": [50, 150, 80, 28],
                },
            ],
        }
    ],
}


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


def make_png(path: Path, width: int = 200, height: int = 160, color=(200, 30, 30, 255)) -> None:
    rgba = bytes(color) * (width * height)
    save_png(path, width, height, rgba)


class ParserTests(unittest.TestCase):
    def test_password_role_and_redaction(self) -> None:
        self.assertTrue(is_password_role("password-text"))
        self.assertTrue(is_password_role("PASSWORD_TEXT"))
        tree = parse_tree(TREE)
        dumped = json.dumps(tree)
        self.assertNotIn("hunter2", dumped)
        self.assertNotIn("secret-ne-doit-pas-fuir", dumped)
        boxes = password_boxes(tree)
        self.assertEqual(boxes, [[50, 110, 180, 28]])
        self.assertEqual(tree["windows"][0]["name"], "Connexion")
        summary = summarize_tree(tree)
        self.assertIn("[champ masqué]", summary)
        self.assertNotIn("hunter2", summary)

    def test_parse_action_json(self) -> None:
        action = parse_action('Voici\n{"type":"click","x":12,"y":34}\n')
        self.assertEqual(action["type"], "click")
        self.assertEqual(action["x"], 12)


class MaskingTests(unittest.TestCase):
    def test_password_box_is_masked_before_resize(self) -> None:
        width, height = 200, 160
        rgba = bytes((200, 30, 30, 255)) * (width * height)
        masked = mask_boxes(width, height, rgba, [(50, 110, 180, 28)])
        inside = pixel_at(width, masked, 60, 120)
        outside = pixel_at(width, masked, 10, 10)
        self.assertEqual(inside[:3], MASK_RGB)
        self.assertEqual(outside[:3], (200, 30, 30))

    def test_capture_masks_from_tree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "raw.png"
            make_png(src)
            tree = parse_tree(TREE)
            with EnvGuard(
                AGENTICD_RUNTIME_DIR=str(root / "run"),
                AGENTICD_CAPTURE_FILE=str(src),
                AGENTICD_INDICATOR="0",
            ):
                (root / "run").mkdir()
                shot = capture_screen(target="screen", tree=tree, dest=root / "out.png")
            self.assertGreaterEqual(shot["masked_boxes"], 1)
            width, height, rgba = load_image(Path(shot["path"]))
            self.assertLessEqual(width, 1280)
            # La boîte source (50,110) reste dans l'image 200x160 non redimensionnée.
            pixel = pixel_at(width, rgba, 60, 120)
            self.assertEqual(pixel[:3], MASK_RGB)


class AutonomyTests(unittest.TestCase):
    def test_observation_blocks_actions(self) -> None:
        ctl = AutonomyController("observation")
        decision = ctl.decide({"type": "click", "x": 1, "y": 1}, 1)
        self.assertFalse(decision["execute"])
        self.assertFalse(decision["allow"])

    def test_assiste_asks_for_sensitive(self) -> None:
        ctl = AutonomyController("assiste")
        safe = ctl.decide({"type": "click", "x": 1, "y": 1}, 1)
        sensitive = ctl.decide({"type": "clipboard_write", "text": "bonjour"}, 1)
        destructive = ctl.decide({"type": "type", "text": "sudo rm -rf /"}, 1)
        self.assertTrue(safe["execute"])
        self.assertTrue(sensitive["approval"])
        self.assertTrue(destructive["approval"])

    def test_autonome_borne_guardrails_and_ceiling(self) -> None:
        ctl = AutonomyController("autonome_borne", max_steps=2)
        blocked = ctl.decide({"type": "key", "keys": "alt+F4"}, 1)
        sensitive = ctl.decide({"type": "clipboard_write", "text": "ok"}, 1)
        password = ctl.decide({"type": "type", "text": "secret"}, 1, password_target=True)
        safe = ctl.decide({"type": "click", "x": 1, "y": 1}, 1)
        ceiling = ctl.decide({"type": "click", "x": 1, "y": 1}, 3)
        self.assertFalse(blocked["allow"])
        self.assertTrue(sensitive["approval"])
        self.assertFalse(sensitive["execute"])
        self.assertTrue(password["approval"])
        self.assertTrue(safe["execute"])
        self.assertFalse(ceiling["allow"])
        self.assertEqual(classify({"type": "type", "text": "shutdown now"}), "destructive")


class EngineLoopTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.env = EnvGuard(
            AGENTICD_RUNTIME_DIR=str(root / "run"),
            AGENTICD_DATA_DIR=str(root / "data"),
            AGENTICD_COMPUTER="mock",
            AGENTICD_INDICATOR="0",
            AGENTICD_CONFIG=str(CONFIG),
            AGENTICD_SECRETS="memory",
            AGENTICD_SYSTEMD="0",
        )
        self.env.__enter__()
        (root / "run").mkdir()
        (root / "data").mkdir()
        self.db = Store(root / "data" / "agenticd.sqlite")
        self.actor = MockActor()
        self.plans = [
            {"type": "click", "x": 10, "y": 10},
            {"type": "done", "summary": "Fenêtre ouverte."},
        ]

        def observer(_target: str) -> dict:
            tree = parse_tree(TREE)
            return {
                "tree": tree,
                "summary": summarize_tree(tree),
                "screenshot": {"masked_boxes": 1},
                "image_b64": "",
                "password_boxes": tree["password_boxes"],
            }

        def planner(_payload: dict) -> dict:
            if self.plans:
                return dict(self.plans.pop(0))
            return {"type": "done", "summary": "fin"}

        self.engine = ComputerEngine(
            store=self.db,
            complete=lambda role, payload: {"content": '{"type":"done","summary":"x"}'},
            profile_getter=lambda: "local",
            actor=self.actor,
            observer=observer,
            planner=planner,
        )

    def tearDown(self) -> None:
        self.engine.stop("fin de test")
        self.db.close()
        self.env.__exit__(None, None, None)
        self.tmp.cleanup()

    def _wait_idle(self, timeout: float = 3.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not self.engine.status()["running"]:
                return
            time.sleep(0.05)
        self.fail("la boucle Computer Use ne s'est pas arrêtée")

    def test_assiste_executes_safe_click(self) -> None:
        conv = self.db.create_conversation("CU")
        self.engine.set_autonomy("assiste")
        self.engine.start({"prompt": "Clique Valider", "conversation_id": conv["id"]})
        self._wait_idle()
        kinds = [item["type"] for item in self.actor.calls]
        self.assertIn("click", kinds)
        self.assertIn("Fenêtre ouverte.", self.engine.status()["summary"])

    def test_observation_does_not_click(self) -> None:
        self.engine.set_autonomy("observation")
        self.engine.start({"prompt": "Regarde l'écran"})
        self._wait_idle()
        self.assertEqual(self.actor.calls, [])

    def test_emergency_stop_cuts_loop(self) -> None:
        self.plans = [{"type": "wait"}] * 20
        self.engine.set_autonomy("autonome_borne")
        self.engine.start({"prompt": "Boucle longue"})
        time.sleep(0.05)
        self.engine.stop("Ctrl+Alt+Esc")
        self._wait_idle()
        self.assertFalse(self.engine.status()["running"])
        self.assertFalse(indicator_active())
        actions = self.db.list_actions()
        labels = [item["label"] for item in actions]
        self.assertTrue(any("Arrêt" in label for label in labels))

    def test_indicator_flag_lifecycle(self) -> None:
        hide_indicator()
        show_indicator()
        self.assertTrue(flag_path().is_file())
        hide_indicator()
        self.assertFalse(indicator_active())


class DaemonComputerTests(unittest.TestCase):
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
            AGENTICD_COMPUTER="mock",
            AGENTICD_INDICATOR="0",
            XDG_RUNTIME_DIR=str(root / "run"),
        )
        self.env.__enter__()
        (root / "run").mkdir()
        (root / "data").mkdir()
        self.db = Store(root / "data" / "agenticd.sqlite")
        profiles = ProfileManager(self.db, MemoryServiceController(True), "local")
        self.app = App(
            config=load_config(CONFIG),
            store=self.db,
            secrets_store=MemorySecretStore(),
            profiles=profiles,
        )
        self.app.computer.actor = MockActor()
        self.app.computer.observer = lambda target: {
            "tree": parse_tree(TREE),
            "summary": "arbre",
            "screenshot": {"masked_boxes": 1},
            "image_b64": "",
            "password_boxes": [[50, 110, 180, 28]],
        }
        self.app.computer.planner = lambda payload: {"type": "done", "summary": "vu"}
        self.sock = str(root / "run" / "agenticd.sock")
        self.unix = UnixHTTPServer(self.sock, self.app)
        self.thread = threading.Thread(target=self.unix.serve_forever, daemon=True)
        self.thread.start()
        deadline = time.time() + 2
        while time.time() < deadline and not Path(self.sock).exists():
            time.sleep(0.01)

    def tearDown(self) -> None:
        self.app.computer.stop("fin")
        self.unix.shutdown()
        self.unix.server_close()
        self.db.close()
        self.env.__exit__(None, None, None)
        self.tmp.cleanup()

    def _req(self, method: str, route: str, body: dict | None = None) -> tuple[int, dict]:
        import http.client
        import socket

        class UnixClient(http.client.HTTPConnection):
            def __init__(self, path: str) -> None:
                super().__init__("localhost")
                self.unix_path = path

            def connect(self) -> None:
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.connect(self.unix_path)
                self.sock = sock

        conn = UnixClient(self.sock)
        payload = None if body is None else json.dumps(body).encode("utf-8")
        conn.request(method, route, body=payload, headers={"Content-Type": "application/json"})
        response = conn.getresponse()
        data = json.loads(response.read().decode("utf-8") or "{}")
        status = response.status
        conn.close()
        return status, data

    def test_status_autonomy_observe_stop(self) -> None:
        status, info = self._req("GET", "/v1/computer/status")
        self.assertEqual(status, 200)
        self.assertEqual(info["autonomy"], "assiste")
        status, switched = self._req("PUT", "/v1/computer/autonomy", {"autonomy": "observation"})
        self.assertEqual(switched["autonomy"], "observation")
        status, observed = self._req("POST", "/v1/computer/observe", {"target": "screen"})
        self.assertEqual(status, 200)
        dumped = json.dumps(observed)
        self.assertNotIn("hunter2", dumped)
        self.assertNotIn("image_b64", dumped)
        status, started = self._req(
            "POST",
            "/v1/computer/start",
            {"prompt": "Décris l'écran", "autonomy": "observation"},
        )
        self.assertEqual(status, 202)
        deadline = time.time() + 3
        while time.time() < deadline:
            _st, current = self._req("GET", "/v1/computer/status")
            if not current.get("running"):
                break
            time.sleep(0.05)
        status, stopped = self._req("POST", "/v1/computer/stop", {"reason": "Ctrl+Alt+Esc"})
        self.assertEqual(status, 200)
        self.assertFalse(stopped["running"])


class ShortcutAndPackagingTests(unittest.TestCase):
    def test_emergency_shortcut_and_stop_binary(self) -> None:
        stop = (REPO / "packaging/agentic-core/tree/usr/bin/agentic-cu-stop").read_text(encoding="utf-8")
        install = (
            REPO / "packaging/agentic-core/tree/usr/libexec/agenticd/install-cu-shortcut"
        ).read_text(encoding="utf-8")
        desktop = (
            REPO / "packaging/agentic-core/tree/etc/xdg/autostart/agentic-cu-shortcut.desktop"
        ).read_text(encoding="utf-8")
        chat = (
            REPO / "packaging/agentic-chat/tree/usr/libexec/agentic-chat/integrate-desktop"
        ).read_text(encoding="utf-8")
        self.assertIn("computer-stop", stop)
        self.assertIn("<Primary><Alt>Escape", install)
        self.assertIn("agentic-cu-stop", install)
        self.assertIn("install-cu-shortcut", desktop)
        self.assertIn("<Primary><Alt>Escape", chat)
        service = (
            REPO / "packaging/agentic-core/tree/usr/lib/systemd/user/agenticd.service"
        ).read_text(encoding="utf-8")
        self.assertIn("/tmp/.X11-unix", service)


class XvfbLiveTests(unittest.TestCase):
    def test_capture_and_click_under_x11(self) -> None:
        if not os.environ.get("DISPLAY"):
            self.skipTest("DISPLAY absent")
        if os.environ.get("AGENTICD_SKIP_XVFB") == "1":
            self.skipTest("Xvfb désactivé")
        if os.environ.get("AGENTICD_COMPUTER") == "mock":
            self.skipTest("backend mock")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with EnvGuard(
                AGENTICD_RUNTIME_DIR=str(root / "run"),
                AGENTICD_INDICATOR="0",
            ):
                (root / "run").mkdir()
                try:
                    shot = capture_screen(target="screen", tree=parse_tree(TREE), dest=root / "live.png")
                except AgenticError as exc:
                    self.skipTest(exc.message)
                self.assertTrue(Path(shot["path"]).is_file())
                self.assertGreater(shot["width"], 0)
                actor = __import__("agentic_os.computer.actions", fromlist=["X11Actor"]).X11Actor()
                result = actor.execute({"type": "move", "x": 5, "y": 5})
                self.assertTrue(result["ok"])


class ClipboardWriteTests(unittest.TestCase):
    def test_xclip_write_returns_without_holding_pipes(self) -> None:
        if not os.environ.get("DISPLAY"):
            self.skipTest("DISPLAY absent")
        if not __import__("shutil").which("xclip"):
            self.skipTest("xclip absent")
        from agentic_os.computer.actions import X11Actor

        actor = X11Actor()
        started = time.time()
        result = actor.execute({"type": "clipboard_write", "text": "presse-papiers-agentic"})
        elapsed = time.time() - started
        self.assertTrue(result["ok"])
        self.assertLess(elapsed, 3.0)
        read = actor.execute({"type": "clipboard_read"})
        self.assertIn("presse-papiers-agentic", read["text"])


class BlockingGuardTests(unittest.TestCase):
    def test_aliases_and_focus_require_approval(self) -> None:
        from agentic_os.computer.autonomy import AutonomyController, canonical_shortcut, normalize_action
        from agentic_os.computer.engine import hits_password

        ctrl = AutonomyController("autonome_borne")
        typed = normalize_action({"type": "type", "x": 0, "y": 0, "text": "abc", "key": "ignored"})
        self.assertNotIn("key", typed)
        keyed = normalize_action({"type": "key", "key": "F4+alt"})
        self.assertEqual(keyed["keys"], "Alt_L+F4")
        self.assertEqual(canonical_shortcut("control+alt+Delete"), "ctrl+alt+delete")
        self.assertEqual(canonical_shortcut("Alt_L+F4"), "alt+f4")
        del_key = ctrl.decide(normalize_action({"type": "key", "keys": "ctrl+alt+Del"}), 1)
        self.assertFalse(del_key["execute"])
        unknown = None
        try:
            normalize_action({"type": "key", "keys": "ctrl+notakey"})
        except Exception as exc:
            unknown = exc
        self.assertIsNotNone(unknown)
        tree = {
            "password_boxes": [(100, 100, 200, 30)],
            "role": "desktop",
            "children": [
                {
                    "role": "password text",
                    "name": "mdp",
                    "password": True,
                    "focused": True,
                    "bbox": [100, 100, 200, 30],
                    "children": [],
                }
            ],
        }
        self.assertTrue(hits_password(typed, tree))
        paste = ctrl.decide(normalize_action({"type": "key", "keys": "ctrl+v"}), 1)
        self.assertTrue(paste["approval"])
        alt = ctrl.decide(keyed, 1)
        self.assertFalse(alt["execute"])
        terminal = ctrl.decide(
            {"type": "click", "x": 1, "y": 1},
            1,
            sensitive_context=True,
        )
        self.assertTrue(terminal["approval"])

    def test_unavailable_atspi_refuses_action(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        (root / "run").mkdir()
        (root / "data").mkdir()
        env = EnvGuard(
            AGENTICD_RUNTIME_DIR=str(root / "run"),
            AGENTICD_DATA_DIR=str(root / "data"),
            AGENTICD_COMPUTER="mock",
            AGENTICD_INDICATOR="0",
        )
        env.__enter__()
        db = Store(root / "data" / "cu.sqlite")
        actor = MockActor()
        empty = parse_tree({"role": "desktop", "children": []})
        empty["unavailable"] = True
        engine = ComputerEngine(
            store=db,
            complete=lambda role, payload: {"content": "{}"},
            profile_getter=lambda: "local",
            actor=actor,
            observer=lambda _t: {"tree": empty, "summary": ""},
            planner=lambda _p: {"type": "click", "x": 1, "y": 1},
        )
        try:
            engine.set_autonomy("assiste")
            engine.start({"prompt": "clique"})
            engine._thread.join(3)
            self.assertEqual(actor.calls, [])
            self.assertIn("AT-SPI", engine.status()["summary"])
        finally:
            engine.stop("fin")
            db.close()
            env.__exit__(None, None, None)
            tmp.cleanup()

    def test_restart_waits_for_previous_thread(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        (root / "run").mkdir()
        (root / "data").mkdir()
        env = EnvGuard(
            AGENTICD_RUNTIME_DIR=str(root / "run"),
            AGENTICD_DATA_DIR=str(root / "data"),
            AGENTICD_COMPUTER="mock",
            AGENTICD_INDICATOR="0",
        )
        env.__enter__()
        db = Store(root / "data" / "race.sqlite")
        actor = MockActor()
        gate = threading.Event()
        empty = parse_tree({"role": "desktop", "children": []})

        def planner(payload: dict) -> dict:
            if payload["prompt"] == "ancienne":
                gate.wait(5)
                return {"type": "type", "text": "ANCIENNE"}
            return {"type": "done"}

        engine = ComputerEngine(
            store=db,
            complete=lambda role, payload: {"content": "{}"},
            profile_getter=lambda: "local",
            actor=actor,
            observer=lambda _t: {"tree": empty},
            planner=planner,
        )
        try:
            engine.start({"prompt": "ancienne"})
            time.sleep(0.2)
            engine.stop("Ctrl+Alt+Esc")
            with self.assertRaises(AgenticError):
                engine.start({"prompt": "nouvelle"})
            gate.set()
            engine._thread.join(3)
            self.assertEqual(actor.calls, [])
        finally:
            engine.stop("fin")
            db.close()
            env.__exit__(None, None, None)
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main(verbosity=2)
