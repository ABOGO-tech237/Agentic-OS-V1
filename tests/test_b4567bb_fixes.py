#!/usr/bin/env python3
# Tests de comportement des correctifs b4567bb. GNU GPL v3.
"""Chaque cas doit échouer sur b4567bb et passer après correctif."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CORE = REPO / "packaging/agentic-core/tree/usr/libexec/agenticd"
OFFICE = REPO / "packaging/agentic-office/extension/pythonpath"
INSTALL = REPO / "build/install-v24.sh"
sys.path.insert(0, str(CORE))
sys.path.insert(0, str(OFFICE))

from agentic_os.computer.autonomy import SENSITIVE_WINDOW_RE, classify  # noqa: E402
from agentic_os.computer.engine import focused_window_name, sensitive_context  # noqa: E402
from agentic_office.document import CalcDoc, WriterDoc  # noqa: E402
from agentic_office.runtime import _selection_fingerprint  # noqa: E402


class ComputerUseWindowTests(unittest.TestCase):
    def test_real_appfinder_titles_and_alt_f3(self) -> None:
        for title in (
            "Liste des applications",
            "Application Finder",
            "Run Program",
            "xfce4-appfinder",
        ):
            self.assertTrue(SENSITIVE_WINDOW_RE.search(title), title)
        self.assertEqual(classify({"type": "key", "keys": "alt+F3"}), "destructive")
        self.assertEqual(classify({"type": "key", "keys": "Alt_L+F3"}), "destructive")

    def test_unknown_window_is_sensitive_and_parent_is_used(self) -> None:
        unknown = {"role": "desktop", "name": "bureau", "children": []}
        self.assertTrue(sensitive_context({"type": "key", "keys": "a"}, unknown))
        tree = {
            "role": "desktop",
            "name": "bureau",
            "children": [
                {
                    "role": "frame",
                    "name": "Liste des applications",
                    "class": "xfce4-appfinder",
                    "active": True,
                    "children": [
                        {"role": "text", "name": "", "focused": True, "children": []}
                    ],
                }
            ],
        }
        self.assertIn("Liste des applications", focused_window_name(tree))
        self.assertTrue(sensitive_context({"type": "key", "keys": "Return"}, tree))


class OfficeRuntimeTests(unittest.TestCase):
    def test_busy_uses_show_error_only(self) -> None:
        source = (OFFICE / "agentic_office/runtime.py").read_text(encoding="utf-8")
        busy = source.split("if not _BUSY.acquire", 1)[1].split("held = True", 1)[0]
        self.assertIn("show_error", busy)
        self.assertNotIn("on_status", busy)

    def test_writer_and_calc_fingerprints_include_range_and_sheet(self) -> None:
        writer = WriterDoc(text="abc def", selection="def")
        finger = _selection_fingerprint(writer, "docs.proofread")
        self.assertEqual(finger[0], "docs")
        self.assertIn("def", finger)
        calc = CalcDoc(selection="B2", sheet_name="Budget")
        sheets = _selection_fingerprint(calc, "sheets.formula")
        self.assertEqual(sheets[1], "Budget")

    def test_async_callback_failure_is_queued_for_main_thread(self) -> None:
        source = (OFFICE / "agentic_office/runtime.py").read_text(encoding="utf-8")
        self.assertIn("_PENDING_MAIN", source)
        self.assertIn("report_failure", source)


class PackagingTests(unittest.TestCase):
    def test_apparmor_postinst_loads_profile_without_recreating_old_file(self) -> None:
        postinst = (REPO / "packaging/agentic-office/debian/postinst").read_text(encoding="utf-8")
        self.assertIn("apparmor_parser", postinst)
        self.assertIn("/etc/apparmor.d/local/libreoffice-soffice", postinst)
        self.assertNotIn("usr.lib.libreoffice.program.soffice.bin", postinst)
        loader = REPO / "packaging/agentic-office/tree/usr/libexec/agentic-office/load-apparmor"
        self.assertTrue(loader.is_file())
        self.assertIn("libreoffice-soffice", loader.read_text(encoding="utf-8"))
        unit = (
            REPO / "packaging/agentic-office/tree/usr/lib/systemd/system/agentic-office-apparmor.service"
        ).read_text(encoding="utf-8")
        self.assertIn("load-apparmor", unit)

    def test_broken_xml_has_no_python_traceback(self) -> None:
        source = INSTALL.read_text(encoding="utf-8")
        self.assertIn("ET.ParseError", source)
        broken = Path("/tmp/agentic-broken-skel.xcu")
        broken.write_text("<oor:items><unclosed>", encoding="utf-8")
        match = __import__("re").search(
            r"python3 - \"\$ROOTFS/etc/skel/\.config/libreoffice/4/user/registrymodifications\.xcu\" <<'PY'\n(.*?)\nPY\n",
            source,
            __import__("re").S,
        )
        self.assertIsNotNone(match)
        proc = subprocess.run(
            [sys.executable, "-", str(broken)],
            input=match.group(1),
            text=True,
            capture_output=True,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertNotIn("Traceback", proc.stdout)

    def test_chat_send_and_welcome_connection_are_guarded(self) -> None:
        chat = (
            REPO / "packaging/agentic-chat/tree/usr/libexec/agentic-chat/agentic_chat/window.py"
        ).read_text(encoding="utf-8")
        self.assertIn("self.send_btn.set_sensitive(False)", chat)
        self.assertIn("self.send_btn.set_sensitive(True)", chat)
        css = (REPO / "packaging/agentic-chat/tree/usr/share/agentic-chat/braise.css").read_text(
            encoding="utf-8"
        )
        self.assertIn("#2A2A33", css)
        self.assertIn("#9A9AA3", css)
        welcome = (
            REPO
            / "packaging/agentic-welcome/tree/usr/libexec/agentic-welcome/agentic_welcome/window.py"
        ).read_text(encoding="utf-8")
        self.assertIn("threading.Thread", welcome)
        self.assertIn("self.back_btn.set_sensitive(not active)", welcome)
        self.assertIn("_center_on_primary", welcome)

    def test_core_depends_on_gtk3(self) -> None:
        control = (REPO / "packaging/agentic-core/debian/control").read_text(encoding="utf-8")
        depends = [line for line in control.splitlines() if line.startswith("Depends:")][0]
        self.assertIn("gir1.2-gtk-3.0", depends)

    def test_port_8090_probe_can_fail(self) -> None:
        source = (REPO / "tests/test_agentic_core.py").read_text(encoding="utf-8")
        self.assertIn('HTTPServer(("127.0.0.1", 8090), Handler)', source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
