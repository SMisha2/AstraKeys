"""Platform-specific guidance for global keyboard input."""

from __future__ import annotations

import os
import platform
from collections.abc import Mapping


def keyboard_input_notice(
    *,
    system: str | None = None,
    env: Mapping[str, str] | None = None,
    is_macos_trusted: bool | None = None,
) -> str | None:
    """Return a short capability notice, or None when no special action is needed."""
    current_system = system or platform.system()
    environment = os.environ if env is None else env

    if current_system == "Darwin" and is_macos_trusted is False:
        return "macos_permissions"
    if current_system == "Linux":
        if environment.get("WAYLAND_DISPLAY"):
            return "wayland_limited"
        if not environment.get("DISPLAY"):
            return "x_server_missing"
    return None
