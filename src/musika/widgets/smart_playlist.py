"""Rule editor for smart playlists."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

FIELDS = (
    ("title", "Title", "text"),
    ("artist", "Artist", "text"),
    ("album", "Album", "text"),
    ("genre", "Genre", "text"),
    ("year", "Year", "number"),
    ("rating", "Rating", "number"),
    ("favorite", "Favourite", "bool"),
    ("play_count", "Play count", "number"),
    ("duration", "Duration (minutes)", "duration"),
    ("last_played", "Last played", "days"),
    ("added", "Date added", "days"),
)
FIELD_TYPES = {key: kind for key, _label, kind in FIELDS}
FIELD_LABELS = {key: label for key, label, _kind in FIELDS}

OPS = {
    "text": (("contains", "contains"), ("is", "is"), ("is_not", "is not")),
    "number": (("at_least", "at least"), ("at_most", "at most"), ("is", "is")),
    "duration": (("at_least", "at least"), ("at_most", "at most")),
    "bool": (("is", "is"),),
    "days": (("within", "within the last"), ("older_than", "older than")),
}

SORTS = (
    ("title", "Title"),
    ("artist", "Artist"),
    ("album", "Album"),
    ("year", "Year"),
    ("rating", "Rating"),
    ("play_count", "Most played"),
    ("last_played", "Recently played"),
    ("added", "Recently added"),
    ("duration", "Longest first"),
    ("random", "Random"),
)

DEFAULT_VALUES = {
    "text": "",
    "number": 0,
    "duration": 4,
    "days": 30,
    "bool": True,
}


class RuleRow(Gtk.Box):
    """One field / operator / value row."""

    def __init__(self, on_remove) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.set_margin_top(4)
        self.set_margin_bottom(4)
        self._on_remove = on_remove

        self.field = Gtk.DropDown.new_from_strings([label for _k, label, _t in FIELDS])
        self.field.set_hexpand(True)
        self.field.connect("notify::selected", self._on_field_changed)
        self.append(self.field)

        self.op = Gtk.DropDown.new_from_strings([label for _k, label in OPS["text"]])
        self.op.set_hexpand(True)
        self.append(self.op)

        self.value_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.value_box.set_hexpand(True)
        self.append(self.value_box)

        remove = Gtk.Button(icon_name="list-remove-symbolic")
        remove.add_css_class("flat")
        remove.set_tooltip_text("Remove rule")
        remove.connect("clicked", lambda _b: self._on_remove(self))
        self.append(remove)

        self._kind = "text"
        self.value_entry = Gtk.Entry()
        self.value_spin = Gtk.SpinButton.new_with_range(0, 100000, 1)
        self.value_switch = Gtk.Switch()
        self.value_switch.set_halign(Gtk.Align.START)
        self._on_field_changed()

    # ------------------------------------------------------------------ state

    @property
    def field_key(self) -> str:
        return FIELDS[self.field.get_selected()][0]

    @property
    def op_key(self) -> str:
        options = OPS[self._kind]
        index = min(self.op.get_selected(), len(options) - 1)
        return options[index][0]

    def _on_field_changed(self, *_args) -> None:
        kind = FIELD_TYPES[self.field_key]
        if kind != self._kind:
            self._kind = kind
            self.op.set_model(Gtk.StringList.new([label for _k, label in OPS[kind]]))
            self.op.set_selected(0)
            self._swap_value_widget(kind)
        else:
            self._swap_value_widget(kind)

    def _swap_value_widget(self, kind: str) -> None:
        while (child := self.value_box.get_first_child()) is not None:
            self.value_box.remove(child)
        if kind == "text":
            self.value_box.append(self.value_entry)
        elif kind == "bool":
            self.value_box.append(self.value_switch)
        else:
            if kind == "duration":
                self.value_spin.set_range(0, 600)
                self.value_spin.set_increments(1, 5)
            elif kind == "days":
                self.value_spin.set_range(1, 3650)
                self.value_spin.set_increments(1, 10)
            else:
                self.value_spin.set_range(0, 100000)
                self.value_spin.set_increments(1, 10)
            self.value_box.append(self.value_spin)

    def value(self):
        if self._kind == "text":
            return self.value_entry.get_text().strip()
        if self._kind == "bool":
            return bool(self.value_switch.get_active())
        return self.value_spin.get_value_as_int()

    def load(self, rule: dict) -> None:
        key = rule.get("field")
        if key not in FIELD_TYPES:
            return
        index = next((i for i, (k, _l, _t) in enumerate(FIELDS) if k == key), 0)
        self.field.set_selected(index)
        self._on_field_changed()
        options = OPS[self._kind]
        op = rule.get("op")
        op_index = next((i for i, (k, _l) in enumerate(options) if k == op), 0)
        self.op.set_selected(op_index)
        value = rule.get("value")
        if self._kind == "text":
            self.value_entry.set_text(str(value or ""))
        elif self._kind == "bool":
            self.value_switch.set_active(bool(value))
        else:
            try:
                self.value_spin.set_value(float(value or 0))
            except (TypeError, ValueError):
                pass

    def spec(self) -> dict:
        return {"field": self.field_key, "op": self.op_key, "value": self.value()}


class SmartPlaylistDialog(Adw.Dialog):
    __gtype_name__ = "MusikaSmartPlaylistDialog"

    def __init__(self, window, library, on_save, *, name: str = "", rules=None) -> None:
        super().__init__(title="Smart Playlist")
        self.win = window
        self.library = library
        self._on_save = on_save
        self._rows: list[RuleRow] = []
        self.set_content_width(640)
        self.set_content_height(560)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title="Smart Playlist", subtitle="Updates itself"))
        save = Gtk.Button(label="Save")
        save.add_css_class("suggested-action")
        save.connect("clicked", self._save)
        header.pack_end(save)
        toolbar.add_top_bar(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content.set_margin_top(12)
        content.set_margin_bottom(18)
        content.set_margin_start(18)
        content.set_margin_end(18)

        name_group = Adw.PreferencesGroup(title="Name")
        self.name_entry = Gtk.Entry()
        self.name_entry.set_text(name)
        self.name_entry.set_placeholder_text("Smart playlist name")
        name_group.add(self.name_entry)
        content.append(name_group)

        match_group = Adw.PreferencesGroup(title="Match")
        self.match = Gtk.DropDown.new_from_strings(["All rules", "Any rule"])
        match_group.add(self.match)
        content.append(match_group)

        rules_group = Adw.PreferencesGroup(title="Rules")
        self.rules_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        rules_group.add(self.rules_box)
        add_button = Gtk.Button(label="Add rule")
        add_button.add_css_class("flat")
        add_button.set_halign(Gtk.Align.START)
        add_button.connect("clicked", lambda _b: self.add_rule())
        rules_group.add(add_button)
        content.append(rules_group)

        sort_group = Adw.PreferencesGroup(title="Order")
        sort_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.sort = Gtk.DropDown.new_from_strings([label for _k, label in SORTS])
        self.limit = Gtk.SpinButton.new_with_range(1, 5000, 25)
        self.limit.set_value(500)
        sort_box.append(Gtk.Label(label="Sort by"))
        sort_box.append(self.sort)
        sort_box.append(Gtk.Label(label="Limit"))
        sort_box.append(self.limit)
        sort_group.add(sort_box)
        content.append(sort_group)

        scrolled = Gtk.ScrolledWindow(vexpand=True)
        scrolled.set_child(content)
        toolbar.set_content(scrolled)
        self.set_child(toolbar)

        if rules:
            spec = library.db.normalise_rules(rules)
            self.match.set_selected(0 if spec["match"] == "all" else 1)
            index = next((i for i, (k, _l) in enumerate(SORTS) if k == spec["sort"]), 0)
            self.sort.set_selected(index)
            self.limit.set_value(spec["limit"])
            for rule in spec["rules"]:
                self.add_rule(rule)
        if not self._rows:
            self.add_rule()

    # ------------------------------------------------------------------- rules

    def add_rule(self, rule: dict | None = None) -> None:
        row = RuleRow(self._remove_rule)
        if rule:
            row.load(rule)
        self._rows.append(row)
        self.rules_box.append(row)

    def _remove_rule(self, row: RuleRow) -> None:
        if row in self._rows:
            self._rows.remove(row)
        self.rules_box.remove(row)

    def _save(self, _button) -> None:
        name = self.name_entry.get_text().strip()
        if not name:
            self.win.toast("Give the smart playlist a name")
            return
        spec = {
            "match": "any" if self.match.get_selected() == 1 else "all",
            "rules": [row.spec() for row in self._rows],
            "sort": SORTS[self.sort.get_selected()][0],
            "limit": int(self.limit.get_value()),
        }
        self._on_save(name, spec)
        self.close()
