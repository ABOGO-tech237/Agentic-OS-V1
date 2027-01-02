# Fenêtre principale d'Agentic Chat. GNU GPL v3.
"""Barre latérale, fil, journal, validations et compositeur."""

from __future__ import annotations

import os
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from .ui_idle import ui_invoke

from .capture import CaptureJob
from .controllers import (
    AUTONOMY_LABELS,
    AUTONOMY_LEVELS,
    PROFILE_LABELS,
    ConversationController,
    SettingsController,
)
from .errors import ChatError
from .icons import icon_button, icon_image, logo_picture
from .layout import (
    JOURNAL_NARROW,
    JOURNAL_WIDE,
    REVEAL_MS,
    SIDEBAR_OPEN,
    SIDEBAR_RAIL,
    THREAD_MIN,
    FixedEndPaned,
    MaxWidthBox,
)
from .markdown import split_blocks
from .settings import SettingsWindow
from .theme import apply_braise


def _label(text: str, css: str | None = None, wrap: bool = True) -> Gtk.Label:
    widget = Gtk.Label(label=text, xalign=0)
    widget.set_wrap(wrap)
    widget.set_selectable(True)
    if css:
        widget.add_css_class(css)
    return widget


def local_model_name() -> str:
    try:
        text = Path("/proc/meminfo").read_text(encoding="utf-8")
    except OSError:
        return "Qwen3 4B"
    for line in text.splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit() and int(parts[1]) < 7 * 1024 * 1024:
                return "Qwen3 1.7B"
            break
    return "Qwen3 4B"


def active_model_label(catalog: dict[str, Any], profile: str) -> str:
    role = (catalog.get("roles") or {}).get("chat") or {}
    model = str(role.get("model") or "")
    provider = str(role.get("provider") or "")
    if provider == "local" or model in {"", "emperor-ia"}:
        if profile == "api" and provider and provider != "local":
            return f"{model or provider} ({provider})"
        return f"{local_model_name()} (local)"
    if model and provider:
        return f"{model} ({provider})"
    return PROFILE_LABELS.get(profile, "Qwen3 4B (local)")


class ChatWindow(Gtk.ApplicationWindow):
    def __init__(
        self,
        app: Gtk.Application,
        conversations: ConversationController,
        settings: SettingsController,
    ) -> None:
        super().__init__(application=app, title="Agentic Chat")
        apply_braise()
        self.add_css_class("chat-window")
        self.set_default_size(1280, 800)
        self._pending_fit = True
        self.set_size_request(640, 480)
        self.conversations = conversations
        self.settings = settings
        self._busy = False
        self._stopping = False
        self._queues: dict[str, deque[str]] = {}
        self._send_done = False
        self._send_token = 0
        self._send_cid = ""
        self._pending: dict[str, str] | None = None
        self._allow_external = False
        self._capture: CaptureJob | None = None
        self._saved_geometry: tuple[int, int, int, int] | None = None
        self.connect("close-request", self._on_close)
        self.connect("map", self._on_map)
        self.connect("realize", self._on_realize)
        self._painted = False
        self._loaded = False
        self._centered = False
        self._center_tries = 0
        self._refreshing = False
        self._refresh_again = False
        self._polling = False
        self._rendering_sidebar = False
        self._compact: bool | None = None
        self._user_collapsed = False
        self._journal_wanted = False
        self._journal_hidden = False

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        header = Gtk.HeaderBar()
        header.add_css_class("chat-headerbar")
        header.set_show_title_buttons(True)
        title = Gtk.Label(label="Agentic Chat")
        title.add_css_class("title")
        header.set_title_widget(title)
        # La HeaderBar est la barre de titre. xfwm4 ne doit pas en dessiner une seconde.
        self.set_titlebar(header)
        self._root = root
        placeholder = Gtk.Label(label="Chargement d’Agentic Chat…")
        placeholder.add_css_class("muted")
        root.append(placeholder)
        self._placeholder = placeholder
        self.set_child(root)
        self._built = False
        # Le premier rendu reste le placeholder. L'interface complète attend after-paint.

    def do_size_allocate(self, width: int, height: int, baseline: int) -> None:
        Gtk.ApplicationWindow.do_size_allocate(self, width, height, baseline)
        if self._built:
            self._apply_breakpoint(self._is_compact(width))
            self._sync_journal_layout(width)
            self._lock_sidebar_width()

    def _finish_build(self) -> bool:
        if self._built:
            return False
        if self._placeholder.get_parent() is self._root:
            self._root.remove(self._placeholder)
        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        body.set_vexpand(True)
        body.set_hexpand(True)
        self.sidebar_slot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.sidebar_slot.set_hexpand(False)
        self.sidebar_slot.set_size_request(SIDEBAR_OPEN, -1)
        center = self._build_center()
        self.journal_revealer = Gtk.Revealer()
        self.journal_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_LEFT)
        self.journal_revealer.set_transition_duration(REVEAL_MS)
        self.journal_revealer.set_child(self._build_journal_panel())
        self.journal_revealer.set_reveal_child(False)
        self.paned = FixedEndPaned(JOURNAL_WIDE)
        self.center_overlay = Gtk.Overlay()
        self.center_overlay.set_child(center)
        self.center_overlay.set_hexpand(True)
        self.center_overlay.set_vexpand(True)
        self.paned.set_start_child(self.center_overlay)
        self.paned.set_end_child(self.journal_revealer)
        self.paned.set_hexpand(True)
        self.paned.set_vexpand(True)
        self.shell = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.shell.set_start_child(self.sidebar_slot)
        self.shell.set_end_child(self.paned)
        self.shell.set_resize_start_child(False)
        self.shell.set_shrink_start_child(False)
        self.shell.set_resize_end_child(True)
        self.shell.set_shrink_end_child(True)
        self.shell.set_position(SIDEBAR_OPEN)
        self.shell.set_hexpand(True)
        self.shell.set_vexpand(True)
        body.append(self.shell)
        self.journal_badge = Gtk.Button()
        self.journal_badge.add_css_class("journal-badge")
        self.journal_badge_label = Gtk.Label(label="Journal (0)")
        self.journal_badge.set_child(self.journal_badge_label)
        self.journal_badge.set_halign(Gtk.Align.END)
        self.journal_badge.set_valign(Gtk.Align.START)
        self.journal_badge.set_margin_top(8)
        self.journal_badge.set_margin_end(12)
        self.journal_badge.set_visible(False)
        self.journal_badge.connect("clicked", self._on_journal_badge)
        self.center_overlay.add_overlay(self.journal_badge)
        self._root.append(body)
        self._built = True
        width = self.get_width() or 1280
        self._apply_breakpoint(self._is_compact(width))
        self._sync_journal_layout(width)
        self._lock_sidebar_width()
        self._sync_composer_actions()
        from .trace import trace

        trace("construction différée terminée")
        return False

    def _clear_slot(self, box: Gtk.Box) -> None:
        child = box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

    def _apply_breakpoint(self, compact: bool) -> None:
        collapsed = compact or self._user_collapsed
        if compact == self._compact and self.sidebar_slot.get_first_child() is not None:
            current_rail = self.sidebar_slot.get_first_child().has_css_class("chat-sidebar-rail")
            if current_rail == collapsed:
                return
        self._compact = compact
        self._clear_slot(self.sidebar_slot)
        if collapsed:
            self.sidebar_slot.append(self._build_sidebar_rail())
        else:
            self.sidebar_slot.append(self._build_sidebar_open())
        self._render_sidebar()
        self._refresh_model_label()

    def _lock_sidebar_width(self) -> None:
        if not hasattr(self, "shell"):
            return
        width = self.get_width() or 1280
        target = SIDEBAR_RAIL if self._is_compact(width) or self._user_collapsed else SIDEBAR_OPEN
        self.sidebar_slot.set_size_request(target, -1)
        if self.shell.get_position() != target:
            self.shell.set_position(target)

    def _is_compact(self, width: int) -> bool:
        # Large dès que le contenu tient : 260 + 480 + 312 = 1052.
        return width < (SIDEBAR_OPEN + THREAD_MIN + JOURNAL_WIDE)

    def _journal_width(self) -> int:
        width = self.get_width() or 1280
        return JOURNAL_NARROW if self._is_compact(width) else JOURNAL_WIDE

    def _sync_journal_layout(self, width: int) -> None:
        if not self._built:
            return
        journal_w = JOURNAL_NARROW if self._is_compact(width) else JOURNAL_WIDE
        self.paned.set_end_width(journal_w)
        self.journal_pane.set_size_request(journal_w, -1)
        collapsed = self._is_compact(width) or self._user_collapsed
        sidebar_w = SIDEBAR_RAIL if collapsed else SIDEBAR_OPEN
        fits = (width - sidebar_w - journal_w) >= THREAD_MIN
        show = self._journal_wanted and fits and not self._journal_hidden
        self.journal_revealer.set_reveal_child(show)
        self.journal_revealer.set_visible(show)
        count = len(self.conversations.actions) + len(self.conversations.approvals)
        self.journal_badge_label.set_text(f"Journal ({count})")
        self.journal_badge.set_visible(self._journal_wanted and not show)
        self.journal_count.set_text(f"({count})")

    def _on_journal_badge(self, *_args: object) -> None:
        self._journal_hidden = False
        self._sync_journal_layout(self.get_width() or 1280)

    def _hide_journal(self, *_args: object) -> None:
        self._journal_hidden = True
        self._sync_journal_layout(self.get_width() or 1280)

    def _toggle_sidebar(self, *_args: object) -> None:
        self._user_collapsed = not self._user_collapsed
        width = self.get_width() or 1280
        self._compact = None
        self._apply_breakpoint(self._is_compact(width))
        self._sync_journal_layout(width)

    def _build_sidebar_open(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.add_css_class("chat-sidebar")
        box.set_size_request(SIDEBAR_OPEN, -1)
        box.set_hexpand(False)
        box.set_halign(Gtk.Align.START)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        new_btn = Gtk.Button()
        new_btn.add_css_class("new-chat-btn")
        new_btn.set_hexpand(True)
        new_btn.set_halign(Gtk.Align.FILL)
        new_label = Gtk.Label(label="Nouvelle conversation", xalign=0)
        new_label.set_ellipsize(0)
        new_label.set_wrap(False)
        new_btn.set_child(new_label)
        new_btn.connect("clicked", self._on_new)
        new_btn.set_tooltip_text("Nouvelle conversation (Ctrl+N)")
        top.append(new_btn)
        collapse = icon_button("sidebar-collapse-left", "Replier la barre latérale (Ctrl+Maj+S)")
        collapse.add_css_class("sidebar-plain-btn")
        collapse.connect("clicked", self._toggle_sidebar)
        top.append(collapse)
        box.append(top)
        scroll = Gtk.ScrolledWindow()
        scroll.add_css_class("sidebar-scroll")
        scroll.set_vexpand(True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.sidebar_groups = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        scroll.set_child(self.sidebar_groups)
        box.append(scroll)
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        footer.add_css_class("sidebar-footer")
        profile_btn = Gtk.Button()
        profile_btn.add_css_class("sidebar-footer-btn")
        profile_btn.set_hexpand(True)
        profile_btn.connect("clicked", self._on_profile_clicked)
        self.profile_btn = profile_btn
        profile_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        profile_row.append(icon_image("user-identity", 18))
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.profile_name = Gtk.Label(label=self._account_name(), xalign=0)
        self.profile_name.add_css_class("profile-name")
        self.profile_meta = Gtk.Label(label="Profil · local", xalign=0)
        self.profile_meta.add_css_class("profile-meta")
        texts.append(self.profile_name)
        texts.append(self.profile_meta)
        profile_row.append(texts)
        profile_btn.set_child(profile_row)
        footer.append(profile_btn)
        settings_btn = icon_button("configure", "Réglages")
        settings_btn.add_css_class("sidebar-plain-btn")
        settings_btn.connect("clicked", self._on_settings)
        footer.append(settings_btn)
        box.append(footer)
        return box

    def _build_sidebar_rail(self) -> Gtk.Widget:
        rail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        rail.add_css_class("chat-sidebar-rail")
        rail.set_size_request(SIDEBAR_RAIL, -1)
        expand = icon_button("sidebar-expand-left", "Déplier la barre latérale (Ctrl+Maj+S)")
        expand.connect("clicked", self._toggle_sidebar)
        rail.append(expand)
        new_btn = icon_button("document-edit", "Nouvelle conversation (Ctrl+N)")
        new_btn.connect("clicked", self._on_new)
        rail.append(new_btn)
        spacer = Gtk.Box()
        spacer.set_vexpand(True)
        rail.append(spacer)
        profile = icon_button("user-identity", "Profil")
        profile.connect("clicked", self._on_settings)
        rail.append(profile)
        settings_btn = icon_button("configure", "Réglages")
        settings_btn.add_css_class("sidebar-plain-btn")
        settings_btn.connect("clicked", self._on_settings)
        rail.append(settings_btn)
        self.sidebar_groups = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        return rail

    def _build_center(self) -> Gtk.Widget:
        pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        pane.add_css_class("main-pane")
        pane.set_hexpand(True)
        pane.set_vexpand(True)
        pane.append(self._build_computer_banner())
        self.error_banner = Gtk.Label(label="", xalign=0)
        self.error_banner.add_css_class("error-banner")
        self.error_banner.set_wrap(True)
        self.error_banner.set_visible(False)
        self.error_banner.set_margin_start(16)
        self.error_banner.set_margin_end(16)
        self.error_banner.set_margin_top(8)
        pane.append(self.error_banner)
        self.settings_from_error = Gtk.Button(label="Ouvrir les réglages")
        self.settings_from_error.set_visible(False)
        self.settings_from_error.connect("clicked", self._on_settings)
        pane.append(self.settings_from_error)
        self.thread_stack = Gtk.Stack()
        self.thread_stack.set_vexpand(True)
        self.thread_stack.add_named(self._build_empty_state(), "empty")
        self.thread_stack.add_named(self._build_thread_scroll(), "thread")
        pane.append(self.thread_stack)
        pane.append(self._build_composer())
        GLib.timeout_add(500, self._poll_computer)
        return pane

    def _build_computer_banner(self) -> Gtk.Widget:
        banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        banner.add_css_class("computer-banner")
        dot = Gtk.Box()
        dot.add_css_class("banner-dot")
        dot.set_valign(Gtk.Align.CENTER)
        banner.append(dot)
        banner.append(icon_image("video-display", 16))
        title = Gtk.Label(label="Contrôle de l’écran actif", xalign=0)
        title.add_css_class("banner-title")
        banner.append(title)
        meta = Gtk.Label(label="Autonomie : Assisté · Échap pour arrêter", xalign=0)
        meta.add_css_class("banner-meta")
        meta.set_hexpand(True)
        meta.set_ellipsize(3)
        banner.append(meta)
        self.cu_banner = banner
        self.cu_meta = meta
        stop = Gtk.Button(label="Arrêter")
        stop.add_css_class("banner-stop-btn")
        stop.connect("clicked", self._on_computer_stop)
        self.stop_btn = stop
        banner.append(stop)
        banner.set_visible(False)
        return banner

    def _build_empty_state(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.add_css_class("empty-state")
        box.set_valign(Gtk.Align.CENTER)
        box.set_vexpand(False)
        logo = logo_picture(44, 18)
        logo.set_halign(Gtk.Align.CENTER)
        logo.set_valign(Gtk.Align.CENTER)
        logo.set_hexpand(False)
        logo.set_vexpand(False)
        logo.set_margin_bottom(4)
        box.append(logo)
        title = Gtk.Label(label="Agentic Chat")
        title.add_css_class("empty-title")
        title.set_margin_bottom(4)
        box.append(title)
        sub = Gtk.Label(label="Questions, documents Docs et Sheets, actions sur l’écran.")
        sub.add_css_class("empty-subtitle")
        sub.set_margin_bottom(12)
        box.append(sub)
        chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        chips.set_halign(Gtk.Align.CENTER)
        for icon, label, handler in (
            ("x-office-document", "Résumer un document Docs", self._suggest_docs),
            ("x-office-spreadsheet", "Vérifier un tableau Sheets", self._suggest_sheets),
            ("video-display", "Agir sur l’écran", self._on_computer_start),
        ):
            btn = Gtk.Button()
            btn.add_css_class("suggestion-chip")
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.append(icon_image(icon, 16))
            text = Gtk.Label(label=label, xalign=0)
            row.append(text)
            btn.set_child(row)
            btn.connect("clicked", handler)
            chips.append(btn)
        box.append(chips)
        clamp = MaxWidthBox(box)
        clamp.set_vexpand(True)
        return clamp

    def _suggest_docs(self, *_args: object) -> None:
        self.input.get_buffer().set_text("Résume le document Docs ouvert.")
        self.input.grab_focus()

    def _suggest_sheets(self, *_args: object) -> None:
        self.input.get_buffer().set_text("Vérifie le tableau Sheets ouvert.")
        self.input.grab_focus()

    def _build_thread_scroll(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        scroll.add_css_class("thread-scroll")
        scroll.set_vexpand(True)
        scroll.set_hexpand(True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.thread_scroll = scroll
        self.thread_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.thread_box.add_css_class("thread-column")
        scroll.set_child(MaxWidthBox(self.thread_box))
        scroll.get_vadjustment().connect("notify::upper", self._on_thread_upper)
        return scroll

    def _build_composer(self) -> Gtk.Widget:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        outer.add_css_class("composer-outer")
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        outer.append(MaxWidthBox(inner))
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.add_css_class("composer-card")
        self.composer_card = card
        inner.append(card)
        self.attach_label = Gtk.Label(label="", xalign=0)
        self.attach_label.add_css_class("muted")
        self.attach_label.set_visible(False)
        card.append(self.attach_label)
        overlay = Gtk.Overlay()
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_propagate_natural_height(True)
        scroll.set_max_content_height(176)
        scroll.set_min_content_height(28)
        scroll.set_min_content_width(48)
        scroll.set_propagate_natural_width(False)
        overlay.set_hexpand(True)
        self.input = Gtk.TextView()
        self.input.add_css_class("composer-input")
        self.input.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.input.update_property([Gtk.AccessibleProperty.LABEL], ["Message"])
        scroll.set_child(self.input)
        overlay.set_child(scroll)
        self.input_hint = Gtk.Label(label="Message", xalign=0)
        self.input_hint.add_css_class("composer-placeholder")
        self.input_hint.set_halign(Gtk.Align.START)
        self.input_hint.set_valign(Gtk.Align.START)
        self.input_hint.set_margin_start(6)
        self.input_hint.set_margin_top(4)
        self.input_hint.set_can_target(False)
        overlay.add_overlay(self.input_hint)
        self.input.get_buffer().connect("changed", self._on_input_changed)
        card.append(overlay)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_input_key)
        self.input.add_controller(keys)
        window_keys = Gtk.EventControllerKey()
        window_keys.connect("key-pressed", self._on_window_key)
        self.add_controller(window_keys)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        toolbar.add_css_class("composer-toolbar")
        self.plus_btn = Gtk.MenuButton()
        self.plus_btn.add_css_class("plus-btn")
        self.plus_btn.set_child(icon_image("list-add", 16))
        self.plus_btn.set_tooltip_text("Ajouter une pièce jointe ou une action")
        self.plus_btn.update_property(
            [Gtk.AccessibleProperty.LABEL],
            ["Ajouter une pièce jointe ou une action"],
        )
        self.plus_btn.set_direction(Gtk.ArrowType.UP)
        pop = Gtk.Popover()
        pop.add_css_class("plus-popover")
        pop.set_has_arrow(True)
        pop.set_position(Gtk.PositionType.TOP)
        # Le popover s'ouvre au-dessus du composeur, sans couvrir la dernière ligne.
        pop.set_offset(0, -8)
        pop.connect("show", self._on_plus_popover)
        pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        for icon, text, handler in (
            ("mail-attachment", "Joindre un fichier", self._on_attach),
            ("camera-photo", "Capturer l’écran", self._on_screenshot),
            ("video-display", "Agir sur l’écran", self._on_computer_start),
        ):
            item = Gtk.Button()
            item.add_css_class("popover-item")
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.append(icon_image(icon, 16))
            row.append(Gtk.Label(label=text, xalign=0))
            item.set_child(row)
            item.connect("clicked", self._plus_action, handler)
            pop_box.append(item)
        pop.set_child(pop_box)
        self.plus_btn.set_popover(pop)
        self.plus_popover = pop
        toolbar.append(self.plus_btn)

        self.model_btn = Gtk.Button()
        self.model_btn.add_css_class("compact-select")
        self.model_label = Gtk.Label(label="Qwen3 4B (local)")
        model_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        model_row.append(self.model_label)
        model_row.append(icon_image("pan-down", 12))
        self.model_btn.set_child(model_row)
        self.model_btn.connect("clicked", self._on_settings)
        toolbar.append(self.model_btn)

        self.autonomy_combo = Gtk.DropDown.new_from_strings(
            [AUTONOMY_LABELS[level] for level in AUTONOMY_LEVELS]
        )
        self.autonomy_combo.set_selected(AUTONOMY_LEVELS.index("assiste"))
        self.autonomy_combo.connect("notify::selected", self._on_autonomy)
        self.autonomy_combo.set_visible(False)
        self.autonomy_combo.add_css_class("compact-select")
        toolbar.append(self.autonomy_combo)
        self.autonomy_btn = Gtk.MenuButton()
        self.autonomy_btn.add_css_class("compact-select")
        self.autonomy_label = Gtk.Label(label="Autonomie : Assisté")
        auto_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        auto_row.append(self.autonomy_label)
        auto_row.append(icon_image("pan-down", 12))
        self.autonomy_btn.set_child(auto_row)
        auto_pop = Gtk.Popover()
        auto_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        for index, level in enumerate(AUTONOMY_LEVELS):
            item = Gtk.Button(label=AUTONOMY_LABELS[level])
            item.add_css_class("popover-item")
            item.connect("clicked", self._choose_autonomy, index)
            auto_box.append(item)
        auto_pop.set_child(auto_box)
        self.autonomy_btn.set_popover(auto_pop)
        toolbar.append(self.autonomy_btn)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        toolbar.append(spacer)
        self.send_btn = Gtk.Button()
        self.send_btn.add_css_class("send-btn")
        self.send_btn.set_child(icon_image("go-up", 16))
        self.send_btn.set_tooltip_text("Envoyer (Entrée)")
        self.send_btn.update_property([Gtk.AccessibleProperty.LABEL], ["Envoyer"])
        self.send_btn.connect("clicked", self._on_send)
        toolbar.append(self.send_btn)
        self.send_stop = Gtk.Button()
        self.send_stop.add_css_class("stop-btn")
        self.send_stop.set_child(icon_image("media-playback-stop", 16))
        self.send_stop.set_tooltip_text("Arrêter la génération (Échap)")
        self.send_stop.update_property([Gtk.AccessibleProperty.LABEL], ["Arrêter"])
        self.send_stop.set_sensitive(False)
        self.send_stop.set_visible(False)
        self.send_stop.connect("clicked", self._on_send_stop)
        toolbar.append(self.send_stop)
        card.append(toolbar)
        disc = Gtk.Label(label="Agentic Chat peut se tromper. Vérifiez les actions importantes.")
        disc.add_css_class("composer-disclaimer")
        inner.append(disc)
        self.shot_btn = self.plus_btn
        return outer

    def _composer_height(self) -> int:
        outer = getattr(self, "composer_card", None)
        if outer is None:
            return 96
        height = outer.get_height()
        parent = outer.get_parent()
        if parent is not None and parent.get_height() > height:
            height = parent.get_height()
        return max(height, 72)

    def _reserve_composer_space(self) -> None:
        if hasattr(self, "thread_box"):
            self.thread_box.set_margin_bottom(self._composer_height())

    def _scroll_thread_end(self) -> bool:
        if not hasattr(self, "thread_scroll"):
            return False
        adj = self.thread_scroll.get_vadjustment()
        adj.set_value(max(0.0, adj.get_upper() - adj.get_page_size()))
        return False

    def _on_thread_upper(self, *_args: object) -> None:
        # L'allocation arrive après le rendu. On recolle le fil en bas.
        self._scroll_thread_end()

    def _schedule_thread_end(self) -> None:
        ui_invoke(self._scroll_thread_end)
        GLib.idle_add(self._scroll_thread_end)

    def _on_plus_popover(self, _pop: Gtk.Popover) -> None:
        self._reserve_composer_space()
        self._schedule_thread_end()

    def _plus_action(self, _btn: Gtk.Button, handler) -> None:
        self.plus_popover.popdown()
        handler()

    def _choose_autonomy(self, _btn: Gtk.Button, index: int) -> None:
        self.autonomy_combo.set_selected(index)
        self.autonomy_label.set_text("Autonomie : " + AUTONOMY_LABELS[AUTONOMY_LEVELS[index]].split(" (")[0])
        popover = self.autonomy_btn.get_popover()
        if popover is not None:
            popover.popdown()

    def _sync_composer_actions(self) -> None:
        # Pendant l’arrêt, Envoyer reste utilisable pour la file, et Arrêter reste visible.
        self.send_stop.set_visible(self._busy or self._stopping)
        self.send_stop.set_sensitive(self._busy and not self._stopping)
        self.send_btn.set_visible((not self._busy) or self._stopping)
        if (not self._busy) or self._stopping:
            empty = True
            if hasattr(self, "input"):
                empty = self.input.get_buffer().get_char_count() == 0
            attached = bool(getattr(self.conversations, "attachments", None))
            self.send_btn.set_sensitive((not empty) or attached)

    def _on_input_changed(self, buf: Gtk.TextBuffer) -> None:
        self.input_hint.set_visible(buf.get_char_count() == 0)
        self._sync_composer_actions()

    def _build_journal_panel(self) -> Gtk.Widget:
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        panel.add_css_class("journal-pane")
        panel.set_size_request(JOURNAL_WIDE, -1)
        self.journal_pane = panel
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.add_css_class("journal-header")
        title = Gtk.Label(label="Journal d’actions", xalign=0)
        title.add_css_class("journal-title")
        header.append(title)
        self.journal_count = Gtk.Label(label="(0)")
        self.journal_count.add_css_class("journal-count")
        header.append(self.journal_count)
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        header.append(spacer)
        hide = icon_button("sidebar-collapse-right", "Masquer le journal")
        hide.connect("clicked", self._hide_journal)
        header.append(hide)
        panel.append(header)
        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.journal_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        scroll.set_child(self.journal_box)
        self.journal_scroll = scroll
        panel.append(scroll)
        return panel


    def show_error(self, message: str, code: str = "") -> None:
        self.error_banner.set_text(message)
        self.error_banner.set_visible(bool(message))
        self.settings_from_error.set_visible(code == "hote")

    def refresh_all(self) -> bool:
        if self._refreshing:
            self._refresh_again = True
            return False
        self._refreshing = True
        self._refresh_again = False

        def worker() -> None:
            error = ""
            try:
                self.conversations.refresh()
                if self.conversations.current_id:
                    self.conversations.open(self.conversations.current_id)
                else:
                    self.conversations.refresh_journal()
            except ChatError as exc:
                error = exc.message
            try:
                self.settings.refresh()
            except ChatError:
                pass
            ui_invoke(self._apply_refresh, error)

        threading.Thread(target=worker, daemon=True).start()
        return False

    def _apply_refresh(self, error: str) -> bool:
        self._refreshing = False
        if error:
            self.show_error(error)
        self._render_sidebar()
        self._render_thread()
        self._render_journal()
        self._render_computer()
        self._refresh_model_label()
        if not self._loaded:
            self._loaded = True
            from .trace import trace

            trace("fin du premier chargement")
        if self._refresh_again:
            self._refresh_again = False
            self.refresh_all()
        return False

    def _refresh_model_label(self) -> None:
        if not hasattr(self, "model_label"):
            return
        label = active_model_label(self.settings.catalog, self.settings.profile)
        self.model_label.set_text(label)
        mode = {"api": "API", "local": "local", "hybrid": "hybride"}.get(
            self.settings.profile, self.settings.profile
        )
        if hasattr(self, "profile_name") and self.profile_name.get_parent() is not None:
            self.profile_name.set_ellipsize(3)
            self.profile_name.set_hexpand(False)
            self.profile_name.set_text(self._account_name())
        if hasattr(self, "profile_meta") and self.profile_meta.get_parent() is not None:
            self.profile_meta.set_ellipsize(3)
            self.profile_meta.set_hexpand(False)
            self.profile_meta.set_text(f"Profil · {mode}")

    def _date_group(self, stamp: object) -> str:
        try:
            value = float(stamp)
        except (TypeError, ValueError):
            return "Aujourd’hui"
        moment = datetime.fromtimestamp(value)
        today = datetime.now().date()
        day = moment.date()
        if day == today:
            return "Aujourd’hui"
        if (today - day).days == 1:
            return "Hier"
        if (today - day).days < 7:
            return "7 derniers jours"
        return "Plus ancien"

    def _render_sidebar(self) -> None:
        if not hasattr(self, "sidebar_groups"):
            return
        self._rendering_sidebar = True
        self._clear_box(self.sidebar_groups)
        groups: dict[str, list[dict[str, Any]]] = {}
        for conv in self.conversations.conversations:
            groups.setdefault(self._date_group(conv.get("updated") or conv.get("created")), []).append(conv)
        order = ["Aujourd’hui", "Hier", "7 derniers jours", "Plus ancien", "Conversations"]
        for name in order:
            items = groups.get(name) or []
            if not items:
                continue
            label = Gtk.Label(label=name, xalign=0)
            label.add_css_class("sidebar-group-label")
            self.sidebar_groups.append(label)
            listing = Gtk.ListBox()
            listing.add_css_class("sidebar-list")
            listing.set_selection_mode(Gtk.SelectionMode.SINGLE)
            listing.connect("row-selected", self._on_select)
            listing.connect("row-activated", self._on_select)
            for conv in items:
                row = Gtk.ListBoxRow()
                row.conversation_id = conv["id"]  # type: ignore[attr-defined]
                title = Gtk.Label(label=str(conv.get("title") or "Conversation"), xalign=0)
                title.add_css_class("conv-title")
                title.set_ellipsize(3)
                title.set_hexpand(True)
                line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
                line.append(title)
                hover = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
                hover.add_css_class("conv-actions")
                hover.set_visible(False)
                rename = icon_button("document-edit", "Renommer", size=14)
                delete = icon_button("edit-delete", "Supprimer", size=14)
                rename.add_css_class("conv-action-btn")
                delete.add_css_class("conv-action-btn")
                cid = str(conv["id"])
                rename.connect("clicked", self._on_rename_id, cid)
                delete.connect("clicked", self._on_delete_id, cid)
                hover.append(rename)
                hover.append(delete)
                if not self.conversations.conversations:
                    hover.set_visible(False)
                    rename.set_sensitive(False)
                    delete.set_sensitive(False)
                line.append(hover)
                row.set_child(line)
                motion = Gtk.EventControllerMotion()
                motion.connect("enter", self._on_row_enter, hover)
                motion.connect("leave", self._on_row_leave, hover)
                row.add_controller(motion)
                menu = Gtk.GestureClick()
                menu.set_button(3)
                menu.connect("pressed", self._on_row_menu, cid)
                row.add_controller(menu)
                listing.append(row)
                if conv["id"] == self.conversations.current_id:
                    listing.select_row(row)
            self.sidebar_groups.append(listing)
        self._rendering_sidebar = False

    def _clear_box(self, box: Gtk.Box) -> None:
        child = box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

    def _render_thread(self) -> None:
        if not hasattr(self, "thread_box"):
            return
        self._clear_box(self.thread_box)
        shown = list(self.conversations.messages)
        if self._pending is not None:
            shown.append(self._pending)
        cid = self.conversations.current_id or ""
        for queued in self._queue_for(cid):
            shown.append({"role": "user", "content": queued, "queued": "1"})
        if not shown:
            self.thread_stack.set_visible_child_name("empty")
            return
        self.thread_stack.set_visible_child_name("thread")
        for message in shown:
            role = str(message.get("role") or "")
            content = str(message.get("content") or "")
            if role == "user":
                self.thread_box.append(self._user_message(content, bool(message.get("queued"))))
            else:
                self.thread_box.append(self._assistant_message(content))
        self._reserve_composer_space()
        self._schedule_thread_end()

    def _user_message(self, text: str, queued: bool) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        row.set_hexpand(True)
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        row.append(spacer)
        bubble = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        bubble.add_css_class("user-bubble")
        if queued:
            who = Gtk.Label(label="Vous — En file d’attente", xalign=0)
            who.add_css_class("muted")
            bubble.append(who)
        label = Gtk.Label(label=text, xalign=0)
        label.add_css_class("user-text")
        label.set_wrap(True)
        label.set_max_width_chars(56)
        label.set_selectable(True)
        bubble.append(label)
        row.append(bubble)
        return row

    def _assistant_message(self, content: str) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.add_css_class("assistant-row")
        row.set_hexpand(True)
        avatar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        avatar.add_css_class("assistant-avatar")
        avatar.set_size_request(32, 18)
        avatar.set_hexpand(False)
        avatar.set_halign(Gtk.Align.START)
        avatar.set_valign(Gtk.Align.START)
        avatar.set_overflow(Gtk.Overflow.HIDDEN)
        logo = logo_picture(22, 9)
        logo.set_halign(Gtk.Align.CENTER)
        logo.set_valign(Gtk.Align.START)
        avatar.append(logo)
        row.append(avatar)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        body.add_css_class("assistant-body")
        body.set_hexpand(True)
        for block in split_blocks(content):
            if block["type"] == "code":
                body.append(self._code_widget(block.get("language") or "", block["text"]))
            else:
                body.append(self._prose_widget(block["text"]))
        if self._busy and not self._stopping:
            state = Gtk.Label(label="Génération en cours…", xalign=0)
            state.add_css_class("streaming-indicator")
            body.append(state)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        actions.add_css_class("msg-actions")
        copy_btn = Gtk.Button()
        copy_btn.add_css_class("msg-action-btn")
        copy_btn.set_child(icon_image("edit-copy", 14))
        copy_btn.set_tooltip_text("Copier")
        copy_btn.update_property([Gtk.AccessibleProperty.LABEL], ["Copier"])
        copy_btn.connect("clicked", lambda *_: self._copy(content))
        regen = Gtk.Button()
        regen.add_css_class("msg-action-btn")
        regen.set_child(icon_image("view-refresh", 14))
        regen.set_tooltip_text("Régénérer")
        regen.update_property([Gtk.AccessibleProperty.LABEL], ["Régénérer"])
        regen.connect("clicked", self._on_regenerate)
        actions.append(copy_btn)
        actions.append(regen)
        body.append(actions)
        row.append(body)
        return row

    def _prose_widget(self, text: str) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        for raw in text.splitlines() or [""]:
            line = raw.rstrip()
            if line.startswith("### "):
                label = Gtk.Label(label=line[4:], xalign=0)
                label.add_css_class("md-h3")
                label.set_wrap(True)
                box.append(label)
            elif line.startswith("## "):
                label = Gtk.Label(label=line[3:], xalign=0)
                label.add_css_class("md-h2")
                label.set_wrap(True)
                box.append(label)
            elif line.startswith("- ") or line.startswith("* "):
                item = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
                item.set_margin_start(8)
                bullet = Gtk.Label(label="•", xalign=0.5)
                bullet.add_css_class("md-bullet")
                bullet.set_size_request(20, -1)
                bullet.set_valign(Gtk.Align.BASELINE)
                content = Gtk.Label(label=line[2:], xalign=0)
                content.add_css_class("md-li")
                content.set_wrap(True)
                content.set_hexpand(True)
                content.set_valign(Gtk.Align.BASELINE)
                item.set_baseline_position(Gtk.BaselinePosition.CENTER)
                item.append(bullet)
                item.append(content)
                box.append(item)
            elif line:
                label = _label(line, "md-p")
                box.append(label)
        return box

    def _on_regenerate(self, *_args: object) -> None:
        if self._busy or self._stopping:
            return
        prompt = ""
        for message in reversed(self.conversations.messages):
            if str(message.get("role") or "") == "user":
                prompt = str(message.get("content") or "")
                break
        if prompt:
            self._begin_send(prompt, clear_input=False)

    def _code_widget(self, language: str, text: str) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.add_css_class("code-block")
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        head.add_css_class("code-header")
        caption = Gtk.Label(label=language or "code", xalign=0)
        caption.add_css_class("code-lang")
        caption.set_hexpand(True)
        copy_btn = Gtk.Button()
        copy_btn.add_css_class("code-copy-btn")
        copy_btn.set_child(icon_image("edit-copy", 14))
        copy_btn.set_tooltip_text("Copier")
        copy_btn.update_property([Gtk.AccessibleProperty.LABEL], ["Copier"])
        copy_btn.connect("clicked", lambda *_: self._copy(text))
        head.append(caption)
        head.append(copy_btn)
        box.append(head)
        body = Gtk.Label(label=text, xalign=0)
        body.add_css_class("code-content")
        body.set_selectable(True)
        body.set_wrap(False)
        box.append(body)
        return box

    def _copy(self, text: str) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        clipboard = display.get_clipboard()
        clipboard.set(text)

    def _render_journal(self) -> None:
        if not hasattr(self, "journal_box"):
            return
        self._clear_box(self.journal_box)
        for action in self.conversations.actions:
            self.journal_box.append(self._journal_entry(action))
        for approval in self.conversations.approvals:
            self.journal_box.append(self._approval_card(approval))
        names = ", ".join(item.get("name") or "fichier" for item in self.conversations.attachments)
        self.attach_label.set_text(f"Pièces jointes : {names}" if names else "")
        self.attach_label.set_visible(bool(names))
        computer = self.conversations.computer or {}
        self._journal_wanted = bool(
            computer.get("running")
            or computer.get("indicator")
            or self.conversations.actions
            or self.conversations.approvals
        )
        if not self._journal_wanted:
            self._journal_hidden = False
        self._sync_journal_layout(self.get_width() or 1280)
        self._render_computer()

    def _journal_entry(self, action: dict[str, Any]) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.add_css_class("journal-entry")
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        raw = str(action.get("status") or "")
        head.append(icon_image(self._journal_icon(raw), 14))
        title = Gtk.Label(label=str(action.get("label") or "Action"), xalign=0)
        title.add_css_class("journal-entry-title")
        title.set_wrap(True)
        title.set_hexpand(True)
        head.append(title)
        stamp = self._journal_time(action.get("created"))
        if stamp:
            clock = Gtk.Label(label=stamp, xalign=1)
            clock.add_css_class("journal-time")
            head.append(clock)
        card.append(head)
        status = self._journal_status(raw)
        badge = Gtk.Label(label=status, xalign=0)
        if raw == "done":
            badge.add_css_class("status-badge-ok")
        elif raw == "running":
            badge.add_css_class("status-badge-running")
        elif raw in {"error", "cancelled", "canceled", "stopped", "denied", "blocked"}:
            badge.add_css_class("status-badge-muted")
        else:
            badge.add_css_class("status-badge-warn")
        card.append(badge)
        return card

    def _journal_icon(self, status: str) -> str:
        if status == "done":
            return "emblem-ok"
        if status == "running":
            return "content-loading"
        if status in {"pending", "Validation demandée", "en attente"}:
            return "dialog-warning"
        if status in {"error", "denied", "blocked"}:
            return "dialog-error"
        return "dialog-information"

    def _journal_time(self, stamp: object) -> str:
        try:
            return datetime.fromtimestamp(float(stamp)).strftime("%H:%M")
        except (TypeError, ValueError, OSError):
            return ""

    def _journal_status(self, status: object) -> str:
        labels = {
            "cancelled": "Annulé",
            "canceled": "Annulé",
            "stopped": "Annulé",
            "error": "Erreur",
            "running": "En cours",
            "pending": "En attente",
            "Validation demandée": "En attente",
            "done": "Terminé",
            "denied": "Refusé",
            "blocked": "Bloqué",
        }
        raw = str(status or "")
        return labels.get(raw, "État inconnu")

    def _render_computer(self) -> None:
        status = self.conversations.computer or {}
        active = bool(status.get("running") or status.get("indicator"))
        self.cu_banner.set_visible(active)
        self.stop_btn.set_sensitive(active)
        self.stop_btn.set_visible(True)
        if active:
            self.add_css_class("cu-active")
        else:
            self.remove_css_class("cu-active")

    def _poll_computer(self) -> bool:
        if self._polling or self._refreshing:
            return True
        self._polling = True

        def worker() -> None:
            try:
                self.conversations.refresh_computer()
                if self.conversations.current_id:
                    self.conversations.refresh_journal()
            except Exception:
                pass
            ui_invoke(self._apply_poll)

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _apply_poll(self) -> bool:
        self._polling = False
        self._render_computer()
        if self.conversations.computer.get("running") or self.conversations.approvals:
            self._render_journal()
        return False

    def _on_autonomy(self, combo: Gtk.DropDown, _pspec: object) -> None:
        index = int(combo.get_selected())
        if index < 0 or index >= len(AUTONOMY_LEVELS):
            return
        try:
            self.conversations.set_autonomy(AUTONOMY_LEVELS[index])
            self.show_error("")
        except ChatError as exc:
            self.show_error(exc.message)

    def _on_computer_start(self, *_args: object) -> None:
        text = self._input_text()
        try:
            self.conversations.start_computer(text)
            self.show_error("")
        except ChatError as exc:
            self.show_error(exc.message)
        self._render_journal()
        self._render_computer()

    def _on_computer_stop(self, *_args: object) -> None:
        try:
            self.conversations.stop_computer()
            self.show_error("")
        except ChatError as exc:
            self.show_error(exc.message)
        self._render_journal()
        self._render_computer()

    def _approval_card(self, approval: dict[str, Any]) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("approval-card")
        waiting = Gtk.Label(label="En attente", xalign=0)
        waiting.add_css_class("status-badge-warn")
        card.append(waiting)
        card.append(_label("Validation requise"))
        card.append(_label(str(approval.get("action") or "Action sensible")))
        card.append(_label(str(approval.get("detail") or ""), "muted"))
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        allow = Gtk.Button(label="Autoriser")
        deny = Gtk.Button(label="Refuser")
        pid = str(approval.get("id") or "")
        allow.connect("clicked", lambda *_: self._decide(pid, True))
        deny.connect("clicked", lambda *_: self._decide(pid, False))
        row.append(allow)
        row.append(deny)
        card.append(row)
        return card

    def _decide(self, pid: str, allow: bool) -> None:
        try:
            self.conversations.decide(pid, allow)
            self.show_error("")
        except ChatError as exc:
            self.show_error(exc.message)
        self._render_journal()

    def _account_name(self) -> str:
        try:
            import pwd

            info = pwd.getpwuid(os.getuid())
            gecos = (info.pw_gecos or "").split(",")[0].strip()
            if gecos:
                return gecos
            if info.pw_name:
                return info.pw_name
        except Exception:
            pass
        return os.environ.get("USER") or "Compte"

    def _on_select(self, _list: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is None or self._rendering_sidebar:
            return
        cid = getattr(row, "conversation_id", None)
        if not cid:
            return
        if cid == (self.conversations.current_id or ""):
            return
        if self._busy:
            self.show_error("Un envoi est en cours. Arrêtez-le avant de changer de conversation.")
            return

        def worker() -> None:
            error = ""
            try:
                self.conversations.open(str(cid))
            except ChatError as exc:
                error = exc.message
            ui_invoke(self._after_open, error)

        threading.Thread(target=worker, daemon=True).start()

    def _after_open(self, error: str) -> bool:
        if error:
            self.show_error(error)
        else:
            self._clear_status()
        self._render_thread()
        self._render_journal()
        return False

    def _on_new(self, *_args: object) -> None:
        if self._busy:
            self.show_error("Un envoi est en cours. Arrêtez-le avant de changer de conversation.")
            return
        try:
            self.conversations.create()
            self.show_error("")
        except ChatError as exc:
            self.show_error(exc.message)
        self.refresh_all()

    def _prompt_text(self, title: str, value: str, callback) -> None:
        dialog = Gtk.Dialog(transient_for=self, title=title, modal=True)
        entry = Gtk.Entry()
        entry.set_text(value)
        dialog.get_content_area().append(entry)
        dialog.add_button("Annuler", Gtk.ResponseType.CANCEL)
        dialog.add_button("Enregistrer", Gtk.ResponseType.OK)

        def on_response(_dialog: Gtk.Dialog, response: int) -> None:
            if response == Gtk.ResponseType.OK:
                callback(entry.get_text())
            dialog.destroy()

        dialog.connect("response", on_response)
        dialog.present()

    def _on_row_enter(self, _motion: Gtk.EventControllerMotion, _x: float, _y: float, hover: Gtk.Widget) -> None:
        hover.set_visible(True)

    def _on_row_leave(self, _motion: Gtk.EventControllerMotion, hover: Gtk.Widget) -> None:
        hover.set_visible(False)

    def _on_row_menu(self, _gesture: Gtk.GestureClick, _n: int, _x: float, _y: float, cid: str) -> None:
        menu = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        rename = Gtk.Button(label="Renommer")
        delete = Gtk.Button(label="Supprimer")
        rename.connect("clicked", lambda *_: (menu.popdown(), self._on_rename_id(None, cid)))
        delete.connect("clicked", lambda *_: (menu.popdown(), self._on_delete_id(None, cid)))
        box.append(rename)
        box.append(delete)
        menu.set_child(box)
        menu.set_parent(self)
        menu.popup()

    def _on_rename_id(self, _btn: object, cid: str) -> None:
        self._on_rename(cid)

    def _on_delete_id(self, _btn: object, cid: str) -> None:
        self._on_delete(cid)

    def _on_rename(self, cid: object = None) -> None:
        if not isinstance(cid, str) or not cid:
            cid = self.conversations.current_id
        if not cid:
            self.show_error("Sélectionnez une conversation à renommer.")
            return
        current = ""
        for conv in self.conversations.conversations:
            if conv["id"] == cid:
                current = str(conv.get("title") or "")
        def apply(title: str) -> None:
            try:
                self.conversations.rename(cid, title)
                self.show_error("")
            except ChatError as exc:
                self.show_error(exc.message)
            self.refresh_all()
        self._prompt_text("Renommer la conversation", current, apply)

    def _on_delete(self, cid: object = None) -> None:
        if not isinstance(cid, str) or not cid:
            cid = self.conversations.current_id
        if not cid:
            self.show_error("Sélectionnez une conversation à supprimer.")
            return
        dialog = Gtk.Dialog(transient_for=self, title="Supprimer la conversation ?", modal=True)
        body = Gtk.Label(label="Cette action retire le fil et ses messages.", xalign=0)
        body.set_wrap(True)
        dialog.get_content_area().append(body)
        dialog.add_button("Annuler", Gtk.ResponseType.CANCEL)
        dialog.add_button("Supprimer", Gtk.ResponseType.OK)

        def on_response(_dialog: Gtk.Dialog, response: int) -> None:
            dialog.destroy()
            if response != Gtk.ResponseType.OK:
                return
            try:
                self.conversations.delete(cid)
                self.show_error("")
            except ChatError as exc:
                self.show_error(exc.message)
            self.refresh_all()

        dialog.connect("response", on_response)
        dialog.present()

    def _input_text(self) -> str:
        buf = self.input.get_buffer()
        start, end = buf.get_bounds()
        return buf.get_text(start, end, True)

    def _on_input_key(
        self,
        _controller: Gtk.EventControllerKey,
        keyval: int,
        _keycode: int,
        state: Gdk.ModifierType,
    ) -> bool:
        if keyval in (Gdk.KEY_a, Gdk.KEY_A) and state & Gdk.ModifierType.CONTROL_MASK:
            buf = self.input.get_buffer()
            start, end = buf.get_bounds()
            buf.select_range(start, end)
            return True
        if keyval not in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            return False
        if state & Gdk.ModifierType.SHIFT_MASK:
            return False
        self._on_send()
        return True

    def _on_window_key(
        self,
        _controller: Gtk.EventControllerKey,
        keyval: int,
        _keycode: int,
        _state: Gdk.ModifierType,
    ) -> bool:
        if keyval == Gdk.KEY_Escape and self._capture is not None:
            self._capture.cancel()
            return True
        if keyval == Gdk.KEY_Escape and (self._busy or self._stopping):
            self._on_send_stop()
            return True
        if keyval == Gdk.KEY_Escape and (self.conversations.computer or {}).get("running"):
            self._on_computer_stop()
            return True
        control = bool(_state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(_state & Gdk.ModifierType.SHIFT_MASK)
        if control and not shift and keyval in (Gdk.KEY_n, Gdk.KEY_N):
            self._on_new()
            return True
        if control and shift and keyval in (Gdk.KEY_s, Gdk.KEY_S):
            self._toggle_sidebar()
            return True
        return False

    def _queue_for(self, cid: str) -> deque[str]:
        return self._queues.setdefault(cid, deque())

    def _queued_waiting(self) -> bool:
        return any(queue for queue in self._queues.values())

    def _queue_banner(self) -> str:
        waiting = (
            "Message mis en file d’attente. Il partira quand le modèle aura libéré le créneau."
        )
        if self._stopping:
            return "Arrêt en cours, le modèle termine le bloc en cours… " + waiting
        return waiting

    def _show_queue_banner(self) -> None:
        if self._queued_waiting():
            self.show_error(self._queue_banner())

    def _clear_status(self) -> None:
        if self._queued_waiting():
            self._show_queue_banner()
        else:
            self.show_error("")

    def _next_queued_cid(self, preferred: str = "") -> str:
        if preferred and self._queues.get(preferred):
            return preferred
        for cid, queue in self._queues.items():
            if queue:
                return cid
        return ""

    def _drain_queue(self, preferred: str = "") -> None:
        cid = self._next_queued_cid(preferred)
        if cid and not self._busy and not self._stopping:
            ui_invoke(self._send_queued, cid)

    def _on_send(self, *_args: object) -> None:
        if self._busy or self._stopping:
            queued = self._input_text().strip()
            if queued:
                cid = self.conversations.current_id or ""
                self._queue_for(cid).append(queued)
                self.input.get_buffer().set_text("")
                self._render_thread()
                self._show_queue_banner()
            else:
                self.show_error("Un envoi est déjà en cours.")
            return
        self._begin_send(self._input_text(), clear_input=True)

    def _begin_send(self, text: str, clear_input: bool, conversation_id: str = "") -> None:
        if self._capture is not None:
            self.show_error("La capture d’écran est encore en cours.")
            return
        target = conversation_id or (self.conversations.current_id or "")
        foreign = bool(conversation_id) and conversation_id != (self.conversations.current_id or "")
        if not text.strip() and (foreign or not self.conversations.attachments):
            self.show_error("Écrivez un message ou joignez un fichier.")
            return
        self._busy = True
        self._send_done = False
        self._send_cid = target
        self._send_token += 1
        token = self._send_token
        self.send_btn.set_sensitive(False)
        self.send_stop.set_sensitive(True)
        self._sync_composer_actions()
        pending = text.strip()
        if not foreign and self.conversations.attachments:
            names = ", ".join(item.get("name") or "fichier" for item in self.conversations.attachments)
            pending = (pending + "\n" if pending else "") + "Pièce jointe : " + names
        # Affichage temporaire seulement. Ce texte n'entre pas dans l'historique envoyé.
        if foreign:
            self._pending = None
        else:
            self._pending = {"role": "user", "content": pending or "Pièce jointe", "pending": "1"}
        self._render_thread()
        self._sent_text = text
        if clear_input:
            self.input.get_buffer().set_text("")
        self.show_error("Génération…")

        def worker() -> None:
            error = ""
            try:
                self.conversations.send(text, conversation_id=target or None)
            except ChatError as exc:
                if exc.code == "repli_externe":
                    ui_invoke(self._confirm_external, exc.message, text, token)
                    return
                error = exc.message
                self._send_error_code = exc.code
            except Exception as exc:  # noqa: BLE001
                print(f"agentic-chat: envoi impossible ({exc})", file=sys.stderr)
                error = "L’envoi a échoué. Réessayez."
            self._send_done = True
            ui_invoke(self._after_send, error, token)

        threading.Thread(target=worker, daemon=True).start()

    def _on_send_stop(self, *_args: object) -> None:
        if not self._busy or getattr(self, "_send_done", False):
            return
        self.conversations.cancel_send()
        self._stopping = True
        self._pending = None
        self.send_stop.set_sensitive(False)
        # Envoyer reste utilisable pour mettre le prochain message en file.
        self.send_btn.set_sensitive(True)
        self._sync_composer_actions()
        self.send_stop.set_visible(True)
        self.show_error("Arrêt en cours, le modèle termine le bloc en cours…")
        cid = self.conversations.current_id
        if cid:
            def worker() -> None:
                try:
                    self.conversations.open(cid)
                except ChatError:
                    pass
                ui_invoke(self._after_stop_open)

            threading.Thread(target=worker, daemon=True).start()
        else:
            self._render_thread()
            self.refresh_all()

    def _after_stop_open(self) -> bool:
        self._render_thread()
        self.refresh_all()
        return False

    def _confirm_external(self, message: str, text: str, token: int) -> bool:
        if token != self._send_token:
            return False
        dialog = Gtk.Dialog(transient_for=self, title="Envoyer le fichier à un service externe ?", modal=True)
        body = Gtk.Label(label=message, xalign=0)
        body.set_wrap(True)
        dialog.get_content_area().append(body)
        dialog.add_button("Annuler", Gtk.ResponseType.CANCEL)
        dialog.add_button("Autoriser", Gtk.ResponseType.OK)

        def chosen(_dialog: Gtk.Dialog, response: int) -> None:
            dialog.destroy()
            if response != Gtk.ResponseType.OK:
                self._after_send("Envoi annulé. Le fichier n’a pas été transmis.", token)
                return

            def worker() -> None:
                error = ""
                try:
                    self.conversations.send(text, allow_external_fallback=True)
                except ChatError as exc:
                    error = exc.message
                except Exception as exc:  # noqa: BLE001
                    print(f"agentic-chat: envoi impossible ({exc})", file=sys.stderr)
                    error = "L’envoi a échoué. Réessayez."
                ui_invoke(self._after_send, error, token)

            threading.Thread(target=worker, daemon=True).start()

        dialog.connect("response", chosen)
        dialog.present()
        return False

    def _after_send(self, error: str, token: int) -> bool:
        if token != self._send_token:
            return False
        self._busy = False
        self._pending = None
        self.send_btn.set_sensitive(True)
        self.send_stop.set_sensitive(False)
        self._sync_composer_actions()
        stopped = self._stopping
        if stopped:
            # La fermeture du flux ne libère pas encore le slot.
            self._busy = False
            self._stopping = True
            self.send_btn.set_sensitive(True)
            self.send_stop.set_sensitive(False)
            if self._queued_waiting():
                self._show_queue_banner()
            else:
                self.show_error("Arrêt en cours, le modèle termine le bloc en cours…")
            self._wait_for_slot(token)
            return False
        self._stopping = False
        if not error:
            self._drop_capture()
        self.refresh_all()
        if stopped:
            self.show_error("Envoi arrêté.")
        elif error:
            failed = getattr(self, "_sent_text", "")
            current = self._input_text()
            if failed and failed.strip() and failed.strip() not in current:
                restored = failed if not current.strip() else failed.rstrip() + "\n" + current
                self.input.get_buffer().set_text(restored)
            self.show_error(error, getattr(self, "_send_error_code", ""))
            self._send_error_code = ""
        elif (
            not error
            and self._send_cid
            and self._send_cid == (self.conversations.current_id or "")
            and not self.conversations.messages
            and not self._queued_waiting()
        ):
            self.show_error("Le message n’a pas été enregistré. Réessayez.")
        elif not error and getattr(self, "_keep_error_banner", False) and getattr(self, "_kept_banner", ""):
            self.show_error(self._kept_banner)
        elif not error and not getattr(self, "_keep_error_banner", False):
            self._clear_status()
        self._keep_error_banner = False
        self._kept_banner = ""
        # La file appartient à la conversation d'origine, même si une autre
        # conversation est affichée. La bannière reste jusqu'au départ.
        if self._queued_waiting() and not error:
            self._show_queue_banner()
        self._drain_queue(self._send_cid)
        return False

    def _wait_for_slot(self, token: int) -> None:
        def worker() -> None:
            started = time.monotonic()
            warned = False
            while True:
                free = False
                try:
                    status = self.conversations.client.status()
                    busy = status.get("local_slot_busy")
                    unknown = bool(status.get("local_slot_unknown"))
                    # Sans modèle local suivi, l'arrêt est fini dès que la requête l'est.
                    # Pour le modèle local, inconnu n'est jamais libre.
                    if busy is None and not unknown:
                        free = True
                    else:
                        free = busy is False and not unknown
                except Exception:
                    free = False
                if free:
                    break
                elapsed = time.monotonic() - started
                if elapsed >= 120 and not warned:
                    warned = True
                    warning = (
                        "Le modèle met plus de temps que prévu à s’arrêter. Votre message partira dès qu’il sera libre."
                    )
                    if self._queued_waiting():
                        warning = warning + " " + self._queue_banner()
                    ui_invoke(self.show_error, warning)
                # /metrics attend la fin de l'ubatch. Une sonde toutes les 2 s
                # évite de couper la lecture pendant que llama travaille.
                time.sleep(2.0)
            ui_invoke(self._finish_stop, token)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_stop(self, token: int) -> bool:
        if token != self._send_token:
            return False
        self._stopping = False
        self._busy = False
        self._sync_composer_actions()
        if self._queued_waiting():
            self._show_queue_banner()
        else:
            self.show_error("Envoi arrêté.")
        self.refresh_all()
        self._drain_queue(self._send_cid)
        return False

    def _send_queued(self, cid: str) -> bool:
        queue = self._queue_for(cid)
        if not queue or self._busy or self._stopping:
            return False
        text = queue.popleft()
        if self._queued_waiting():
            self._show_queue_banner()
        visible = self.error_banner.get_visible()
        previous = self.error_banner.get_text()
        queue_text = "file d’attente" in (previous or "")
        self._keep_error_banner = bool(
            visible and previous and previous != "Génération…" and not queue_text
        )
        self._kept_banner = previous if self._keep_error_banner else ""
        self._begin_send(text, clear_input=False, conversation_id=cid)
        return False

    def _c_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["LC_ALL"] = "C"
        env["LANGUAGE"] = ""
        return env

    def _on_realize(self, *_args: object) -> None:
        clock = self.get_frame_clock()
        if clock is not None:
            clock.connect("after-paint", self._on_after_paint)
        self._watch_monitor()
        # xprop et le dock attendent le premier rendu.

    def _on_after_paint(self, *_args: object) -> None:
        if self._painted:
            return
        self._painted = True
        from .trace import trace

        trace("premier frame-clock after-paint")
        if not self._built:
            ui_invoke(self._finish_build_then_load)
        elif not self._loaded:
            ui_invoke(self.refresh_all)
        if not self._centered:
            self._centered = True
            ui_invoke(self._center_on_workarea)

    def _on_map(self, *_args: object) -> None:
        if self._centered or self._painted:
            return
        # Le centrage attend le premier after-paint, pour ne pas
        # retarder le dessin avec xprop et xdotool.
        return

    def _watch_monitor(self) -> None:
        if getattr(self, "_monitor_watch", False):
            return
        display = self.get_display()
        if display is None:
            return
        self._monitor_watch = True
        monitors = display.get_monitors()
        monitors.connect("items-changed", self._on_monitor_changed)
        if monitors.get_n_items() > 0:
            monitor = monitors.get_item(0)
            monitor.connect("notify::geometry", self._on_monitor_changed)
            monitor.connect("notify::scale-factor", self._on_monitor_changed)

    def _on_monitor_changed(self, *_args: object) -> None:
        self._centered = False
        self._center_tries = 0
        self._fit_to_workarea()
        ui_invoke(self._center_on_workarea)

    def _finish_build_then_load(self) -> bool:
        self._finish_build()
        self._fit_to_workarea()
        if not self._loaded:
            ui_invoke(self.refresh_all)
        return False

    def _dock_bottom_margin(self) -> int:
        """Marge basse si le dock est masqué automatiquement ou superposé."""
        try:
            import subprocess

            behavior = subprocess.run(
                ["xfconf-query", "-c", "xfce4-panel", "-p", "/panels/panel-2/autohide-behavior"],
                check=False,
                capture_output=True,
                text=True,
                timeout=1,
                env=self._c_env(),
            )
            mode = (behavior.stdout or "").strip()
            size = subprocess.run(
                ["xfconf-query", "-c", "xfce4-panel", "-p", "/panels/panel-2/size"],
                check=False,
                capture_output=True,
                text=True,
                timeout=1,
                env=self._c_env(),
            )
            raw = (size.stdout or "").strip()
            dock = int(raw) if raw.isdigit() else 48
            if mode in {"1", "2"}:
                return max(dock, 36)
            # Si la zone de travail a encore la hauteur de l'écran, le dock recouvre le composeur.
            work = self._work_area()
            screen = self._screen_area()
            if work is not None and screen is not None and work[3] >= screen[3] - 2:
                return max(dock, 36)
            return 0
        except Exception:  # noqa: BLE001
            return 0

    def _usable_area(self) -> tuple[int, int, int, int] | None:
        area = self._work_area() or self._screen_area()
        if area is None:
            return None
        x, y, width, height = area
        margin = self._dock_bottom_margin()
        if margin and height > margin + 240:
            height -= margin
        return x, y, width, height

    def _request_size(self, width: int, height: int) -> None:
        """Une taille demandée après l'ouverture reste dans la zone de travail."""
        area = self._usable_area()
        if area is not None:
            width = min(width, max(320, area[2]))
            height = min(height, max(240, area[3]))
        self.set_default_size(width, height)

    def _fit_to_workarea(self) -> None:
        area = self._usable_area()
        if area is not None:
            self._cached_work = area
        if area is None:
            return
        _x, _y, width, height = area
        # La fenêtre doit tenir dans la zone de travail, même sous 640×480.
        # Une fenêtre qui tient déjà n'est pas rabotée de 16 px.
        cur_w = self.get_width() or 1280
        cur_h = self.get_height() or 800
        max_w = max(320, width)
        max_h = max(240, height)
        if cur_w <= max_w and cur_h <= max_h and not self.is_maximized():
            self._request_size(min(cur_w, max_w), min(cur_h, max_h))
            return
        self.set_size_request(min(640, max_w), min(480, max_h))
        cur_w = self.get_width() or 1100
        cur_h = self.get_height() or 720
        target_w = min(cur_w, max_w)
        target_h = min(cur_h, max_h)
        if cur_h < 120:
            target_h = min(720, max_h)
        if target_w != cur_w or target_h != cur_h or cur_w > max_w or cur_h > max_h:
            self._request_size(target_w, target_h)

    def _work_area(self) -> tuple[int, int, int, int] | None:
        try:
            import subprocess

            proc = subprocess.run(
                ["xprop", "-root", "_NET_WORKAREA"],
                check=False,
                capture_output=True,
                text=True,
                timeout=1,
                env=self._c_env(),
            )
            nums = [
                int(part)
                for part in (proc.stdout or "").replace(",", " ").split()
                if part.lstrip("-").isdigit()
            ]
            if len(nums) >= 4 and nums[2] > 0 and nums[3] > 0:
                return nums[0], nums[1], nums[2], nums[3]
        except Exception:  # noqa: BLE001
            return None
        return None

    def _screen_area(self) -> tuple[int, int, int, int] | None:
        try:
            display = self.get_display()
            # GTK4 n'a pas get_primary_monitor. Le premier moniteur sert de secours.
            monitor = None
            if display is not None and display.get_monitors().get_n_items() > 0:
                monitor = display.get_monitors().get_item(0)
            if monitor is None:
                return None
            geo = monitor.get_geometry()
            return int(geo.x), int(geo.y), int(geo.width), int(geo.height)
        except Exception:  # noqa: BLE001
            return None

    def _center_on_workarea(self) -> bool:
        """Centre la fenêtre sur la zone de travail, hors barre du haut."""
        if getattr(self, "_center_busy", False):
            return False
        if self._center_tries >= 5:
            return False
        self._center_tries += 1
        wid = self._chat_window_id()
        if not wid:
            if self._center_tries < 5:
                GLib.timeout_add(150, self._center_on_workarea)
            return False
        fallback = self._screen_area()
        width_hint = self.get_width() or 0
        height_hint = self.get_height() or 0
        env = self._c_env()
        self._center_busy = True

        def worker() -> None:
            import subprocess

            retry = False
            try:
                area = subprocess.run(
                    ["xprop", "-root", "_NET_WORKAREA"],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=2,
                    env=env,
                )
                nums = [
                    int(part)
                    for part in (area.stdout or "").replace(",", " ").split()
                    if part.lstrip("-").isdigit()
                ]
                if len(nums) < 4:
                    if fallback is None:
                        ui_invoke(self._center_finished, False)
                        return
                    nums = list(fallback)
                wa_x, wa_y, wa_w, wa_h = nums[0], nums[1], nums[2], nums[3]
                geo = subprocess.run(
                    ["xdotool", "getwindowgeometry", "--shell", wid],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=2,
                    env=env,
                )
                placed: dict[str, str] = {}
                for line in (geo.stdout or "").splitlines():
                    if "=" in line:
                        key, value = line.split("=", 1)
                        placed[key] = value
                width = int(placed.get("WIDTH") or width_hint or 0)
                height = int(placed.get("HEIGHT") or height_hint or 0)
                if width < 2 or height < 2:
                    retry = self._center_tries < 5
                    ui_invoke(self._center_finished, retry)
                    return
                frame = subprocess.run(
                    ["xprop", "-id", wid, "_NET_FRAME_EXTENTS"],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=2,
                    env=env,
                )
                left = right = top = bottom = 0
                if "=" in (frame.stdout or ""):
                    extents = [
                        int(part)
                        for part in frame.stdout.split("=", 1)[1].replace(",", " ").split()
                        if part.strip().lstrip("-").isdigit()
                    ]
                    if len(extents) == 4:
                        left, right, top, bottom = extents
                outer_w = width + left + right
                outer_h = height + top + bottom
                x = int(wa_x + max(0, (wa_w - outer_w) // 2))
                y = int(wa_y + max(0, (wa_h - outer_h) // 2))
                subprocess.run(
                    ["xdotool", "windowmove", wid, str(x), str(y)],
                    check=False,
                    timeout=2,
                    env=env,
                )
            except Exception as exc:  # noqa: BLE001
                print(f"agentic-chat: centrage impossible ({exc})", file=sys.stderr)
            ui_invoke(self._center_finished, False)

        threading.Thread(target=worker, daemon=True).start()
        return False

    def _center_finished(self, retry: bool) -> bool:
        self._center_busy = False
        if retry:
            GLib.timeout_add(150, self._center_on_workarea)
        return False

    def _window_geometry(self) -> tuple[int, int, int, int] | None:
        try:
            import subprocess

            wid = self._chat_window_id()
            if not wid:
                return None
            proc = subprocess.run(
                ["xdotool", "getwindowgeometry", "--shell", wid],
                check=False,
                capture_output=True,
                text=True,
                timeout=1,
                env=self._c_env(),
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        values: dict[str, int] = {}
        for line in (proc.stdout or "").splitlines():
            key, _, raw = line.partition("=")
            if key in {"X", "Y", "WIDTH", "HEIGHT"} and raw.lstrip("-").isdigit():
                values[key] = int(raw)
        if len(values) != 4:
            width = self.get_width()
            height = self.get_height()
            if width > 0 and height > 0:
                return (0, 0, width, height)
            return None
        return (values["X"], values["Y"], values["WIDTH"], values["HEIGHT"])

    def _chat_window_id(self) -> str:
        try:
            surface = self.get_surface()
            if surface is not None:
                gi.require_version("GdkX11", "4.0")
                from gi.repository import GdkX11

                if isinstance(surface, GdkX11.X11Surface):
                    self._chat_xid = str(int(surface.get_xid()))
                    return self._chat_xid
        except Exception:
            pass
        return getattr(self, "_chat_xid", "")

    def _restore_geometry(self) -> None:
        geometry = self._saved_geometry
        self._saved_geometry = None
        if geometry is None:
            return
        x, y, width, height = geometry
        area = self._usable_area()
        if area is not None:
            width = min(width, area[2])
            height = min(height, area[3])
        if width > 0 and height > 0:
            self._request_size(width, height)
        if x == 0 and y == 0:
            return

        def place() -> bool:
            try:
                import subprocess

                wid = self._chat_window_id()
                if wid:
                    subprocess.run(
                        ["xdotool", "windowmove", wid, str(x), str(y), "windowsize", wid, str(width), str(height)],
                        check=False,
                        timeout=1,
                        env=self._c_env(),
                    )
            except (OSError, subprocess.TimeoutExpired):
                pass
            return False

        ui_invoke(place)

    def _drop_capture(self) -> None:
        capture = getattr(self, "_capture_path", None)
        if isinstance(capture, Path) and capture.is_file() and not capture.is_symlink():
            capture.unlink()
        self._capture_path = None

    def _on_close(self, *_args: object) -> bool:
        self._drop_capture()
        folder = getattr(self, "_capture_dir", None)
        if isinstance(folder, Path) and folder.is_dir() and not folder.is_symlink():
            for item in folder.glob("capture-*.png"):
                if item.is_file() and not item.is_symlink():
                    item.unlink()
        return False

    def _on_attach(self, *_args: object) -> None:
        dialog = Gtk.FileDialog(title="Joindre un fichier")
        dialog.open(self, None, self._attach_done)

    def _attach_done(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            file = dialog.open_finish(result)
        except GLib.Error:
            return
        path = file.get_path() if file is not None else None
        if not path:
            self.show_error("Impossible de lire le fichier choisi.")
            return

        def worker() -> None:
            error = ""
            try:
                self.conversations.attach_path(Path(path))
            except ChatError as exc:
                error = exc.message
            except Exception as exc:  # noqa: BLE001
                print(f"agentic-chat: pièce jointe illisible ({exc})", file=sys.stderr)
                error = "La pièce jointe n’a pas pu être lue."
            ui_invoke(self._after_attach, error)

        threading.Thread(target=worker, daemon=True).start()

    def _after_attach(self, error: str) -> bool:
        if error:
            self.show_error(error)
        else:
            self.show_error("")
        self._render_journal()
        self._sync_composer_actions()
        return False

    def _on_screenshot(self, *_args: object) -> None:
        if self._capture is not None:
            self._capture.cancel()
            return
        runtime = os.environ.get("XDG_RUNTIME_DIR") or ""
        if not runtime or not Path(runtime).is_dir():
            self.show_error("La capture d’écran a échoué. Le dossier d’exécution est absent.")
            return
        folder = Path(runtime) / "agentic-chat" / f"captures-{os.getpid()}"
        previous_umask = os.umask(0o077)
        try:
            folder.parent.mkdir(mode=0o700, exist_ok=True)
            if folder.parent.is_symlink() or folder.is_symlink():
                self.show_error("La capture d’écran a échoué. Le dossier de capture est refusé.")
                return
            if folder.parent.stat().st_uid != os.getuid():
                self.show_error("La capture d’écran a échoué. Le dossier de capture est refusé.")
                return
            folder.mkdir(mode=0o700, exist_ok=True)
            os.chmod(folder, 0o700)
            self._capture_dir = folder
            self._cleanup_old_captures(folder)
            dest = folder / f"capture-{os.getpid()}-{time.time_ns()}.png"
            fd = os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            os.close(fd)
        finally:
            os.umask(previous_umask)
        self._capture_path = dest
        job = CaptureJob(dest)
        self._capture = job
        self.shot_btn.set_label("Annuler")
        self.show_error("Capture de tout l’écran en cours.")
        self._chat_xid = ""
        self._chat_window_id()
        self._saved_geometry = self._window_geometry()
        self.hide()

        def worker() -> None:
            error = ""
            path: Path | None = None
            try:
                path = job.run()
            except ChatError as exc:
                error = exc.message
            except Exception as exc:  # noqa: BLE001
                print(f"agentic-chat: capture impossible ({exc})", file=sys.stderr)
                error = "La capture d’écran a échoué."
            ui_invoke(self._after_capture, path, error)

        threading.Thread(target=worker, daemon=True).start()

    def _after_capture(self, path: Path | None, error: str) -> bool:
        self._capture = None
        self.shot_btn.set_label("Capture")
        self.present()
        self._restore_geometry()
        try:
            if error:
                self.show_error(error)
                return False
            if path is None:
                self.show_error("La capture d’écran a échoué.")
                return False
            try:
                self.conversations.attach_path(path)
                self.show_error("")
            except ChatError as exc:
                self.show_error(exc.message)
            self._render_journal()
            return False
        finally:
            self._drop_capture()

    def _cleanup_old_captures(self, folder: Path) -> None:
        parent = folder.parent
        if not parent.is_dir() or parent.is_symlink():
            return
        for item in parent.glob("captures-*"):
            if item == folder or item.is_symlink() or not item.is_dir():
                continue
            for shot in item.glob("capture-*.png"):
                if shot.is_file() and not shot.is_symlink():
                    shot.unlink()
            try:
                item.rmdir()
            except OSError:
                pass

    def _on_profile_clicked(self, button: Gtk.Button) -> None:
        button.add_css_class("selected")
        self._on_settings()

    def _on_settings(self, *_args: object) -> None:
        win = SettingsWindow(self, self.settings)
        win.present()

    def toggle_visible(self) -> None:
        if self.is_visible():
            self.hide()
        else:
            self.present()
