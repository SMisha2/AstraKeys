from pathlib import Path

import pytest

from astrakeys_core.paths import user_data_dir


def test_windows_uses_existing_appdata_location(tmp_path):
    roaming = tmp_path / "Roaming"
    result = user_data_dir(
        system="Windows",
        home=tmp_path,
        environ={"APPDATA": str(roaming)},
    )
    assert result == roaming / "AstraKeys"


def test_windows_falls_back_to_roaming_under_home(tmp_path):
    result = user_data_dir(system="Windows", home=tmp_path, environ={})
    assert result == tmp_path / "AppData" / "Roaming" / "AstraKeys"


def test_macos_uses_application_support(tmp_path):
    result = user_data_dir(system="Darwin", home=tmp_path, environ={})
    assert result == tmp_path / "Library" / "Application Support" / "AstraKeys"


def test_linux_prefers_absolute_xdg_data_home(tmp_path):
    data_home = tmp_path / "xdg-data"
    result = user_data_dir(
        system="Linux",
        home=tmp_path,
        environ={"XDG_DATA_HOME": str(data_home)},
    )
    assert result == data_home / "AstraKeys"


def test_linux_defaults_to_local_share(tmp_path):
    result = user_data_dir(system="Linux", home=tmp_path, environ={})
    assert result == tmp_path / ".local" / "share" / "AstraKeys"


def test_relative_xdg_data_home_is_ignored(tmp_path):
    result = user_data_dir(
        system="Linux",
        home=tmp_path,
        environ={"XDG_DATA_HOME": "relative/path"},
    )
    assert result == tmp_path / ".local" / "share" / "AstraKeys"


@pytest.mark.parametrize(
    "name",
    ["", ".", "..", "subdir/AstraKeys", "subdir\\\\AstraKeys"],
)
def test_app_name_must_be_a_single_directory_name(name, tmp_path):
    with pytest.raises(ValueError):
        user_data_dir(name, system="Linux", home=tmp_path, environ={})


def test_path_resolution_does_not_create_directories(tmp_path):
    result = user_data_dir(system="Linux", home=tmp_path, environ={})
    assert result == tmp_path / ".local" / "share" / "AstraKeys"
    assert not result.exists()
