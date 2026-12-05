"""Platform-specific guidance for global keyboard input."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from collections.abc import Mapping
from collections.abc import Callable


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

def activate_roblox_application(
    *,
    system: str | None = None,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess] | None = None,
) -> bool:
    """Best-effort focus activation without shell parsing or external dependencies.

    Windows keeps its existing Win32 implementation. Linux can use wmctrl or
    xdotool when installed; macOS uses the built-in osascript command.
    """
    current_system = system or platform.system()
    find_executable = shutil.which if which is None else which
    run_process = subprocess.run if run is None else run

    def execute(arguments: list[str]) -> subprocess.CompletedProcess | None:
        try:
            return run_process(
                arguments,
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None

    if current_system == "Darwin":
        osascript = find_executable("osascript")
        if not osascript:
            return False
        result = execute(
            [osascript, "-e", 'tell application "Roblox" to activate']
        )
        return result is not None and result.returncode == 0

    if current_system == "Linux":
        wmctrl = find_executable("wmctrl")
        if wmctrl:
            result = execute([wmctrl, "-a", "Roblox"])
            if result is not None and result.returncode == 0:
                return True

        xdotool = find_executable("xdotool")
        if not xdotool:
            return False
        search = execute(
            [xdotool, "search", "--onlyvisible", "--name", "Roblox"]
        )
        if search is None or search.returncode != 0:
            return False

        for window_id in search.stdout.split():
            activated = execute(
                [xdotool, "windowactivate", "--sync", window_id]
            )
            if activated is not None and activated.returncode == 0:
                return True
    return False
