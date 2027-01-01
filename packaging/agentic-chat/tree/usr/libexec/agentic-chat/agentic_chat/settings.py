# Panneau Réglages, modèles et clés API. GNU GPL v3.
"""Profils, rôles et coffre-fort, sans jamais afficher une clé."""

from __future__ import annotations

import shutil
import subprocess
import threading

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from .controllers import PROFILE_LABELS, PROFILES, ROLE_LABELS, ROLES, SettingsController
from .errors import ChatError
from .ui_idle import ui_invoke


class SettingsWindow(Gtk.Window):
    def __init__(self, parent: Gtk.Window, controller: SettingsController) -> None:
        super().__init__(transient_for=parent, title="Réglages")
        self.controller = controller
        self.set_default_size(720, 700)
        self.add_css_class("chat-window")
        self.status = Gtk.Label(label="", xalign=0)
        self.status.set_wrap(True)
        self._secret_rows: dict[str, Gtk.Label] = {}
        try:
            self.controller.refresh()
        except ChatError as exc:
            self.status.set_text(exc.message)
        self._build()

    def _section(self, title: str, description: str = "") -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        heading = Gtk.Label(label=title, xalign=0)
        heading.add_css_class("journal-title")
        box.append(heading)
        if description:
            note = Gtk.Label(label=description, xalign=0)
            note.add_css_class("muted")
            note.set_wrap(True)
            box.append(note)
        return box

    def _build(self) -> None:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        root.set_margin_top(16)
        root.set_margin_bottom(16)
        root.set_margin_start(16)
        root.set_margin_end(16)
        scroll.set_child(root)
        self.set_child(scroll)

        profile = self._section(
            "Profil d’exécution",
            "API libère la mémoire du modèle local. Local reste hors ligne. Hybride combine les deux.",
        )
        self.profile_drop = Gtk.DropDown.new_from_strings([PROFILE_LABELS[name] for name in PROFILES])
        try:
            self.profile_drop.set_selected(PROFILES.index(self.controller.profile))
        except ValueError:
            self.profile_drop.set_selected(1)
        apply_profile = Gtk.Button(label="Appliquer le profil")
        apply_profile.connect("clicked", self._on_profile)
        welcome_btn = Gtk.Button(label="Assistant de premier démarrage")
        welcome_btn.connect("clicked", self._on_welcome)
        profile.append(self.profile_drop)
        profile.append(apply_profile)
        profile.append(welcome_btn)
        root.append(profile)

        roles = self._section("Fournisseur et modèle par rôle")
        self.role_rows: dict[str, tuple[Gtk.DropDown, Gtk.Entry, list[str]]] = {}
        providers = [item["id"] for item in self.controller.catalog.get("providers") or []]
        for role in ROLES:
            roles.append(Gtk.Label(label=ROLE_LABELS[role], xalign=0))
            drop = Gtk.DropDown.new_from_strings(providers or ["local"])
            current = ((self.controller.catalog.get("roles") or {}).get(role) or {}).get("provider")
            if current in providers:
                drop.set_selected(providers.index(current))
            entry = Gtk.Entry()
            entry.set_placeholder_text(f"Modèle {ROLE_LABELS[role]}")
            current_model = ((self.controller.catalog.get("roles") or {}).get(role) or {}).get("model") or ""
            entry.set_text(str(current_model))
            apply_btn = Gtk.Button(label="Appliquer")
            apply_btn.connect("clicked", self._on_role, role, drop, entry, providers)
            roles.append(drop)
            roles.append(entry)
            roles.append(apply_btn)
            self.role_rows[role] = (drop, entry, providers)
        root.append(roles)

        providers_box = self._section(
            "Fournisseurs",
            "Confirmez l’adresse d’un service compatible OpenAI avant d’y envoyer une clé déjà enregistrée.",
        )
        self.provider_url = Gtk.Entry()
        self.provider_url.set_placeholder_text("Adresse openai_compat")
        current_url = ""
        for item in self.controller.catalog.get("providers") or []:
            if item.get("id") == "openai_compat":
                current_url = str(item.get("base_url") or "")
        self.provider_url.set_text(current_url)
        confirm = Gtk.Button(label="Confirmer l’adresse")
        confirm.connect("clicked", self._on_confirm_provider)
        providers_box.append(self.provider_url)
        providers_box.append(confirm)
        root.append(providers_box)

        keys = self._section(
            "Clés API",
            "Les clés sont rangées dans le coffre-fort libsecret. Elles ne sont jamais affichées.",
        )
        for item in self.controller.catalog.get("providers") or []:
            if item.get("needs_key"):
                keys.append(self._secret_row(str(item["id"]), bool(item.get("secret_present"))))
        root.append(keys)
        root.append(self.status)

    def _secret_row(self, provider: str, present: bool) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        title = Gtk.Label(label=provider, xalign=0)
        state = Gtk.Label(label="Clé enregistrée" if present else "Aucune clé", xalign=0)
        state.add_css_class("muted")
        self._secret_rows[provider] = state
        entry = Gtk.PasswordEntry()
        entry.set_show_peek_icon(True)
        save = Gtk.Button(label="Enregistrer")
        test = Gtk.Button(label="Tester")
        delete = Gtk.Button(label="Supprimer")
        recover = Gtk.Button(label="Retrouver une clé déjà enregistrée")
        save.connect("clicked", self._on_save_secret, provider, entry)
        test.connect("clicked", self._on_test_secret, provider)
        delete.connect("clicked", self._on_delete_secret, provider)
        recover.connect("clicked", self._on_recover_secret, provider)
        recover.set_visible(not present)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for button in (save, test, recover, delete):
            actions.append(button)
        box.append(title)
        box.append(state)
        box.append(entry)
        box.append(actions)
        return box

    def _on_welcome(self, _btn: Gtk.Button) -> None:
        binary = shutil.which("agentic-welcome") or "/usr/bin/agentic-welcome"
        try:
            subprocess.Popen([binary], start_new_session=True)  # noqa: S603
            self.status.set_text("Assistant de premier démarrage ouvert.")
        except OSError:
            self.status.set_text("Impossible d’ouvrir l’assistant de premier démarrage.")

    def _on_profile(self, _btn: Gtk.Button) -> None:
        index = int(self.profile_drop.get_selected())
        if index < 0 or index >= len(PROFILES):
            return
        try:
            self.controller.set_profile(PROFILES[index])
            self.status.set_text(f"Profil actif : {PROFILE_LABELS[self.controller.profile]}")
        except ChatError as exc:
            self.status.set_text(exc.message)

    def _on_role(self, _btn: Gtk.Button, role: str, drop: Gtk.DropDown, entry: Gtk.Entry, providers: list[str]) -> None:
        index = int(drop.get_selected())
        if index < 0 or index >= len(providers):
            self.status.set_text("Choisissez un fournisseur.")
            return
        try:
            self.controller.set_role(role, providers[index], entry.get_text())
            self.status.set_text(f"Rôle {ROLE_LABELS[role]} mis à jour.")
        except ChatError as exc:
            self.status.set_text(exc.message)

    def _on_confirm_provider(self, _btn: Gtk.Button) -> None:
        from urllib.parse import urlparse

        raw = self.provider_url.get_text().strip()
        parsed = urlparse(raw)
        scheme = parsed.scheme or "https"
        host = parsed.hostname or raw
        port = parsed.port or (443 if scheme == "https" else 80)
        shown = f"{scheme}://{host}:{port}"
        try:
            self.controller.set_provider("openai_compat", raw, confirm_host_change=True)
            self.status.set_text(f"Adresse du service confirmée : {shown}.")
        except ChatError as exc:
            self.status.set_text(exc.message)

    def _on_save_secret(self, _btn: Gtk.Button, provider: str, entry: Gtk.PasswordEntry) -> None:
        try:
            saved = self.controller.save_secret(provider, entry.get_text())
            entry.set_text("")
            self._secret_rows[provider].set_text("Clé enregistrée")
            notice = str((saved or {}).get("notice") or "")
            self.status.set_text(notice or f"Clé enregistrée pour {provider}.")
        except ChatError as exc:
            self.status.set_text(exc.message)

    def _on_test_secret(self, _btn: Gtk.Button, provider: str) -> None:
        try:
            self.controller.test_secret(provider)
            self.status.set_text(f"Clé présente et vérifiée pour {provider}.")
        except ChatError as exc:
            self.status.set_text(exc.message)

    def _on_recover_secret(self, btn: Gtk.Button, provider: str) -> None:
        btn.set_sensitive(False)
        self.status.set_text("Recherche d’une clé déjà enregistrée…")

        def worker() -> None:
            error = ""
            present = False
            done = threading.Event()

            def run() -> None:
                nonlocal error, present
                try:
                    result = self.controller.recover_secret(provider)
                    present = bool(result.get("present"))
                except ChatError as exc:
                    error = exc.message
                finally:
                    done.set()

            threading.Thread(target=run, daemon=True).start()
            if not done.wait(8.0):
                error = "La recherche de clé a dépassé le délai. Réessayez."
            ui_invoke(self._after_recover_secret, btn, provider, present, error)

        threading.Thread(target=worker, daemon=True).start()

    def _after_recover_secret(self, btn: Gtk.Button, provider: str, present: bool, error: str) -> bool:
        btn.set_sensitive(True)
        if error:
            self.status.set_text(error)
            return False
        if present:
            self._secret_rows[provider].set_text("Clé enregistrée")
            self.status.set_text(f"Clé retrouvée pour {provider}.")
        else:
            self._secret_rows[provider].set_text("Aucune clé")
            self.status.set_text(f"Aucune clé déjà enregistrée pour {provider}.")
        return False

    def _on_delete_secret(self, _btn: Gtk.Button, provider: str) -> None:
        try:
            self.controller.delete_secret(provider)
            self._secret_rows[provider].set_text("Aucune clé")
            self.status.set_text(f"Clé supprimée pour {provider}.")
        except ChatError as exc:
            self.status.set_text(exc.message)
