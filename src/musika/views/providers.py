"""Dialog for managing assistant provider API keys."""

from __future__ import annotations

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import secrets
from ..assistant import find_opencode


class ProvidersDialog(Adw.Dialog):
    __gtype_name__ = "MusikaProvidersDialog"

    def __init__(self, window, library):
        super().__init__(title="AI Providers")
        self.win = window
        self.library = library
        self._existing = {pid: secrets.get_key(pid) for pid, _label, _env in secrets.PROVIDERS}

        self.set_content_width(580)
        self.set_content_height(640)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)
        header.set_title_widget(
            Adw.WindowTitle(title="AI Providers", subtitle="Only used by the in-app assistant")
        )
        save_button = Gtk.Button(label="Save")
        save_button.add_css_class("suggested-action")
        save_button.connect("clicked", lambda _b: self._save())
        header.pack_end(save_button)
        toolbar.add_top_bar(header)

        page = Adw.PreferencesPage()

        opencode_group = Adw.PreferencesGroup(
            title="OpenCode",
            description="The assistant runs the OpenCode CLI. If it is not on your "
            "desktop session's PATH, set its location here.",
        )
        self.binary_row = Adw.EntryRow(title="OpenCode executable")
        detected = find_opencode(library.config) or ""
        configured = library.config.get("opencode_bin") or ""
        self.binary_row.set_text(configured or detected)
        opencode_group.add(self.binary_row)

        detected_row = Adw.ActionRow()
        detected_row.set_use_markup(False)
        detected_row.set_title("Detected")
        detected_row.set_subtitle(detected or "Not found — install OpenCode or paste its path above")
        detected_row.set_activatable(False)
        opencode_group.add(detected_row)

        auth_row = Adw.ActionRow()
        auth_row.set_title("OpenCode account")
        auth_row.set_subtitle(
            "For OpenCode Go, paste an OpenCode API key in the list below, or run "
            "`opencode auth login` in a terminal."
        )
        auth_row.set_activatable(False)
        opencode_group.add(auth_row)
        page.add(opencode_group)

        group = Adw.PreferencesGroup(
            title="Provider API keys",
            description="Paste a key to let the assistant use that provider. "
            "Leave a field empty to remove a saved key.",
        )
        self.rows: dict[str, Adw.PasswordEntryRow] = {}
        for provider, label, variable in secrets.PROVIDERS:
            row = Adw.PasswordEntryRow(title=label)
            row.set_show_apply_button(False)
            stored = self._existing.get(provider, "")
            if stored:
                row.set_text(stored)
            tooltip = variable
            if os.environ.get(variable):
                tooltip += " — also set in your environment"
            row.set_tooltip_text(tooltip)
            group.add(row)
            self.rows[provider] = row
        page.add(group)

        info = Adw.PreferencesGroup()
        note = Adw.ActionRow()
        note.set_title("Storage")
        note.set_subtitle(
            secrets.storage_description()
            + " Keys are passed to OpenCode as environment variables for assistant runs only."
        )
        note.set_activatable(False)
        info.add(note)
        page.add(info)

        toolbar.set_content(page)
        self.set_child(toolbar)

    def _save(self) -> None:
        changed = 0
        binary = self.binary_row.get_text().strip()
        previous_binary = self.library.config.get("opencode_bin") or ""
        if binary != previous_binary:
            self.library.config.set("opencode_bin", binary)
            changed += 1
        for provider, row in self.rows.items():
            text = row.get_text().strip()
            previous = self._existing.get(provider, "")
            if text and text != previous:
                if secrets.set_key(provider, text):
                    changed += 1
            elif not text and previous:
                secrets.delete_key(provider)
                changed += 1
        self.win.on_providers_saved(changed)
        self.close()
