"""Cross-platform locations for AstraKeys per-user data.

This module is intentionally side-effect free: it resolves paths but never
creates directories. The application bootstrap or the persistence operation
that needs a path is responsible for creating it.
"""

from __future__ import annotations

import os
import platform
from collections.abc import Mapping
from pathlib import Path


def user_data_dir(
    app_name: str = "AstraKeys",
    *,
    system: str | None = None,
    home: str | os.PathLike[str] | None = None,
    environ: Mapping[str, str] | None = None,
) -> Path:
    """Return the platform-native per-user data directory for app_name.

    Windows preserves its existing APPDATA/AstraKeys location.
    macOS uses ~/Library/Application Support/AstraKeys.
    Linux follows XDG_DATA_HOME or defaults to ~/.local/share/AstraKeys.
    Relative XDG values are ignored as required by the specification.

    Optional arguments make path policy deterministic in unit tests and allow
    callers to resolve paths for another platform without global monkeypatches.
    """
    name = str(app_name).strip()
    if not name or name in {".", ".."} or "/" in name or "\\" in name:
        raise ValueError("app_name must be a non-empty single directory name")

    operating_system = (system or platform.system()).strip()
    user_home = Path(home).expanduser() if home is not None else Path.home()
    environment = os.environ if environ is None else environ

    if operating_system == "Windows":
        roaming = str(environment.get("APPDATA", "")).strip()
        base = (
            Path(roaming).expanduser()
            if roaming
            else user_home / "AppData" / "Roaming"
        )
    elif operating_system == "Darwin":
        base = user_home / "Library" / "Application Support"
    else:
        xdg_data_home = str(environment.get("XDG_DATA_HOME", "")).strip()
        xdg_path = Path(xdg_data_home).expanduser() if xdg_data_home else None
        base = (
            xdg_path
            if xdg_path is not None and xdg_path.is_absolute()
            else user_home / ".local" / "share"
        )

    return base / name
