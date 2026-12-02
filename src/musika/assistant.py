"""In-app assistant: drives `opencode run` with the Musika-only agent."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Optional

import gi

gi.require_version("GLib", "2.0")
gi.require_version("GObject", "2.0")
from gi.repository import GLib, GObject

PROJECT_ROOT = Path(__file__).resolve().parents[2]

OPENCODE_CANDIDATES = (
    "~/.opencode/bin/opencode",
    "~/.local/bin/opencode",
    "~/.bun/bin/opencode",
    "~/bin/opencode",
    "/usr/local/bin/opencode",
    "/usr/bin/opencode",
    "/opt/opencode/bin/opencode",
)


def find_opencode(config=None) -> Optional[str]:
    """Locate the OpenCode CLI for GUI sessions with a minimal PATH."""
    configured = ""
    if config is not None:
        configured = (config.get("opencode_bin") or "").strip()
    env_override = os.environ.get("MUSIKA_OPENCODE_BIN", "").strip()
    configured = env_override or configured
    if configured:
        path = Path(os.path.expanduser(configured))
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)

    found = shutil.which("opencode")
    if found:
        return found

    for candidate in OPENCODE_CANDIDATES:
        path = Path(os.path.expanduser(candidate))
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None

TOOL_LABELS = {
    "musika_get_library_stats": "Checking the library",
    "musika_search_library": "Searching the library",
    "musika_show_tracks": "Picking songs",
    "musika_propose_playlist": "Drafting a playlist",
    "musika_propose_playlist_update": "Refining the playlist",
    "musika_find_online": "Searching YouTube",
    "musika_play_online": "Fetching from YouTube",
    "musika_list_tracks": "Reading tracks",
    "musika_list_albums": "Reading albums",
    "musika_list_artists": "Reading artists",
    "musika_list_genres": "Reading genres",
    "musika_list_playlists": "Reading playlists",
    "musika_get_album": "Looking up an album",
    "musika_get_artist": "Looking up an artist",
    "musika_get_playlist": "Looking up a playlist",
    "musika_create_playlist": "Creating a playlist",
    "musika_rename_playlist": "Renaming a playlist",
    "musika_delete_playlist": "Deleting a playlist",
    "musika_add_to_playlist": "Adding tracks to a playlist",
    "musika_remove_from_playlist": "Removing tracks from a playlist",
    "musika_play": "Starting playback",
    "musika_pause": "Pausing",
    "musika_resume": "Resuming",
    "musika_toggle_playback": "Toggling playback",
    "musika_stop": "Stopping playback",
    "musika_next_track": "Skipping ahead",
    "musika_previous_track": "Going back a track",
    "musika_seek": "Seeking",
    "musika_set_volume": "Changing volume",
    "musika_set_shuffle": "Changing shuffle",
    "musika_set_repeat": "Changing repeat",
    "musika_queue_tracks": "Updating the queue",
    "musika_clear_queue": "Clearing the queue",
    "musika_scan_library": "Scanning for music",
    "musika_add_music_folder": "Adding a folder",
    "musika_set_theme": "Changing the theme",
    "musika_get_status": "Checking playback",
}


def tool_label(tool: str) -> str:
    return TOOL_LABELS.get(tool, "Working")


def parse_card(output: object) -> Optional[dict]:
    """Return the card payload buried in a tool result, if there is one."""
    if not isinstance(output, str) or '"card"' not in output:
        return None
    try:
        data = json.loads(output)
    except ValueError:
        return None
    if isinstance(data, dict) and isinstance(data.get("card"), str):
        return data
    return None


class Assistant(GObject.Object):
    __gtype_name__ = "MusikaAssistant"

    __gsignals__ = {
        "started": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "text": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "tool": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "card": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "finished": (GObject.SignalFlags.RUN_FIRST, None, (bool, str)),
    }

    TIMEOUT_SECONDS = 180

    def __init__(self, config) -> None:
        super().__init__()
        self.config = config
        self.session_id: str = config.get("assistant_session") or ""
        self._proc: Optional[subprocess.Popen] = None
        self._thread: Optional[threading.Thread] = None
        self._cancel = threading.Event()
        self._timer: Optional[threading.Timer] = None
        self._last_tool = ""

    @property
    def busy(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def new_conversation(self) -> None:
        self.cancel()
        self.session_id = ""
        self.config.set("assistant_session", "")

    def cancel(self) -> None:
        self._cancel.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def ask(self, prompt: str) -> bool:
        prompt = prompt.strip()
        if not prompt or self.busy:
            return False
        binary = find_opencode(self.config)
        if binary is None:
            GLib.idle_add(
                self.emit,
                "finished",
                False,
                "OpenCode CLI not found. Set its path under AI Providers…, or install it "
                "at ~/.opencode/bin/opencode.",
            )
            return False

        command = [
            binary,
            "run",
            "--standalone",
            "--agent",
            "musika",
            "--format",
            "json",
            "--archived",
            "--title",
            "Musika Assistant",
        ]
        model = (self.config.get("assistant_model") or "").strip()
        if model:
            command += ["--model", model]
        if self.session_id:
            command += ["--session", self.session_id]
        command.append(prompt)

        self._cancel.clear()
        self._last_tool = ""
        # Never inherit the host agent's session identity: the app may itself be
        # launched from an OpenCode shell.
        env = os.environ.copy()
        for key in ("OPENCODE_SESSION_ID", "OPENCODE_CLIENT", "OPENCODE_TERMINAL", "OPENCODE", "AI_AGENT"):
            env.pop(key, None)
        from .secrets import environment as secret_environment

        env.update(secret_environment())
        binary_dir = str(Path(binary).parent)
        env["PATH"] = binary_dir + os.pathsep + env.get("PATH", "")
        try:
            self._proc = subprocess.Popen(
                command,
                cwd=str(PROJECT_ROOT),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                env=env,
            )
        except OSError as exc:
            GLib.idle_add(self.emit, "finished", False, f"Could not start OpenCode: {exc}")
            return False

        self.emit("started")
        self._thread = threading.Thread(target=self._run, name="musika-assistant", daemon=True)
        self._thread.start()
        self._timer = threading.Timer(self.TIMEOUT_SECONDS, self._on_timeout)
        self._timer.daemon = True
        self._timer.start()
        return True

    def _on_timeout(self) -> None:
        self._cancel.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass

    def _save_session(self, session_id: str) -> bool:
        self.session_id = session_id
        self.config.set("assistant_session", session_id)
        return False

    def _run(self) -> None:
        proc = self._proc
        if proc is None:
            return
        stderr_lines: list[str] = []

        def drain_stderr() -> None:
            assert proc.stderr is not None
            for line in proc.stderr:
                stderr_lines.append(line.rstrip())

        drain_thread = threading.Thread(target=drain_stderr, daemon=True)
        drain_thread.start()

        received_text = False
        received_card = False
        protocol_error = ""
        seen_parts: set[str] = set()
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue

            event_type = event.get("type")
            part = event.get("part") or {}
            session_id = event.get("sessionID") or ""
            if session_id and session_id != self.session_id:
                GLib.idle_add(self._save_session, session_id)

            if event_type == "text":
                text = part.get("text") or ""
                if text:
                    received_text = True
                    GLib.idle_add(self.emit, "text", text)
            elif event_type == "tool_use":
                tool = part.get("tool") or ""
                if tool:
                    self._last_tool = tool
                    GLib.idle_add(self.emit, "tool", tool_label(tool))
                state = part.get("state") or {}
                part_id = part.get("partID") or part.get("id") or ""
                if state.get("status") == "completed" and part_id not in seen_parts:
                    seen_parts.add(part_id)
                    card = parse_card(state.get("output"))
                    if card is not None:
                        received_card = True
                        GLib.idle_add(self.emit, "card", card)
            elif event_type == "error":
                error = event.get("error") or {}
                if isinstance(error, dict):
                    protocol_error = error.get("message") or json.dumps(error)
                else:
                    protocol_error = str(error)

        code = proc.wait()
        drain_thread.join(timeout=2)
        if self._timer is not None:
            self._timer.cancel()

        if self._cancel.is_set():
            GLib.idle_add(self.emit, "finished", False, "Cancelled.")
            return
        if code != 0 or protocol_error:
            detail = protocol_error or "\n".join(stderr_lines[-6:]) or f"OpenCode exited with {code}."
            GLib.idle_add(self.emit, "finished", False, detail.strip())
        elif not received_text and not received_card:
            GLib.idle_add(self.emit, "finished", False, "OpenCode returned no answer.")
        else:
            GLib.idle_add(self.emit, "finished", True, "")
