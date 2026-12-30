# Panneau Réglages, modèles et clés API. GNU GPL v3.
"""Profils, rôles et coffre-fort, sans jamais afficher une clé."""

from __future__ import annotations

import shutil
import subprocess
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from .ui_idle import ui_invoke

from .controllers import PROFILE_LABELS, PROFILES, ROLE_LABELS, ROLES, SettingsController
from .errors import ChatError


class SettingsWindow(Adw.PreferencesWindow):
    def __init__(self, parent: Gtk.Window, controller: SettingsController) -> None:
        super().__init__(transient_for=parent, title="Réglages")
        self.controller = controller
        self.set_default_size(720, 700)
        self.page = Adw.PreferencesPage(title="Modèles et clés")
        self.add(self.page)
        self.status = Gtk.Label(label="", xalign=0)
        self.status.set_wrap(True)
        try:
            self.controller.refresh()
        except ChatError as exc:
            self.status.set_text(exc.message)
        self._build()

    def _build(self) -> None:
        profile_group = Adw.PreferencesGroup(title="Profil d’exécution")
        profile_group.set_description(
            "API libère la mémoire du modèle local. Local reste hors ligne. Hybride combine les deux."
        )
        self.profile_row = Adw.ComboRow(title="Profil")
        model = Gtk.StringList()
        for name in PROFILES:
            model.append(PROFILE_LABELS[name])
        self.profile_row.set_model(model)
        try:
            self.profile_row.set_selected(PROFILES.index(self.controller.profile))
        except ValueError:
            self.profile_row.set_selected(1)
        self.profile_row.connect("notify::selected", self._on_profile)
        profile_group.add(self.profile_row)
        welcome_btn = Gtk.Button(label="Assistant de premier démarrage")
        welcome_btn.connect("clicked", self._on_welcome)
        profile_group.add(welcome_btn)
        self.page.add(profile_group)

        roles_group = Adw.PreferencesGroup(title="Fournisseur et modèle par rôle")
        self.role_rows: dict[str, tuple[Adw.ComboRow, Adw.EntryRow, list[str]]] = {}
        providers = [item["id"] for item in self.controller.catalog.get("providers") or []]
        for role in ROLES:
            box = Adw.ComboRow(title=ROLE_LABELS[role])
            sl = Gtk.StringList()
            for provider in providers:
                sl.append(provider)
            box.set_model(sl)
            current = ((self.controller.catalog.get("roles") or {}).get(role) or {}).get("provider")
            if current in providers:
                box.set_selected(providers.index(current))
            entry = Adw.EntryRow(title=f"Modèle {ROLE_LABELS[role]}")
            current_model = ((self.controller.catalog.get("roles") or {}).get(role) or {}).get("model") or ""
            entry.set_text(str(current_model))
            apply_btn = Gtk.Button(label="Appliquer")
            apply_btn.connect("clicked", self._on_role, role, box, entry, providers)
            roles_group.add(box)
            roles_group.add(entry)
            roles_group.add(apply_btn)
            self.role_rows[role] = (box, entry, providers)
        self.page.add(roles_group)

        providers_group = Adw.PreferencesGroup(title="Fournisseurs")
        providers_group.set_description(
            "Confirmez l’adresse d’un service compatible OpenAI avant d’y envoyer une clé déjà enregistrée."
        )
        self.provider_url = Adw.EntryRow(title="Adresse openai_compat")
        current_url = ""
        for item in self.controller.catalog.get("providers") or []:
            if item.get("id") == "openai_compat":
                current_url = str(item.get("base_url") or "")
        self.provider_url.set_text(current_url)
        confirm = Gtk.Button(label="Confirmer l’adresse")
        confirm.connect("clicked", self._on_confirm_provider)
        providers_group.add(self.provider_url)
        providers_group.add(confirm)
        self.page.add(providers_group)

        keys = Adw.PreferencesGroup(title="Clés API")
        keys.set_description(
            "Les clés sont rangées dans le coffre-fort libsecret. Elles ne sont jamais affichées."
        )
        for item in self.controller.catalog.get("providers") or []:
            if not item.get("needs_key"):
                continue
            keys.add(self._secret_row(str(item["id"]), bool(item.get("secret_present"))))
        self.page.add(keys)
        status_group = Adw.PreferencesGroup(title="État")
        status_group.add(self.status)
        self.page.add(status_group)

    def _secret_row(self, provider: str, present: bool) -> Adw.ExpanderRow:
        row = Adw.ExpanderRow(title=provider)
        row.set_subtitle("Clé enregistrée" if present else "Aucune clé")
        entry = Adw.PasswordEntryRow(title="Clé API")
        save = Gtk.Button(label="Enregistrer")
        test = Gtk.Button(label="Tester")
        delete = Gtk.Button(label="Supprimer")
        recover = Gtk.Button(label="Retrouver une clé déjà enregistrée")
        save.connect("clicked", self._on_save_secret, provider, entry, row)
        test.connect("clicked", self._on_test_secret, provider)
        delete.connect("clicked", self._on_delete_secret, provider, row)
        recover.connect("clicked", self._on_recover_secret, provider, row)
        recover.set_visible(not present)
        row.add_row(entry)
        actions = Adw.ActionRow(title="Actions")
        actions.add_suffix(save)
        actions.add_suffix(test)
        actions.add_suffix(recover)
        actions.add_suffix(delete)
        row.add_row(actions)
        return row

    def _on_welcome(self, _btn: Gtk.Button) -> None:
        binary = shutil.which("agentic-welcome") or "/usr/bin/agentic-welcome"
        try:
            subprocess.Popen([binary], start_new_session=True)  # noqa: S603
            self.status.set_text("Assistant de premier démarrage ouvert.")
        except OSError:
            self.status.set_text("Impossible d’ouvrir l’assistant de premier démarrage.")

    def _on_profile(self, row: Adw.ComboRow, _pspec: object) -> None:
        index = int(row.get_selected())
        if index < 0 or index >= len(PROFILES):
            return
        try:
            self.controller.set_profile(PROFILES[index])
            self.status.set_text(f"Profil actif : {PROFILE_LABELS[self.controller.profile]}")
        except ChatError as exc:
            self.status.set_text(exc.message)

    def _on_role(self, _btn: Gtk.Button, role: str, combo: Adw.ComboRow, entry: Adw.EntryRow, providers: list[str]) -> None:
        index = int(combo.get_selected())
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
            self.controller.set_provider(
                "openai_compat",
                raw,
                confirm_host_change=True,
            )
            self.status.set_text(f"Adresse du service confirmée : {shown}.")
        except ChatError as exc:
            self.status.set_text(exc.message)

    def _on_save_secret(self, _btn: Gtk.Button, provider: str, entry: Adw.PasswordEntryRow, row: Adw.ExpanderRow) -> None:
        try:
            self.controller.save_secret(provider, entry.get_text())
            entry.set_text("")
            row.set_subtitle("Clé enregistrée")
            self.status.set_text(f"Clé enregistrée pour {provider}.")
        except ChatError as exc:
            self.status.set_text(exc.message)

    def _on_test_secret(self, _btn: Gtk.Button, provider: str) -> None:
        try:
            self.controller.test_secret(provider)
            self.status.set_text(f"Clé présente et vérifiée pour {provider}.")
        except ChatError as exc:
            self.status.set_text(exc.message)

    def _on_recover_secret(self, btn: Gtk.Button, provider: str, row: Adw.ExpanderRow) -> None:
        btn.set_sensitive(False)
        self.status.set_text("Recherche d’une clé déjà enregistrée…")

        def worker() -> None:
            error = ""
            present = False
            try:
                result = self.controller.recover_secret(provider)
                present = bool(result.get("present"))
            except ChatError as exc:
                error = exc.message
            ui_invoke(self._after_recover_secret, btn, provider, row, present, error)

        threading.Thread(target=worker, daemon=True).start()

    def _after_recover_secret(
        self,
        btn: Gtk.Button,
        provider: str,
        row: Adw.ExpanderRow,
        present: bool,
        error: str,
    ) -> bool:
        btn.set_sensitive(True)
        if error:
            self.status.set_text(error)
            return False
        if present:
            row.set_subtitle("Clé enregistrée")
            self.status.set_text(f"Clé retrouvée pour {provider}.")
        else:
            row.set_subtitle("Aucune clé")
            self.status.set_text(f"Aucune clé déjà enregistrée pour {provider}.")
        return False

    def _on_delete_secret(self, _btn: Gtk.Button, provider: str, row: Adw.ExpanderRow) -> None:
        try:
            self.controller.delete_secret(provider)
            row.set_subtitle("Aucune clé")
            self.status.set_text(f"Clé supprimée pour {provider}.")
        except ChatError as exc:
            self.status.set_text(exc.message)
