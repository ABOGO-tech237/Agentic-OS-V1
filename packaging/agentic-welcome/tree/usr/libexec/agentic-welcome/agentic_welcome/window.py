# Fenêtre de l'assistant de premier démarrage. GNU GPL v3.
"""Parcours en quelques clics, entièrement en français."""

from __future__ import annotations

import shutil
import subprocess

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from .controller import (
    PROFILE_HELP,
    PROFILE_LABELS,
    PROFILES,
    PROVIDERS,
    WelcomeController,
)
from .errors import WelcomeError


def _label(text: str, css: str | None = None) -> Gtk.Label:
    widget = Gtk.Label(label=text, xalign=0)
    widget.set_wrap(True)
    if css:
        widget.add_css_class(css)
    return widget


class WelcomeWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application, controller: WelcomeController) -> None:
        super().__init__(application=app, title="Bienvenue dans Agentic OS")
        self.set_default_size(760, 640)
        self.set_size_request(680, 560)
        self.controller = controller
        self.page = "accueil"
        self.profile_buttons: dict[str, Gtk.Button] = {}

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(
            Adw.WindowTitle(title="Agentic OS", subtitle="Assistant de premier démarrage")
        )
        toolbar.add_top_bar(header)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self._page_accueil(), "accueil")
        self.stack.add_named(self._page_profil(), "profil")
        self.stack.add_named(self._page_api(), "api")
        self.stack.add_named(self._page_fin(), "fin")

        self.status = _label("", "muted")
        self.status.set_margin_start(24)
        self.status.set_margin_end(24)
        self.status.set_margin_bottom(8)

        nav = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        nav.set_margin_start(24)
        nav.set_margin_end(24)
        nav.set_margin_bottom(18)
        self.back_btn = Gtk.Button(label="Retour")
        self.back_btn.connect("clicked", self._on_back)
        self.next_btn = Gtk.Button(label="Continuer")
        self.next_btn.add_css_class("suggested-action")
        self.next_btn.connect("clicked", self._on_next)
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        nav.append(self.back_btn)
        nav.append(spacer)
        nav.append(self.next_btn)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        body.append(self.stack)
        body.append(self.status)
        body.append(nav)
        toolbar.set_content(body)
        self.set_content(toolbar)
        self._sync_nav()

    def _page_accueil(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_top(28)
        box.set_margin_bottom(12)
        box.set_margin_start(28)
        box.set_margin_end(28)
        box.append(_label("Bienvenue dans Agentic OS", "welcome-title"))
        box.append(
            _label(
                "En quelques clics, choisissez comment l'assistant doit fonctionner. "
                "Vous pourrez modifier ce choix plus tard dans les réglages d'Agentic Chat.",
                "welcome-lead",
            )
        )
        box.append(
            _label(
                "Trois profils sont proposés : une clé API externe, le modèle local hors-ligne, "
                "ou un mode hybride qui combine les deux.",
                "muted",
            )
        )
        return box

    def _page_profil(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(20)
        box.set_margin_start(28)
        box.set_margin_end(28)
        box.append(_label("Choisissez le profil d'exécution", "welcome-title"))
        for name in PROFILES:
            card = Gtk.Button()
            card.add_css_class("profile-card")
            if name == "api":
                card.add_css_class("recommended")
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            title = PROFILE_LABELS[name]
            if name == "api":
                title = f"{title}  ·  recommandé"
            inner.append(_label(title, "badge" if name == "api" else None))
            inner.append(_label(PROFILE_HELP[name], "muted"))
            card.set_child(inner)
            card.connect("clicked", self._on_profile, name)
            box.append(card)
            self.profile_buttons[name] = card
        self._refresh_profile_cards()
        return box

    def _page_api(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(20)
        box.set_margin_start(28)
        box.set_margin_end(28)
        box.append(_label("Fournisseur et clé API", "welcome-title"))
        box.append(
            _label(
                "La clé est rangée dans le coffre-fort libsecret. Elle n'est jamais affichée.",
                "muted",
            )
        )
        self.provider_row = Gtk.DropDown.new_from_strings([label for _id, label in PROVIDERS])
        self.provider_row.connect("notify::selected", self._on_provider)
        box.append(_label("Fournisseur"))
        box.append(self.provider_row)

        self.endpoint_entry = Gtk.Entry()
        self.endpoint_entry.set_placeholder_text("https://exemple.fr/v1")
        self.endpoint_entry.set_visible(False)
        box.append(_label("URL de l'endpoint compatible OpenAI"))
        box.append(self.endpoint_entry)
        self.endpoint_caption = box.get_last_child()
        # Le libellé précédent est l'avant-dernier enfant.
        children = []
        child = box.get_first_child()
        while child is not None:
            children.append(child)
            child = child.get_next_sibling()
        self.endpoint_label = children[-2]
        self.endpoint_label.set_visible(False)

        self.key_entry = Gtk.PasswordEntry()
        self.key_entry.set_show_peek_icon(True)
        self.key_entry.set_property("placeholder-text", "Collez la clé API")
        box.append(_label("Clé API"))
        box.append(self.key_entry)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        save = Gtk.Button(label="Enregistrer la clé")
        save.connect("clicked", self._on_save_key)
        test = Gtk.Button(label="Tester la connexion")
        test.add_css_class("suggested-action")
        test.connect("clicked", self._on_test)
        actions.append(save)
        actions.append(test)
        box.append(actions)
        return box

    def _page_fin(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(20)
        box.set_margin_start(28)
        box.set_margin_end(28)
        box.append(_label("Agentic OS est prêt", "welcome-title"))
        self.summary = _label("", "welcome-lead")
        box.append(self.summary)
        points = (
            ("Super+Espace", "Ouvre ou masque Agentic Chat."),
            ("Ctrl+Alt+Esc", "Arrêt d'urgence du Computer Use."),
            ("Agentic Docs / Sheets / Slides", "Suite bureautique dans le menu Agentic OS."),
        )
        for title, detail in points:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            card.add_css_class("entry-point")
            card.append(_label(title, "badge"))
            card.append(_label(detail, "muted"))
            box.append(card)
        open_chat = Gtk.Button(label="Ouvrir Agentic Chat")
        open_chat.add_css_class("suggested-action")
        open_chat.connect("clicked", self._on_open_chat)
        box.append(open_chat)
        return box

    def show_page(self, name: str) -> None:
        self.page = name
        self.stack.set_visible_child_name(name)
        if name == "fin":
            profile = PROFILE_LABELS.get(self.controller.profile, self.controller.profile)
            self.summary.set_text(f"Profil retenu : {profile}.")
        self._sync_nav()

    def _sync_nav(self) -> None:
        self.back_btn.set_visible(self.page != "accueil")
        if self.page == "fin":
            self.next_btn.set_label("Terminer")
        elif self.page == "accueil":
            self.next_btn.set_label("Commencer")
        else:
            self.next_btn.set_label("Continuer")

    def _refresh_profile_cards(self) -> None:
        for name, button in self.profile_buttons.items():
            if name == self.controller.profile:
                button.add_css_class("selected")
            else:
                button.remove_css_class("selected")

    def _set_status(self, text: str, error: bool = False) -> None:
        self.status.set_text(text)
        if error:
            self.status.add_css_class("error-banner")
            self.status.remove_css_class("ok-banner")
        else:
            self.status.remove_css_class("error-banner")
            if text:
                self.status.add_css_class("ok-banner")

    def _on_profile(self, _btn: Gtk.Button, name: str) -> None:
        try:
            self.controller.choose_profile(name)
            self._refresh_profile_cards()
            self._set_status(PROFILE_HELP[name])
        except WelcomeError as exc:
            self._set_status(exc.message, error=True)

    def _on_provider(self, dropdown: Gtk.DropDown, _pspec: object) -> None:
        index = int(dropdown.get_selected())
        if index < 0 or index >= len(PROVIDERS):
            return
        provider = PROVIDERS[index][0]
        try:
            self.controller.choose_provider(provider)
        except WelcomeError as exc:
            self._set_status(exc.message, error=True)
            return
        custom = provider == "openai_compat"
        self.endpoint_entry.set_visible(custom)
        self.endpoint_label.set_visible(custom)

    def _on_save_key(self, _btn: Gtk.Button) -> None:
        try:
            if self.controller.provider == "openai_compat":
                self.controller.set_endpoint(self.endpoint_entry.get_text())
            self.controller.save_key(self.key_entry.get_text())
            self.key_entry.set_text("")
            self._set_status(self.controller.status)
        except WelcomeError as exc:
            self._set_status(exc.message, error=True)

    def _on_test(self, _btn: Gtk.Button) -> None:
        try:
            if self.key_entry.get_text().strip():
                self.controller.save_key(self.key_entry.get_text())
                self.key_entry.set_text("")
            if self.controller.provider == "openai_compat":
                self.controller.set_endpoint(self.endpoint_entry.get_text())
            self.controller.test_connection()
            self._set_status(self.controller.status)
        except WelcomeError as exc:
            self._set_status(exc.message, error=True)

    def _on_back(self, _btn: Gtk.Button) -> None:
        order = ["accueil", "profil", "api", "fin"]
        index = order.index(self.page)
        previous = order[max(0, index - 1)]
        if self.page == "fin" and not self.controller.needs_api():
            previous = "profil"
        self.show_page(previous)
        self._set_status("")

    def _on_next(self, _btn: Gtk.Button) -> None:
        try:
            if self.page == "accueil":
                self.show_page("profil")
                return
            if self.page == "profil":
                if self.controller.needs_api():
                    self.show_page("api")
                    return
                self.controller.apply()
                self.show_page("fin")
                self._set_status(self.controller.status)
                return
            if self.page == "api":
                if self.controller.provider == "openai_compat":
                    self.controller.set_endpoint(self.endpoint_entry.get_text())
                if self.key_entry.get_text().strip():
                    self.controller.save_key(self.key_entry.get_text())
                    self.key_entry.set_text("")
                self.controller.apply()
                self.show_page("fin")
                self._set_status(self.controller.status)
                return
            if self.page == "fin":
                self.controller.finish()
                self.close()
        except WelcomeError as exc:
            self._set_status(exc.message, error=True)

    def _on_open_chat(self, _btn: Gtk.Button) -> None:
        binary = shutil.which("agentic-chat") or "/usr/bin/agentic-chat"
        try:
            subprocess.Popen([binary], start_new_session=True)  # noqa: S603
        except OSError:
            self._set_status("Impossible d'ouvrir Agentic Chat.", error=True)
