"""In-app assistant page: chat with OpenCode constrained to Musika tools."""

from __future__ import annotations

import re
import shutil
import subprocess
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, GLib, Gtk

from ..assistant import PROJECT_ROOT, Assistant, find_opencode
from ..widgets.global_search import GlobalSearch
from .common import available_icon

SUGGESTIONS = (
    "What's playing right now?",
    "Play something folky",
    "Make a playlist of ambient tracks",
    "Suggest additions to a playlist",
    "Find covers of an album",
)


def format_markup(text: str) -> str:
    """Very small Markdown subset (bold, inline code) for replies."""
    escaped = GLib.markup_escape_text(text)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped, flags=re.S)
    escaped = re.sub(r"`([^`]+)`", r"<tt>\1</tt>", escaped)
    return escaped


class AssistantPage(Adw.NavigationPage):
    __gtype_name__ = "MusikaAssistantPage"

    def __init__(self, window, library):
        super().__init__(title="Assistant")
        self.win = window
        self.library = library
        self.assistant = Assistant(library.config)
        self._bot_label: Gtk.Label | None = None
        self._bot_box: Gtk.Box | None = None
        self._bot_text = ""
        self._has_messages = False

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(
            Adw.WindowTitle(title="Assistant", subtitle="OpenCode, limited to your music")
        )
        new_button = Gtk.Button(icon_name="document-new-symbolic")
        new_button.add_css_class("flat")
        new_button.set_tooltip_text("New conversation")
        new_button.connect("clicked", lambda _b: self._new_conversation())
        header.pack_end(new_button)

        key_button = Gtk.Button(icon_name="channel-secure-symbolic")
        key_button.add_css_class("flat")
        key_button.set_tooltip_text("AI provider API keys")
        key_button.connect("clicked", lambda _b: self.win.open_providers())
        header.pack_end(key_button)

        self.search_widget = GlobalSearch(window, library)
        header.pack_end(self.search_widget)

        self._models: list[str] = [""]
        self._model_handler = None
        self.model_list = Gtk.StringList.new(["Auto (default)"])
        self.model_dropdown = Gtk.DropDown(model=self.model_list)
        self.model_dropdown.set_tooltip_text("Model used by the assistant")
        self.model_dropdown.set_size_request(200, -1)
        self.model_dropdown.set_sensitive(False)
        if hasattr(self.model_dropdown, "set_enable_search"):
            self.model_dropdown.set_enable_search(True)
        toolbar.add_top_bar(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        self.scrolled = Gtk.ScrolledWindow(vexpand=True)
        self.scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        clamp = Adw.Clamp()
        clamp.set_maximum_size(760)
        clamp.set_tightening_threshold(640)

        self.messages = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.messages.set_margin_top(20)
        self.messages.set_margin_bottom(20)
        self.messages.set_margin_start(20)
        self.messages.set_margin_end(20)

        self.empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.empty.set_valign(Gtk.Align.CENTER)
        self.empty.set_vexpand(True)
        self.empty.set_margin_top(32)
        self.empty.set_margin_bottom(32)

        icon = Gtk.Image(
            icon_name=available_icon(
                "chat-symbolic", "user-available-symbolic", "comment-symbolic"
            ),
            pixel_size=56,
        )
        icon.add_css_class("dim-label")
        icon.set_halign(Gtk.Align.CENTER)
        self.empty.append(icon)

        title = Gtk.Label(label="Ask Musika")
        title.add_css_class("title-1")
        self.empty.append(title)

        subtitle = Gtk.Label(
            label="Play music, build playlists, control playback or change the theme.\n"
            "Answers come from OpenCode running in this project.",
            justify=Gtk.Justification.CENTER,
        )
        subtitle.add_css_class("dim-label")
        subtitle.set_wrap(True)
        self.empty.append(subtitle)

        chips = Gtk.FlowBox()
        chips.set_selection_mode(Gtk.SelectionMode.NONE)
        chips.set_max_children_per_line(2)
        chips.set_min_children_per_line(1)
        chips.set_column_spacing(8)
        chips.set_row_spacing(8)
        chips.set_halign(Gtk.Align.CENTER)
        chips.set_margin_top(8)
        chips.set_margin_start(24)
        chips.set_margin_end(24)
        for suggestion in SUGGESTIONS:
            chip = Gtk.Button(label=suggestion)
            chip.add_css_class("pill")
            chip.connect("clicked", lambda _b, text=suggestion: self._submit(text))
            chips.append(chip)
        self.empty.append(chips)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self.empty, "empty")
        self.stack.add_named(self.messages, "messages")
        self.stack.set_visible_child_name("empty")
        clamp.set_child(self.stack)
        self.scrolled.set_child(clamp)
        content.append(self.scrolled)

        self.status_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.status_box.set_margin_start(20)
        self.status_box.set_margin_end(20)
        self.status_box.set_margin_bottom(4)
        self.status_box.set_visible(False)
        self.spinner = Gtk.Spinner()
        self.status_label = Gtk.Label(label="Thinking…")
        self.status_label.add_css_class("dim-label")
        self.status_label.add_css_class("caption")
        self.status_label.set_xalign(0.0)
        self.status_box.append(self.spinner)
        self.status_box.append(self.status_label)
        content.append(self.status_box)

        model_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        model_row.set_margin_start(20)
        model_row.set_margin_end(20)
        model_row.set_margin_bottom(6)
        model_label = Gtk.Label(label="Model")
        model_label.add_css_class("caption")
        model_label.add_css_class("dim-label")
        model_row.append(model_label)
        self.model_dropdown.set_size_request(300, -1)
        model_row.append(self.model_dropdown)
        content.append(model_row)

        composer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        composer.set_margin_top(6)
        composer.set_margin_bottom(16)
        composer.set_margin_start(20)
        composer.set_margin_end(20)
        self.entry = Gtk.Entry()
        self.entry.set_placeholder_text("Ask Musika to play, queue or make playlists…")
        self.entry.set_hexpand(True)
        self.entry.connect("activate", lambda _e: self._submit(self.entry.get_text()))
        composer.append(self.entry)

        self.send_button = Gtk.Button(icon_name="go-next-symbolic")
        self.send_button.add_css_class("suggested-action")
        self.send_button.add_css_class("circular")
        self.send_button.set_tooltip_text("Ask")
        self.send_button.connect("clicked", lambda _b: self._submit(self.entry.get_text()))
        composer.append(self.send_button)
        content.append(composer)

        toolbar.set_content(content)
        self.set_child(toolbar)

        self.assistant.connect("started", self._on_started)
        self.assistant.connect("text", self._on_text)
        self.assistant.connect("tool", self._on_tool)
        self.assistant.connect("card", self._on_card)
        self.assistant.connect("finished", self._on_finished)
        self.connect("map", lambda _p: self.entry.grab_focus())
        threading.Thread(target=self._fetch_models, daemon=True).start()

    # -------------------------------------------------------------------- models

    def _fetch_models(self) -> None:
        binary = find_opencode(self.library.config)
        if binary is None:
            return
        try:
            result = subprocess.run(
                [binary, "models"],
                cwd=str(PROJECT_ROOT),
                capture_output=True,
                text=True,
                timeout=20,
            )
            models = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        except (OSError, subprocess.SubprocessError):
            models = []
        GLib.idle_add(self._apply_models, models)

    def _apply_models(self, models: list[str]) -> bool:
        if not models:
            return False
        self._models = [""] + models
        display = ["Auto (default)"] + models
        if self._model_handler is not None:
            self.model_dropdown.disconnect(self._model_handler)
            self._model_handler = None
        self.model_list.splice(0, self.model_list.get_n_items(), display)
        current = self.library.config.get("assistant_model") or ""
        index = self._models.index(current) if current in self._models else 0
        self.model_dropdown.set_selected(index)
        self.model_dropdown.set_sensitive(True)
        self._model_handler = self.model_dropdown.connect(
            "notify::selected", self._on_model_selected
        )
        return False

    def refresh_models(self) -> None:
        self._models = [""]
        self.model_list.splice(0, self.model_list.get_n_items(), ["Auto (default)"])
        self.model_dropdown.set_sensitive(False)
        threading.Thread(target=self._fetch_models, daemon=True).start()

    def _on_model_selected(self, dropdown: Gtk.DropDown, _param) -> None:
        index = dropdown.get_selected()
        if 0 <= index < len(self._models):
            self.library.config.set("assistant_model", self._models[index])

    # ------------------------------------------------------------------ actions

    def ask(self, text: str) -> None:
        """Submit a prompt from elsewhere in the app (e.g. a playlist button)."""
        if self.assistant.busy:
            self.win.toast("The assistant is busy — try again when it finishes")
            return
        self._submit(text)

    def _submit(self, text: str) -> None:
        text = text.strip()
        if not text or self.assistant.busy:
            return
        self.entry.set_text("")
        self._append_message(text, "user")
        self._bot_label = None
        self._bot_box = None
        self._bot_text = ""
        if self.assistant.ask(text):
            self._set_busy(True)

    def _new_conversation(self) -> None:
        self.assistant.new_conversation()
        while (child := self.messages.get_first_child()) is not None:
            self.messages.remove(child)
        self._has_messages = False
        self._bot_label = None
        self._bot_box = None
        self._bot_text = ""
        self.stack.set_visible_child_name("empty")
        self.status_box.set_visible(False)
        self._set_busy(False)
        self.entry.grab_focus()

    def _set_busy(self, busy: bool) -> None:
        self.entry.set_sensitive(not busy)
        self.send_button.set_sensitive(not busy)
        self.status_box.set_visible(busy)
        if busy:
            self.spinner.start()
            self.status_label.set_text("Thinking…")
        else:
            self.spinner.stop()

    # ------------------------------------------------------------------ signals

    def _on_started(self, _assistant) -> None:
        self._set_busy(True)
        self.status_label.set_text("Thinking…")

    def _on_tool(self, _assistant, label: str) -> None:
        self.status_label.set_text(f"{label}…")

    def _on_text(self, _assistant, text: str) -> None:
        box = self._ensure_bot_box()
        if self._bot_label is None:
            self._bot_label = Gtk.Label(label="", wrap=True, selectable=True, xalign=0.0)
            self._bot_label.set_max_width_chars(64)
            self._bot_label.set_use_markup(True)
            box.append(self._bot_label)
        self._bot_text = text if not self._bot_text else f"{self._bot_text}\n{text}"
        self._bot_label.set_markup(format_markup(self._bot_text))
        self._scroll_bottom()

    def _on_card(self, _assistant, payload: dict) -> None:
        from ..widgets.assistant_cards import build_card

        card = build_card(self.win, self.library, payload)
        if card is None:
            return
        box = self._ensure_bot_box()
        box.append(card)
        # Text that follows a card belongs below it, not merged into the old label.
        self._bot_label = None
        self._bot_text = ""
        self._scroll_bottom()

    def _on_finished(self, _assistant, ok: bool, error: str) -> None:
        self._set_busy(False)
        self._bot_box = None
        self._bot_label = None
        self._bot_text = ""
        if not ok and error:
            hint = ""
            lowered = error.lower()
            if "usage limit" in lowered or "rate limit" in lowered or "model unavailable" in lowered:
                hint = " Pick a different model from the Model dropdown below."
            self._append_message(f"OpenCode error: {error}{hint}", "error")
        self.entry.grab_focus()
        self._scroll_bottom()

    # -------------------------------------------------------------------- widgets

    def _append_message(self, text: str, role: str) -> Gtk.Label:
        if not self._has_messages:
            self._has_messages = True
            self.stack.set_visible_child_name("messages")

        bubble = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        bubble.add_css_class("assistant-bubble")
        bubble.add_css_class(
            {"user": "assistant-user", "bot": "assistant-bot", "error": "assistant-error"}[role]
        )
        bubble.set_halign(Gtk.Align.END if role == "user" else Gtk.Align.START)

        label = Gtk.Label(label=text, wrap=True, selectable=True, xalign=0.0)
        label.set_max_width_chars(64)
        bubble.append(label)
        self.messages.append(bubble)
        self._scroll_bottom()
        return label

    def _ensure_bot_box(self) -> Gtk.Box:
        if self._bot_box is None:
            if not self._has_messages:
                self._has_messages = True
                self.stack.set_visible_child_name("messages")
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.add_css_class("assistant-bubble")
            box.add_css_class("assistant-bot")
            box.set_halign(Gtk.Align.START)
            self.messages.append(box)
            self._bot_box = box
        return self._bot_box

    def _scroll_bottom(self) -> None:
        def scroll() -> bool:
            adjustment = self.scrolled.get_vadjustment()
            adjustment.set_value(adjustment.get_upper())
            return False

        GLib.idle_add(scroll)
