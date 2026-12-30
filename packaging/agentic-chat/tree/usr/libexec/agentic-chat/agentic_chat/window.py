# Fenêtre principale d'Agentic Chat. GNU GPL v3.
"""Barre latérale, fil, journal, validations et compositeur."""

from __future__ import annotations

import os
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from .ui_idle import ui_invoke

from .capture import CaptureJob
from .controllers import AUTONOMY_LABELS, AUTONOMY_LEVELS, ConversationController, SettingsController
from .errors import ChatError
from .markdown import split_blocks
from .settings import SettingsWindow


def _label(text: str, css: str | None = None, wrap: bool = True) -> Gtk.Label:
    widget = Gtk.Label(label=text, xalign=0)
    widget.set_wrap(wrap)
    widget.set_selectable(True)
    if css:
        widget.add_css_class(css)
    return widget


class ChatWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application, conversations: ConversationController, settings: SettingsController) -> None:
        super().__init__(application=app, title="Agentic Chat")
        self.set_default_size(1100, 720)
        # La taille minimale ne doit pas dépasser la zone de travail.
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

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title="Agentic Chat", subtitle="Assistant Agentic OS"))
        new_btn = Gtk.Button(label="Nouvelle conversation")
        new_btn.connect("clicked", self._on_new)
        header.pack_start(new_btn)
        settings_btn = Gtk.Button(label="Réglages")
        settings_btn.connect("clicked", self._on_settings)
        header.pack_end(settings_btn)
        toolbar.add_top_bar(header)
        self._toolbar = toolbar
        # Fenêtre légère d'abord. La barre latérale, le fil et le mode
        # ordinateur sont construits ensuite, pour que le premier affichage
        # n'attende pas tout le CSS et les widgets.
        placeholder = Gtk.Label(label="Chargement d’Agentic Chat…")
        placeholder.add_css_class("muted")
        toolbar.set_content(placeholder)
        self.set_content(toolbar)
        self._built = False
        ui_invoke(self._finish_build)

    def _finish_build(self) -> bool:
        if self._built:
            return False
        split = Adw.OverlaySplitView()
        split.set_sidebar(self._build_sidebar())
        split.set_content(self._build_thread())
        split.set_min_sidebar_width(240)
        split.set_max_sidebar_width(320)
        self._toolbar.set_content(split)
        self._built = True
        from .trace import trace

        trace("construction différée terminée")
        return False

    def _build_sidebar(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.add_css_class("sidebar")
        title = Gtk.Label(label="Conversations", xalign=0)
        title.add_css_class("sidebar-title")
        box.append(title)
        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Rechercher")
        self.search.connect("search-changed", self._on_search)
        box.append(self.search)
        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        self.conv_list = Gtk.ListBox()
        self.conv_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.conv_list.connect("row-selected", self._on_select)
        scroller.set_child(self.conv_list)
        box.append(scroller)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        rename_btn = Gtk.Button(label="Renommer")
        rename_btn.connect("clicked", self._on_rename)
        delete_btn = Gtk.Button(label="Supprimer")
        delete_btn.connect("clicked", self._on_delete)
        actions.append(rename_btn)
        actions.append(delete_btn)
        box.append(actions)
        return box

    def _build_thread(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.add_css_class("thread")
        self.error_banner = Gtk.Label(label="", xalign=0)
        self.error_banner.add_css_class("error-banner")
        self.error_banner.set_wrap(True)
        self.error_banner.set_visible(False)
        box.append(self.error_banner)
        self.settings_from_error = Gtk.Button(label="Ouvrir les réglages")
        self.settings_from_error.set_visible(False)
        self.settings_from_error.connect("clicked", self._on_settings)
        box.append(self.settings_from_error)

        self.cu_banner = Gtk.Label(
            label="Agent en contrôle de l’écran — Ctrl+Alt+Échap pour arrêter",
            xalign=0,
        )
        self.cu_banner.add_css_class("cu-banner")
        self.cu_banner.set_visible(False)
        box.append(self.cu_banner)

        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_hexpand(True)
        self.thread_scroll = scroller
        self.thread_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.thread_box.set_margin_top(12)
        self.thread_box.set_margin_bottom(12)
        self.thread_box.set_margin_start(16)
        self.thread_box.set_margin_end(16)
        scroller.set_child(self.thread_box)
        box.append(scroller)

        self.journal_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.journal_box.add_css_class("journal")
        journal_scroll = Gtk.ScrolledWindow()
        journal_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        journal_scroll.set_min_content_height(72)
        journal_scroll.set_max_content_height(168)
        journal_scroll.set_propagate_natural_height(True)
        journal_scroll.set_vexpand(False)
        journal_scroll.set_hexpand(True)
        journal_scroll.add_css_class("journal-scroll")
        journal_scroll.set_child(self.journal_box)
        self.journal_scroll = journal_scroll
        journal_expander = Gtk.Expander(label="Journal d’actions")
        journal_expander.set_expanded(True)
        journal_expander.set_margin_start(16)
        journal_expander.set_margin_end(16)
        journal_expander.set_margin_bottom(8)
        journal_expander.set_child(journal_scroll)
        self.journal_expander = journal_expander
        box.append(journal_expander)

        composer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        composer.add_css_class("composer")
        self.attach_label = Gtk.Label(label="", xalign=0)
        self.attach_label.add_css_class("muted")
        self.attach_label.set_visible(False)
        composer.append(self.attach_label)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.input = Gtk.TextView()
        self.input.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.input.set_size_request(-1, 72)
        # Pas de marges internes : seul le padding CSS de 8 px place le texte,
        # au même endroit que l'indication « Écrire un message… ».
        self.input.update_property(
            [Gtk.AccessibleProperty.LABEL],
            ["Message"],
        )
        input_scroll = Gtk.ScrolledWindow()
        input_scroll.set_child(self.input)
        input_scroll.set_hexpand(True)
        input_scroll.set_min_content_height(80)
        input_hint = Gtk.Label(label="Écrire un message…", xalign=0)
        input_hint.add_css_class("muted")
        input_hint.set_halign(Gtk.Align.START)
        input_hint.set_valign(Gtk.Align.START)
        input_hint.set_margin_start(9)
        input_hint.set_margin_top(9)
        input_hint.set_can_target(False)
        self.input.get_buffer().connect(
            "changed", lambda buf: input_hint.set_visible(buf.get_char_count() == 0)
        )
        input_overlay = Gtk.Overlay()
        input_overlay.set_child(input_scroll)
        input_overlay.add_overlay(input_hint)
        input_overlay.set_hexpand(True)
        row.append(input_overlay)
        buttons = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        attach_btn = Gtk.Button(label="Joindre")
        attach_btn.connect("clicked", self._on_attach)
        shot_btn = Gtk.Button(label="Capture")
        shot_btn.connect("clicked", self._on_screenshot)
        self.shot_btn = shot_btn
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_input_key)
        self.input.add_controller(keys)
        window_keys = Gtk.EventControllerKey()
        window_keys.connect("key-pressed", self._on_window_key)
        self.add_controller(window_keys)
        send_btn = Gtk.Button(label="Envoyer")
        send_btn.add_css_class("accent")
        send_btn.connect("clicked", self._on_send)
        self.send_btn = send_btn
        send_stop = Gtk.Button(label="Arrêter l’envoi")
        send_stop.add_css_class("deny")
        send_stop.set_sensitive(False)
        send_stop.connect("clicked", self._on_send_stop)
        self.send_stop = send_stop
        buttons.append(attach_btn)
        buttons.append(shot_btn)
        buttons.append(send_btn)
        buttons.append(send_stop)
        row.append(buttons)
        composer.append(row)

        cu_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        cu_label = Gtk.Label(label="Autonomie", xalign=0)
        cu_label.add_css_class("muted")
        self.autonomy_combo = Gtk.DropDown.new_from_strings(
            [AUTONOMY_LABELS[level] for level in AUTONOMY_LEVELS]
        )
        self.autonomy_combo.set_selected(AUTONOMY_LEVELS.index("assiste"))
        self.autonomy_combo.connect("notify::selected", self._on_autonomy)
        act_btn = Gtk.Button(label="Agir sur l’écran")
        act_btn.connect("clicked", self._on_computer_start)
        self.stop_btn = Gtk.Button(label="Arrêter")
        self.stop_btn.add_css_class("deny")
        self.stop_btn.set_sensitive(False)
        stop_btn = self.stop_btn
        stop_btn.connect("clicked", self._on_computer_stop)
        cu_row.append(cu_label)
        cu_row.append(self.autonomy_combo)
        cu_row.append(act_btn)
        cu_row.append(stop_btn)
        composer.append(cu_row)
        box.append(composer)
        GLib.timeout_add(500, self._poll_computer)
        return box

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
        if not self._loaded:
            self._loaded = True
            from .trace import trace

            trace("fin du premier chargement")
        if self._refresh_again:
            self._refresh_again = False
            self.refresh_all()
        return False

    def _render_sidebar(self) -> None:
        self._rendering_sidebar = True
        child = self.conv_list.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.conv_list.remove(child)
            child = nxt
        for conv in self.conversations.conversations:
            row = Gtk.ListBoxRow()
            row.conversation_id = conv["id"]  # type: ignore[attr-defined]
            label = Gtk.Label(label=str(conv.get("title") or "Conversation"), xalign=0)
            label.add_css_class("conversation-title")
            row.set_child(label)
            self.conv_list.append(row)
            if conv["id"] == self.conversations.current_id:
                self.conv_list.select_row(row)
        self._rendering_sidebar = False

    def _clear_box(self, box: Gtk.Box) -> None:
        child = box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

    def _render_thread(self) -> None:
        self._clear_box(self.thread_box)
        shown = list(self.conversations.messages)
        if self._pending is not None:
            shown.append(self._pending)
        cid = self.conversations.current_id or ""
        for queued in self._queue_for(cid):
            shown.append({"role": "user", "content": queued, "queued": "1"})
        if not shown:
            empty = _label("Aucun message. Écrivez pour commencer.", "muted")
            self.thread_box.append(empty)
            return
        for message in shown:
            role = str(message.get("role") or "")
            content = str(message.get("content") or "")
            bubble = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            bubble.add_css_class("bubble-user" if role == "user" else "bubble-assistant")
            who = "Vous" if role == "user" else "Assistant"
            if message.get("queued"):
                who = "Vous — En file d’attente"
            bubble.append(_label(who, "muted", wrap=False))
            for block in split_blocks(content):
                if block["type"] == "code":
                    bubble.append(self._code_widget(block.get("language") or "", block["text"]))
                else:
                    bubble.append(_label(block["text"]))
            self.thread_box.append(bubble)

    def _code_widget(self, language: str, text: str) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.add_css_class("code-block")
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        caption = Gtk.Label(label=language or "code", xalign=0)
        caption.add_css_class("muted")
        caption.set_hexpand(True)
        copy_btn = Gtk.Button(label="Copier")
        copy_btn.connect("clicked", lambda *_: self._copy(text))
        head.append(caption)
        head.append(copy_btn)
        box.append(head)
        body = Gtk.Label(label=text, xalign=0)
        body.set_selectable(True)
        body.set_wrap(True)
        box.append(body)
        return box

    def _copy(self, text: str) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        clipboard = display.get_clipboard()
        clipboard.set(text)

    def _render_journal(self) -> None:
        self._clear_box(self.journal_box)
        if not self.conversations.actions:
            self.journal_box.append(_label("Aucune action en cours.", "muted"))
        for action in self.conversations.actions[:6]:
            line = f"{action.get('label')} — {self._journal_status(action.get('status'))}"
            self.journal_box.append(_label(line, "muted"))
        for approval in self.conversations.approvals:
            self.journal_box.append(self._approval_card(approval))
        names = ", ".join(item.get("name") or "fichier" for item in self.conversations.attachments)
        self.attach_label.set_text(f"Pièces jointes : {names}" if names else "")
        self.attach_label.set_visible(bool(names))
        # Journal masqué tant qu'aucune action ni validation n'est en cours.
        visible = bool(self.conversations.actions or self.conversations.approvals)
        self.journal_box.set_visible(visible)
        if hasattr(self, "journal_scroll"):
            self.journal_scroll.set_visible(True)
        if hasattr(self, "journal_expander"):
            self.journal_expander.set_visible(visible)
        self._render_computer()

    def _journal_status(self, status: object) -> str:
        labels = {
            "cancelled": "Annulé",
            "canceled": "Annulé",
            "stopped": "Annulé",
            "error": "Erreur",
            "running": "En cours",
            "pending": "En cours",
            "done": "Terminé",
        }
        raw = str(status or "")
        return labels.get(raw, raw)

    def _render_computer(self) -> None:
        status = self.conversations.computer or {}
        active = bool(status.get("running") or status.get("indicator"))
        self.cu_banner.set_visible(active)
        self.stop_btn.set_sensitive(active)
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
        card.append(_label("Validation requise"))
        card.append(_label(str(approval.get("action") or "Action sensible")))
        card.append(_label(str(approval.get("detail") or ""), "muted"))
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        card.append(_label("Confirmez dans la fenêtre de validation.", "muted"))
        card.append(row)
        return card

    def _decide(self, pid: str, allow: bool) -> None:
        try:
            self.conversations.decide(pid, allow)
            self.show_error("")
        except ChatError as exc:
            self.show_error(exc.message)
        self._render_journal()

    def _on_search(self, entry: Gtk.SearchEntry) -> None:
        try:
            self.conversations.search(entry.get_text())
            self.show_error("")
        except ChatError as exc:
            self.show_error(exc.message)
        self._render_sidebar()

    def _on_select(self, _list: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is None or self._rendering_sidebar:
            return
        if self._busy:
            self.show_error("Un envoi est en cours. Arrêtez-le avant de changer de conversation.")
            return
        cid = getattr(row, "conversation_id", None)
        if not cid:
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
        dialog = Adw.MessageDialog(transient_for=self, heading=title)
        entry = Gtk.Entry()
        entry.set_text(value)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "Annuler")
        dialog.add_response("ok", "Enregistrer")
        dialog.set_default_response("ok")

        def on_response(_dialog, response: str) -> None:
            if response == "ok":
                callback(entry.get_text())

        dialog.connect("response", on_response)
        dialog.present()

    def _on_rename(self, *_args: object) -> None:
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

    def _on_delete(self, *_args: object) -> None:
        cid = self.conversations.current_id
        if not cid:
            self.show_error("Sélectionnez une conversation à supprimer.")
            return
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Supprimer la conversation ?",
            body="Cette action retire le fil et ses messages.",
        )
        dialog.add_response("cancel", "Annuler")
        dialog.add_response("delete", "Supprimer")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_response(_dialog, response: str) -> None:
            if response != "delete":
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
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Envoyer le fichier à un service externe ?",
            body=message,
        )
        dialog.add_response("cancel", "Annuler")
        dialog.add_response("allow", "Autoriser")
        dialog.set_response_appearance("allow", Adw.ResponseAppearance.SUGGESTED)

        def chosen(_dialog: Adw.MessageDialog, response: str) -> None:
            if response != "allow":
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
        elif not self.conversations.messages and not self._queued_waiting():
            self.show_error("Le message n’a pas été enregistré. Réessayez.")
        elif not error:
            self._clear_status()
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
                    # Une erreur ou un état inconnu ne libère jamais le slot.
                    free = (
                        status.get("local_slot_busy") is False
                        and not status.get("local_slot_unknown")
                    )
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
                time.sleep(2.0 if elapsed >= 120 else 0.2)
            ui_invoke(self._finish_stop, token)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_stop(self, token: int) -> bool:
        if token != self._send_token:
            return False
        self._stopping = False
        self._busy = False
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
        self._fit_to_workarea()

    def _on_after_paint(self, *_args: object) -> None:
        if self._painted:
            return
        self._painted = True
        from .trace import trace

        trace("premier frame-clock after-paint")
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

    def _fit_to_workarea(self) -> None:
        area = self._screen_area()
        if area is None:
            return
        _x, _y, width, height = area
        # La fenêtre doit tenir dans la zone de travail, même sous 640×480.
        max_w = max(320, width - 16)
        max_h = max(240, height - 16)
        self.set_size_request(min(640, max_w), min(480, max_h))
        cur_w = self.get_width() or 1100
        cur_h = self.get_height() or 720
        target_w = min(cur_w, max_w)
        target_h = min(cur_h, max_h)
        if cur_h < 120:
            target_h = min(720, max_h)
        if target_w != cur_w or target_h != cur_h or cur_w > max_w or cur_h > max_h:
            self.set_default_size(target_w, target_h)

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
        if width > 0 and height > 0:
            self.set_default_size(width, height)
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

    def _on_settings(self, *_args: object) -> None:
        win = SettingsWindow(self, self.settings)
        win.present()

    def toggle_visible(self) -> None:
        if self.is_visible():
            self.hide()
        else:
            self.present()
