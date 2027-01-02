#!/usr/bin/env python3
# Tests de comportement des correctifs b4567bb. GNU GPL v3.
"""Chaque cas doit échouer sur b4567bb et passer après correctif."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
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

    def test_active_window_wins_and_multiple_candidates_are_sensitive(self) -> None:
        tree = {
            "role": "desktop",
            "name": "bureau",
            "children": [
                {"role": "frame", "name": "Notes", "class": "mousepad", "active": True, "children": []},
                {"role": "frame", "name": "Liste des applications", "class": "xfce4-appfinder", "focused": True, "children": []},
            ],
        }
        self.assertEqual(focused_window_name(tree), "Notes mousepad")
        tree["children"][1]["active"] = True
        self.assertTrue(sensitive_context({"type": "key", "keys": "a"}, tree))
        self.assertTrue(sensitive_context({"type": "focus_window", "name": "Term"}, tree))
        self.assertTrue(sensitive_context({"type": "focus_window", "window_id": "42"}, tree))
        self.assertTrue(sensitive_context({"type": "focus_window"}, tree))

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
        self.assertTrue(
            sensitive_context({"type": "focus_window", "title": "Liste des applications"}, tree)
        )
        self.assertTrue(sensitive_context({"type": "focus_window", "title": "Terminal"}, tree))

    def test_probe_28_focused_password_window_blocks_typing(self) -> None:
        from agentic_os.computer import engine
        from agentic_os.computer.autonomy import AutonomyController

        tree = {
            "role": "desktop",
            "name": "bureau",
            "children": [
                {
                    "role": "frame",
                    "name": "Document",
                    "class": "mousepad",
                    "children": [],
                },
                {
                    "role": "frame",
                    "name": "Document - Mots de passe",
                    "class": "seahorse",
                    "focused": True,
                    "children": [],
                },
            ],
        }
        original = engine.active_x11_window
        engine.active_x11_window = lambda: {"id": "1", "name": "Document", "class": "mousepad"}
        try:
            self.assertTrue(engine.sensitive_context({"type": "type", "text": "secret"}, tree))
            for level in ("assiste", "autonome_borne"):
                decision = AutonomyController(level).decide(
                    {"type": "type", "text": "secret"},
                    1,
                    sensitive_context=engine.sensitive_context({"type": "type", "text": "secret"}, tree),
                )
                self.assertFalse(decision["execute"], level)
                self.assertTrue(decision["approval"], level)
        finally:
            engine.active_x11_window = original


class OfficeRuntimeTests(unittest.TestCase):
    def test_busy_uses_show_error_only(self) -> None:
        source = (OFFICE / "agentic_office/runtime.py").read_text(encoding="utf-8")
        busy = source.split("busy_token = _acquire_busy()", 1)[1].split("held = True", 1)[0]
        self.assertIn("show_error", busy)
        self.assertNotIn("on_status", busy)

    def test_late_busy_release_keeps_new_action_lock(self) -> None:
        import agentic_office.runtime as runtime

        first = runtime._acquire_busy()
        runtime._release_busy(first)
        second = runtime._acquire_busy()
        runtime._release_busy(first)
        self.assertTrue(runtime._BUSY.locked())
        runtime._release_busy(second)
        self.assertFalse(runtime._BUSY.locked())

    def test_duplicate_writer_ranges_are_distinguished(self) -> None:
        from agentic_office.runtime import _writer_range_unchanged

        class Text:
            def __init__(self) -> None:
                self.body = "aaa BBB ccc BBB ddd"

            def createTextCursorByRange(self, rng: "Range") -> "Range":
                return Range(self, rng.start, rng.end)

            def compareRegionStarts(self, left: "Range", right: "Range") -> int:
                return (left.start > right.start) - (left.start < right.start)

            def compareRegionEnds(self, left: "Range", right: "Range") -> int:
                return (left.end > right.end) - (left.end < right.end)

        class Range:
            def __init__(self, text: Text, start: int, end: int) -> None:
                self._text = text
                self.start = start
                self.end = end

            def getText(self) -> Text:
                return self._text

            def getString(self) -> str:
                return self._text.body[self.start:self.end]

        class Selection:
            def __init__(self, rng: Range) -> None:
                self.rng = rng

            def getCount(self) -> int:
                return 1

            def getByIndex(self, _index: int) -> Range:
                return self.rng

        class Controller:
            def __init__(self, rng: Range) -> None:
                self.rng = rng

            def getSelection(self) -> Selection:
                return Selection(self.rng)

            def getViewCursor(self) -> Range:
                return self.rng

        class Raw:
            def __init__(self, rng: Range) -> None:
                self.rng = rng

            def getCurrentController(self) -> Controller:
                return Controller(self.rng)

        text = Text()
        first = Range(text, 4, 7)
        second = Range(text, 12, 15)
        self.assertEqual(first.getString(), "BBB")
        self.assertEqual(second.getString(), "BBB")
        origin = text.createTextCursorByRange(first)
        fingerprint = ("docs", "BBB", id(text), origin)
        self.assertTrue(_writer_range_unchanged(Raw(first), fingerprint))
        self.assertFalse(_writer_range_unchanged(Raw(second), fingerprint))
        header = Text()
        header.body = "BBB"
        header_range = Range(header, 0, 3)
        self.assertFalse(_writer_range_unchanged(Raw(header_range), fingerprint))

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
        self.assertIn("_release_busy", source)
        self.assertIn("report_failure()", source)


class PackagingTests(unittest.TestCase):
    def test_load_apparmor_uses_ubuntu_profile_name(self) -> None:
        loader = REPO / "packaging/agentic-office/tree/usr/libexec/agentic-office/load-apparmor"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "apparmor.d"
            bindir = Path(tmp) / "bin"
            root.mkdir()
            bindir.mkdir()
            (root / "disable").mkdir()
            (root / "libreoffice-soffice.bin").write_text("profile libreoffice-soffice flags=(complain) {}\n", encoding="utf-8")
            log = Path(tmp) / "parser.log"
            parser = bindir / "apparmor_parser"
            parser.write_text(
                "#!/bin/sh\nprintf '%s\\n' \"$*\" >>\"$AGENTIC_PARSER_LOG\"\nexit 0\n",
                encoding="utf-8",
            )
            parser.chmod(0o755)
            env = os.environ.copy()
            env["AGENTIC_APPARMOR_ROOT"] = str(root)
            env["AGENTIC_PARSER_LOG"] = str(log)
            env["AGENTIC_APPARMOR_PARSER"] = str(parser)
            env["AGENTIC_APPARMOR_STATE"] = str(Path(tmp) / "apparmor.state")
            loaded = subprocess.run(["sh", str(loader)], env=env, text=True, capture_output=True)
            self.assertEqual(loaded.returncode, 0, loaded.stderr)
            recorded = log.read_text(encoding="utf-8")
            self.assertIn("libreoffice-soffice.bin", recorded)
            self.assertNotIn("/libreoffice-soffice ", recorded + " ")

            log.write_text("", encoding="utf-8")
            (root / "libreoffice-soffice.bin").unlink()
            missing = subprocess.run(["sh", str(loader)], env=env, text=True, capture_output=True)
            self.assertEqual(missing.returncode, 0, missing.stderr)
            self.assertIn("aucun profil", missing.stderr)
            self.assertEqual(log.read_text(encoding="utf-8"), "")

            (root / "usr.lib.libreoffice.program.soffice.bin").write_text("profile\n", encoding="utf-8")
            (root / "disable" / "usr.lib.libreoffice.program.soffice.bin").symlink_to(
                root / "usr.lib.libreoffice.program.soffice.bin"
            )
            disabled = subprocess.run(["sh", str(loader)], env=env, text=True, capture_output=True)
            self.assertEqual(disabled.returncode, 0, disabled.stderr)
            self.assertIn("désactivé", disabled.stderr)
            self.assertEqual(log.read_text(encoding="utf-8"), "")

    def test_install_v24_apparmor_block_three_cases(self) -> None:
        source = INSTALL.read_text(encoding="utf-8")
        start = source.index("# BEGIN apparmor-profile-check")
        end = source.index("# END apparmor-profile-check")
        block = source[start:end]
        self.assertIn("libreoffice-soffice.bin", block)
        self.assertNotIn("apparmor_parser -Q /etc/apparmor.d/libreoffice-soffice\n", block)

        def run_case(profile: str | None, parser_ok: bool) -> subprocess.CompletedProcess[str]:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "root"
                bindir = Path(tmp) / "bin"
                (root / "etc/apparmor.d").mkdir(parents=True)
                (root / "etc/apparmor").mkdir(parents=True)
                (root / "etc/apparmor/features").write_text("file\n", encoding="utf-8")
                bindir.mkdir()
                if profile is not None:
                    (root / "etc/apparmor.d/libreoffice-soffice.bin").write_text(profile, encoding="utf-8")
                parser = bindir / "apparmor_parser"
                parser.write_text(
                    "#!/bin/sh\n"
                    "printf '%s\\n' \"$*\" >>\"$AGENTIC_PARSER_LOG\"\n"
                    "case \" $* \" in\n"
                    "  *\" -W \"*|*\" --write-cache \"*)\n"
                    "    mkdir -p \"$AGENTIC_CACHE_ROOT/var/cache/apparmor\"\n"
                    "    printf 'cache\\n' >\"$AGENTIC_CACHE_ROOT/var/cache/apparmor/stub\"\n"
                    "    ;;\n"
                    "esac\n"
                    f"exit {0 if parser_ok else 1}\n",
                    encoding="utf-8",
                )
                parser.chmod(0o755)
                chroot = bindir / "chroot"
                chroot.write_text(
                    "#!/bin/sh\n"
                    "root=$1\n"
                    "shift\n"
                    "if [ \"$1\" = apparmor_parser ]; then\n"
                    "  shift\n"
                    "  exec \"$AGENTIC_FAKE_PARSER\" \"$@\"\n"
                    "fi\n"
                    "exit 127\n",
                    encoding="utf-8",
                )
                chroot.chmod(0o755)
                script = Path(tmp) / "check.sh"
                script.write_text(
                    "#!/usr/bin/env bash\n"
                    "set -euo pipefail\n"
                    "log() { printf '%s\\n' \"$*\"; }\n"
                    f"ROOTFS={root}\n"
                    f"{block}\n",
                    encoding="utf-8",
                )
                env = os.environ.copy()
                env["PATH"] = f"{bindir}:{env.get('PATH', '')}"
                env["AGENTIC_FAKE_PARSER"] = str(parser)
                env["AGENTIC_PARSER_LOG"] = str(Path(tmp) / "parser.log")
                env["AGENTIC_CACHE_ROOT"] = str(root)
                result = subprocess.run(["bash", str(script)], env=env, text=True, capture_output=True)
                result.parser_log = Path(tmp).joinpath("parser.log").read_text(encoding="utf-8") if Path(tmp, "parser.log").exists() else ""
                return result

        valid = run_case("profile libreoffice-soffice flags=(complain) {}\n", True)
        self.assertEqual(valid.returncode, 0, valid.stdout + valid.stderr)
        self.assertIn("/etc/apparmor.d/libreoffice-soffice.bin", valid.parser_log)
        self.assertIn("--cache-loc /var/cache/apparmor", valid.parser_log)
        self.assertIn("-M /etc/apparmor/features", valid.parser_log)
        self.assertIn("-Q", valid.parser_log)
        self.assertNotIn(" -r ", f" {valid.parser_log} ")
        self.assertNotIn("/etc/apparmor.d/libreoffice-soffice ", valid.parser_log + " ")

        invalid = run_case("this is not a profile\n", False)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn("existe mais ne compile pas", invalid.stdout + invalid.stderr)
        self.assertIn("libreoffice-soffice.bin", invalid.stdout + invalid.stderr)

        missing = run_case(None, True)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("absent", missing.stdout + missing.stderr)
        self.assertEqual(missing.parser_log, "")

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
        self.assertNotIn("get_primary_monitor", welcome)
        self.assertIn("get_monitors", welcome)
        self.assertIn("self.save_btn.set_sensitive(not active)", welcome)
        self.assertIn("finally:", welcome)
        self.assertIn('connect("realize"', welcome)

    def test_core_depends_on_gtk3(self) -> None:
        control = (REPO / "packaging/agentic-core/debian/control").read_text(encoding="utf-8")
        depends = [line for line in control.splitlines() if line.startswith("Depends:")][0]
        self.assertIn("gir1.2-gtk-3.0", depends)

    def test_port_8090_probe_can_fail(self) -> None:
        source = (REPO / "tests/test_agentic_core.py").read_text(encoding="utf-8")
        self.assertIn('HTTPServer(("127.0.0.1", 8090), TrapHandler)', source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
