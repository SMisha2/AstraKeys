"""Small, testable helpers for OS-specific desktop behavior."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path

WINDOWS = "windows"
LINUX = "linux"
MACOS = "macos"
OTHER = "other"


def current_platform(sys_platform: str | None = None) -> str:
    """Return a stable platform identifier without relying on package imports."""
    value = (sys.platform if sys_platform is None else sys_platform).lower()
    if value == "win32":
        return WINDOWS
    if value == "darwin":
        return MACOS
    if value.startswith("linux"):
        return LINUX
    return OTHER


def user_data_directory(
    app_name: str,
    *,
    platform_name: str | None = None,
    env: Mapping[str, str] | None = None,
    home: str | os.PathLike[str] | None = None,
) -> Path:
    """Return the platform-native per-user data directory for the application."""
    if not app_name or app_name in {".", ".."} or any(
        separator in app_name for separator in ("/", "\\")
    ):
        raise ValueError("app_name must be a single non-empty directory name")

    selected_platform = platform_name or current_platform()
    variables = os.environ if env is None else env
    home_path = Path.home() if home is None else Path(home)

    if selected_platform == WINDOWS:
        base = Path(variables.get("APPDATA") or home_path / "AppData" / "Roaming")
    elif selected_platform == MACOS:
        base = home_path / "Library" / "Application Support"
    else:
        base = Path(variables.get("XDG_DATA_HOME") or home_path / ".local" / "share")

    return base / app_name


def is_wayland_session(env: Mapping[str, str] | None = None) -> bool:
    """Detect Wayland without assuming that XWayland exposes full input control."""
    variables = os.environ if env is None else env
    session_type = str(variables.get("XDG_SESSION_TYPE", "")).strip().lower()
    if session_type:
        return session_type == "wayland"
    return bool(variables.get("WAYLAND_DISPLAY"))


def keyboard_permission_hint(
    platform_name: str | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> str:
    """Return actionable, platform-specific help when global input is unavailable."""
    selected_platform = platform_name or current_platform()
    if selected_platform == MACOS:
        return (
            "Разрешите AstraKeys управление клавиатурой в "
            "System Settings → Privacy & Security → Accessibility, "
            "затем перезапустите приложение."
        )
    if selected_platform == LINUX:
        if is_wayland_session(env):
            return (
                "В Wayland глобальный ввод через pynput ограничен. "
                "Для полноценного управления клавишами используйте сеанс X11; "
                "в XWayland события могут быть доступны не всем приложениям."
            )
        return (
            "Проверьте, что запущен графический сеанс X11 и задана переменная "
            "DISPLAY. Глобальный ввод может быть ограничен удалённым сеансом "
            "или песочницей."
        )
    return "Проверьте разрешения системы и доступность устройства ввода."


def supports_windows_window_management(platform_name: str | None = None) -> bool:
    """Window enumeration/following currently relies on the Windows API."""
    return (platform_name or current_platform()) == WINDOWS
