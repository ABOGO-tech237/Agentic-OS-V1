#!/usr/bin/env python3
# Tests de comportement des correctifs 3eafe31. GNU GPL v3.
"""Chaque cas doit échouer sur 3eafe31 et passer après correctif."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

REPO = Path(__file__).resolve().parents[1]
CORE = REPO / "packaging/agentic-core/tree/usr/libexec/agenticd"
OFFICE = REPO / "packaging/agentic-office/extension/pythonpath"
MERGE = REPO / "packaging/agentic-office/tree/usr/libexec/agentic-office/merge-lo-profile"
OVERLAY = REPO / "packaging/agentic-office/tree/usr/share/agentic-office/registrymodifications.xcu"
INSTALL = REPO / "build/install-v24.sh"
sys.path.insert(0, str(CORE))
sys.path.insert(0, str(OFFICE))

from agentic_os.computer.autonomy import (  # noqa: E402
    AutonomyController,
    SENSITIVE_WINDOW_RE,
    classify,
    normalize_action,
)
from agentic_office.document import WriterDoc  # noqa: E402
from agentic_office.errors import OfficeError  # noqa: E402
from agentic_office.panel_state import busy_controls  # noqa: E402
import agentic_office.runtime as runtime  # noqa: E402


def install_v24_skel_check_source() -> str:
    """Extrait le contrôle Python réellement exécuté par build/install-v24.sh."""
    text = INSTALL.read_text(encoding="utf-8")
    match = re.search(
        r"python3 - \"\$ROOTFS/etc/skel/\.config/libreoffice/4/user/registrymodifications\.xcu\" <<'PY'\n(.*?)\nPY\n",
        text,
        re.S,
    )
    if not match:
        raise AssertionError("contrôle skel introuvable dans build/install-v24.sh")
    return match.group(1)


def run_install_v24_skel_check(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-", str(path)],
        input=install_v24_skel_check_source(),
        text=True,
        capture_output=True,
    )


class SkelCheckTests(unittest.TestCase):
    def test_valid_skel_accepted_duplicate_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            valid = Path(tmp) / "valid.xcu"
            subprocess.check_call([sys.executable, str(MERGE), str(OVERLAY), str(valid)])
            accepted = run_install_v24_skel_check(valid)
            self.assertEqual(accepted.returncode, 0, accepted.stderr)
            mode = stat.S_IMODE(valid.stat().st_mode)
            self.assertEqual(mode, 0o644)
            broken = Path(tmp) / "broken.xcu"
            raw = valid.read_text(encoding="utf-8")
            broken.write_text(
                raw.replace(
                    "<oor:items",
                    '<oor:items xmlns:oor="http://openoffice.org/2001/registry"',
                    1,
                ),
                encoding="utf-8",
            )
            rejected = run_install_v24_skel_check(broken)
            self.assertNotEqual(rejected.returncode, 0)


class _EmptySel(WriterDoc):
    def selected_text(self) -> str:
        return self.selection


class RuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.errors: list[str] = []
        self.status: list[str] = []
        self.doc = _EmptySel(text="aaa BBB ccc", selection="BBB")
        self.current = self.doc
        self._orig = {
            "current_document": runtime.current_document,
            "wrap_document": runtime.wrap_document,
            "show_error": runtime.show_error,
            "DaemonBridge": runtime.DaemonBridge,
            "_invoke_main": runtime._invoke_main,
        }
        runtime.current_document = lambda _ctx: self.current  # type: ignore[assignment]
        runtime.wrap_document = lambda doc: doc  # type: ignore[assignment]
        runtime.show_error = lambda _ctx, err: self.errors.append(  # type: ignore[assignment]
            err.message if isinstance(err, OfficeError) else str(err)
        )
        runtime._invoke_main = lambda _ctx, fn: (fn() or True)  # type: ignore[assignment]
        uno = types.ModuleType("uno")
        uno.getComponentContext = lambda: object()  # type: ignore[attr-defined]
        sys.modules["uno"] = uno
        if runtime._BUSY.locked():
            runtime._BUSY.release()

    def tearDown(self) -> None:
        runtime.current_document = self._orig["current_document"]
        runtime.wrap_document = self._orig["wrap_document"]
        runtime.show_error = self._orig["show_error"]
        runtime.DaemonBridge = self._orig["DaemonBridge"]
        runtime._invoke_main = self._orig["_invoke_main"]
        if runtime._BUSY.locked():
            runtime._BUSY.release()

    def _wait_idle(self) -> None:
        for _ in range(50):
            if not runtime._BUSY.locked():
                return
            time.sleep(0.05)
        self.fail("le verrou du panneau IA est resté pris")

    def test_empty_selection_releases_lock(self) -> None:
        self.doc.selection = ""
        runtime.run_command(object(), "docs.proofread", on_status=self.status.append)
        self.assertTrue(self.errors)
        self.assertFalse(runtime._BUSY.locked())
        self.doc.selection = "BBB"

        class Bridge:
            def complete(self, prompt: str, system: str = "") -> str:
                return "CORRIGE"

        runtime.DaemonBridge = Bridge  # type: ignore[assignment]
        runtime.run_command(object(), "docs.proofread", on_status=self.status.append)
        self._wait_idle()
        self.assertIn("CORRIGE", self.doc.text)
        self.assertNotIn("Une action Agentic IA est déjà en cours.", self.status)

    def test_changed_selection_is_not_applied(self) -> None:
        started = threading.Event()
        release = threading.Event()

        class Bridge:
            def complete(self, prompt: str, system: str = "") -> str:
                started.set()
                release.wait(2)
                return "CORRIGE"

        runtime.DaemonBridge = Bridge  # type: ignore[assignment]
        runtime.run_command(object(), "docs.proofread", on_status=self.status.append)
        self.assertTrue(started.wait(2))
        self.doc.selection = "ccc"
        release.set()
        self._wait_idle()
        self.assertEqual(self.doc.text, "aaa BBB ccc")
        self.assertTrue(any(runtime.CHANGED_MSG in item for item in self.errors))

    def test_settings_and_cancel_do_not_leave_generation_status(self) -> None:
        runtime.show_error = lambda *_args, **_kwargs: None  # type: ignore[assignment]
        import agentic_office.dialogs as dialogs

        original_settings = dialogs.open_chat_settings
        original_ask = runtime.ask_text
        dialogs.open_chat_settings = lambda: None  # type: ignore[assignment]
        runtime.ask_text = lambda *_args, **_kwargs: ""  # type: ignore[assignment]
        try:
            runtime.run_command(object(), "settings", on_status=self.status.append)
            runtime.run_command(object(), "docs.write", on_status=self.status.append)
        finally:
            dialogs.open_chat_settings = original_settings
            runtime.ask_text = original_ask
        self.assertNotIn("Génération en cours…", self.status)

    def test_failed_async_callback_does_not_apply_off_main_thread(self) -> None:
        runtime._invoke_main = self._orig["_invoke_main"]

        class Bridge:
            def complete(self, prompt: str, system: str = "") -> str:
                return "CORRIGE"

        runtime.DaemonBridge = Bridge  # type: ignore[assignment]
        runtime.run_command(object(), "docs.proofread", on_status=self.status.append)
        self._wait_idle()
        pending = list(runtime._PENDING_MAIN)
        runtime._PENDING_MAIN.clear()
        for callback in pending:
            callback()
        self.assertEqual(self.doc.text, "aaa BBB ccc")
        self.assertTrue(self.errors)


class ComputerUseTests(unittest.TestCase):
    def test_system_keys_paste_and_sensitive_windows(self) -> None:
        for n in range(1, 13):
            self.assertEqual(classify({"type": "key", "keys": f"ctrl+alt+F{n}"}), "destructive")
        for keys in ("ctrl+alt+t", "alt+F2", "super+t", "super+d", "alt+Tab"):
            self.assertEqual(classify({"type": "key", "keys": keys}), "destructive")
        self.assertEqual(classify({"type": "key", "keys": "ctrl+shift+Insert"}), "sensitive")
        for keys in ("ctrl+c", "ctrl+x", "ctrl+Insert"):
            self.assertEqual(classify({"type": "key", "keys": keys}), "sensitive")
            decision = AutonomyController("assiste").decide(
                normalize_action({"type": "key", "keys": keys}), 1
            )
            self.assertFalse(decision["execute"])
            self.assertTrue(decision["approval"])
        for title in ("xfce4-appfinder", "Whisker Menu", "Exécuter une commande"):
            self.assertTrue(SENSITIVE_WINDOW_RE.search(title), title)
        self.assertEqual(
            classify({"type": "key", "keys": "Return"}, sensitive_context=True),
            "sensitive",
        )
        self.assertEqual(
            classify({"type": "type", "text": "ls\n"}, sensitive_context=True),
            "sensitive",
        )


class PanelStateTests(unittest.TestCase):
    def test_busy_style_and_sidebar_does_not_preannounce(self) -> None:
        busy = busy_controls(True)
        idle = busy_controls(False)
        self.assertFalse(busy["enabled"])
        self.assertEqual(busy["primary_bg"], 0x2A2A33)
        self.assertEqual(busy["primary_fg"], 0x9A9AA3)
        self.assertTrue(idle["enabled"])
        self.assertEqual(idle["primary_bg"], 0xFF2A35)
        sidebar = (
            REPO / "packaging/agentic-office/extension/pythonpath/agentic_office/sidebar.py"
        ).read_text(encoding="utf-8")
        click = sidebar.split("def actionPerformed", 1)[1]
        self.assertNotIn("Génération en cours…", click)
        runtime_src = (
            REPO / "packaging/agentic-office/extension/pythonpath/agentic_office/runtime.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn("\n        fn()\n", runtime_src)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--skel-check":
        result = run_install_v24_skel_check(Path(sys.argv[2]))
        sys.stderr.write(result.stderr)
        raise SystemExit(result.returncode)
    unittest.main()
