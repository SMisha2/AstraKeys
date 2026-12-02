from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
_SPEC = importlib.util.spec_from_file_location(
    "astrakeys_build_windows", SCRIPTS_DIR / "build_windows.py"
)
assert _SPEC is not None and _SPEC.loader is not None
build_windows = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build_windows)


def test_icon_is_used_when_file_is_under_the_limit(tmp_path):
    icon = tmp_path / "small.ico"
    icon.write_bytes(b"small icon")

    assert build_windows.icon_option(icon) == [
        f"--windows-icon-from-ico={icon}"
    ]


def test_icon_is_skipped_when_file_exceeds_twenty_megabytes(tmp_path):
    icon = tmp_path / "large.ico"
    with icon.open("wb") as stream:
        stream.truncate(build_windows.MAX_ICON_BYTES + 1)

    assert build_windows.icon_option(icon) == []


def test_missing_icon_does_not_break_packaging(tmp_path):
    assert build_windows.icon_option(tmp_path / "missing.ico") == []


def test_repository_icon_is_within_the_configured_limit():
    assert Path(build_windows.ICON_FILE).stat().st_size <= build_windows.MAX_ICON_BYTES
