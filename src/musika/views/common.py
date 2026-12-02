"""Small shared helpers for building views."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Adw, Gdk, Gtk, Pango


def available_icon(*names: str) -> str:
    """Pick the first icon this theme actually provides."""
    display = Gdk.Display.get_default()
    if display is not None:
        theme = Gtk.IconTheme.get_for_display(display)
        for name in names:
            if theme.has_icon(name):
                return name
    return names[0]


def title_label(text: str, css: str = "title-2") -> Gtk.Label:
    label = Gtk.Label(label=text)
    label.add_css_class(css)
    label.set_xalign(0.0)
    label.set_ellipsize(Pango.EllipsizeMode.END)
    return label


def dim_label(text: str = "", css: str = "caption") -> Gtk.Label:
    label = Gtk.Label(label=text)
    label.add_css_class("dim-label")
    label.add_css_class(css)
    label.set_xalign(0.0)
    label.set_ellipsize(Pango.EllipsizeMode.END)
    return label


def view_header(title: str, subtitle: str = "") -> tuple[Gtk.Box, Gtk.Label]:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    heading = title_label(title, "title-1")
    box.append(heading)
    if subtitle:
        box.append(dim_label(subtitle, "body"))
    return box, heading


def scrolled_content(child: Gtk.Widget, maximum_size: int = 1100) -> Gtk.ScrolledWindow:
    scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
    scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    clamp = Adw.Clamp()
    clamp.set_maximum_size(maximum_size)
    clamp.set_tightening_threshold(maximum_size - 120)
    clamp.set_margin_top(18)
    clamp.set_margin_bottom(24)
    clamp.set_margin_start(18)
    clamp.set_margin_end(18)
    clamp.set_child(child)
    scrolled.set_child(clamp)
    return scrolled


def icon_text_button(label: str, icon_name: str, suggested: bool = False) -> Gtk.Button:
    """Gtk.Button with both an icon and a visible label."""
    button = Gtk.Button()
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    box.append(Gtk.Image(icon_name=icon_name))
    box.append(Gtk.Label(label=label))
    button.set_child(box)
    if suggested:
        button.add_css_class("suggested-action")
    return button


def prompt_text(
    parent,
    *,
    heading: str,
    body: str = "",
    value: str = "",
    action: str = "OK",
    on_accept,
) -> Adw.AlertDialog:
    """Single-line text prompt dialog that focuses its entry on open."""
    from gi.repository import GLib

    dialog = Adw.AlertDialog(heading=heading, body=body)
    entry = Gtk.Entry()
    entry.set_text(value)
    entry.set_activates_default(True)
    entry.set_hexpand(True)
    entry.set_position(-1)
    dialog.set_extra_child(entry)
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("ok", action)
    dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("ok")
    dialog.set_close_response("cancel")

    def on_response(_dialog, response: str) -> None:
        if response == "ok":
            text = entry.get_text().strip()
            if text:
                on_accept(text)

    dialog.connect("response", on_response)
    dialog.present(parent)
    GLib.idle_add(lambda: (entry.grab_focus(), False)[1])
    return dialog
