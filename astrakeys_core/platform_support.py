"""Small, testable OS-specific decisions for the desktop application.

Keep OS detection and user-data paths out of the GUI so they can be
regression-tested on every CI runner without starting Qt or pynput.
"""
from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path


def platform_name(value: str | None = None) -> str:
    """Return one of: windows, macos, linux, or unknown."""
    value = (value or sys.platform).casefold()
    if value in {"win32", "cygwin", "windows"}:
        return "windows"
    if value in {"darwin", "macos", "mac"}:
        return "macos"
    if value.startswith("linux"):
        return "linux"
    return "unknown"


def is_windows(value: str | None = None) -> bool:
    return platform_name(value) == "windows"


def supports_native_window_tracking(value: str | None = None) -> bool:
    """The current app-window picker/anchored overlay uses the Windows API."""
    return is_windows(value)


def should_poll_pedal_with_winapi(value: str | None = None) -> bool:
    """Only Windows has the current GetAsyncKeyState pedal watchdog."""
    return is_windows(value)


def app_data_directory(
    app_name: str = "AstraKeys",
    *,
    system: str | None = None,
    environ: Mapping[str, str] | None = None,
    home: str | Path | None = None,
) -> Path:
    """Resolve a persistent, per-user data directory for each desktop OS."""
    system_name = platform_name(system)
    env = os.environ if environ is None else environ
    user_home = Path(home).expanduser() if home is not None else Path.home()

    if system_name == "windows":
        base_value = env.get("APPDATA")
        base = Path(base_value).expanduser() if base_value else user_home / "AppData" / "Roaming"
    elif system_name == "macos":
        base = user_home / "Library" / "Application Support"
    else:
        xdg_value = env.get("XDG_DATA_HOME", "")
        xdg_path = Path(xdg_value).expanduser() if xdg_value else None
        base = (
            xdg_path
            if xdg_path is not None and xdg_path.is_absolute()
            else user_home / ".local" / "share"
        )

    return base / app_name


def keyboard_input_guidance(
    *,
    system: str | None = None,
    display: str | None = None,
    wayland_display: str | None = None,
) -> str | None:
    """Return actionable, non-privileged setup guidance for pynput users."""
    system_name = platform_name(system)
    if system_name == "macos":
        return (
            "macOS requires AstraKeys to be allowed under System Settings → "
            "Privacy & Security → Accessibility before global keyboard input works."
        )
    if system_name == "linux":
        if wayland_display and not display:
            return (
                "AstraKeys needs an X11/XWayland display for global keyboard input. "
                "A native Wayland session without XWayland is not supported."
            )
        if wayland_display:
            return (
                "On Wayland, keyboard input is limited to applications exposed "
                "through XWayland; use an X11 session for full compatibility."
            )
        if not display:
            return (
                "Linux global keyboard input requires a running X11 display and a "
                "valid DISPLAY environment variable."
            )
    return None
