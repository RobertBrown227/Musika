"""Main application window."""

from __future__ import annotations

import logging
import os
import random
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, Gio, GLib, Gtk

from . import APP_ICON, APP_NAME, APP_VERSION
from . import theme
from .models import format_total_duration
from .mini import MiniPlayer
from .playback_state import PlaybackState
from .ui_scale import STEP, Metrics, clamp_scale
from .widgets.global_search import GlobalSearch
from .views.albums import AlbumPage, AlbumsView, compilation_summary
from .views.biggrid import BigGridView
from .views.devices import DevicesView
from .views.favourites import FavouritesView
from .views.artists import ArtistPage, ArtistsView
from .views.assistant import AssistantPage
from .views.genres import GenrePage, GenresView
from .views.health import HealthView
from .views.history import HistoryView
from .views.playlists import PlaylistPage, PlaylistsView
from .views.radio import RadioView
from .views.search import SearchView
from .views.songs import SongsView
from .views.visualizer import MilkdropView
from .views.common import available_icon, icon_text_button
from .widgets.player_bar import PlayerBar

NAV_ITEMS = (
    ("home", "Home", "go-home-symbolic"),
    ("albums", "Albums", "view-grid-symbolic"),
    ("radio", "Radio", "audio-radio-symbolic"),
    ("favourites", "Favourites", "emblem-favorite-symbolic"),
    ("history", "History", "document-open-recent-symbolic"),
    ("biggrid", "Big Grid", "view-app-grid-symbolic"),
    ("visualizer", "Visualiser", "view-media-visualization-symbolic"),
    ("compilations", "Compilations", "media-optical-symbolic"),
    ("songs", "Songs", "audio-x-generic-symbolic"),
    ("artists", "Artists", "avatar-default-symbolic"),
    ("genres", "Genres", "folder-music-symbolic"),
    ("playlists", "Playlists", "view-list-symbolic"),
    ("devices", "Devices", "phone-symbolic"),
    ("health", "Library Health", "dialog-warning-symbolic"),
)

PAIRING_DISABLED_MESSAGE = (
    "New phone pairing is turned off — enable “Allow new pairing” in "
    "Preferences → Library."
)


def should_start_sync_on_launch(config, device_count) -> bool:
    """Start-on-launch is opt-in and only meaningful once a phone is paired."""
    try:
        enabled = bool(config.get("sync_start_on_launch", False))
    except Exception:
        return False
    try:
        count = int(device_count or 0)
    except (TypeError, ValueError):
        count = 0
    return enabled and count > 0


def configured_sync_port(config) -> int:
    """The persisted port, or 0 (random) when it is missing or invalid."""
    try:
        port = int(config.get("sync_port", 0) or 0)
    except (TypeError, ValueError):
        return 0
    return port if port == 0 or 1024 <= port <= 65535 else 0


class MusikaWindow(Adw.ApplicationWindow):
    __gtype_name__ = "MusikaWindow"

    def __init__(self, application, library, player):
        super().__init__(application=application, title=APP_NAME)
        self.library = library
        self.player = player
        self._current_view = "home"
        self._stale_views: set[str] = set()
        self._assistant_page = None
        self._equalizer_dialog = None
        self._listening_dialog = None
        self._tag_editor = None
        self._mini = None
        self._tray = None
        self._quitting = False
        self._preferences = None
        self._lyrics_dialog = None
        self._sleep_source = 0
        self._sleep_fade_source = 0
        self._sleep_until_track = False
        self._sleep_volume = None
        self._sleep_track_handler = 0
        self._sync_server = None
        self._sync_launch_queued = False
        self._sync_launch_attempted = False
        self._usb_tunnel = None
        self._usb_serial = ""
        self._usb_port = 0

        config = library.config
        self.set_default_size(
            int(config.get("window_width") or 1180), int(config.get("window_height") or 760)
        )
        self.set_size_request(720, 480)

        self._install_actions()
        self._build_ui()

        self._playback_state = PlaybackState(self.library, self.player)
        GLib.idle_add(self._restore_playback)

        self.library.connect("changed", self._on_library_changed)
        self.library.connect("scan-started", self._on_scan_started)
        self.library.connect("scan-progress", self._on_scan_progress)
        self.library.connect("scan-finished", self._on_scan_finished)
        self.library.connect("error", lambda _lib, message: self.toast(message))
        self.player.connect("error", lambda _p, message: self.toast(message))
        self.connect("close-request", self._on_close)
        self.connect("realize", self._on_sync_realize)

        if config.get("window_maximized"):
            self.maximize()

        settings = Gtk.Settings.get_default()
        if settings is not None:
            settings.connect("notify::gtk-enable-animations", self._sync_reduced_motion)
        self._sync_reduced_motion(settings)

    def _sync_reduced_motion(self, settings=None, _pspec=None) -> None:
        """Mirror the desktop reduced-motion setting into CSS."""
        settings = settings or Gtk.Settings.get_default()
        reduce = bool(settings) and not bool(
            settings.get_property("gtk-enable-animations")
        )
        if reduce:
            self.add_css_class("reduced-motion")
        else:
            self.remove_css_class("reduced-motion")

    # ------------------------------------------------------------------- setup

    def _install_actions(self) -> None:
        group = Gio.SimpleActionGroup()
        handlers = {
            "add-folder": self.add_music_folder,
            "rescan": self.rescan,
            "about": self._show_about,
            "quit": self.close,
            "toggle-play": self.player.toggle,
            "next": lambda: self.player.next(),
            "previous": self.player.previous,
            "focus-search": self.focus_search,
            "toggle-sidebar": self._toggle_sidebar,
            "open-assistant": self.open_assistant,
            "equalizer": self.open_equalizer,
            "ai-providers": self.open_providers,
            "mini-player": self.toggle_mini_player,
            "visualizer": lambda: self.show_view("visualizer"),
            "zoom-in": lambda: self._step_grid_scale(STEP),
            "zoom-out": lambda: self._step_grid_scale(-STEP),
            "zoom-reset": lambda: self._set_grid_scale(1.0),
            "preferences": self.open_preferences,
            "devices": self.open_devices,
            "quit-app": self.quit_app,
            "undo-tag-edit": self.undo_last_tag_edit,
        }
        for name, handler in handlers.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _action, _param, fn=handler: fn())
            group.add_action(action)

        sleep = Gio.SimpleAction.new("sleep-timer", GLib.VariantType.new("s"))
        sleep.connect("activate", self._on_sleep_timer)
        group.add_action(sleep)

        close_to_tray = Gio.SimpleAction.new_stateful(
            "close-to-tray",
            None,
            GLib.Variant.new_boolean(bool(self.library.config.get("close_to_tray", True))),
        )
        close_to_tray.connect("change-state", self._on_close_to_tray)
        group.add_action(close_to_tray)
        self._close_to_tray_action = close_to_tray

        scheme = self.library.config.get("color_scheme") or "system"
        color_action = Gio.SimpleAction.new_stateful(
            "color-scheme", GLib.VariantType.new("s"), GLib.Variant.new_string(scheme)
        )
        color_action.connect("activate", self._on_color_scheme)
        group.add_action(color_action)
        self._color_action = color_action

        self.insert_action_group("win", group)

        app = self.get_application()
        if app is not None:
            app.set_accels_for_action("win.focus-search", ["<Control>f"])
            app.set_accels_for_action("win.open-assistant", ["<Control>k"])
            app.set_accels_for_action("win.equalizer", ["<Control>e"])
            app.set_accels_for_action("win.rescan", ["<Control>r"])
            app.set_accels_for_action("win.toggle-play", ["<Control>p"])
            app.set_accels_for_action("win.toggle-sidebar", ["F9"])
            app.set_accels_for_action("win.mini-player", ["<Control>m"])
            app.set_accels_for_action("win.visualizer", ["<Control><Shift>v"])
            app.set_accels_for_action("win.preferences", ["<Control>comma"])
            app.set_accels_for_action("win.next", ["<Control>Right"])
            app.set_accels_for_action("win.previous", ["<Control>Left"])
            app.set_accels_for_action("win.zoom-in", ["<Control>plus", "<Control>equal"])
            app.set_accels_for_action("win.zoom-out", ["<Control>minus"])
            app.set_accels_for_action("win.zoom-reset", ["<Control>0"])

    def _on_color_scheme(self, action: Gio.SimpleAction, param) -> None:
        self.apply_theme(param.get_string())

    def apply_theme(self, scheme: str) -> str:
        scheme = theme.apply(scheme)
        self.library.config.set("color_scheme", scheme)
        action = getattr(self, "_color_action", None)
        if action is not None:
            action.set_state(GLib.Variant.new_string(scheme))
        return scheme

    def _build_ui(self) -> None:
        self.split = Adw.OverlaySplitView()
        self.split.set_min_sidebar_width(220)
        self.split.set_max_sidebar_width(300)
        self.split.set_sidebar_width_fraction(0.23)
        self.split.set_sidebar(self._build_sidebar())
        self.split.set_content(self._build_content())
        self.split.set_show_sidebar(bool(self.library.config.get("sidebar_visible", True)))
        self.split.connect("notify::show-sidebar", lambda *_: self._update_sidebar_button())
        self.set_content(self.split)

        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 760sp"))
        narrow.add_setter(self.split, "collapsed", True)
        narrow.add_setter(self.split, "show-sidebar", False)
        self.add_breakpoint(narrow)

    def _toggle_sidebar(self) -> None:
        show = not self.split.get_show_sidebar()
        self.split.set_show_sidebar(show)
        self.library.config.set("sidebar_visible", show)
        self._update_sidebar_button()

    def _update_sidebar_button(self) -> None:
        if not hasattr(self, "sidebar_button"):
            return
        visible = self.split.get_show_sidebar()
        self.sidebar_button.set_icon_name(
            "sidebar-hide-symbolic" if visible else "sidebar-show-symbolic"
        )
        self.sidebar_button.set_tooltip_text(
            "Hide sidebar" if visible else "Show sidebar"
        )

    def _build_sidebar(self) -> Adw.ToolbarView:
        toolbar = Adw.ToolbarView()

        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)

        self.scan_button = Gtk.Button()
        self.scan_button.add_css_class("flat")
        self.scan_button.set_tooltip_text("Rescan library")
        self.scan_button.connect("clicked", lambda _b: self.rescan())
        scan_stack = Gtk.Stack()
        scan_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.scan_icon = Gtk.Image(icon_name="view-refresh-symbolic")
        self.scan_spinner = Gtk.Spinner()
        scan_stack.add_named(self.scan_icon, "icon")
        scan_stack.add_named(self.scan_spinner, "spinner")
        self.scan_stack = scan_stack
        self.scan_button.set_child(scan_stack)
        header.pack_start(self.scan_button)

        menu_button = Gtk.MenuButton()
        menu_button.set_icon_name("open-menu-symbolic")
        menu_button.set_tooltip_text("Main menu")
        menu = Gio.Menu()
        library_section = Gio.Menu()
        library_section.append("Add Music Folder…", "win.add-folder")
        library_section.append("Rescan Library", "win.rescan")
        library_section.append("Undo last tag edit", "win.undo-tag-edit")
        menu.append_section(None, library_section)

        view_section = Gio.Menu()
        view_section.append("Toggle Sidebar", "win.toggle-sidebar")
        view_section.append("Visualiser", "win.visualizer")
        view_section.append("Devices", "win.devices")
        view_section.append("Mini Player", "win.mini-player")
        view_section.append("Zoom In", "win.zoom-in")
        view_section.append("Zoom Out", "win.zoom-out")
        view_section.append("Reset Grid Size", "win.zoom-reset")
        sleep_menu = Gio.Menu()
        for label, value in (
            ("15 minutes", "15"),
            ("30 minutes", "30"),
            ("45 minutes", "45"),
            ("60 minutes", "60"),
            ("End of track", "track"),
            ("Off", "off"),
        ):
            item = Gio.MenuItem.new(label, None)
            item.set_action_and_target_value("win.sleep-timer", GLib.Variant("s", value))
            sleep_menu.append_item(item)
        view_section.append_submenu("Sleep Timer", sleep_menu)
        view_section.append("Minimize to Tray", "win.close-to-tray")
        appearance = Gio.Menu()
        for label, value in (("System", "system"), ("Light", "light"), ("Dark", "dark")):
            item = Gio.MenuItem.new(label, None)
            item.set_action_and_target_value(
                "win.color-scheme", GLib.Variant("s", value)
            )
            appearance.append_item(item)
        view_section.append_submenu("Appearance", appearance)
        menu.append_section(None, view_section)

        app_section = Gio.Menu()
        app_section.append("Preferences…", "win.preferences")
        app_section.append("AI Providers…", "win.ai-providers")
        app_section.append("About Musika", "win.about")
        app_section.append("Quit", "win.quit-app")
        menu.append_section(None, app_section)
        menu_button.set_menu_model(menu)
        header.pack_end(menu_button)
        toolbar.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        self.nav_list = Gtk.ListBox()
        self.nav_list.add_css_class("nav-list")
        self.nav_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.nav_list.set_margin_top(4)
        self.nav_list.set_margin_start(6)
        self.nav_list.set_margin_end(6)
        self.nav_list.connect("row-selected", self._on_nav_selected)
        self.nav_rows: dict[str, Gtk.ListBoxRow] = {}
        for tag, label, icon_name in NAV_ITEMS:
            row = Gtk.ListBoxRow()
            row.nav_tag = tag
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            box.set_margin_top(8)
            box.set_margin_bottom(8)
            box.set_margin_start(10)
            box.set_margin_end(10)
            icon = Gtk.Image(icon_name=available_icon(icon_name))
            icon.set_pixel_size(16)
            box.append(icon)
            text = Gtk.Label(label=label)
            text.set_xalign(0.0)
            text.set_hexpand(True)
            box.append(text)
            row.set_child(box)
            self.nav_list.append(row)
            self.nav_rows[tag] = row

        assistant_row = Gtk.ListBoxRow()
        assistant_row.assistant = True
        assistant_row.set_selectable(False)
        assistant_row.set_activatable(True)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        box.set_margin_start(10)
        box.set_margin_end(10)
        icon = Gtk.Image(
            icon_name=available_icon(
                "chat-symbolic", "user-available-symbolic", "comment-symbolic"
            )
        )
        icon.set_pixel_size(16)
        box.append(icon)
        text = Gtk.Label(label="Ask Musika")
        text.set_xalign(0.0)
        text.set_hexpand(True)
        box.append(text)
        assistant_row.set_child(box)
        self.nav_list.append(assistant_row)
        self.nav_list.connect("row-activated", self._on_nav_activated)

        nav_scroll = Gtk.ScrolledWindow(vexpand=True)
        nav_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        nav_scroll.set_child(self.nav_list)
        body.append(nav_scroll)

        footer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        footer.set_margin_start(14)
        footer.set_margin_end(14)
        footer.set_margin_top(8)
        footer.set_margin_bottom(14)

        add_button = icon_text_button("Add Music Folder", "folder-new-symbolic")
        add_button.add_css_class("pill")
        add_button.connect("clicked", lambda _b: self.add_music_folder())
        footer.append(add_button)

        self.stats_label = Gtk.Label(label="")
        self.stats_label.add_css_class("caption")
        self.stats_label.add_css_class("dim-label")
        self.stats_label.set_xalign(0.0)
        self.stats_label.set_ellipsize(3)
        footer.append(self.stats_label)
        body.append(footer)

        toolbar.set_content(body)
        return toolbar

    def _build_content(self) -> Gtk.Widget:
        outer = Adw.ToolbarView()
        self.nav = Adw.NavigationView()
        self.toast_overlay = Adw.ToastOverlay()
        self.toast_overlay.set_child(self.nav)
        outer.set_content(self.toast_overlay)

        self.player_bar = PlayerBar(self, self.library, self.player)
        outer.add_bottom_bar(self.player_bar)

        self._root_page = self._build_root_page()
        self.nav.push(self._root_page)
        return outer

    def _build_root_page(self) -> Adw.NavigationPage:
        toolbar = Adw.ToolbarView()

        header = Adw.HeaderBar()
        self.sidebar_button = Gtk.Button(icon_name="sidebar-hide-symbolic")
        self.sidebar_button.add_css_class("flat")
        self.sidebar_button.set_tooltip_text("Hide sidebar")
        self.sidebar_button.connect("clicked", lambda _b: self._toggle_sidebar())
        header.pack_start(self.sidebar_button)

        self.root_search = GlobalSearch(self, self.library)
        header.pack_end(self.root_search)
        toolbar.add_top_bar(header)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(140)

        # Views are built on first use. Constructing all six up front (600+
        # album tiles, 9k song rows) delayed the first frame by several seconds.
        self._view_factories = {
            "home": self._make_home_view,
            "albums": lambda: AlbumsView(self, self.library, self.player),
            "radio": lambda: RadioView(self, self.library, self.player),
            "biggrid": lambda: BigGridView(self, self.library, self.player),
            "visualizer": lambda: MilkdropView(self, self.library, self.player),
            "favourites": lambda: FavouritesView(self, self.library, self.player),
            "history": lambda: HistoryView(self, self.library, self.player),
            "compilations": lambda: AlbumsView(
                self,
                self.library,
                self.player,
                title="Compilations",
                albums_source=self.library.db.compilation_albums,
                summary=compilation_summary,
            ),
            "songs": lambda: SongsView(self, self.library, self.player),
            "artists": lambda: ArtistsView(self, self.library, self.player),
            "genres": lambda: GenresView(self, self.library, self.player),
            "playlists": lambda: PlaylistsView(self, self.library, self.player),
            "devices": lambda: DevicesView(self, self.library, self.player),
            "health": lambda: HealthView(self, self.library, self.player),
            "search": lambda: SearchView(self, self.library, self.player),
        }
        self.stack.add_named(self._build_welcome(), "welcome")
        toolbar.set_content(self.stack)

        page = Adw.NavigationPage(child=toolbar, title="Library", tag="root")
        page.search_widget = self.root_search
        self._update_sidebar_button()
        return page

    def _build_welcome(self) -> Adw.StatusPage:
        page = Adw.StatusPage(
            title="Welcome to Musika",
            description="Point Musika at a folder of audio files and it will read the tags, "
            "build your library and keep everything up to date.",
            icon_name="audio-x-generic-symbolic",
        )
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.set_halign(Gtk.Align.CENTER)
        add = icon_text_button("Add Music Folder", "folder-new-symbolic", suggested=True)
        add.add_css_class("pill")
        add.connect("clicked", lambda _b: self.add_music_folder())
        scan = icon_text_button("Rescan Library", "view-refresh-symbolic")
        scan.add_css_class("pill")
        scan.connect("clicked", lambda _b: self.rescan())
        box.append(add)
        box.append(scan)
        page.set_child(box)
        return page

    # -------------------------------------------------------------------- views

    def _make_home_view(self):
        # Imported lazily: the view is built on first use, like every other one.
        from .views.home import HomeView

        return HomeView(self, self.library, self.player)

    def show_view(self, name: str) -> None:
        if name not in ("home", "albums", "radio", "biggrid", "visualizer",
                        "favourites", "compilations", "songs", "artists", "genres",
                        "playlists", "devices", "health", "history"):
            return
        self._current_view = name
        row = self.nav_rows.get(name)
        if row is not None and self.nav_list.get_selected_row() is not row:
            self.nav_list.select_row(row)
        self._pop_to_root()
        if self.root_search.text():
            self.root_search.clear()
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)
        self._ensure_view(name)
        self._reload_view(name)
        self._update_visible_page()
        if name == "playlists":
            self._reload_view("playlists")
        if name == "history":
            self._ensure_view("history").reload()

    def _on_nav_selected(self, _list, row) -> None:
        if row is None:
            return
        tag = getattr(row, "nav_tag", None)
        if tag:
            self.show_view(tag)

    def _on_nav_activated(self, _list, row) -> None:
        if getattr(row, "assistant", False):
            self.open_assistant()

    def open_assistant(self, prompt: str | None = None) -> None:
        if self._assistant_page is not None and self.nav.get_visible_page() is self._assistant_page:
            if prompt:
                self._assistant_page.ask(prompt)
            else:
                self._assistant_page.entry.grab_focus()
            return
        self._pop_to_root()
        if self._assistant_page is None:
            self._assistant_page = AssistantPage(self, self.library)
        self.nav.push(self._assistant_page)
        if prompt:
            GLib.idle_add(self._assistant_page.ask, prompt)

    def open_providers(self) -> None:
        from .views.providers import ProvidersDialog

        dialog = ProvidersDialog(self, self.library)
        dialog.present(self)
        self._providers_dialog = dialog

    def open_equalizer(self) -> None:
        from .widgets.equalizer import EqualizerDialog

        if self._equalizer_dialog is not None:
            self._equalizer_dialog.present(self)
            return
        dialog = EqualizerDialog(self, self.library, self.player)
        dialog.connect("closed", self._on_equalizer_closed)
        self._equalizer_dialog = dialog
        dialog.present(self)

    def open_lyrics(self) -> None:
        from .widgets.lyrics import LyricsDialog

        if self._lyrics_dialog is not None:
            self._lyrics_dialog.present(self)
            return
        self._lyrics_dialog = LyricsDialog(self, self.library, self.player)
        self._lyrics_dialog.connect("closed", self._on_lyrics_closed)
        self._lyrics_dialog.present(self)

    def _on_lyrics_closed(self, *_args) -> None:
        self._lyrics_dialog = None

    def open_listening(self) -> None:
        """Open the Listening suggestions dialog, or raise the open one."""
        if self._listening_dialog is not None:
            self._listening_dialog.present(self)
            return
        from .widgets.listening_dialog import ListeningDialog

        dialog = ListeningDialog(self, self.library, self.player)
        dialog.connect("closed", self._on_listening_closed)
        self._listening_dialog = dialog
        dialog.present(self)

    def _on_listening_closed(self, *_args) -> None:
        self._listening_dialog = None

    def open_preferences(self) -> None:
        from .widgets.preferences import PreferencesDialog

        if self._preferences is not None:
            self._preferences.present(self)
            return
        self._preferences = PreferencesDialog(self, self.library, self.player)
        self._preferences.connect("closed", self._on_preferences_closed)
        self._preferences.present(self)

    def _on_preferences_closed(self, *_args) -> None:
        self._preferences = None
        self._lyrics_dialog = None

    # --------------------------------------------------------- devices / sync

    def open_devices(self) -> None:
        self.show_view("devices")

    def get_sync_server(self):
        """The lazily created local sync server; created, never started here."""
        if self._sync_server is None:
            from .sync.server import SyncServer

            self._sync_server = SyncServer(self.library.db, self.library.config)
        return self._sync_server

    def sync_server_running(self) -> bool:
        server = getattr(self, "_sync_server", None)
        return bool(server is not None and getattr(server, "running", False))

    def sync_allow_pairing(self) -> bool:
        """Whether the Devices pairing entry point may issue a new code."""
        try:
            return bool(self.library.config.get("sync_allow_pairing", True))
        except Exception:
            return True

    def start_sync_server(self, host: str | None = None):
        """Start the sync server. Only call this from a worker thread."""
        server = self.get_sync_server()
        if not server.running:
            if host:
                server.start(host=host, port=configured_sync_port(self.library.config))
            else:
                server.start(port=configured_sync_port(self.library.config))
            self._warm_sync_hashes()
        return server

    def _warm_sync_hashes(self) -> None:
        """Hash the library in the background so the first manifest is quick."""
        thread = getattr(self, "_sync_warm_thread", None)
        if thread is not None and thread.is_alive():
            return

        def work() -> None:
            try:
                from .sync.manifest import warm_hash_cache

                warm_hash_cache(self.library.db)
            except Exception:
                logging.getLogger(__name__).debug("sync hash warm-up failed", exc_info=True)

        thread = threading.Thread(target=work, name="musika-sync-warm", daemon=True)
        self._sync_warm_thread = thread
        thread.start()

    def stop_sync_server(self) -> None:
        """Stop the server if it is running; safe to call more than once."""
        server = getattr(self, "_sync_server", None)
        if server is not None and getattr(server, "running", False):
            try:
                server.stop()
            except Exception:
                pass

    def start_sync_server_async(self, on_ready=None) -> None:
        """Start the server off the GTK loop and call ``on_ready(server, error)``."""
        server = self.get_sync_server()
        if server.running:
            if on_ready is not None:
                on_ready(server, None)
            return

        def work() -> None:
            try:
                self.start_sync_server()
            except Exception as exc:
                error = str(exc) or "Could not start the sync server"
                GLib.idle_add(self._sync_server_ready, on_ready, None, error)
            else:
                GLib.idle_add(self._sync_server_ready, on_ready, server, "")

        threading.Thread(
            target=work, name="musika-sync-server-start", daemon=True
        ).start()

    def ensure_sync_server(self, on_ready=None) -> None:
        """Pairing entry point: enforce the pairing switch, then start the server."""
        if not self.sync_allow_pairing():
            if on_ready is not None:
                self._sync_server_ready(on_ready, None, PAIRING_DISABLED_MESSAGE)
            return
        self.start_sync_server_async(on_ready)

    def stop_sync_server_async(self, on_done=None) -> None:
        """Stop the server on a worker and call ``on_done()`` on the main loop."""
        server = getattr(self, "_sync_server", None)
        if server is None or not getattr(server, "running", False):
            if on_done is not None:
                GLib.idle_add(self._sync_stop_done, on_done)
            return

        def work() -> None:
            try:
                self.stop_sync_server()
            finally:
                GLib.idle_add(self._sync_stop_done, on_done)

        threading.Thread(
            target=work, name="musika-sync-server-stop", daemon=True
        ).start()

    def _sync_server_ready(self, on_ready, server, error: str) -> bool:
        if on_ready is not None:
            try:
                on_ready(server, error)
            except Exception:
                pass
        return False

    def _sync_stop_done(self, on_done) -> bool:
        if on_done is not None:
            try:
                on_done()
            except Exception:
                pass
        return False

    # -------------------------------------------------------- USB transport

    def usb_tunnel_active(self) -> bool:
        tunnel = getattr(self, "_usb_tunnel", None)
        return bool(tunnel is not None and getattr(tunnel, "active", False))

    def has_usb_paired_device(self) -> bool:
        try:
            devices = self.library.db.sync_devices() or []
        except Exception:
            return False
        for device in devices:
            settings = device.get("settings") or {}
            if isinstance(settings, dict) and settings.get("transport") == "usb":
                return True
        return False

    def prepare_usb_tunnel(self, *, loopback_only: bool = False):
        """Start the sync server and bridge it to the phone with adb reverse.

        Runs on a worker thread: it shells out to adb. The returned port is the
        one the phone's stored ``127.0.0.1`` URL must use. ``loopback_only``
        keeps the server off the LAN, which is what an unattended launch should
        do unless the user opted into the LAN server.
        """
        from .sync import adb as usb

        adb = usb.find_adb(self.library.config)
        if not adb:
            raise usb.AdbError(
                "adb was not found. Install Android platform-tools, then plug the "
                "phone in with USB debugging on."
            )
        device = usb.choose_device(usb.adb_devices(adb))
        port = configured_sync_port(self.library.config) or usb.free_port()
        try:
            # A stable port keeps the phone's saved loopback URL working on the
            # next launch; random ports are only used when nothing is configured.
            self.library.config.set("sync_port", port)
        except Exception:
            pass
        server = self.start_sync_server(host="127.0.0.1" if loopback_only else None)
        port = int(getattr(server, "port", port) or port)
        self.stop_usb_tunnel()
        tunnel = usb.UsbTunnel(adb, device["serial"], port).open()
        self._usb_tunnel = tunnel
        self._usb_serial = str(device.get("serial") or "")
        self._usb_port = port
        return server, self._usb_serial, port

    def stop_usb_tunnel(self) -> None:
        """Remove the adb reverse mapping; safe to call when none is active."""
        tunnel = getattr(self, "_usb_tunnel", None)
        self._usb_tunnel = None
        self._usb_serial = ""
        self._usb_port = 0
        if tunnel is not None:
            try:
                tunnel.close()
            except Exception:
                pass

    def usb_pairing_async(self, on_ready=None, *, loopback_only: bool = False) -> None:
        """Prepare the tunnel off the GTK loop, then ``on_ready(server, serial, port, error)``."""

        def work() -> None:
            try:
                server, serial, port = self.prepare_usb_tunnel(loopback_only=loopback_only)
            except Exception as exc:
                error = str(exc) or "USB sync is not available"
                GLib.idle_add(self._usb_ready, on_ready, None, "", 0, error)
            else:
                GLib.idle_add(self._usb_ready, on_ready, server, serial, port, "")

        threading.Thread(target=work, name="musika-usb-tunnel", daemon=True).start()

    def _usb_ready(self, on_ready, server, serial, port, error) -> bool:
        if on_ready is not None:
            try:
                on_ready(server, serial, port, error)
            except Exception:
                pass
        return False

    # --------------------------------------------------- launch sync lifecycle

    def _on_sync_realize(self, *_args) -> None:
        if self._sync_launch_queued:
            return
        self._sync_launch_queued = True
        GLib.idle_add(self._maybe_start_sync_on_launch)

    def _maybe_start_sync_on_launch(self) -> bool:
        """Start once after the window is realised when the user opted in."""
        if self._sync_launch_attempted:
            return False
        self._sync_launch_attempted = True
        if getattr(self, "_quitting", False):
            return False
        try:
            devices = len(self.library.db.sync_devices() or [])
        except Exception:
            devices = 0
        start_usb = getattr(self, "usb_pairing_async", None)
        if devices > 0 and callable(start_usb):
            # A paired phone may be on the far end of a cable, with no Wi-Fi in
            # common. Opening the tunnel is silent and costs nothing when adb or
            # the cable is missing; the phone then falls back to loopback. The
            # server stays on loopback unless the user asked for the LAN one.
            start_usb(
                self._on_launch_usb_ready,
                loopback_only=not self.sync_start_on_launch_wanted(),
            )
            return False
        if not should_start_sync_on_launch(self.library.config, devices):
            return False
        self.start_sync_server_async(self._on_launch_sync_ready)
        return False

    def _on_launch_sync_ready(self, _server, error: str) -> bool:
        if error:
            self.toast(f"Could not start the sync server: {error}")
        return False

    def _on_launch_usb_ready(self, _server, _serial, _port, error: str) -> bool:
        if error:
            # Silent by default: most launches happen with the cable unplugged.
            logging.getLogger(__name__).debug("USB sync not connected: %s", error)
            if self.sync_start_on_launch_wanted():
                self.start_sync_server_async(self._on_launch_sync_ready)
        return False

    def sync_start_on_launch_wanted(self) -> bool:
        try:
            devices = len(self.library.db.sync_devices() or [])
        except Exception:
            devices = 0
        return should_start_sync_on_launch(self.library.config, devices)

    # -------------------------------------------------- metadata and curation

    @staticmethod
    def _is_local_track(track) -> bool:
        return (
            track is not None
            and not getattr(track, "stream_url", None)
            and not getattr(track, "radio", False)
        )

    def _open_tag_editor(self, tracks, *, album=None) -> None:
        """Open the one tag editor, replacing any dialog already open."""
        from .widgets.tag_editor import TagEditorDialog

        old = self._tag_editor
        if old is not None:
            self._tag_editor = None
            try:
                old.close()
            except Exception:
                pass
        dialog = TagEditorDialog(self, self.library, list(tracks), album=album)
        dialog.connect("closed", self._on_tag_editor_closed)
        self._tag_editor = dialog
        dialog.present(self)

    def _on_tag_editor_closed(self, dialog, *_args) -> None:
        if self._tag_editor is dialog:
            self._tag_editor = None

    def edit_track_tags(self, track) -> None:
        """Edit the tags of one local track."""
        if track is None:
            return
        if not self._is_local_track(track):
            self.toast("Only local files can be edited")
            return
        self._open_tag_editor([track])

    def edit_tracks_tags(self, tracks) -> None:
        """Edit the tags of a selection, ignoring streams and radio."""
        tracks = list(tracks or [])
        local = [track for track in tracks if self._is_local_track(track)]
        if not local:
            self.toast(
                "No tracks selected"
                if not tracks
                else "Only local files can be edited"
            )
            return
        self._open_tag_editor(local)

    def edit_album_tags(self, album) -> None:
        """Edit album-level fields and the per-track titles of one album."""
        if isinstance(album, int):
            album = self.library.db.album(album)
        if album is None:
            self.toast("That album is no longer in the library")
            return
        album_id = getattr(album, "id", None)
        if album_id is None:
            self.toast("That album is no longer in the library")
            return
        try:
            tracks = self.library.db.album_tracks(album_id)
        except Exception:
            tracks = []
        local = [track for track in tracks if self._is_local_track(track)]
        if not local:
            self.toast(
                "That album has no tracks to edit"
                if not tracks
                else "Only local files can be edited"
            )
            return
        self._open_tag_editor(local, album=album)

    def undo_last_tag_edit(self) -> None:
        """Restore the last undo batch on a worker; never block the main loop."""
        batch_id = self.library.config.get("last_tag_undo")
        if not batch_id:
            self.toast("No tag edit to undo")
            return
        from . import tagedit

        def work() -> None:
            try:
                count = tagedit.undo_batch(batch_id)
            except tagedit.TagWriteError as exc:
                GLib.idle_add(self._on_undo_failed, str(exc) or "The undo failed")
                return
            except Exception as exc:
                GLib.idle_add(self._on_undo_failed, str(exc) or "The undo failed")
                return
            GLib.idle_add(self._on_undo_done, count)

        self.toast("Undoing last tag edit…")
        threading.Thread(
            target=work, name="musika-tag-undo", daemon=True
        ).start()

    def _on_undo_failed(self, message: str) -> bool:
        self.toast(message)
        return False

    def _on_undo_done(self, count: int) -> bool:
        self.library.config.set("last_tag_undo", "")
        self._refresh_after_curation()
        files = f"file{'s' if count != 1 else ''}"
        scanner = getattr(self.library, "scanner", None)
        if scanner is not None and getattr(scanner, "running", False):
            self.toast(f"Restored {count} {files}; the next scan will refresh the library")
            return False
        # Undo rewrites each file, so the mtime bump lets an incremental scan
        # re-read it and bring the database back in line with the old tags.
        if self.library.start_scan():
            self.toast(f"Restored {count} {files}; refreshing metadata…")
        else:
            self.toast(f"Restored {count} {files}")
        return False

    def _refresh_after_curation(self) -> None:
        """Drop cached art, tell the library, and reload the affected views."""
        covers = getattr(self.library, "covers", None)
        if covers is not None and hasattr(covers, "clear"):
            try:
                covers.clear()
            except Exception:
                pass
        emit = getattr(self.library, "emit", None)
        if callable(emit):
            try:
                emit("changed")
            except Exception:
                pass
        for name in ("home", "playlists", "favourites", "history"):
            view = getattr(self, f"{name}_view", None)
            if view is not None and hasattr(view, "reload"):
                try:
                    view.reload()
                    self._stale_views.discard(name)
                except Exception:
                    pass
        self._reload_view(self._current_view)

    def export_curation(self, path):
        """Write a curation backup and return its payload."""
        from . import backup

        try:
            payload = backup.export_curation(
                path,
                include_history=True,
                db=self.library.db,
                config=self.library.config,
            )
        except Exception as exc:
            self.toast(f"Backup failed: {exc}")
            return None
        counts = payload.get("counts") or {}
        tracks = int(counts.get("tracks") or 0)
        playlists = int(counts.get("playlists") or 0)
        self.toast(
            f"Backed up {tracks} track{'s' if tracks != 1 else ''} and "
            f"{playlists} playlist{'s' if playlists != 1 else ''}"
        )
        return payload

    def import_curation(self, path, *, replace: bool = False):
        """Merge or replace curation and refresh every affected view."""
        from . import backup

        try:
            report = backup.import_curation(
                path,
                replace=replace,
                include_history=True,
                db=self.library.db,
                config=self.library.config,
            )
        except ValueError as exc:
            self.toast(str(exc) or "That file is not a Musika curation backup")
            return None
        except Exception as exc:
            self.toast(f"Restore failed: {exc}")
            return None
        self._refresh_after_curation()
        message = (
            f"Restored {report.matched} track"
            f"{'s' if report.matched != 1 else ''}"
        )
        if report.skipped:
            message += f", {report.skipped} skipped"
        self.toast(message)
        return report

    def apply_auto_advance(self) -> None:
        view = getattr(self, "visualizer_view", None)
        if view is not None and hasattr(view, "apply_auto_advance"):
            view.apply_auto_advance()

    # --------------------------------------------------------------- grid zoom

    def metrics(self) -> Metrics:
        return Metrics.from_config(self.library.config)

    def _step_grid_scale(self, delta: float) -> None:
        self._set_grid_scale(self.metrics().scale + delta)

    def _set_grid_scale(self, value: float) -> None:
        scale = clamp_scale(value)
        if scale != self.metrics().scale:
            self.library.config.set("grid_scale", scale)
        self.apply_grid_scale()

    def apply_grid_scale(self) -> None:
        if self.nav.get_visible_page() is not self._root_page:
            self._pop_to_root()
        # Metric-dependent widgets take their sizes at construction time, so the
        # grid views are dropped and rebuilt at the new scale. The Big Grid and
        # the Visualiser keep their own full-screen scale and stay untouched.
        for name in ("home", "albums", "radio", "favourites", "compilations",
                     "songs", "artists", "genres", "playlists", "health", "history"):
            view = getattr(self, f"{name}_view", None)
            if view is not None:
                self.stack.remove(view)
                delattr(self, f"{name}_view")
        if getattr(self, "search_view", None) is not None:
            self.stack.remove(self.search_view)
            self.search_view = None
        self._stale_views.clear()
        self._ensure_view(self._current_view)
        self._update_visible_page()
        prefs = getattr(self, "_preferences", None)
        if prefs is not None and hasattr(prefs, "sync_grid_scale"):
            prefs.sync_grid_scale(self.metrics().scale)
        self.toast(f"Grid size {self.metrics().percent}%")

    # ------------------------------------------------------------- sleep timer

    def _on_sleep_timer(self, _action, param) -> None:
        value = param.get_string()
        if value == "off":
            self.cancel_sleep_timer()
            self.toast("Sleep timer off")
            return
        self.cancel_sleep_timer()
        if value == "track":
            current = self.player.current
            if current is None:
                self.toast("Start something playing first")
                return
            if current.is_radio:
                self.toast("End of track is not available for radio")
                return
            self._sleep_until_track = True
            self._sleep_track_handler = self.player.connect(
                "position-changed", self._on_sleep_position_changed
            )
            self.toast("Playback will stop at the end of this track")
            return
        try:
            minutes = int(value)
        except (TypeError, ValueError):
            return
        if self.player.current is None:
            self.toast("Start something playing first")
            return
        self._sleep_volume = self.player.volume
        self._sleep_source = GLib.timeout_add_seconds(
            minutes * 60, self._on_sleep_expired
        )
        self.toast(f"Sleep timer set for {minutes} minutes")

    def _on_sleep_position_changed(self, _player, position: float, duration: float) -> None:
        if not self._sleep_until_track or duration <= 0:
            return
        if position < duration - 0.3:
            return
        self._sleep_until_track = False
        if self._sleep_track_handler:
            self.player.disconnect(self._sleep_track_handler)
            self._sleep_track_handler = 0
        GLib.idle_add(self._stop_for_sleep)

    def _on_sleep_expired(self) -> bool:
        self._sleep_source = 0
        self._fade_and_stop()
        return False

    def _fade_and_stop(self) -> None:
        level = self.player.volume
        self._sleep_volume = level
        steps = 20

        def step(index: int = 0) -> bool:
            if index >= steps:
                self._sleep_fade_source = 0
                self._stop_for_sleep()
                return False
            self.player.set_volume(level * (1.0 - (index / steps)))
            self._sleep_fade_source = GLib.timeout_add(100, step, index + 1)
            return False

        if level <= 0.01:
            self._stop_for_sleep()
            return
        step()

    def _stop_for_sleep(self) -> bool:
        self.player.stop()
        if self._sleep_volume is not None:
            self.player.set_volume(self._sleep_volume)
            self._sleep_volume = None
        self.toast("Sleep timer stopped playback")
        return False

    def cancel_sleep_timer(self) -> None:
        if self._sleep_source:
            GLib.source_remove(self._sleep_source)
            self._sleep_source = 0
        if self._sleep_fade_source:
            GLib.source_remove(self._sleep_fade_source)
            self._sleep_fade_source = 0
        if self._sleep_track_handler:
            self.player.disconnect(self._sleep_track_handler)
            self._sleep_track_handler = 0
        if self._sleep_volume is not None:
            self.player.set_volume(self._sleep_volume)
            self._sleep_volume = None
        self._sleep_until_track = False

    def _on_equalizer_closed(self, *_args) -> None:
        self._equalizer_dialog = None

    def on_providers_saved(self, changed: int) -> None:
        self.toast("Assistant settings updated" if changed else "No changes")
        if self._assistant_page is not None:
            self._assistant_page.refresh_models()

    # ------------------------------------------------------- mini player / tray

    def _on_close_to_tray(self, action: Gio.SimpleAction, value) -> None:
        enabled = value.get_boolean()
        action.set_state(value)
        self.library.config.set("close_to_tray", enabled)

    def set_tray(self, tray) -> None:
        self._tray = tray

    def toggle_mini_player(self) -> None:
        if self._mini is not None:
            self.show_main()
        else:
            self.open_mini_player()

    def open_mini_player(self) -> None:
        if self._mini is None:
            self._mini = MiniPlayer(self, self.library, self.player)
        self.hide()
        self._mini.present()

    def show_main(self) -> None:
        mini = self._mini
        self._mini = None
        if mini is not None:
            mini.destroy()
        self.present()
        app = self.get_application()
        if app is not None:
            app.withdraw_notification("musika-tray")

    def quit_app(self) -> None:
        self._quitting = True
        if self._assistant_page is not None:
            self._assistant_page.assistant.cancel()
        self.stop_usb_tunnel()
        self.stop_sync_server()
        app = self.get_application()
        if app is not None:
            app.quit()

    def _notify_tray(self) -> None:
        app = self.get_application()
        if app is None:
            return
        notification = Gio.Notification.new("Musika is still running")
        notification.set_body("Playback continues. Use the tray icon to reopen or quit.")
        notification.set_icon(Gio.ThemedIcon.new(APP_ICON))
        app.send_notification("musika-tray", notification)

    def _update_visible_page(self) -> None:
        if self.root_search.text().strip():
            self._ensure_view("search")
            self.stack.set_visible_child_name("search")
            return
        if (
            self._current_view in ("home", "albums")
            and self.library.db.stats()["tracks"] == 0
        ):
            self.stack.set_visible_child_name("welcome")
            return
        self._ensure_view(self._current_view)
        self.stack.set_visible_child_name(self._current_view)

    def invalidate_favourites(self) -> None:
        self._stale_views.add("favourites")

    def invalidate_home(self) -> None:
        self._stale_views.add("home")

    def refresh_playlists(self) -> None:
        self.playlists_view.reload()

    def _on_library_changed(self, _library=None) -> None:
        # Rebuilding every grid at once after a scan is a visible freeze, so
        # only the visible view is refreshed; the rest reload when opened.
        self._stale_views = {
            "home", "albums", "biggrid", "favourites", "compilations", "songs",
            "artists", "genres", "playlists", "devices", "health", "history",
        }
        self._reload_view(self._current_view)
        if getattr(self, "search_view", None) is not None:
            self.search_view.set_query(self.root_search.text())
        self._update_stats()
        self._update_visible_page()

    def _ensure_view(self, name: str):
        view = getattr(self, f"{name}_view", None)
        if view is not None:
            return view
        factory = self._view_factories.get(name)
        if factory is None:
            return None
        view = factory()
        setattr(self, f"{name}_view", view)
        self.stack.add_named(view, name)
        self._stale_views.discard(name)
        return view

    def _reload_view(self, name: str) -> None:
        view = getattr(self, f"{name}_view", None)
        if view is not None and name in self._stale_views:
            view.reload()
            self._stale_views.discard(name)

    def _update_stats(self) -> None:
        stats = self.library.db.stats()
        if not stats["tracks"]:
            self.stats_label.set_text("No songs yet")
        else:
            self.stats_label.set_text(
                f"{stats['tracks']:,} songs • {stats['albums']:,} albums • "
                f"{format_total_duration(stats['duration'])}"
            )

    # ------------------------------------------------------------------- search

    def show_search(self, query: str) -> None:
        """Show the full results view for a query from anywhere in the app."""
        self._pop_to_root()
        self.root_search.set_text(query)
        self._ensure_view("search")
        self.search_view.set_query(query)
        self.stack.set_visible_child_name("search")

    def focus_search(self) -> None:
        """Focus the search entry on whichever page is visible."""
        page = self.nav.get_visible_page()
        widget = getattr(page, "search_widget", None)
        if widget is None:
            widget = getattr(self._root_page, "search_widget", None)
        if widget is not None:
            widget.focus()

    def _pop_to_root(self) -> None:
        while self.nav.get_visible_page() is not self._root_page:
            if not self.nav.pop():
                break

    # ---------------------------------------------------------------- playback

    def play_tracks(self, tracks, index: int = 0) -> None:
        if not tracks:
            return
        self.player.play_tracks(tracks, index)
        self.player.play()

    def play_radio(self, station) -> None:
        self.player.play_tracks([station.to_track()], 0)
        self.player.play()

    def play_online(self, url: str) -> None:
        """Queue a YouTube video/playlist and start it. Safe to call from D-Bus."""
        from . import stream as stream_module

        url = (url or "").strip()
        if not url:
            self.toast("No link to play")
            return
        self.toast("Loading from YouTube…")

        def work() -> None:
            try:
                tracks = stream_module.tracks_for(url, self.library.config)
            except Exception as exc:
                GLib.idle_add(self.toast, f"YouTube: {exc}")
                return
            GLib.idle_add(self._start_online, tracks)

        threading.Thread(target=work, name="musika-play-online", daemon=True).start()

    def _start_online(self, tracks) -> bool:
        if tracks:
            self.player.play_tracks(tracks, 0)
            self.player.play()
        return False

    def play_shuffled(self, tracks) -> None:
        if not tracks:
            return
        self.player.set_shuffle(True)
        self.player_bar.shuffle_button.set_active(True)
        self.player.play_tracks(tracks, random.randrange(len(tracks)))
        self.player.play()

    def _restore_playback(self) -> bool:
        """Bring back the last local queue, paused, once the window is up."""
        state = getattr(self, "_playback_state", None)
        if state is None:
            return False
        try:
            restored = state.restore()
        except Exception as exc:  # a bad saved state must not block startup
            print(f"Musika: could not restore playback: {exc}", flush=True)
            return False
        if not restored:
            return False
        view = getattr(self, "home_view", None)
        if view is not None and hasattr(view, "reload"):
            view.reload()
        self._stale_views.discard("home")
        self.toast("Queue restored — press play to continue")
        return False

    # -------------------------------------------------------------- navigation

    def open_album(self, album_id: int, focus_track: int | None = None) -> None:
        self._pop_to_root()
        self.nav.push(
            AlbumPage(self, self.library, self.player, album_id, focus_track_id=focus_track)
        )

    def open_track(self, track) -> None:
        """Open the album containing a song and scroll to it."""
        if track is not None and track.album_id:
            self.open_album(track.album_id, focus_track=track.id)

    def open_artist(self, artist_id: int) -> None:
        self._pop_to_root()
        self.nav.push(ArtistPage(self, self.library, self.player, artist_id))

    def open_genre(self, genre: str) -> None:
        self._pop_to_root()
        self.nav.push(GenrePage(self, self.library, self.player, genre))

    def open_playlist(self, playlist_id: int) -> None:
        self._pop_to_root()
        self.nav.push(PlaylistPage(self, self.library, self.player, playlist_id))

    # ------------------------------------------------------------------ library

    def add_music_folder(self) -> None:
        dialog = Gtk.FileDialog(title="Choose a music folder")
        dialog.select_folder(self, None, self._on_folder_chosen)

    def _on_folder_chosen(self, dialog, result) -> None:
        try:
            folder = dialog.select_folder_finish(result)
        except GLib.Error:
            return
        if folder is None:
            return
        path = folder.get_path()
        if not path:
            return
        if self.library.add_folder(path):
            self.toast(f"Added {path}")
            self.show_view("albums")
        else:
            self.toast("That folder is already part of your library")
            self.rescan()

    def rescan(self) -> None:
        if not self.library.config.music_dirs:
            self.toast("Add a music folder first")
            self.add_music_folder()
            return
        if not self.library.start_scan(force=True):
            self.toast("A scan is already running")

    def auto_scan(self) -> None:
        self._update_stats()
        # Let the window paint before building a 600-tile grid, and start the
        # scan only after the first view exists so the two do not compete.
        GLib.timeout_add(120, self._show_initial_view)
        GLib.timeout_add(1500, self._start_initial_scan)

    def _show_initial_view(self) -> bool:
        self._update_visible_page()
        return False

    def _start_initial_scan(self) -> bool:
        self.library.scan_if_needed()
        return False

    # -------------------------------------------------------------------- scan

    def _on_scan_started(self, _library=None) -> None:
        self.scan_stack.set_visible_child_name("spinner")
        self.scan_spinner.start()
        self.stats_label.set_text("Scanning library…")

    def _on_scan_progress(self, _library, done: int, total: int, _filename: str) -> None:
        if total:
            self.stats_label.set_text(f"Scanning {done:,} / {total:,} files…")

    def _on_scan_finished(self, _library, updated: int, added: int, removed: int) -> None:
        self.scan_spinner.stop()
        self.scan_stack.set_visible_child_name("icon")
        self._update_stats()
        self._update_visible_page()
        parts = [f"{added} new"]
        refreshed = max(0, updated - added)
        if refreshed:
            parts.append(f"{refreshed} refreshed")
        if removed:
            parts.append(f"{removed} removed")
        self.toast("Library updated — " + ", ".join(parts))

    # ------------------------------------------------------------------ toasts

    def toast(self, message: str) -> None:
        toast = Adw.Toast.new(message)
        toast.set_timeout(3)
        self.toast_overlay.add_toast(toast)

    def _show_about(self) -> None:
        about = Adw.AboutDialog(
            application_name=APP_NAME,
            application_icon=APP_ICON,
            version=APP_VERSION,
            developer_name="Rob",
            comments="A small local music library and player built with GTK 4 and GStreamer.",
        )
        about.present(self)

    # ------------------------------------------------------------------- close

    def _save_state(self) -> None:
        state = getattr(self, "_playback_state", None)
        if state is not None:
            state.save_now()
        config = self.library.config
        config.set("window_width", self.get_width())
        config.set("window_height", self.get_height())
        config.set("window_maximized", self.is_maximized())
        config.set("sidebar_visible", self.split.get_show_sidebar())

    def _on_close(self, *_args) -> bool:
        self._save_state()
        if self._quitting:
            return False
        tray = self._tray
        if os.environ.get("MUSIKA_DEBUG"):
            print(
                f"Musika: close requested tray={tray is not None} "
                f"available={getattr(tray, 'available', False)} "
                f"setting={self.library.config.get('close_to_tray', True)}",
                flush=True,
            )
        if (
            tray is not None
            and tray.available
            and bool(self.library.config.get("close_to_tray", True))
        ):
            self.hide()
            self._notify_tray()
            return True
        if self._assistant_page is not None:
            self._assistant_page.assistant.cancel()
        self.stop_usb_tunnel()
        self.stop_sync_server()
        return False
