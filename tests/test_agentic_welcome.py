#!/usr/bin/env python3
# Tests du lot V2-5 : assistant de premier démarrage. GNU GPL v3.
"""Profils, marqueur, coffre-fort mocké et fenêtre headless."""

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
WELCOME = REPO / "packaging/agentic-welcome/tree/usr/libexec/agentic-welcome"
CONFIG = REPO / "packaging/agentic-core/tree/etc/agenticd/config.toml"
sys.path.insert(0, str(CORE))
sys.path.insert(0, str(WELCOME))

from agentic_os.config import load_config  # noqa: E402
from agentic_os.daemon import App, UnixHTTPServer  # noqa: E402
from agentic_os.profiles import MemoryServiceController, ProfileManager  # noqa: E402
from agentic_os.secrets import MemorySecretStore  # noqa: E402
from agentic_os.store import Store  # noqa: E402

from agentic_welcome.controller import WelcomeController  # noqa: E402
from agentic_welcome.errors import WelcomeError  # noqa: E402
from agentic_welcome.onboarding import is_done, marker_path, should_autostart  # noqa: E402

SECRET = "welcome-test-secret-value-xyz"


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
        self.profile = "local"
        self.secrets: dict[str, str] = {}
        self.roles: dict[str, tuple[str, str]] = {}
        self.providers: dict[str, dict[str, str]] = {}
        self.key_hosts: dict[str, str] = {}
        self.last_confirm = False
        self.local_active = True
        self.local_enabled = True

    def health(self) -> dict:
        return {"ok": True}

    def get_profile(self) -> dict:
        return {
            "ok": True,
            "profile": self.profile,
            "local_server": "active" if self.local_active else "inactive",
            "local_enabled": self.local_enabled,
        }

    def set_profile(self, profile: str) -> dict:
        self.profile = profile
        if profile == "api":
            self.local_active = False
            self.local_enabled = False
        else:
            self.local_active = True
            self.local_enabled = True
        return self.get_profile()

    def set_role(self, role: str, provider: str, model: str) -> dict:
        self.roles[role] = (provider, model)
        return self.catalog()

    def set_provider(
        self,
        provider: str,
        base_url: str = "",
        model: str = "",
        confirm_host_change: bool = False,
    ) -> dict:
        previous = (self.providers.get(provider) or {}).get("base_url") or ""
        if (
            previous
            and base_url
            and previous.rstrip("/") != base_url.rstrip("/")
            and "api.openai.com" not in previous
            and not confirm_host_change
        ):
            raise WelcomeError(
                "L'hôte du fournisseur a changé. Confirmez avant de réutiliser la clé.",
                code="hote",
            )
        self.providers[provider] = {"base_url": base_url, "model": model}
        self.last_confirm = confirm_host_change
        return self.catalog()

    def catalog(self) -> dict:
        providers = [
            {"id": name, "base_url": spec.get("base_url") or "https://api.openai.com/v1"}
            for name, spec in self.providers.items()
        ]
        if not any(item["id"] == "openai_compat" for item in providers):
            providers.append({"id": "openai_compat", "base_url": "https://api.openai.com/v1"})
        return {"ok": True, "profile": self.profile, "providers": providers}

    def secret_status(self, provider: str) -> dict:
        host = getattr(self, "key_hosts", {}).get(provider, "")
        return {
            "ok": True,
            "provider": provider,
            "present": provider in self.secrets,
            "key_host": host,
            "key_host_known": bool(host),
            "key_port": int(getattr(self, "key_ports", {}).get(provider) or 443),
            "key_scheme": str(getattr(self, "key_schemes", {}).get(provider) or "https"),
        }

    def secret_recover(self, provider: str) -> dict:
        return {"ok": True, "provider": provider, "present": provider in self.secrets}

    def secret_set(self, provider: str, key: str) -> dict:
        self.secrets[provider] = key
        host = (self.providers.get(provider) or {}).get("base_url") or "https://api.openai.com/v1"
        if not hasattr(self, "key_hosts"):
            self.key_hosts = {}
        from urllib.parse import urlparse

        self.key_hosts[provider] = (urlparse(host).hostname or "").lower()
        return {"ok": True, "provider": provider, "present": True}

    def secret_probe(self, provider: str, key: str = "") -> dict:
        if key:
            self.probed_with = key
        elif provider not in self.secrets and provider != "local":
            raise WelcomeError("Aucune clé API n'est enregistrée.", code="cle_absente")
        return {"ok": True, "provider": provider, "present": True, "verified": True, "reachable": True}


class ControllerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.env = EnvGuard(
            AGENTIC_WELCOME_CONFIG=str(root / "agentic-os"),
            XDG_CONFIG_HOME=str(root / "config"),
        )
        self.env.__enter__()
        self.client = FakeClient()
        self.ctl = WelcomeController(self.client)

    def tearDown(self) -> None:
        self.env.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_key_hint_ignores_provider_alone(self) -> None:
        root = Path(self.tmp.name) / "config" / "agenticd"
        root.mkdir(parents=True)
        (root / "config.toml").write_text('provider = "openai"\nbase_url = "https://api.openai.com/v1"\n', encoding="utf-8")
        self.ctl.refresh_secret()
        self.assertNotIn("Retrouver", self.ctl.status)
        (root / "key-bindings.json").write_text(
            '{"openai": {"host": "api.openai.com", "port": 443, "scheme": "https"}}\n',
            encoding="utf-8",
        )
        self.ctl.refresh_secret()
        self.assertIn("Retrouver", self.ctl.status)
        (root / "key-bindings.json").unlink()
        (root / "config.toml").write_text("# enregistré avec agentic-secret\n", encoding="utf-8")
        self.ctl.status = ""
        self.ctl.refresh_secret()
        self.assertIn("Retrouver", self.ctl.status)

    def test_profile_switch_and_marker(self) -> None:
        self.assertTrue(should_autostart())
        self.ctl.choose_profile("local")
        self.ctl.apply()
        self.ctl.apply()
        self.assertEqual(self.client.profile, "local")
        self.assertTrue(self.client.local_active)
        self.ctl.finish()
        self.assertTrue(is_done())
        self.assertFalse(should_autostart())
        self.assertIn("profile=local", marker_path().read_text(encoding="utf-8"))
        marker_path().unlink()
        self.assertTrue(should_autostart())
        self.ctl.finish()
        self.assertFalse(should_autostart())

        self.ctl.choose_profile("hybrid")
        self.ctl.save_key(SECRET)
        self.ctl.apply()
        self.assertEqual(self.client.profile, "hybrid")
        self.assertTrue(self.client.local_active)
        self.assertEqual(self.client.roles["vision"][0], "openai")

        self.ctl.choose_profile("api")
        self.ctl.apply()
        self.assertEqual(self.client.profile, "api")
        self.assertFalse(self.client.local_active)
        self.assertFalse(self.client.local_enabled)

    def test_secret_never_echoed(self) -> None:
        self.ctl.choose_profile("api")
        stored = self.ctl.save_key(SECRET)
        self.assertTrue(stored["present"])
        self.assertNotIn(SECRET, json.dumps(stored))
        probed = self.ctl.test_connection()
        self.assertTrue(probed["reachable"])
        self.assertNotIn(SECRET, json.dumps(probed))
        self.assertEqual(self.client.secrets["openai"], SECRET)

    def test_empty_key_without_saved_key_skips_keyring(self) -> None:
        self.ctl.choose_profile("api")
        self.client.probed = False

        def probe(provider: str, key: str = "") -> dict:
            self.client.probed = True
            raise WelcomeError("Saisissez une clé API", code="cle_absente")

        self.client.secret_probe = probe  # type: ignore[method-assign]
        with self.assertRaises(WelcomeError) as caught:
            self.ctl.test_connection("")
        self.assertEqual(caught.exception.message, "Saisissez une clé API")
        self.assertTrue(self.client.probed)

    def test_recover_runs_only_when_asked(self) -> None:
        self.ctl.choose_profile("api")
        self.client.secrets["openai"] = SECRET
        self.client.recover_calls = 0

        def recover(provider: str) -> dict:
            self.client.recover_calls += 1
            return {"ok": True, "provider": provider, "present": provider in self.client.secrets}

        self.client.secret_recover = recover  # type: ignore[method-assign]
        self.ctl.refresh_secret()
        self.assertEqual(self.client.recover_calls, 0)
        found = self.ctl.recover_key()
        self.assertEqual(self.client.recover_calls, 1)
        self.assertTrue(found["present"])
        self.assertNotIn(SECRET, str(found))

    def test_reopened_welcome_reads_saved_key_status(self) -> None:
        self.client.secrets["openai"] = SECRET
        restarted = WelcomeController(self.client)
        self.assertTrue(restarted.secret_present)
        restarted.choose_provider("anthropic")
        self.assertFalse(restarted.secret_present)
        restarted.choose_provider("openai")
        self.assertTrue(restarted.secret_present)

    def test_empty_tester_finds_legacy_key(self) -> None:
        self.ctl.choose_profile("api")
        self.client.secrets["openai"] = SECRET

        def status(provider: str) -> dict:
            return {"ok": True, "provider": provider, "present": False}

        self.client.secret_status = status  # type: ignore[method-assign]
        self.ctl.secret_present = False
        probed = self.ctl.test_connection("")
        self.assertTrue(probed["reachable"])
        self.assertTrue(self.ctl.secret_present)

    def test_refused_key_message(self) -> None:
        self.ctl.choose_profile("api")

        def probe(provider: str, key: str = "") -> dict:
            raise WelcomeError("Authentification refusée.", code="auth")

        self.client.secret_probe = probe  # type: ignore[method-assign]
        with self.assertRaises(WelcomeError) as caught:
            self.ctl.test_connection("sk-fake")
        self.assertEqual(caught.exception.message, "Clé refusée par le fournisseur (401).")

    def test_connection_uses_typed_key_without_saving(self) -> None:
        self.ctl.choose_profile("api")
        probed = self.ctl.test_connection(SECRET)
        self.assertTrue(probed["reachable"])
        self.assertEqual(self.client.probed_with, SECRET)
        self.assertNotIn("openai", self.client.secrets)

    def test_api_requires_key(self) -> None:
        self.ctl.choose_profile("api")
        with self.assertRaises(WelcomeError):
            self.ctl.apply()

    def test_first_custom_host_needs_no_confirm_then_change_does(self) -> None:
        self.ctl.choose_profile("api")
        self.ctl.choose_provider("openai_compat")
        self.ctl.set_endpoint("https://llm.example/v1")
        self.assertFalse(self.ctl.host_change_needs_confirm(self.ctl.endpoint))
        self.ctl.apply_endpoint()
        self.assertFalse(self.client.last_confirm)
        self.client.secrets["openai_compat"] = SECRET
        self.client.key_hosts = {"openai_compat": "llm.example"}
        self.ctl.set_endpoint("https://autre.example/v1")
        self.assertTrue(self.ctl.host_change_needs_confirm(self.ctl.endpoint))
        with self.assertRaises(WelcomeError) as caught:
            self.ctl.apply_endpoint()
        self.assertEqual(caught.exception.code, "hote")
        self.assertIn("La clé sera envoyée à https://autre.example:443. Continuer ?", caught.exception.message)
        self.ctl.apply_endpoint(confirm_host_change=True)
        self.assertTrue(self.client.last_confirm)
        self.assertEqual(self.client.providers["openai_compat"]["base_url"], "https://autre.example/v1")

    def test_catalog_failure_still_requires_confirm_before_host_change(self) -> None:
        self.ctl.choose_profile("api")
        self.ctl.choose_provider("openai_compat")
        self.client.secrets["openai_compat"] = SECRET
        self.client.key_hosts = {"openai_compat": "hote-a.example"}
        self.client.providers["openai_compat"] = {"base_url": "https://hote-a.example/v1", "model": "gpt"}

        def catalog() -> dict:
            raise WelcomeError("catalogue indisponible", code="reseau")

        self.client.catalog = catalog  # type: ignore[method-assign]
        self.ctl.set_endpoint("https://hote-b.example/v1")
        self.assertTrue(self.ctl.host_change_needs_confirm(self.ctl.endpoint))
        with self.assertRaises(WelcomeError) as caught:
            self.ctl.apply_endpoint()
        self.assertEqual(caught.exception.code, "hote")
        self.assertFalse(self.client.last_confirm)
        self.assertEqual(self.client.providers["openai_compat"]["base_url"], "https://hote-a.example/v1")

    def test_reopened_welcome_confirms_when_key_is_bound_to_openai(self) -> None:
        self.ctl.choose_profile("api")
        self.ctl.choose_provider("openai_compat")
        self.client.secrets["openai_compat"] = SECRET
        self.client.key_hosts = {"openai_compat": "api.openai.com"}
        self.ctl.host_confirmed = False
        self.ctl.set_endpoint("https://llm.example/v1")
        self.assertTrue(self.ctl.host_change_needs_confirm(self.ctl.endpoint))
        with self.assertRaises(WelcomeError) as caught:
            self.ctl.apply_endpoint()
        self.assertEqual(caught.exception.code, "hote")
        self.assertFalse(getattr(self.client, "last_confirm", False))

    def test_provider_change_does_not_open_keyring(self) -> None:
        self.ctl.choose_profile("api")
        self.client.secrets["openai"] = SECRET
        calls = {"n": 0}
        original = self.client.secret_status

        def counted(provider: str) -> dict:
            calls["n"] += 1
            return original(provider)

        self.client.secret_status = counted  # type: ignore[method-assign]
        self.ctl.choose_provider("openai")
        self.assertTrue(self.ctl.secret_present)
        self.assertGreaterEqual(calls["n"], 1)
        restarted = WelcomeController(self.client)
        self.assertTrue(restarted.secret_present)
        self.ctl.choose_provider("anthropic")
        self.assertFalse(self.ctl.secret_present)

    def test_port_or_scheme_change_needs_confirm(self) -> None:
        self.ctl.choose_profile("api")
        self.ctl.choose_provider("openai_compat")
        self.client.secrets["openai_compat"] = SECRET
        self.client.key_hosts = {"openai_compat": "llm.example"}
        self.client.key_ports = {"openai_compat": 443}
        self.client.key_schemes = {"openai_compat": "https"}
        self.assertTrue(self.ctl.host_change_needs_confirm("https://llm.example:8443/v1"))
        self.assertTrue(self.ctl.host_change_needs_confirm("http://llm.example/v1"))
        self.assertFalse(self.ctl.host_change_needs_confirm("https://llm.example/v1"))
        self.client.key_hosts = {"openai_compat": "a.example"}
        self.client.key_ports = {"openai_compat": 443}
        self.client.key_schemes = {"openai_compat": "https"}
        self.assertTrue(self.ctl.host_change_needs_confirm("http://a.example:8080/v1"))

    def test_cancel_host_change_does_not_apply_endpoint(self) -> None:
        self.ctl.choose_profile("api")
        self.ctl.choose_provider("openai_compat")
        self.client.secrets["openai_compat"] = SECRET
        self.client.key_hosts = {"openai_compat": "hote-a.example"}
        self.client.key_ports = {"openai_compat": 443}
        self.client.key_schemes = {"openai_compat": "https"}
        self.client.providers["openai_compat"] = {
            "base_url": "https://hote-a.example/v1",
            "model": "gpt",
        }
        self.ctl.set_endpoint("https://hote-b.example/v1")
        with self.assertRaises(WelcomeError):
            self.ctl.apply_endpoint()
        self.assertFalse(self.client.last_confirm)
        self.assertEqual(
            self.client.providers["openai_compat"]["base_url"],
            "https://hote-a.example/v1",
        )

    def test_saved_key_without_base_url_needs_confirm(self) -> None:
        self.ctl.choose_profile("api")
        self.ctl.choose_provider("openai_compat")
        self.client.secrets["openai_compat"] = SECRET
        self.client.key_hosts = {}
        self.assertTrue(self.ctl.host_change_needs_confirm("https://llm.example/v1"))


class DaemonIntegrationTests(unittest.TestCase):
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
            AGENTICD_PROBE="mock",
            AGENTIC_WELCOME_CONFIG=str(root / "agentic-os"),
            XDG_RUNTIME_DIR=str(root / "run"),
            XDG_CONFIG_HOME=str(root / "config"),
        )
        self.env.__enter__()
        (root / "run").mkdir()
        (root / "data").mkdir()
        (root / "config").mkdir()
        self.db = Store(root / "data" / "agenticd.sqlite")
        self.secrets = MemorySecretStore()
        self.svc = MemoryServiceController(True)
        profiles = ProfileManager(self.db, self.svc, "local")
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
        from agentic_welcome.client import DaemonClient

        self.client = DaemonClient(sock=Path(self.sock), token_file=root / "data" / "loopback.token")
        self.ctl = WelcomeController(self.client)

    def tearDown(self) -> None:
        self.unix.shutdown()
        self.unix.server_close()
        self.db.close()
        self.env.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_daemon_api_profile_secret_and_probe(self) -> None:
        self.ctl.choose_profile("api")
        self.ctl.choose_provider("openai")
        stored = self.ctl.save_key(SECRET)
        self.assertTrue(stored["present"])
        self.assertNotIn(SECRET, json.dumps(stored))
        probed = self.ctl.test_connection()
        self.assertTrue(probed["verified"])
        self.assertNotIn(SECRET, json.dumps(probed))
        self.ctl.apply()
        info = self.client.get_profile()
        self.assertEqual(info["profile"], "api")
        self.assertEqual(info["local_server"], "inactive")
        self.assertFalse(info.get("local_enabled", True))
        self.assertEqual(self.secrets.get_key("openai"), SECRET)
        self.ctl.finish()
        self.assertTrue(is_done())

        self.ctl.choose_profile("local")
        self.ctl.apply()
        local = self.client.get_profile()
        self.assertEqual(local["profile"], "local")
        self.assertEqual(local["local_server"], "active")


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
        from agentic_welcome.theme import apply_braise
        from agentic_welcome.window import WelcomeWindow

        apply_braise()
        app = Adw.Application(application_id="org.agentic.Welcome.Test")
        app.register(None)
        ctl = WelcomeController(FakeClient())
        win = WelcomeWindow(app, ctl)
        self.assertEqual(win.get_title(), "Bienvenue dans Agentic OS")
        win.show_page("profil")
        win.controller.choose_profile("local")
        win.show_page("api")
        win.show_page("fin")
        self.assertEqual(win.page, "fin")
        win.destroy()

    def test_refused_key_reaches_ui_under_one_second(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Adw, Gdk, GLib, Gtk
        except (ImportError, ValueError):
            self.skipTest("GTK4 / Libadwaita indisponibles")
        if not Gtk.init_check() or Gdk.Display.get_default() is None:
            self.skipTest("affichage GTK indisponible")
        Adw.init()
        from agentic_welcome.theme import apply_braise
        from agentic_welcome.window import WelcomeWindow

        apply_braise()
        app = Adw.Application(application_id="org.agentic.Welcome.AuthTest")
        app.register(None)
        client = FakeClient()
        ctl = WelcomeController(client)
        ctl.choose_profile("api")

        def probe(provider: str, key: str = "") -> dict:
            raise WelcomeError("Authentification refusée.", code="auth")

        client.secret_probe = probe  # type: ignore[method-assign]
        win = WelcomeWindow(app, ctl)
        win.key_entry.set_text("sk-test")
        started = time.monotonic()
        win._on_test(win.test_btn)
        deadline = started + 1.0
        while time.monotonic() < deadline and "401" not in (win.status.get_text() or ""):
            while GLib.MainContext.default().pending():
                GLib.MainContext.default().iteration(False)
            time.sleep(0.01)
        elapsed = time.monotonic() - started
        self.assertIn("401", win.status.get_text())
        self.assertLess(elapsed, 1.0)
        win.destroy()


if __name__ == "__main__":
    unittest.main(verbosity=2)
