#!/usr/bin/env python3
# Tests du lot V2-4 : profil LibreOffice, extension, pont et commandes. GNU GPL v3.
"""Validation XML, .oxt, commandes Docs/Sheets/Slides et pont agenticd."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.etree import ElementTree as ET

REPO = Path(__file__).resolve().parents[1]
CORE = REPO / "packaging/agentic-core/tree/usr/libexec/agenticd"
OFFICE = REPO / "packaging/agentic-office/extension/pythonpath"
CONFIG = REPO / "packaging/agentic-core/tree/etc/agenticd/config.toml"
PROFILE = (
    REPO
    / "packaging/agentic-office/tree/usr/share/agentic-office/registrymodifications.xcu"
)
XCU = REPO / "packaging/agentic-office/tree/usr/lib/libreoffice/share/registry/data/zz-agentic-office.xcu"
MIGRATE = (
    REPO
    / "packaging/agentic-office/tree/usr/libexec/agentic-office/migrate-lo-profile"
)
FONTS = REPO / "packaging/agentic-office/tree/etc/fonts/conf.d/56-agentic-office-metric.conf"
EXT = REPO / "packaging/agentic-office/extension"
sys.path.insert(0, str(CORE))
sys.path.insert(0, str(OFFICE))

from agentic_os.config import load_config  # noqa: E402
from agentic_os.daemon import App, UnixHTTPServer  # noqa: E402
from agentic_os.profiles import MemoryServiceController, ProfileManager  # noqa: E402
from agentic_os.secrets import MemorySecretStore  # noqa: E402
from agentic_os.store import Store  # noqa: E402

from agentic_office.bridge import DaemonBridge, MockCompleter  # noqa: E402
from agentic_office.commands import (  # noqa: E402
    docs_proofread,
    docs_rewrite,
    docs_structure,
    docs_summarize,
    docs_write,
    sheets_analyze,
    sheets_explain,
    sheets_formula,
    slides_build,
    slides_outline,
)
from agentic_office.document import CalcDoc, ImpressDoc, WriterDoc  # noqa: E402
from agentic_office.errors import OfficeError  # noqa: E402
from agentic_office.parse import extract_formula, extract_json  # noqa: E402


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


class OfficeTests(unittest.TestCase):
    def test_profile_xcu(self) -> None:
        tree = ET.parse(PROFILE)
        root = tree.getroot()
        self.assertTrue(root.tag.endswith("items"))
        text = PROFILE.read_text(encoding="utf-8")
        for needle in (
            "notebookbar.ui",
            "MS Word 2007 XML",
            "Calc MS Excel 2007 XML",
            "Impress MS PowerPoint 2007 XML",
            "colibre",
            "ApplicationAppearance",
        ):
            self.assertIn(needle, text)

    def _run_migration(self, tmp: str, profile_text: str) -> str:
        import subprocess

        config = Path(tmp) / "config"
        target = config / "libreoffice/4/user/registrymodifications.xcu"
        target.parent.mkdir(parents=True)
        target.write_text(profile_text, encoding="utf-8")
        env = dict(os.environ, XDG_CONFIG_HOME=str(config), AGENTIC_OFFICE_LAYER=str(XCU))
        subprocess.check_call([sys.executable, str(MIGRATE)], env=env)
        marker = config / "agentic-office/profile-migrated"
        self.assertEqual(marker.read_text(encoding="utf-8").strip(), "braise-v2.5.1")
        return target.read_text(encoding="utf-8")

    HEADER = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<oor:items xmlns:oor="http://openoffice.org/2001/registry" '
        'xmlns:xs="http://www.w3.org/2001/XMLSchema" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n'
    )

    def test_migration_removes_conflicting_keys_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            text = self._run_migration(
                tmp,
                self.HEADER
                + '<item oor:path="/org.openoffice.Office.Common/Misc">'
                '<prop oor:name="SymbolStyle" oor:op="fuse"><value>elementary</value></prop></item>\n'
                '<item oor:path="/org.openoffice.Office.Common/Misc">'
                '<prop oor:name="Persona" oor:op="fuse"><value>choix-personnel</value></prop></item>\n'
                "</oor:items>\n",
            )
            # La clé en conflit est retirée : la couche système colibre_dark reprend la main.
            self.assertNotIn("elementary", text)
            # Une clé personnelle hors couche système est conservée.
            self.assertIn("choix-personnel", text)
            self.assertIn('xmlns:xs="http://www.w3.org/2001/XMLSchema"', text)
            ET.fromstring(text)

    def test_migration_keeps_user_save_format(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            text = self._run_migration(
                tmp,
                self.HEADER
                + '<item oor:path="/org.openoffice.Setup/Office/Factories/'
                "org.openoffice.Setup:Factory['com.sun.star.text.TextDocument']\">"
                '<prop oor:name="ooSetupFactoryDefaultFilter" oor:op="fuse">'
                "<value>writer8</value></prop></item>\n</oor:items>\n",
            )
            self.assertIn("writer8", text)

    def test_system_xcu_and_fonts(self) -> None:
        ET.parse(XCU)
        xcd = XCU.read_text(encoding="utf-8")
        self.assertIn('oor:name="ooLocale"', xcd)
        self.assertIn(">fr<", xcd)
        self.assertIn("notebookbar.ui", xcd)
        self.assertIn("MS Word 2007 XML", xcd)
        ET.parse(FONTS)
        fonts = FONTS.read_text(encoding="utf-8")
        for family in ("Carlito", "Caladea", "Liberation Sans", "Liberation Serif", "Liberation Mono"):
            self.assertIn(family, fonts)

    def test_desktop_files_french(self) -> None:
        for name in ("agentic-docs", "agentic-sheets", "agentic-slides"):
            desktop = (
                REPO / f"packaging/agentic-office/tree/usr/share/applications/{name}.desktop"
            )
            text = desktop.read_text(encoding="utf-8")
            self.assertIn("Name[fr]=", text)
            self.assertIn("X-AgenticOS", text)
            self.assertIn(
                {
                    "agentic-docs": "Icon=libreoffice-writer",
                    "agentic-sheets": "Icon=libreoffice-calc",
                    "agentic-slides": "Icon=libreoffice-impress",
                }[name],
                text,
            )
            self.assertNotIn(f"Icon={name}", text)

    def test_extension_manifests(self) -> None:
        ET.parse(EXT / "description.xml")
        ET.parse(EXT / "META-INF/manifest.xml")
        ET.parse(EXT / "Addons.xcu")
        ET.parse(EXT / "ProtocolHandler.xcu")
        ET.parse(EXT / "registry/data/org/openoffice/Office/UI/Sidebar.xcu")
        ET.parse(EXT / "registry/data/org/openoffice/Office/UI/Factories.xcu")
        desc = (EXT / "description.xml").read_text(encoding="utf-8")
        self.assertIn('version value="2.5.22"', desc)
        self.assertIn("org.agentic.office", desc)
        self.assertIn("Agentic IA", desc)
        addons = (EXT / "Addons.xcu").read_text(encoding="utf-8")
        self.assertIn("Rédiger avec l’IA", addons)
        self.assertIn("Générer une formule", addons)
        self.assertIn("Créer des diapositives", addons)
        self.assertIn("OfficeNotebookBar", addons)
        self.assertEqual(addons.count("org.agentic.office:settings"), 2)
        self.assertNotIn("Réglages IA", addons)
        self.assertNotIn("Réglages Agentic Chat", addons)
        sidebar = (EXT / "pythonpath/agentic_office/sidebar.py").read_text(encoding="utf-8")
        self.assertIn("TOOLPANEL", sidebar)
        self.assertIn("XUIElement", sidebar)
        self.assertIn("XToolPanel", sidebar)

    def test_json_and_formula_parse(self) -> None:
        data = extract_json('Voici\n```json\n{"formula":"=SOMME(A1:A3)"}\n```')
        self.assertEqual(data["formula"], "=SOMME(A1:A3)")
        self.assertEqual(extract_formula("=SUM(A1:A3)"), "=SUM(A1:A3)")

    def test_docs_commands_single_undo(self) -> None:
        doc = WriterDoc(text="bonjour le monde", selection="bonjour le monde")
        mock = MockCompleter(
            {
                "Rédige": "Texte rédigé.",
                "bonjour": "Bonjour le monde.",
            },
            default="Réponse.",
        )
        docs_write(doc, mock, "Rédige une phrase")
        self.assertIn("Texte rédigé.", doc.text)
        self.assertEqual(doc.undo.stack, ["Agentic IA : rédiger"])
        docs_rewrite(doc, mock)
        self.assertEqual(doc.undo.undo(), "Agentic IA : reformuler")
        docs_summarize(WriterDoc(text="abc", selection="abc"), MockCompleter(default="Résumé"))
        proof = WriterDoc(text="fote", selection="fote")
        proof_mock = MockCompleter(default="faute")
        docs_proofread(proof, proof_mock)
        self.assertEqual(proof.selection, "faute")
        self.assertTrue(proof_mock.calls)
        structured = WriterDoc(text="idee", selection="idee")
        docs_structure(
            structured,
            MockCompleter(
                default=json.dumps(
                    {
                        "blocks": [
                            {"type": "heading", "level": 1, "text": "Titre"},
                            {"type": "table", "rows": [["A", "B"], ["1", "2"]]},
                        ]
                    }
                )
            ),
        )
        self.assertEqual(structured.undo.stack[-1], "Agentic IA : structurer")
        self.assertIn("Titre", structured.text)

    def test_sheets_and_slides_commands(self) -> None:
        calc = CalcDoc(selection="B2", selected_formula="=A1+1", range_values=[["10", "20"]])
        formula = sheets_formula(
            calc,
            MockCompleter(default='{"formula":"=SOMME(A1:A10)","explanation":"somme"}'),
            "somme de A1 à A10",
        )
        self.assertEqual(formula, "=SOMME(A1:A10)")
        self.assertEqual(calc.cells["B2"], "=SOMME(A1:A10)")
        self.assertEqual(calc.undo.stack, ["Agentic IA : formule"])
        explanation = sheets_explain(calc, MockCompleter(default="Additionne A1 et 1."))
        self.assertIn("Additionne", explanation)
        analysis = sheets_analyze(
            calc,
            MockCompleter(default='{"summary":"Deux valeurs","rows":[["Moyenne","15"]]}'),
        )
        self.assertEqual(analysis["summary"], "Deux valeurs")
        self.assertIn("Deux valeurs", calc.cells["B2"])
        impress = ImpressDoc()
        outline = slides_outline(
            impress,
            MockCompleter(
                default=json.dumps(
                    {
                        "title": "Projet",
                        "slides": [
                            {
                                "title": "Contexte",
                                "bullets": ["Point"],
                                "notes": "Dire bonjour",
                            }
                        ],
                    }
                )
            ),
            "Présente le projet",
        )
        self.assertEqual(outline["title"], "Projet")
        slides_build(
            impress,
            MockCompleter(
                default=json.dumps(
                    {"slides": [{"title": "Suite", "bullets": ["A"], "notes": "N"}]}
                )
            ),
            "Ajoute une diapositive",
        )
        self.assertEqual(len(impress.slides), 2)
        self.assertEqual(impress.undo.stack[-1], "Agentic IA : diapositives")

    def test_missing_selection(self) -> None:
        with self.assertRaises(OfficeError) as ctx:
            docs_rewrite(WriterDoc(), MockCompleter())
        self.assertEqual(ctx.exception.code, "selection")
        self.assertIn("Sélectionnez", ctx.exception.message)


class DaemonBridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.runtime = root / "run"
        self.data = root / "data"
        self.runtime.mkdir()
        self.data.mkdir()
        self.env = EnvGuard(
            AGENTICD_RUNTIME_DIR=str(self.runtime),
            AGENTICD_DATA_DIR=str(self.data),
            AGENTICD_SYSTEMD="0",
            AGENTICD_SECRETS="memory",
            AGENTICD_COMPUTER="mock",
            XDG_RUNTIME_DIR=str(self.runtime),
        )
        self.env.__enter__()
        config = load_config(CONFIG)
        store = Store(self.data / "agenticd.sqlite")
        secrets = MemorySecretStore()
        profiles = ProfileManager(store, MemoryServiceController(), "local")
        self.app = App(config=config, store=store, secrets_store=secrets, profiles=profiles)
        self.server = UnixHTTPServer(str(self.runtime / "agenticd.sock"), self.app)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.env.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_bridge_health_and_office_role(self) -> None:
        bridge = DaemonBridge(sock=self.runtime / "agenticd.sock")
        health = bridge.health()
        self.assertTrue(health.get("ok"))
        # Sans modèle local ni clé, le routeur répond une erreur française.
        with self.assertRaises(OfficeError) as ctx:
            bridge.complete("Bonjour", "Réponds brièvement.")
        self.assertTrue(ctx.exception.message)
        self.assertNotIn("unit-test-secret", ctx.exception.message)

    def test_daemon_unreachable_french(self) -> None:
        bridge = DaemonBridge(sock=self.runtime / "absent.sock", token_file=self.data / "no.token")
        with self.assertRaises(OfficeError) as ctx:
            bridge.health()
        self.assertEqual(ctx.exception.code, "daemon")
        self.assertIn("agenticd", ctx.exception.message)
        self.assertIn("Agentic Chat", ctx.exception.message)


class MockHttpOfficeTests(unittest.TestCase):
    def test_loopback_bridge(self) -> None:
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: object) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802
                blob = json.dumps({"ok": True, "service": "agenticd"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(blob)))
                self.end_headers()
                self.wfile.write(blob)

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode() or "{}")
                assert body.get("role") == "office"
                blob = json.dumps(
                    {"ok": True, "reply": {"content": "Texte office"}}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(blob)))
                self.end_headers()
                self.wfile.write(blob)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            host, port = server.server_address[:2]
            tmp = tempfile.TemporaryDirectory()
            token = Path(tmp.name) / "loopback.token"
            token.write_text("jeton-test\n", encoding="utf-8")
            sock = Path(tmp.name) / "missing.sock"
            bridge = DaemonBridge(sock=sock, token_file=token, host=str(host), port=int(port))
            self.assertEqual(bridge.complete("Consigne"), "Texte office")
            tmp.cleanup()
        finally:
            server.shutdown()
            server.server_close()


class PackageTests(unittest.TestCase):
    def test_built_oxt_if_present(self) -> None:
        oxt = REPO / "out/debs-v24-selftest/agentic-office_2.5.22_all.deb"
        if not oxt.is_file():
            self.skipTest("paquet non construit")
        # Contrôle effectué par le selftest shell ; ici on relit l'oxt du stage si besoin.


class SidebarAndBridgeTests(unittest.TestCase):
    def test_sidebar_buttons_are_filtered_by_application(self) -> None:
        # sidebar.py importe unohelper (LibreOffice) : on lit BUTTONS sans charger le module.
        import ast

        source = (EXT / "pythonpath/agentic_office/sidebar.py").read_text(encoding="utf-8")
        buttons = None
        for node in ast.parse(source).body:
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "BUTTONS" for t in node.targets
            ):
                buttons = ast.literal_eval(node.value)
        self.assertIsNotNone(buttons)

        def buttons_for(kind: str):
            return buttons.get(kind, buttons["writer"])

        writer = [label for _cmd, label, _primary in buttons_for("writer")]
        calc = [label for _cmd, label, _primary in buttons_for("calc")]
        impress = [label for _cmd, label, _primary in buttons_for("impress")]
        self.assertIn("Corriger l’orthographe", writer)
        self.assertNotIn("Générer une formule", writer)
        self.assertIn("Générer une formule", calc)
        self.assertNotIn("Corriger l’orthographe", calc)
        self.assertIn("Créer des diapositives", impress)
        self.assertEqual(writer.count("Réglages"), 0)
        self.assertEqual(calc.count("Réglages"), 0)
        self.assertEqual(impress.count("Réglages"), 0)

    def test_factories_and_ribbon_schema(self) -> None:
        factories = (
            REPO
            / "packaging/agentic-office/extension/registry/data/org/openoffice/Office/UI/Factories.xcu"
        ).read_text(encoding="utf-8")
        self.assertIn('oor:name="Registered"', factories)
        self.assertLess(factories.index('oor:name="Registered"'), factories.index("UIElementFactories"))
        addons = (REPO / "packaging/agentic-office/extension/Addons.xcu").read_text(encoding="utf-8")
        self.assertNotIn("NotebookBarItems", addons)
        self.assertNotIn("ToolBarItems", addons)
        self.assertIn("com.sun.star.text.TextDocument", addons)

    def test_merge_keeps_xmlns_xs(self) -> None:
        merge = REPO / "packaging/agentic-office/tree/usr/libexec/agentic-office/merge-lo-profile"
        overlay = REPO / "packaging/agentic-office/tree/usr/share/agentic-office/registrymodifications.xcu"
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "registrymodifications.xcu"
            target.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<oor:items xmlns:oor="http://openoffice.org/2001/registry" '
                'xmlns:xs="http://www.w3.org/2001/XMLSchema">\n'
                '<item oor:path="/org.openoffice.Office.Common/Save/Document">'
                '<prop oor:name="WarnAlienFormat" oor:op="fuse" oor:type="xs:string">'
                "<value>true</value></prop></item>\n"
                "</oor:items>\n",
                encoding="utf-8",
            )
            subprocess.run(
                [sys.executable, str(merge), "--fill-missing", str(overlay), str(target)],
                check=True,
            )
            text = target.read_text(encoding="utf-8")
            self.assertIn("xmlns:xs=", text)
            self.assertIn("WarnAlienFormat", text)

    def test_wait_apparmor_returns_when_profile_is_listed(self) -> None:
        script = REPO / "packaging/agentic-office/tree/usr/libexec/agentic-office/wait-apparmor"
        source = script.read_text(encoding="utf-8")
        self.assertNotIn("apparmor/profiles", source.split("profiles", 1)[-1] if "grep" in source else "")
        self.assertNotIn("grep -q 'libreoffice-soffice'", source)
        self.assertIn("/sys/module/apparmor/parameters/enabled", source)
        self.assertIn("systemctl is-active agentic-office-apparmor.service", source)
        with tempfile.TemporaryDirectory() as tmp:
            enabled = Path(tmp) / "enabled"
            enabled.write_text("Y\n", encoding="utf-8")
            fake_bin = Path(tmp) / "bin"
            fake_bin.mkdir()
            systemctl = fake_bin / "systemctl"
            systemctl.write_text("#!/bin/sh\necho active\nexit 0\n", encoding="utf-8")
            systemctl.chmod(0o755)
            env = os.environ.copy()
            env["PATH"] = f"{fake_bin}:/usr/bin:/bin"
            env["AGENTIC_APPARMOR_ENABLED"] = str(enabled)
            env["AGENTIC_APPARMOR_STATE"] = str(Path(tmp) / "absent")
            env["AGENTIC_APPARMOR_WAIT_SEC"] = "2"
            started = __import__("time").time()
            result = subprocess.run(["sh", str(script)], env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertLess(__import__("time").time() - started, 1.5)
        with tempfile.TemporaryDirectory() as tmp:
            enabled = Path(tmp) / "enabled"
            enabled.write_text("N\n", encoding="utf-8")
            env = os.environ.copy()
            env["AGENTIC_APPARMOR_ENABLED"] = str(enabled)
            env["AGENTIC_APPARMOR_STATE"] = str(Path(tmp) / "absent")
            env["AGENTIC_APPARMOR_WAIT_SEC"] = "20"
            started = __import__("time").time()
            result = subprocess.run(["sh", str(script)], env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertLess(__import__("time").time() - started, 1.5)
            self.assertNotIn("Préparation de la sécurité", result.stderr)
            self.assertIn("wait-apparmor decision=skip", result.stderr)
            self.assertNotIn("wait-apparmor i=", result.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            enabled = Path(tmp) / "enabled"
            enabled.write_text("Y\n", encoding="utf-8")
            marker = Path(tmp) / "apparmor.state"
            marker.write_text("libreoffice-soffice (loaded)\n", encoding="utf-8")
            os.chmod(marker, 0o644)
            fake_bin = Path(tmp) / "bin"
            fake_bin.mkdir()
            systemctl = fake_bin / "systemctl"
            systemctl.write_text("#!/bin/sh\necho inactive\nexit 3\n", encoding="utf-8")
            systemctl.chmod(0o755)
            env = os.environ.copy()
            env["PATH"] = f"{fake_bin}:/usr/bin:/bin"
            env["AGENTIC_APPARMOR_ENABLED"] = str(enabled)
            env["AGENTIC_APPARMOR_STATE"] = str(marker)
            env["AGENTIC_APPARMOR_WAIT_SEC"] = "2"
            sudo = subprocess.run(["sudo", "-n", "true"], check=False, capture_output=True)
            if sudo.returncode == 0:
                subprocess.run(["sudo", "-n", "chown", "0:0", str(marker)], check=True)
                started = __import__("time").time()
                result = subprocess.run(["sh", str(script)], env=env, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertLess(__import__("time").time() - started, 3.0)
        with tempfile.TemporaryDirectory() as tmp:
            clock = Path(tmp) / "clock"
            clock.write_text("0\n", encoding="utf-8")
            fake_bin = Path(tmp) / "bin"
            fake_bin.mkdir()
            systemctl = fake_bin / "systemctl"
            systemctl.write_text("#!/bin/sh\necho inactive\nexit 3\n", encoding="utf-8")
            systemctl.chmod(0o755)
            env = os.environ.copy()
            env["PATH"] = f"{fake_bin}:/usr/bin:/bin"
            enabled = Path(tmp) / "enabled"
            enabled.write_text("Y\n", encoding="utf-8")
            env["AGENTIC_APPARMOR_ENABLED"] = str(enabled)
            env["AGENTIC_APPARMOR_STATE"] = str(Path(tmp) / "absent")
            env["AGENTIC_APPARMOR_WAIT_SEC"] = "20"
            env["AGENTIC_APPARMOR_FAKE_CLOCK"] = str(clock)
            env["AGENTIC_DEBUG"] = "1"
            started = __import__("time").time()
            result = subprocess.run(["sh", str(script)], env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(clock.read_text(encoding="utf-8").strip(), "20")
            self.assertLess(__import__("time").time() - started, 2)
            self.assertIn("wait-apparmor i=0", result.stderr)
            self.assertIn("service_src=systemctl", result.stderr)
            self.assertIn("state_src=", result.stderr)
            self.assertIn("enabled_src=", result.stderr)
            self.assertEqual(result.stderr.count("wait-apparmor i="), 20)
        unit = (
            REPO / "packaging/agentic-office/tree/usr/lib/systemd/system/agentic-office-apparmor.service"
        ).read_text(encoding="utf-8")
        self.assertIn("After=apparmor.service", unit)
        self.assertNotIn("Before=systemd-user-sessions.service", unit)
        self.assertIn("TimeoutStartSec=300", unit)
        emperor = (
            REPO / "packaging/emperor-ia/tree/usr/lib/systemd/system/emperor-ia-apparmor.service"
        ).read_text(encoding="utf-8")
        self.assertIn("TimeoutStartSec=300", emperor)
        self.assertIn("ExecStart=-/usr/libexec/agentic-office/load-apparmor", unit)
        self.assertNotIn("display-manager.service", unit)
        postinst = (REPO / "packaging/agentic-office/debian/postinst").read_text(encoding="utf-8")
        self.assertIn("/usr/libexec/agentic-office/load-apparmor", postinst)
        self.assertNotIn('"$parser" -r "$profile"', postinst)

    def test_office_socket_rule_compiles_with_apparmor_parser(self) -> None:
        parser = "/usr/sbin/apparmor_parser"
        if not Path(parser).is_file():
            self.skipTest("apparmor_parser absent")
        local = REPO / "packaging/agentic-office/tree/usr/share/agentic-office/apparmor-local-soffice"
        text = local.read_text(encoding="utf-8")
        self.assertIn("owner /run/user/[0-9]*/agenticd.sock rw,", text)
        self.assertNotIn("/run/user/[0-9]*/**", text)
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "libreoffice-soffice"
            profile.write_text(
                "#include <tunables/global>\n"
                "profile libreoffice-soffice flags=(attach_disconnected) {\n"
                f"  #include \"{local}\"\n"
                "}\n",
                encoding="utf-8",
            )
            done = subprocess.run(
                [parser, "-Q", "-K", str(profile)],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            bad = Path(tmp) / "profil-invalide"
            bad.write_text(
                "profile libreoffice-soffice {\n"
                "  ceci n'est pas une règle AppArmor\n"
                "}\n",
                encoding="utf-8",
            )
            refused = subprocess.run(
                [parser, "-Q", "-K", str(bad)],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(refused.returncode, 0, refused.stderr)
        load = (
            REPO / "packaging/agentic-office/tree/usr/libexec/agentic-office/load-apparmor"
        ).read_text(encoding="utf-8")
        self.assertIn("attach_disconnected", load)

    def test_bridge_reads_per_user_loopback_port(self) -> None:
        from agentic_office.bridge import loopback_port

        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            (runtime / "agenticd.port").write_text("18091\n", encoding="utf-8")
            with EnvGuard(AGENTICD_RUNTIME_DIR=str(runtime), AGENTICD_PORT=""):
                os.environ.pop("AGENTICD_PORT", None)
                self.assertEqual(loopback_port(), 18091)


if __name__ == "__main__":
    unittest.main(verbosity=2)
