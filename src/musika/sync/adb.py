"""USB sync transport: reach the desktop sync server through ``adb reverse``.

The phone cannot open a socket to the desktop over USB by itself. ``adb`` can
bridge the two ends: after ``adb reverse tcp:PORT tcp:PORT`` the phone's own
``127.0.0.1:PORT`` is forwarded to the desktop's ``127.0.0.1:PORT``, where the
ordinary ``musika-sync/1`` server is already listening. Nothing about the
protocol changes — the phone just pairs with a loopback URL instead of the LAN
address, and every later sync keeps working while the tunnel is up.

This module is pure: it finds the adb binary, parses ``adb devices -l``, picks
the right phone and runs ``adb reverse``. No GTK and no database.
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

ADB_TIMEOUT = 20.0
USB_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
DEVICE_STATES = frozenset({"device", "unauthorized", "offline", "bootloader", "recovery"})

Runner = Callable[[Sequence[str]], subprocess.CompletedProcess]


class AdbError(RuntimeError):
    """A USB transport failure with a message fit for a toast."""


def find_adb(
    config: Mapping | None = None,
    *,
    env: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> str | None:
    """Locate ``adb``: explicit setting, environment, SDK install, then ``PATH``.

    ``config`` may carry ``adb_path``; ``MUSIKA_ADB`` overrides the search.
    The SDK candidates cover the layout used by Android Studio and by the
    ``scripts/android-env.sh`` helper in this repository.
    """
    environ = os.environ if env is None else env
    if config is not None:
        try:
            configured = str(config.get("adb_path") or "").strip()
        except Exception:
            configured = ""
        if configured:
            path = Path(configured).expanduser()
            return str(path) if path.is_file() else None
    override = (environ.get("MUSIKA_ADB") or "").strip()
    if override:
        path = Path(override).expanduser()
        return str(path) if path.is_file() else None
    for root in (environ.get("ANDROID_HOME"), environ.get("ANDROID_SDK_ROOT")):
        if root:
            candidate = Path(root).expanduser() / "platform-tools" / "adb"
            if candidate.is_file():
                return str(candidate)
    home = Path(environ.get("HOME") or "~").expanduser()
    for candidate in (
        home / "Android" / "Sdk" / "platform-tools" / "adb",
        home / "Android" / "sdk" / "platform-tools" / "adb",
    ):
        if candidate.is_file():
            return str(candidate)
    return which("adb")


def parse_devices(text: str) -> list[dict[str, str]]:
    """Parse ``adb devices -l`` into serial/state/model rows.

    The daemon prints a ``List of devices attached`` header plus one line per
    transport; anything before the header (the occasional warning) is ignored.
    """
    devices: list[dict[str, str]] = []
    started = False
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("List of devices"):
            started = True
            continue
        if not started:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        row = {"serial": parts[0], "state": parts[1]}
        for part in parts[2:]:
            key, _, value = part.partition(":")
            if key and value and key in {"product", "model", "device", "transport_id"}:
                row[key] = value
        devices.append(row)
    return devices


def choose_device(devices: Iterable[Mapping[str, str]]) -> dict[str, str]:
    """The single authorised USB phone, or a message explaining what is wrong."""
    rows = [dict(row) for row in devices or ()]
    ready = [row for row in rows if row.get("state") == "device"]
    if len(ready) == 1:
        return ready[0]
    if not ready:
        if any(row.get("state") == "unauthorized" for row in rows):
            raise AdbError(
                "The phone is connected but has not authorised USB debugging. "
                "Unlock it and accept the prompt."
            )
        raise AdbError("No phone is connected over USB.")
    serials = ", ".join(row.get("serial", "?") for row in ready)
    raise AdbError(f"More than one phone is connected over USB ({serials}).")


def _default_runner(cmd: Sequence[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(cmd),
        capture_output=True,
        text=True,
        timeout=ADB_TIMEOUT,
        check=False,
    )


def _run(adb: str, args: Sequence[str], runner: Runner | None = None) -> str:
    """Run one adb command and return stdout, turning failures into AdbError."""
    cmd = [adb, *args]
    run = runner or _default_runner
    try:
        result = run(cmd)
    except FileNotFoundError as exc:
        raise AdbError(f"adb was not found at {adb}") from exc
    except subprocess.TimeoutExpired as exc:
        raise AdbError("adb did not answer in time") from exc
    except OSError as exc:
        raise AdbError(f"Could not run adb: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        detail = re.sub(r"^adb: ", "", detail)
        raise AdbError(detail or f"adb exited with status {result.returncode}")
    return result.stdout or ""


def adb_devices(adb: str, *, runner: Runner | None = None) -> list[dict[str, str]]:
    """``adb devices -l``, parsed."""
    return parse_devices(_run(adb, ["devices", "-l"], runner))


def _port_available(port: int, host: str) -> bool:
    if not 1 <= int(port) <= 65535:
        return False
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, int(port)))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def free_port(preferred: int = DEFAULT_PORT, host: str = "") -> int:
    """``preferred`` when it is free, otherwise an OS-chosen free port."""
    try:
        wanted = int(preferred)
    except (TypeError, ValueError):
        wanted = 0
    if wanted and _port_available(wanted, host):
        return wanted
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


class UsbTunnel:
    """One ``adb reverse`` mapping: phone ``127.0.0.1:port`` -> desktop ``port``.

    The same port number is used on both ends, so the URL the phone stores
    (``http://127.0.0.1:<port>``) keeps working for every later sync while the
    tunnel is up.
    """

    def __init__(
        self,
        adb: str,
        serial: str,
        port: int,
        *,
        runner: Runner | None = None,
    ) -> None:
        self.adb = str(adb)
        self.serial = str(serial)
        self.port = int(port)
        self._runner = runner
        self.active = False

    def open(self) -> "UsbTunnel":
        _run(
            self.adb,
            ["-s", self.serial, "reverse", f"tcp:{self.port}", f"tcp:{self.port}"],
            self._runner,
        )
        self.active = True
        return self

    def close(self) -> None:
        if not self.active:
            return
        try:
            _run(
                self.adb,
                ["-s", self.serial, "reverse", "--remove", f"tcp:{self.port}"],
                self._runner,
            )
        except AdbError:
            pass
        finally:
            self.active = False

    def __enter__(self) -> "UsbTunnel":
        return self.open()

    def __exit__(self, *_exc) -> None:
        self.close()
