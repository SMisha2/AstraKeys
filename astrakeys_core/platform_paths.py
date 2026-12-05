"""Portable per-user data locations for the AstraKeys desktop application."""

from __future__ import annotations

import os
import platform
from collections.abc import Mapping
from pathlib import Path


def application_data_dir(
    app_name: str = "AstraKeys",
    *,
    system: str | None = None,
    env: Mapping[str, str] | None = None,
    home: str | Path | None = None,
) -> Path:
    """Return the platform-standard writable data directory for *app_name*.

    Windows deliberately keeps the existing %APPDATA% location so upgrades
    preserve all user settings. macOS uses ~/Library/Application Support and
    Linux follows XDG_DATA_HOME (defaulting to ~/.local/share).
    """
    name = str(app_name).strip()
    if not name or name in {".", ".."} or Path(name).name != name:
        raise ValueError("app_name must be a non-empty directory name")

    current_system = system or platform.system()
    environment = os.environ if env is None else env
    home_path = Path(home).expanduser() if home is not None else Path.home()

    if current_system == "Windows":
        root = Path(environment.get("APPDATA") or home_path / "AppData" / "Roaming")
    elif current_system == "Darwin":
        root = home_path / "Library" / "Application Support"
    elif current_system == "Linux":
        configured = environment.get("XDG_DATA_HOME", "")
        xdg_root = Path(configured).expanduser() if configured else Path()
        root = (
            xdg_root
            if configured and xdg_root.is_absolute()
            else home_path / ".local" / "share"
        )
    else:
        root = home_path / ".local" / "share"

    return root / name
