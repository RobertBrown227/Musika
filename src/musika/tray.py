"""StatusNotifierItem tray icon with a DBusMenu.

Works on KDE Plasma (and GNOME with an appindicator extension) without pulling
in GTK3: the item and its menu are plain D-Bus objects on the app connection.
"""

from __future__ import annotations

import os
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib, GObject

from . import APP_ID

ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"
ITEM_IFACE = "org.kde.StatusNotifierItem"
MENU_IFACE = "com.canonical.dbusmenu"
WATCHER_BUS = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"
WATCHER_IFACE = "org.kde.StatusNotifierWatcher"

ICON_NAME = "io.github.musika.Musika"
ICON_THEME_PATH = Path(__file__).resolve().parents[2] / "data" / "icons"

ITEM_XML = """<node>
  <interface name="org.kde.StatusNotifierItem">
    <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="OverlayIconName" type="s" access="read"/>
    <property name="AttentionIconName" type="s" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
  </interface>
</node>"""

MENU_XML = """<node>
  <interface name="com.canonical.dbusmenu">
    <method name="GetLayout">
      <arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
      <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg type="ai" direction="in"/><arg type="as" direction="in"/>
      <arg type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg type="i" direction="in"/><arg type="s" direction="in"/>
      <arg type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg type="i" direction="in"/><arg type="s" direction="in"/>
      <arg type="v" direction="in"/><arg type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/>
    </method>
    <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
    <method name="AboutToShowGroup">
      <arg type="ai" direction="in"/><arg type="ai" direction="out"/><arg type="ai" direction="out"/>
    </method>
    <signal name="ItemsPropertiesUpdated">
      <arg type="a(ia{sv})"/><arg type="a(ias)"/>
    </signal>
    <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
  </interface>
</node>"""


class TrayIcon(GObject.Object):
    __gtype_name__ = "MusikaTrayIcon"

    def __init__(self, connection, window, player) -> None:
        super().__init__()
        self._conn = connection
        self._window = window
        self._player = player
        self._registration: list[int] = []
        self._revision = 1
        self._available = False
        self._subscription = 0
        self._handlers: list[int] = []

        self._items = [
            {"id": 1, "action": "toggle", "icon": "media-playback-start-symbolic"},
            {"id": 2, "action": "previous", "label": "Previous", "icon": "media-skip-backward-symbolic"},
            {"id": 3, "action": "next", "label": "Next", "icon": "media-skip-forward-symbolic"},
            {"id": 4, "separator": True},
            {"id": 5, "action": "show", "label": "Show Musika", "icon": "window-new-symbolic"},
            {"id": 6, "action": "mini", "label": "Mini Player", "icon": "view-restore-symbolic"},
            {"id": 7, "separator": True},
            {"id": 8, "action": "quit", "label": "Quit Musika", "icon": "application-exit-symbolic"},
        ]

        item_node = Gio.DBusNodeInfo.new_for_xml(ITEM_XML)
        menu_node = Gio.DBusNodeInfo.new_for_xml(MENU_XML)
        self._registration.append(
            connection.register_object(
                ITEM_PATH,
                item_node.interfaces[0],
                self._on_item_call,
                self._on_item_property,
                None,
            )
        )
        self._registration.append(
            connection.register_object(
                MENU_PATH,
                menu_node.interfaces[0],
                self._on_menu_call,
                None,
                None,
            )
        )

        self._subscription = connection.signal_subscribe(
            "org.freedesktop.DBus",
            "org.freedesktop.DBus",
            "NameOwnerChanged",
            "/org/freedesktop/DBus",
            WATCHER_BUS,
            Gio.DBusSignalFlags.NONE,
            self._on_watcher_changed,
        )

        self._handlers.append(
            player.connect("playing-changed", lambda *_: self._refresh_menu())
        )
        self._handlers.append(
            player.connect("track-changed", lambda *_: self._refresh_menu())
        )
        self._register_with_watcher()

    # ------------------------------------------------------------------ status

    @property
    def available(self) -> bool:
        return self._available

    def _watcher_running(self) -> bool:
        try:
            result = self._conn.call_sync(
                "org.freedesktop.DBus",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
                "NameHasOwner",
                GLib.Variant("(s)", (WATCHER_BUS,)),
                GLib.VariantType.new("(b)"),
                Gio.DBusCallFlags.NONE,
                1500,
                None,
            )
            return bool(result.unpack()[0])
        except GLib.Error:
            return False

    def _register_with_watcher(self) -> None:
        if not self._watcher_running():
            self._available = False
            return
        try:
            self._conn.call_sync(
                WATCHER_BUS,
                WATCHER_PATH,
                WATCHER_IFACE,
                "RegisterStatusNotifierItem",
                GLib.Variant("(s)", (APP_ID,)),
                None,
                Gio.DBusCallFlags.NONE,
                3000,
                None,
            )
            self._available = True
        except GLib.Error:
            self._available = False
        if os.environ.get("MUSIKA_DEBUG"):
            print(f"Musika: tray watcher registration available={self._available}", flush=True)

    def _on_watcher_changed(self, _conn, _sender, _path, _iface, _signal, params) -> None:
        _name, _old, new_owner = params.unpack()
        if new_owner:
            self._register_with_watcher()
        else:
            self._available = False

    # ---------------------------------------------------------------- item dbus

    def _on_item_call(self, _conn, _sender, _path, _iface, method, params, invocation):
        args = params.unpack() if params is not None else ()
        if method in ("Activate", "SecondaryActivate"):
            self._window.show_main()
        elif method == "Scroll":
            if len(args) >= 1:
                delta = int(args[0])
                self._player.set_volume(
                    max(0.0, min(1.0, self._player.volume + delta * 0.05))
                )
        # ContextMenu is handled by the host using the Menu property.
        invocation.return_value(None)

    def _tooltip(self) -> GLib.Variant:
        track = self._player.current
        if track is None:
            subtitle = "Nothing playing"
        else:
            state = "Playing" if self._player.playing else "Paused"
            subtitle = f"{state} — {track.title} — {track.artist or ''}".strip(" —")
        return GLib.Variant(
            "(sa(iiay)ss)",
            (ICON_NAME, [], "Musika", subtitle),
        )

    def _on_item_property(self, _conn, _sender, _path, _iface, name):
        if name == "Category":
            return GLib.Variant("s", "ApplicationStatus")
        if name == "Id":
            return GLib.Variant("s", "musika")
        if name == "Title":
            return GLib.Variant("s", "Musika")
        if name == "Status":
            return GLib.Variant("s", "Active")
        if name == "WindowId":
            return GLib.Variant("i", 0)
        if name == "IconName":
            return GLib.Variant("s", ICON_NAME)
        if name == "IconThemePath":
            return GLib.Variant(
                "s", str(ICON_THEME_PATH) if ICON_THEME_PATH.is_dir() else ""
            )
        if name in ("OverlayIconName", "AttentionIconName"):
            return GLib.Variant("s", "")
        if name == "ItemIsMenu":
            return GLib.Variant("b", False)
        if name == "Menu":
            return GLib.Variant("o", MENU_PATH)
        if name == "ToolTip":
            return self._tooltip()
        return None

    # ---------------------------------------------------------------- menu dbus

    def _item_label(self, item: dict) -> str:
        if item.get("action") == "toggle":
            return "Pause" if self._player.playing else "Play"
        return item.get("label", "")

    def _item_props(self, item: dict) -> dict[str, GLib.Variant]:
        if item.get("separator"):
            return {"type": GLib.Variant("s", "separator")}
        props = {
            "label": GLib.Variant("s", self._item_label(item)),
            "enabled": GLib.Variant("b", True),
            "visible": GLib.Variant("b", True),
            "type": GLib.Variant("s", "standard"),
        }
        icon = item.get("icon")
        if item.get("action") == "toggle":
            icon = (
                "media-playback-pause-symbolic"
                if self._player.playing
                else "media-playback-start-symbolic"
            )
        if icon:
            props["icon-name"] = GLib.Variant("s", icon)
        return props

    def _layout_node(self, item: dict) -> GLib.Variant:
        return GLib.Variant("(ia{sv}av)", (item["id"], self._item_props(item), []))

    def _root_layout(self) -> GLib.Variant:
        children = [self._layout_node(item) for item in self._items]
        return GLib.Variant(
            "(ia{sv}av)",
            (0, {"children-display": GLib.Variant("s", "submenu")}, children),
        )

    def _on_menu_call(self, _conn, _sender, _path, _iface, method, params, invocation):
        args = params.unpack() if params is not None else ()
        if method == "GetLayout":
            invocation.return_value(
                GLib.Variant.new_tuple(
                    GLib.Variant("u", self._revision), self._root_layout()
                )
            )
        elif method == "GetGroupProperties":
            ids = args[0] if args else []
            result = []
            for item in self._items:
                if ids and item["id"] not in ids:
                    continue
                result.append((item["id"], self._item_props(item)))
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (result,)))
        elif method == "GetProperty":
            item_id, name = args[0], args[1]
            item = next((i for i in self._items if i["id"] == item_id), None)
            props = self._item_props(item) if item else {}
            value = props.get(name)
            if value is None:
                invocation.return_value(GLib.Variant.new_tuple(GLib.Variant("s", "")))
            else:
                invocation.return_value(GLib.Variant.new_tuple(value))
        elif method == "Event":
            item_id, event_id = args[0], args[1]
            if event_id == "clicked":
                self._dispatch(item_id)
            invocation.return_value(None)
        elif method == "EventGroup":
            for entry in args[0]:
                item_id, event_id = entry[0], entry[1]
                if event_id == "clicked":
                    self._dispatch(item_id)
            invocation.return_value(GLib.Variant("(ai)", ([],)))
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
        else:
            invocation.return_value(None)

    def _dispatch(self, item_id: int) -> None:
        item = next((i for i in self._items if i["id"] == item_id), None)
        if item is None or item.get("separator"):
            return
        action = item.get("action")
        if action == "toggle":
            self._player.toggle()
        elif action == "previous":
            self._player.previous()
        elif action == "next":
            self._player.next()
        elif action == "show":
            self._window.show_main()
        elif action == "mini":
            self._window.toggle_mini_player()
        elif action == "quit":
            self._window.quit_app()

    def _refresh_menu(self) -> None:
        self._revision += 1
        self._conn.emit_signal(
            None, MENU_PATH, MENU_IFACE, "LayoutUpdated",
            GLib.Variant.new_tuple(GLib.Variant("u", self._revision), GLib.Variant("i", 0)),
        )
        self._conn.emit_signal(
            None, ITEM_PATH, ITEM_IFACE, "NewToolTip",
            GLib.Variant.new_tuple(self._tooltip()),
        )

    # ----------------------------------------------------------------- shutdown

    def close(self) -> None:
        for handler in self._handlers:
            try:
                self._player.disconnect(handler)
            except Exception:
                pass
        self._handlers.clear()
        if self._subscription:
            self._conn.signal_unsubscribe(self._subscription)
            self._subscription = 0
        for registration in self._registration:
            try:
                self._conn.unregister_object(registration)
            except Exception:
                pass
        self._registration.clear()
