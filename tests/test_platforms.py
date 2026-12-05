from pathlib import Path

import pytest

from astrakeys_core.platforms import (
    LINUX,
    MACOS,
    WINDOWS,
    current_platform,
    is_wayland_session,
    keyboard_permission_hint,
    supports_windows_window_management,
    user_data_directory,
)


@pytest.mark.parametrize(
    ("sys_platform", "expected"),
    [
        ("win32", WINDOWS),
        ("darwin", MACOS),
        ("linux", LINUX),
        ("linux2", LINUX),
        ("freebsd14", "other"),
    ],
)
def test_current_platform_maps_supported_desktop_systems(sys_platform, expected):
    assert current_platform(sys_platform) == expected


def test_windows_user_data_uses_appdata():
    result = user_data_directory(
        "AstraKeys",
        platform_name=WINDOWS,
        env={"APPDATA": r"C:\Users\Tester\AppData\Roaming"},
        home=Path("/home/tester"),
    )
    assert result == Path(r"C:\Users\Tester\AppData\Roaming") / "AstraKeys"


def test_windows_user_data_has_a_home_fallback():
    result = user_data_directory(
        "AstraKeys", platform_name=WINDOWS, env={}, home="/home/tester"
    )
    assert result == Path("/home/tester/AppData/Roaming/AstraKeys")


def test_macos_user_data_uses_application_support():
    result = user_data_directory(
        "AstraKeys", platform_name=MACOS, env={}, home="/Users/tester"
    )
    assert result == Path("/Users/tester/Library/Application Support/AstraKeys")


def test_linux_user_data_respects_xdg_data_home():
    result = user_data_directory(
        "AstraKeys",
        platform_name=LINUX,
        env={"XDG_DATA_HOME": "/mnt/user-data"},
        home="/home/tester",
    )
    assert result == Path("/mnt/user-data/AstraKeys")


def test_linux_user_data_uses_xdg_default():
    result = user_data_directory(
        "AstraKeys", platform_name=LINUX, env={}, home="/home/tester"
    )
    assert result == Path("/home/tester/.local/share/AstraKeys")


@pytest.mark.parametrize("name", ["", ".", "..", "folder/name", r"folder\name"])
def test_user_data_rejects_directory_traversal(name):
    with pytest.raises(ValueError):
        user_data_directory(name, platform_name=LINUX, env={}, home="/home/tester")


def test_wayland_detection_uses_session_type_or_display():
    assert is_wayland_session({"XDG_SESSION_TYPE": "wayland"})
    assert is_wayland_session({"WAYLAND_DISPLAY": "wayland-0"})
    assert not is_wayland_session({"XDG_SESSION_TYPE": "x11"})


def test_platform_guidance_mentions_wayland_limitations():
    hint = keyboard_permission_hint(LINUX, env={"XDG_SESSION_TYPE": "wayland"})
    assert "Wayland" in hint
    assert "X11" in hint


def test_window_management_remains_windows_only():
    assert supports_windows_window_management(WINDOWS)
    assert not supports_windows_window_management(LINUX)
    assert not supports_windows_window_management(MACOS)
