"""Pair a phone: one-time QR code and fallback URL.

The dialog is the desktop half of ``musika-sync/1`` pairing (§3 of
``docs/sync-protocol.md``). It asks :mod:`musika.sync.pairing` for a live code,
renders the ``musika://pair?...`` payload as a QR image with segno and waits for
the phone to redeem the code by watching the ``sync_devices`` table.

Everything except the PNG rendering and the widget tree is a pure function so
the countdown, address choice and "a new device appeared" rule can be tested
without a display. The server is started on a worker thread if the user asks for
it; the GTK loop only ever sees an ``idle_add`` result.
"""

from __future__ import annotations

import io
import math
import socket
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Pango", "1.0")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango

import segno

from ..sync.pairing import PairCode, new_pair_code, pair_uri

QR_SIZE = 240
QR_BORDER = 4
QR_ERROR = "m"
COUNTDOWN_MS = 500
POLL_MS = 1000
WILDCARD_HOSTS = frozenset({"", "0.0.0.0", "::", "[::]", "*"})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "[::1]", "localhost"})


# ------------------------------------------------------------------ helpers


def is_loopback(host: str | None) -> bool:
    value = (host or "").strip().lower()
    return value in LOOPBACK_HOSTS or value.startswith("127.")


def lan_address(socket_factory=None) -> str:
    """Best-effort primary non-loopback IPv4, falling back to 127.0.0.1.

    The UDP ``connect`` only asks the routing table which source address a LAN
    packet would use; it sends nothing. ``socket_factory`` is injectable so the
    selection rule can be tested without a real interface.
    """
    make = socket_factory or socket.socket
    sock = None
    try:
        sock = make(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("192.0.2.1", 80))  # TEST-NET-1: never routed
        address = str(sock.getsockname()[0] or "")
        if address and not is_loopback(address):
            return address
    except Exception:
        pass
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
    try:
        address = socket.gethostbyname(socket.gethostname())
        if address and not is_loopback(address):
            return address
    except Exception:
        pass
    return "127.0.0.1"


def server_host(address: tuple[str, int] | None) -> str:
    """Host to put in the QR: the bound address, or the LAN one for a wildcard."""
    host = (address or (None, 0))[0]
    if not host or str(host).strip().lower() in WILDCARD_HOSTS:
        return lan_address()
    return str(host)


def format_remaining(seconds: float) -> str:
    """``m:ss`` left on the code, rounded up so 1:59 is never shown as 1:58."""
    seconds = max(0.0, float(seconds or 0.0))
    total = int(math.ceil(seconds))
    return f"{total // 60}:{total % 60:02d}"


def countdown_state(seconds: float) -> str:
    """``live`` or ``expired`` for a remaining-seconds value."""
    return "live" if float(seconds or 0.0) > 0.0 else "expired"


def countdown_text(seconds: float) -> str:
    """The sentence under the QR, shared by the dialog and the tests."""
    if countdown_state(seconds) == "expired":
        return "This code has expired"
    return f"Code expires in {format_remaining(seconds)}"


def qr_png(uri: str, *, size: int = QR_SIZE, border: int = QR_BORDER) -> bytes:
    """Render ``uri`` as PNG bytes, scaled so the symbol is about ``size`` px."""
    qr = segno.make(uri, error=QR_ERROR, micro=False)
    modules = qr.symbol_size(scale=1, border=border)[0]
    scale = max(1, int(round(float(size) / max(1, modules))))
    buffer = io.BytesIO()
    qr.save(buffer, kind="png", scale=scale, border=border, dark="#000000", light="#ffffff")
    return buffer.getvalue()


def qr_texture(uri: str, *, size: int = QR_SIZE):
    """A ``Gdk.Texture`` for the QR, built from the in-memory PNG."""
    return Gdk.Texture.new_from_bytes(GLib.Bytes.new(qr_png(uri, size=size)))


class PairingSession:
    """One live pair code plus the rule that decides when a phone has joined.

    ``baseline`` is the set of device ids that already existed when the dialog
    opened; only an id outside it counts as newly paired. Once a device has been
    reported the session reports nothing further, so the dialog can call
    ``on_paired`` exactly once.
    """

    def __init__(
        self,
        host: str,
        port: int,
        *,
        name: str | None = None,
        baseline=(),
    ) -> None:
        self.host = str(host)
        self.port = int(port)
        self.name = name
        self.seen: set[str] = {str(item) for item in baseline}
        self.paired_id: str | None = None
        self.code: PairCode | None = None
        self.uri = ""
        self.refresh()

    def refresh(self, now: float | None = None) -> PairCode:
        """Create a new code, invalidating the previous one."""
        self.code = new_pair_code(self.host, self.port, name=self.name, now=now)
        self.uri = pair_uri(self.code.payload)
        return self.code

    @property
    def payload(self) -> dict:
        return dict(self.code.payload) if self.code is not None else {}

    @property
    def code_text(self) -> str:
        return self.code.code if self.code is not None else ""

    @property
    def fallback_url(self) -> str:
        return str(self.payload.get("url", ""))

    def remaining(self, now: float | None = None) -> float:
        if self.code is None:
            return 0.0
        if now is None:
            return self.code.remaining()
        return max(0.0, self.code.expires_at - float(now))

    def expired(self, now: float | None = None) -> bool:
        return self.remaining(now) <= 0.0

    def observe(self, devices) -> dict | None:
        """Return a newly paired device row, or ``None``.

        Every device in ``devices`` is remembered, so an id that was present
        before the dialog opened can never look new.
        """
        if self.paired_id is not None:
            return None
        fresh: list[dict] = []
        for device in devices or ():
            if not isinstance(device, dict):
                continue
            device_id = str(device.get("id") or "")
            if not device_id:
                continue
            if device_id not in self.seen:
                fresh.append(device)
            self.seen.add(device_id)
        if not fresh:
            return None
        self.paired_id = str(fresh[0].get("id"))
        return fresh[0]


def _describe(widget, text: str) -> None:
    """Give a widget a tooltip and an accessible label where GTK allows it."""
    widget.set_tooltip_text(text)
    try:
        widget.update_property([Gtk.AccessibleProperty.LABEL], [text])
    except Exception:
        pass


# ------------------------------------------------------------------- dialog


class PairDeviceDialog(Adw.Dialog):
    """Show a one-time QR code and close when a phone pairs."""

    __gtype_name__ = "MusikaPairDeviceDialog"

    def __init__(
        self,
        server,
        database,
        on_paired=None,
        parent=None,
        *,
        host: str | None = None,
        usb: bool = False,
    ) -> None:
        super().__init__(title="Pair over USB" if usb else "Pair a phone")
        self.server = server
        self.database = database
        self._on_paired = on_paired
        self.parent_window = parent
        self.host_override = host
        self.usb = bool(usb)
        self._alive = True
        self._paired = False
        self._session: PairingSession | None = None
        self._countdown_source = 0
        self._poll_source = 0
        self._copy_source = 0
        self._expired = False

        self.set_content_width(520)
        self.set_content_height(660)
        self.connect("closed", self._on_closed)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        header.set_title_widget(
            Adw.WindowTitle(title="Pair over USB" if self.usb else "Pair a phone")
        )
        toolbar.add_top_bar(header)

        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._error_page = self._build_error_page()
        self._pair_page = self._build_pair_page()
        self._stack.add_named(self._error_page, "error")
        self._stack.add_named(self._pair_page, "pair")
        toolbar.set_content(self._stack)
        self.set_child(toolbar)

        self._refresh_state()

    # --------------------------------------------------------- construction

    def _build_error_page(self) -> Adw.StatusPage:
        page = Adw.StatusPage()
        page.set_icon_name("network-offline-symbolic")
        page.set_title("Sync server is not running")
        page.set_description(
            "Pairing needs the local sync server. Start it here and the QR code "
            "will appear."
        )
        self._start_button = Gtk.Button(label="Start sync server")
        self._start_button.add_css_class("suggested-action")
        self._start_button.add_css_class("pill")
        self._start_button.set_halign(Gtk.Align.CENTER)
        self._start_button.connect("clicked", self._start_server)
        _describe(self._start_button, "Start the local sync server")
        page.set_child(self._start_button)
        return page

    def _build_pair_page(self) -> Gtk.Widget:
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        body.add_css_class("pair-device")
        body.set_valign(Gtk.Align.CENTER)

        heading = Gtk.Label(
            label="Scan with Musika on your phone", xalign=0.5
        )
        heading.add_css_class("title-2")
        heading.set_wrap(True)
        heading.set_justify(Gtk.Justification.CENTER)
        body.append(heading)

        hint_text = (
            "Keep the phone plugged in. On the phone open Sync and type the "
            "address below with the code — no camera or Wi-Fi needed."
            if self.usb
            else "Open Musika on the phone, choose Pair, and point the camera "
            "at this code."
        )
        hint = Gtk.Label(label=hint_text, xalign=0.5)
        hint.add_css_class("dim-label")
        hint.add_css_class("caption")
        hint.set_wrap(True)
        hint.set_justify(Gtk.Justification.CENTER)
        body.append(hint)

        self._qr_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._qr_frame.add_css_class("pair-qr-frame")
        self._qr_frame.set_halign(Gtk.Align.CENTER)
        self._qr_picture = Gtk.Picture()
        self._qr_picture.set_size_request(QR_SIZE, QR_SIZE)
        self._qr_picture.set_can_shrink(False)
        self._qr_picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        _describe(self._qr_picture, "QR code for pairing this phone")
        self._qr_frame.append(self._qr_picture)
        body.append(self._qr_frame)

        self._code_label = Gtk.Label(label="", xalign=0.5)
        self._code_label.add_css_class("pair-code")
        self._code_label.set_selectable(True)
        _describe(self._code_label, "One-time pairing code")
        body.append(self._code_label)

        self._countdown_label = Gtk.Label(label="", xalign=0.5)
        self._countdown_label.add_css_class("dim-label")
        self._countdown_label.add_css_class("caption")
        self._countdown_label.add_css_class("pair-countdown")
        body.append(self._countdown_label)

        self._waiting = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._waiting.set_halign(Gtk.Align.CENTER)
        self._spinner = Gtk.Spinner()
        self._waiting.append(self._spinner)
        waiting_label = Gtk.Label(label="Waiting for your phone…")
        waiting_label.add_css_class("dim-label")
        waiting_label.add_css_class("caption")
        self._waiting.append(waiting_label)
        body.append(self._waiting)

        fallback = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        fallback.set_halign(Gtk.Align.CENTER)
        fallback.add_css_class("pair-fallback")
        self._url_label = Gtk.Label(label="", xalign=0.0)
        self._url_label.add_css_class("pair-url")
        self._url_label.set_selectable(True)
        self._url_label.set_ellipsize(Pango.EllipsizeMode.END)
        self._url_label.set_hexpand(True)
        _describe(self._url_label, "Pairing address to type on the phone")
        fallback.append(self._url_label)

        self._copy_button = Gtk.Button()
        self._copy_button.set_icon_name("edit-copy-symbolic")
        self._copy_button.add_css_class("flat")
        _describe(self._copy_button, "Copy pairing address")
        self._copy_button.connect("clicked", self._copy_url)
        fallback.append(self._copy_button)
        body.append(fallback)

        type_hint = Gtk.Label(
            label="Then enter the code above if the camera cannot scan.",
            xalign=0.5,
        )
        type_hint.add_css_class("dim-label")
        type_hint.add_css_class("caption")
        type_hint.set_wrap(True)
        type_hint.set_justify(Gtk.Justification.CENTER)
        body.append(type_hint)

        self._new_button = Gtk.Button(label="New code")
        self._new_button.add_css_class("suggested-action")
        self._new_button.add_css_class("pill")
        self._new_button.set_halign(Gtk.Align.CENTER)
        self._new_button.set_visible(False)
        self._new_button.connect("clicked", self._new_code)
        _describe(self._new_button, "Create a new pairing code")
        body.append(self._new_button)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(460)
        clamp.set_tightening_threshold(400)
        clamp.set_child(body)
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(clamp)
        return scroller

    # -------------------------------------------------------------- state

    def _refresh_state(self) -> None:
        if not getattr(self.server, "running", False):
            self._session = None
            self._stop_timers()
            self._stack.set_visible_child_name("error")
            return
        self._stack.set_visible_child_name("pair")
        if self._session is None:
            self._start_session()

    def _start_session(self) -> None:
        address = getattr(self.server, "address", None)
        host = self.host_override or server_host(address)
        port = int((address or (host, 0))[1] or getattr(self.server, "port", 0) or 0)
        try:
            devices = self.database.sync_devices()
        except Exception:
            devices = []
        baseline = [d.get("id") for d in devices if isinstance(d, dict)]
        self._session = PairingSession(
            host,
            port,
            name=getattr(self.server, "name", None),
            baseline=[b for b in baseline if b],
        )
        self._render_code()
        self._start_timers()

    def _render_code(self) -> None:
        session = self._session
        if session is None:
            return
        try:
            self._qr_picture.set_paintable(qr_texture(session.uri))
        except Exception:
            self._qr_picture.set_paintable(None)
        self._code_label.set_text(session.code_text)
        self._url_label.set_text(session.fallback_url)
        self._set_expired(session.expired())
        self._update_countdown()

    def _update_countdown(self) -> None:
        session = self._session
        if session is None:
            return
        remaining = session.remaining()
        self._countdown_label.set_text(countdown_text(remaining))
        expired = countdown_state(remaining) == "expired"
        if expired != self._expired:
            self._set_expired(expired)

    def _set_expired(self, expired: bool) -> None:
        self._expired = bool(expired)
        if self._expired:
            self._qr_frame.add_css_class("pair-qr-expired")
            self._countdown_label.add_css_class("error")
            self._spinner.stop()
            self._waiting.set_visible(False)
        else:
            self._qr_frame.remove_css_class("pair-qr-expired")
            self._countdown_label.remove_css_class("error")
            self._waiting.set_visible(True)
            self._spinner.start()
        self._new_button.set_visible(self._expired)

    # ------------------------------------------------------------- timers

    def _start_timers(self) -> None:
        self._stop_timers()
        self._countdown_source = GLib.timeout_add(COUNTDOWN_MS, self._tick)
        self._poll_source = GLib.timeout_add(POLL_MS, self._poll)

    def _stop_timers(self) -> None:
        for name in ("_countdown_source", "_poll_source"):
            source = getattr(self, name, 0)
            if source:
                try:
                    GLib.source_remove(source)
                except Exception:
                    pass
                setattr(self, name, 0)

    def _tick(self) -> bool:
        if not self._alive or self._session is None:
            self._countdown_source = 0
            return GLib.SOURCE_REMOVE
        self._update_countdown()
        return GLib.SOURCE_CONTINUE

    def _poll(self) -> bool:
        if not self._alive or self._session is None:
            self._poll_source = 0
            return GLib.SOURCE_REMOVE
        try:
            devices = self.database.sync_devices()
        except Exception:
            return GLib.SOURCE_CONTINUE
        device = self._session.observe(devices)
        if device is None:
            return GLib.SOURCE_CONTINUE
        self._poll_source = 0
        self._finish(device)
        return GLib.SOURCE_REMOVE

    # ------------------------------------------------------------ actions

    def _new_code(self, *_args) -> None:
        if self._session is None or not self._alive:
            return
        self._session.refresh()
        self._render_code()

    def _copy_url(self, *_args) -> None:
        address = self._session.fallback_url if self._session is not None else ""
        if not address:
            return
        clipboard = Gdk.Display.get_default().get_clipboard()
        if clipboard is None:
            return
        clipboard.set(address)
        self._copy_button.set_icon_name("object-select-symbolic")
        _describe(self._copy_button, "Pairing address copied")
        self._stop_copy_timer()
        self._copy_source = GLib.timeout_add(1400, self._reset_copy_icon)

    def _stop_copy_timer(self) -> None:
        if self._copy_source:
            try:
                GLib.source_remove(self._copy_source)
            except Exception:
                pass
            self._copy_source = 0

    def _reset_copy_icon(self) -> bool:
        self._copy_source = 0
        if not self._alive:
            return GLib.SOURCE_REMOVE
        self._copy_button.set_icon_name("edit-copy-symbolic")
        _describe(self._copy_button, "Copy pairing address")
        return GLib.SOURCE_REMOVE

    def _start_server(self, *_args) -> None:
        if not self._alive:
            return
        self._start_button.set_sensitive(False)
        self._start_button.set_label("Starting…")

        def work() -> None:
            try:
                address = self.server.start()
            except Exception as exc:  # reported on the main loop, never raised
                GLib.idle_add(self._server_started, None, str(exc) or "Start failed")
            else:
                GLib.idle_add(self._server_started, address, None)

        threading.Thread(target=work, name="musika-pair-server", daemon=True).start()

    def _server_started(self, address, error) -> bool:
        if not self._alive:
            return GLib.SOURCE_REMOVE
        if error or not getattr(self.server, "running", False):
            self._start_button.set_sensitive(True)
            self._start_button.set_label("Try again")
            self._error_page.set_description(
                "The sync server could not start. " + (error or "")
            )
            return GLib.SOURCE_REMOVE
        self._start_button.set_sensitive(True)
        self._start_button.set_label("Start sync server")
        self._refresh_state()
        return GLib.SOURCE_REMOVE

    def _finish(self, device: dict) -> None:
        if self._paired:
            return
        self._paired = True
        self._stop_timers()
        callback = self._on_paired
        self.close()
        if callback is not None:
            callback(device)

    # ------------------------------------------------------------- closing

    def _on_closed(self, *_args) -> None:
        self._alive = False
        self._stop_timers()
        self._stop_copy_timer()
        self._session = None
