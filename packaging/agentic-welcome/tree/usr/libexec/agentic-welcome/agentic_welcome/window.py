# Fenêtre de l'assistant de premier démarrage. GNU GPL v3.
"""Parcours en quelques clics, entièrement en français."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from .ui_idle import animations_allowed, ui_invoke

from .controller import (
    PROFILE_HELP,
    PROFILE_LABELS,
    PROFILES,
    PROVIDERS,
    WelcomeController,
)
from .errors import WelcomeError
from .onboarding import modal_dialog_open

PAGES = ("accueil", "profil", "api", "fin")
# Le PNG (rendu du SVG officiel, fond transparent) passe avant le SVG : GTK4
# ne lit le SVG que si le chargeur gdk-pixbuf librsvg est installé.
_LOGO_DIRS = (
    Path("/usr/share/agentic-welcome"),
    Path(__file__).resolve().parents[3] / "share/agentic-welcome",
)
LOGO_CANDIDATES = tuple(d / "agentic-os-symbole.png" for d in _LOGO_DIRS) + tuple(
    d / "agentic-os-symbole.svg" for d in _LOGO_DIRS
) + (Path("/usr/share/icons/Agentic-Braise/scalable/apps/agentic-os.svg"),)


class _LogoFrame(Gtk.Widget):
    """Contraint un Gtk.Picture à la taille d'affichage.

    Un Gtk.Picture prend la taille naturelle de sa texture : un PNG 2x
    (224 px) s'afficherait donc deux fois trop grand. Ce cadre mesure
    112 px de large et alloue le Picture à cette taille ; le Picture,
    rétrécissable et en CONTAIN, réduit alors le PNG en gardant ses
    proportions, et le 2x reste net en HiDPI.
    """

    def __init__(self, child: Gtk.Widget, width: int, height: int) -> None:
        super().__init__()
        self._child: Gtk.Widget | None = child
        self._w = width
        self._h = height
        child.set_parent(self)

    def do_measure(self, orientation: Gtk.Orientation, for_size: int):  # noqa: N802
        size = self._w if orientation == Gtk.Orientation.HORIZONTAL else self._h
        return (size, size, -1, -1)

    def do_size_allocate(self, width: int, height: int, baseline: int) -> None:  # noqa: N802
        if self._child is not None:
            self._child.allocate(width, height, -1, None)

    def do_dispose(self) -> None:  # noqa: N802
        if self._child is not None:
            self._child.unparent()
            self._child = None
        return


def _logo() -> Gtk.Widget | None:
    """Logo officiel ∞ sans tuile, chargé depuis le fichier SVG."""
    for candidate in LOGO_CANDIDATES:
        if candidate.is_file():
            try:
                texture = Gdk.Texture.new_from_filename(str(candidate))
            except GLib.Error:
                continue
            picture = Gtk.Picture.new_for_paintable(texture)
            picture.set_content_fit(Gtk.ContentFit.CONTAIN)
            picture.set_can_shrink(True)
            # Taille d'affichage fixe, aux proportions du PNG recadré sur le tracé.
            width = 112
            height = max(1, round(width * texture.get_height() / max(texture.get_width(), 1)))
            picture.set_size_request(width, height)
            picture.set_halign(Gtk.Align.START)
            picture.set_valign(Gtk.Align.START)
            picture.set_hexpand(False)
            picture.set_vexpand(False)
            picture.add_css_class("welcome-logo")
            picture.set_can_target(False)
            frame = _LogoFrame(picture, width, height)
            frame.set_halign(Gtk.Align.START)
            frame.set_valign(Gtk.Align.START)
            frame.set_hexpand(False)
            frame.set_vexpand(False)
            return frame
    return None


def _badge(text: str) -> Gtk.Label:
    badge = Gtk.Label(label=text)
    badge.add_css_class("badge")
    badge.set_halign(Gtk.Align.START)
    badge.set_valign(Gtk.Align.CENTER)
    return badge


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
        self._testing = False
        self.connect("map", self._on_map_center)
        self.connect("realize", self._center_on_primary)
        self._center_tries = 0
        self._center_done = False
        self._center_retry_pending = False
        # Invisible tant que la fenêtre n'est pas centrée. Filet à 2 s.
        self.set_opacity(0)
        GLib.timeout_add(2000, self._reveal_after_center)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(
            Adw.WindowTitle(title="Agentic OS", subtitle="Assistant de premier démarrage")
        )
        toolbar.add_top_bar(header)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_vexpand(True)
        self.stack.add_named(self._page_accueil(), "accueil")
        self.stack.add_named(self._page_profil(), "profil")
        self.stack.add_named(self._page_api(), "api")
        self.stack.add_named(self._page_fin(), "fin")

        self.status = _label("", "muted")
        self.status.set_margin_start(24)
        self.status.set_margin_end(24)
        self.status.set_margin_bottom(8)
        self.status.set_visible(False)

        self.steps = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.steps.add_css_class("step-indicator")
        self.steps.set_margin_start(24)
        self.steps.set_margin_end(24)
        self.steps.set_margin_top(24)
        self.step_dots: list[Gtk.Widget] = []
        for _ in PAGES:
            # Gtk.Box plutôt que Gtk.Label : hauteur fixe de 8 px, centrée verticalement.
            dot = Gtk.Box()
            dot.add_css_class("step-dot")
            dot.set_size_request(8, 8)
            dot.set_valign(Gtk.Align.CENTER)
            dot.set_vexpand(False)
            self.steps.append(dot)
            self.step_dots.append(dot)
        self.step_label = Gtk.Label(label="", xalign=0)
        self.step_label.add_css_class("muted")
        self.step_label.set_margin_start(4)
        self.steps.append(self.step_label)

        nav = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        nav.set_margin_start(24)
        nav.set_margin_end(24)
        nav.set_margin_top(4)
        nav.set_margin_bottom(24)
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
        body.append(self.steps)
        body.append(self.stack)
        body.append(self.status)
        body.append(nav)
        toolbar.set_content(body)
        self.set_content(toolbar)
        self._sync_steps()
        self._sync_nav()

    def _page_accueil(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_top(24)
        box.set_margin_bottom(12)
        box.set_margin_start(24)
        box.set_margin_end(24)
        logo = _logo()
        if logo is not None:
            box.append(logo)
        box.append(_label("Bienvenue dans Agentic OS", "welcome-title"))
        box.append(
            _label(
                "En quelques clics, choisissez comment l’assistant doit fonctionner. "
                "Vous pourrez modifier ce choix plus tard dans les réglages d’Agentic Chat.",
                "welcome-lead",
            )
        )
        box.append(
            _label(
                "Trois profils sont proposés : une clé API externe, le modèle local hors ligne, "
                "ou un mode hybride qui combine les deux.",
                "muted",
            )
        )
        return box

    def _page_profil(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(20)
        box.set_margin_start(24)
        box.set_margin_end(24)
        box.append(_label("Choisissez le profil d’exécution", "welcome-title"))
        for name in PROFILES:
            card = Gtk.Button()
            card.add_css_class("profile-card")
            if name == "api":
                card.add_css_class("recommended")
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            title = _label(PROFILE_LABELS[name])
            title.add_css_class("card-title")
            head.append(title)
            if name == "api":
                head.append(_badge("Recommandé"))
            inner.append(head)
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
        box.set_margin_start(24)
        box.set_margin_end(24)
        box.append(_label("Fournisseur et clé API", "welcome-title"))
        box.append(
            _label(
                "La clé est rangée dans le coffre-fort libsecret. Elle n’est jamais affichée.",
                "muted",
            )
        )
        self.provider_row = Gtk.DropDown.new_from_strings([label for _id, label in PROVIDERS])
        self.provider_row.connect("notify::selected", self._on_provider)
        provider_group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        provider_group.append(_label("Fournisseur"))
        provider_group.append(self.provider_row)
        box.append(provider_group)

        self.endpoint_entry = Gtk.Entry()
        self.endpoint_entry.set_placeholder_text("https://exemple.fr/v1")
        self.endpoint_entry.set_visible(True)
        endpoint_group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.endpoint_label = _label("Adresse du service compatible OpenAI")
        endpoint_group.append(self.endpoint_label)
        endpoint_group.append(self.endpoint_entry)
        endpoint_group.set_visible(False)
        self.endpoint_group = endpoint_group
        box.append(endpoint_group)

        self.key_entry = Gtk.PasswordEntry()
        self.key_entry.set_show_peek_icon(True)
        self.key_entry.set_property(
            "placeholder-text",
            "Clé déjà enregistrée" if self.controller.secret_present else "Collez la clé API",
        )
        self.key_entry.set_focusable(True)
        key_click = Gtk.GestureClick()
        key_click.connect("pressed", self._on_key_pressed)
        self.key_entry.add_controller(key_click)
        key_group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        key_group.append(_label("Clé API"))
        key_group.append(self.key_entry)
        self.recover_btn = Gtk.Button(label="Retrouver une clé déjà enregistrée")
        self.recover_btn.connect("clicked", self._on_recover_key)
        key_group.append(self.recover_btn)
        self.recover_spinner = Gtk.Spinner()
        self.recover_spinner.set_visible(False)
        key_group.append(self.recover_spinner)
        box.append(key_group)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        save = Gtk.Button(label="Enregistrer la clé")
        save.connect("clicked", self._on_save_key)
        self.save_btn = save
        test = Gtk.Button(label="Tester la connexion")
        test.connect("clicked", self._on_test)
        self.test_btn = test
        self.test_spinner = Gtk.Spinner()
        self.test_spinner.set_visible(False)
        actions.append(save)
        actions.append(test)
        actions.append(self.test_spinner)
        box.append(actions)
        return box

    def _page_fin(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(20)
        box.set_margin_start(24)
        box.set_margin_end(24)
        box.append(_label("Agentic OS est prêt", "welcome-title"))
        self.summary = _label("", "welcome-lead")
        box.append(self.summary)
        points = (
            ("Super+Espace", "Ouvre ou masque Agentic Chat."),
            ("Ctrl+Alt+Échap", "Arrêt d’urgence du contrôle de l’écran."),
            ("Agentic Docs / Sheets / Slides", "Suite bureautique dans le menu Agentic OS."),
        )
        for title, detail in points:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            card.add_css_class("entry-point")
            head = _label(title)
            head.add_css_class("card-title")
            head.set_halign(Gtk.Align.START)
            card.append(head)
            card.append(_label(detail, "muted"))
            box.append(card)
        open_chat = Gtk.Button(label="Ouvrir Agentic Chat")
        open_chat.set_halign(Gtk.Align.START)
        open_chat.connect("clicked", self._on_open_chat)
        box.append(open_chat)
        return box

    def show_page(self, name: str) -> None:
        self.page = name
        self.stack.set_visible_child_name(name)
        self._sync_steps()
        if name == "profil":
            # L'étape 2 n'attend ni le trousseau ni le réseau.
            self._refresh_profile_cards()
        if name == "api":
            self._refresh_key_placeholder()
            from .trace import trace

            trace("avant lecture du statut de clé")

            def worker() -> None:
                trace("lecture du statut de clé hors interface")
                self.controller.refresh_secret()
                ui_invoke(self._after_secret_status)

            threading.Thread(target=worker, daemon=True).start()
        if name == "fin":
            profile = PROFILE_LABELS.get(self.controller.profile, self.controller.profile)
            self.summary.set_text(f"Profil retenu : {profile}.")
        self._sync_nav()

    def _after_secret_status(self) -> bool:
        from .trace import trace

        trace("statut de clé remis à l’interface")
        self._refresh_key_placeholder()
        if self.controller.status:
            hint = self.controller.status.startswith("Une clé semble")
            self._set_status(self.controller.status, error=(not hint) and "trousseau" in self.controller.status)
        return False

    def _sync_steps(self) -> None:
        pages = list(PAGES)
        if not self.controller.needs_api() and "api" in pages:
            pages.remove("api")
        index = pages.index(self.page) if self.page in pages else 0
        for i, dot in enumerate(self.step_dots):
            dot.set_visible(i < len(pages))
            if i == index:
                dot.add_css_class("current")
            else:
                dot.remove_css_class("current")
            if i < index:
                dot.add_css_class("done")
            else:
                dot.remove_css_class("done")
        self.step_label.set_text(f"Étape {index + 1} sur {len(pages)}")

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
        self.status.set_visible(bool(text))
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
            self._sync_steps()
            self._set_status("")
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
        self.endpoint_group.set_visible(provider == "openai_compat")
        self._refresh_key_placeholder()

    def _refresh_key_placeholder(self) -> None:
        if self.controller.secret_present:
            self.key_entry.set_property("placeholder-text", "Clé déjà enregistrée")
        else:
            self.key_entry.set_property("placeholder-text", "Collez la clé API")
        if hasattr(self, "recover_btn"):
            self.recover_btn.set_visible(not self.controller.secret_present)

    def _confirm_host(self, message: str, retry) -> None:
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Envoi de la clé",
            body=message,
        )
        dialog.add_response("cancel", "Annuler")
        dialog.add_response("continue", "Continuer")
        dialog.set_response_appearance("continue", Adw.ResponseAppearance.SUGGESTED)

        def chosen(_dialog: Adw.MessageDialog, response: str) -> None:
            if response != "continue":
                self._set_status("Envoi de la clé annulé.", error=True)
                return
            try:
                retry()
            except WelcomeError as exc:
                self._set_status(exc.message, error=True)

        dialog.connect("response", chosen)
        dialog.present()

    def _on_recover_key(self, _btn: Gtk.Button) -> None:
        if getattr(self, "_recovering", False):
            return
        self._recovering = True
        self.recover_btn.set_sensitive(False)
        self.recover_spinner.set_visible(True)
        if animations_allowed():
            self.recover_spinner.start()
        self._set_status("Recherche d’une clé déjà enregistrée…")
        self._recover_token = getattr(self, "_recover_token", 0) + 1
        token = self._recover_token

        def worker() -> None:
            error = ""
            try:
                self.controller.recover_key()
            except WelcomeError as exc:
                error = exc.message
            except Exception:
                error = "La recherche de clé n’a pas abouti. Réessayez."
            ui_invoke(self._after_recover_key, error, token)

        threading.Thread(target=worker, daemon=True).start()
        GLib.timeout_add(8000, self._recover_watchdog, token)

    def _recover_watchdog(self, token: int) -> bool:
        if getattr(self, "_recovering", False) and token == getattr(self, "_recover_token", 0):
            self._after_recover_key("La recherche de clé n’a pas répondu à temps.", token)
        return False

    def _after_recover_key(self, error: str, token: int) -> bool:
        if token != getattr(self, "_recover_token", 0):
            return False
        self._recovering = False
        self.recover_btn.set_sensitive(True)
        self.recover_spinner.stop()
        self.recover_spinner.set_visible(False)
        if error:
            self._set_status(error, error=True)
            return False
        self._refresh_key_placeholder()
        self._set_status(self.controller.status, error=not self.controller.secret_present)
        return False

    def _on_save_key(self, _btn: Gtk.Button) -> None:
        def save() -> None:
            if self.controller.provider == "openai_compat":
                self.controller.set_endpoint(self.endpoint_entry.get_text())
                self.controller.apply_endpoint(confirm_host_change=True)
            self.controller.save_key(self.key_entry.get_text())
            self.key_entry.set_text("")
            self._set_status(self.controller.status)

        try:
            if self.controller.provider == "openai_compat":
                self.controller.set_endpoint(self.endpoint_entry.get_text())
                self.controller.apply_endpoint()
            self.controller.save_key(self.key_entry.get_text())
            self.key_entry.set_text("")
            self._set_status(self.controller.status)
        except WelcomeError as exc:
            if exc.code == "hote":
                self._confirm_host(exc.message, save)
                return
            self._set_status(exc.message, error=True)

    def _on_map_center(self, *_args: object) -> None:
        # Chaque affichage recentre la fenêtre dans la zone de travail.
        self._center_done = False
        self._center_tries = 0
        self._center_on_primary()

    def _center_on_primary(self, *_args: object) -> None:
        # Une modale ouverte reporte ce centrage une fois.
        if self._center_done:
            return
        if modal_dialog_open():
            if not self._center_retry_pending:
                self._center_retry_pending = True
                GLib.timeout_add(400, self._center_retry)
            return
        try:
            display = Gdk.Display.get_default()
            if display is None:
                return
            monitor = None
            surface = self.get_surface()
            if surface is not None:
                monitor = display.get_monitor_at_surface(surface)
            if monitor is None:
                monitors = display.get_monitors()
                if monitors.get_n_items() > 0:
                    monitor = monitors.get_item(0)
            if monitor is None:
                return
            geo = monitor.get_geometry()
            work = monitor.get_geometry()
            try:
                work = monitor.get_workarea()
            except Exception:
                work = geo
            surface = self.get_surface()
            if surface is None:
                raise RuntimeError("surface indisponible")
            gi.require_version("GdkX11", "4.0")
            from gi.repository import GdkX11

            if isinstance(surface, GdkX11.X11Surface):
                if getattr(self, "_center_busy", False):
                    return
                xid = int(surface.get_xid())
                width_hint = self.get_width() or 0
                height_hint = self.get_height() or 0
                geo_x = int(getattr(work, "x", geo.x))
                geo_y = int(getattr(work, "y", geo.y))
                geo_w = int(getattr(work, "width", geo.width))
                geo_h = int(getattr(work, "height", geo.height))
                env = {**os.environ, "LC_ALL": "C", "LANGUAGE": ""}
                self._center_busy = True

                def worker() -> None:
                    error = ""
                    try:
                        geo_out = subprocess.run(  # noqa: S603
                            ["xdotool", "getwindowgeometry", "--shell", str(xid)],
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            text=True,
                            check=False,
                            timeout=2,
                            env=env,
                        )
                        placed = {}
                        for line in (geo_out.stdout or "").splitlines():
                            if "=" in line:
                                key, value = line.split("=", 1)
                                placed[key] = value
                        width = int(placed.get("WIDTH") or width_hint or 0)
                        height = int(placed.get("HEIGHT") or height_hint or 0)
                        if width < 2 or height < 2:
                            raise RuntimeError("taille réelle de la fenêtre indisponible")
                        frame = subprocess.run(  # noqa: S603
                            ["xprop", "-id", str(xid), "_NET_FRAME_EXTENTS"],
                            stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL,
                            text=True,
                            check=False,
                            timeout=2,
                            env=env,
                        )
                        left = right = top = bottom = 0
                        if "=" in (frame.stdout or ""):
                            nums = [
                                int(part)
                                for part in frame.stdout.split("=", 1)[1].replace(",", " ").split()
                                if part.strip().lstrip("-").isdigit()
                            ]
                            if len(nums) == 4:
                                left, right, top, bottom = nums
                        outer_w = width + left + right
                        outer_h = height + top + bottom
                        x = max(0, int(geo_x + max(0, (geo_w - outer_w) // 2)))
                        y = max(0, int(geo_y + max(0, (geo_h - outer_h) // 2)))
                        moved = subprocess.run(  # noqa: S603
                            ["xdotool", "windowmove", str(xid), str(x), str(y)],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE,
                            text=True,
                            check=False,
                            timeout=2,
                            env=env,
                        )
                        if moved.returncode != 0:
                            raise RuntimeError(moved.stderr.strip() or "windowmove a échoué")
                        geo_out = subprocess.run(  # noqa: S603
                            ["xdotool", "getwindowgeometry", "--shell", str(xid)],
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            text=True,
                            check=False,
                            timeout=2,
                            env=env,
                        )
                        placed = {}
                        for line in (geo_out.stdout or "").splitlines():
                            if "=" in line:
                                key, value = line.split("=", 1)
                                placed[key] = value
                        if placed and (
                            abs(int(placed.get("X", x)) - x) > 2 or abs(int(placed.get("Y", y)) - y) > 2
                        ):
                            raise RuntimeError("la fenêtre n’est pas encore centrée")
                    except Exception as exc:  # noqa: BLE001
                        error = str(exc)
                    ui_invoke(self._center_finished, error)

                threading.Thread(target=worker, daemon=True).start()
                return
        except Exception as exc:
            self._center_failed(str(exc))
            return

    def _center_finished(self, error: str) -> bool:
        self._center_busy = False
        if error:
            self._center_failed(error)
            return False
        self._center_tries = 0
        self._center_done = True
        self.set_opacity(1)
        return False

    def _reveal_after_center(self) -> bool:
        self.set_opacity(1)
        return False

    def _center_failed(self, message: str) -> None:
        self._center_tries += 1
        print(f"agentic-welcome: centrage impossible ({message})", file=sys.stderr)
        if self._center_tries < 5 and not self._center_retry_pending:
            self._center_retry_pending = True
            GLib.timeout_add(150, self._center_retry)
        else:
            self._center_done = True
            self.set_opacity(1)

    def _center_retry(self) -> bool:
        self._center_retry_pending = False
        self._center_on_primary()
        return False

    def _set_testing(self, active: bool) -> None:
        self._testing = active
        self.test_btn.set_sensitive(not active)
        self.save_btn.set_sensitive(not active)
        self.back_btn.set_sensitive(not active)
        self.next_btn.set_sensitive(not active)
        self.test_spinner.set_visible(active)
        if active:
            # Le spinner GTK redessine en continu. En rendu logiciel, cela
            # affame la remise des résultats du thread de sonde.
            if animations_allowed():
                self.test_spinner.start()
            self._set_status("Test de connexion en cours…")
        else:
            self.test_spinner.stop()

    def _on_key_pressed(self, _gesture: Gtk.GestureClick, _n: int, _x: float, _y: float) -> None:
        self.key_entry.grab_focus()

    def _publish_test(self, status: str, error: str, token: int) -> None:
        def deliver() -> bool:
            from .trace import trace

            trace("réponse remise à l’interface")
            trace("avant mise à jour après test")
            self._after_test(status, error, token)
            trace("après mise à jour après test")
            trace("interface mise à jour")
            return False

        ui_invoke(deliver)

    def _on_test(self, _btn: Gtk.Button) -> None:
        if self._testing:
            return
        pending_key = self.key_entry.get_text().strip()
        try:
            if self.controller.provider == "openai_compat":
                self.controller.set_endpoint(self.endpoint_entry.get_text())
        except WelcomeError as exc:
            self._set_status(exc.message, error=True)
            return
        from .trace import trace

        trace("test demandé")
        trace("avant mise à jour des boutons")
        self._set_testing(True)
        trace("après mise à jour des boutons")
        self._test_token = getattr(self, "_test_token", 0) + 1
        token = self._test_token
        GLib.timeout_add(25000, self._test_watchdog, token)

        def worker() -> None:
            error = ""
            status = ""
            try:
                trace("sonde démarrée")
                self.controller.test_connection(pending_key)
                status = self.controller.status
                trace("réponse de la sonde")
            except WelcomeError as exc:
                trace("réponse de la sonde")
                error = exc.message
                if exc.code == "hote":
                    ui_invoke(self._confirm_host_then_test, exc.message, pending_key)
                    return
            except Exception as exc:  # noqa: BLE001
                error = str(exc) or "Le test de connexion a échoué."
            finally:
                self._publish_test(status, error, token)

        threading.Thread(target=worker, daemon=True).start()

    def _confirm_host_then_test(self, message: str, pending_key: str) -> bool:
        self._set_testing(False)

        def retry() -> None:
            self.controller.apply_endpoint(confirm_host_change=True)
            self._set_testing(True)

            def worker() -> None:
                error = ""
                status = ""
                try:
                    self.controller.test_connection(pending_key)
                    status = self.controller.status
                except WelcomeError as exc:
                    error = exc.message
                except Exception as exc:  # noqa: BLE001
                    error = str(exc)
                finally:
                    self._publish_test(status, error, self._test_token)

            threading.Thread(target=worker, daemon=True).start()

        self._confirm_host(message, retry)
        return False

    def _test_watchdog(self, token: int) -> bool:
        if self._testing and token == getattr(self, "_test_token", 0):
            self._after_test("", "Le test de connexion n’a pas répondu à temps.", token)
        return False

    def _after_test(self, status: str, error: str, token: int = 0) -> bool:
        if token and token != getattr(self, "_test_token", 0):
            return False
        self._set_testing(False)
        if error:
            self._set_status(error, error=True)
        else:
            self._set_status(status)
        return False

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
                self._apply_in_background()
                return
            if self.page == "api":
                def finish_api() -> None:
                    if self.controller.provider == "openai_compat":
                        self.controller.set_endpoint(self.endpoint_entry.get_text())
                        self.controller.apply_endpoint(confirm_host_change=True)
                    if self.key_entry.get_text().strip():
                        self.controller.save_key(self.key_entry.get_text())
                        self.key_entry.set_text("")
                    self.controller.apply()
                    self.show_page("fin")
                    self._set_status("")

                typed = self.key_entry.get_text().strip()
                if typed:
                    try:
                        if self.controller.provider == "openai_compat":
                            self.controller.set_endpoint(self.endpoint_entry.get_text())
                            self.controller.apply_endpoint()
                        self.controller.save_key(typed)
                        self.key_entry.set_text("")
                        self.controller.apply()
                        self.show_page("fin")
                        self._set_status("")
                    except WelcomeError as exc:
                        if exc.code == "hote":
                            self._confirm_host(exc.message, finish_api)
                            return
                        raise
                    return

                def worker() -> None:
                    self.controller.refresh_secret()
                    ui_invoke(self._after_continue_secret, finish_api)

                threading.Thread(target=worker, daemon=True).start()
                return
            if self.page == "fin":
                self.controller.finish()
                self.close()
        except WelcomeError as exc:
            self._set_status(exc.message, error=True)

    def _after_continue_secret(self, finish_api) -> bool:
        if self.controller.secret_present:
            try:
                finish_api()
            except WelcomeError as exc:
                if exc.code == "hote":
                    self._confirm_host(exc.message, finish_api)
                    return False
                self._set_status(exc.message, error=True)
            return False
        self._set_status(
            "Aucune clé connue pour ce fournisseur. Collez votre clé ou cliquez sur « Retrouver une clé déjà enregistrée ».",
            error=True,
        )
        self.recover_btn.set_visible(True)
        if self.controller.profile in {"api", "hybrid"}:
            self.recover_btn.add_css_class("suggested-action")
        self.recover_btn.grab_focus()
        return False

    def _apply_in_background(self) -> None:
        self._set_status("Application du profil…")

        def worker() -> None:
            error = ""
            try:
                self.controller.apply()
            except WelcomeError as exc:
                error = exc.message
            except Exception:
                error = "Le profil n’a pas pu être appliqué. Réessayez."
            ui_invoke(self._after_apply, error)

        threading.Thread(target=worker, daemon=True).start()

    def _after_apply(self, error: str) -> bool:
        if error:
            self._set_status(error, error=True)
            return False
        self.show_page("fin")
        self._set_status("")
        return False

    def _on_open_chat(self, _btn: Gtk.Button) -> None:
        binary = shutil.which("agentic-chat") or "/usr/bin/agentic-chat"
        try:
            subprocess.Popen([binary], start_new_session=True)  # noqa: S603
        except OSError:
            self._set_status("Impossible d’ouvrir Agentic Chat.", error=True)
