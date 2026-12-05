from __future__ import annotations

from pathlib import Path

import pytest

from astrakeys_core.platform_paths import application_data_dir


def test_windows_keeps_existing_appdata_location(tmp_path):
    result = application_data_dir(
        system="Windows",
        env={"APPDATA": str(tmp_path / "Roaming")},
        home=tmp_path,
    )

    assert result == tmp_path / "Roaming" / "AstraKeys"


def test_windows_uses_legacy_fallback_when_appdata_is_missing(tmp_path):
    result = application_data_dir(system="Windows", env={}, home=tmp_path)

    assert result == tmp_path / "AppData" / "Roaming" / "AstraKeys"


def test_macos_uses_application_support(tmp_path):
    result = application_data_dir(system="Darwin", env={}, home=tmp_path)

    assert result == tmp_path / "Library" / "Application Support" / "AstraKeys"


def test_linux_honors_absolute_xdg_data_home(tmp_path):
    root = tmp_path / "xdg-data"
    result = application_data_dir(
        system="Linux",
        env={"XDG_DATA_HOME": str(root)},
        home=tmp_path,
    )

    assert result == root / "AstraKeys"


def test_linux_uses_xdg_default(tmp_path):
    result = application_data_dir(system="Linux", env={}, home=tmp_path)

    assert result == tmp_path / ".local" / "share" / "AstraKeys"


def test_linux_ignores_relative_xdg_data_home(tmp_path):
    result = application_data_dir(
        system="Linux",
        env={"XDG_DATA_HOME": "relative/path"},
        home=tmp_path,
    )

    assert result == tmp_path / ".local" / "share" / "AstraKeys"


@pytest.mark.parametrize("name", ["", ".", "..", "../outside", "folder/name"])
def test_app_name_must_be_a_single_directory_name(name):
    with pytest.raises(ValueError):
        application_data_dir(name, system="Linux", env={}, home=Path("/tmp"))
