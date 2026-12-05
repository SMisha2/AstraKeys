from __future__ import annotations

from astrakeys_core.platform_input import keyboard_input_notice


def test_macos_warns_when_accessibility_trust_is_missing():
    assert keyboard_input_notice(
        system="Darwin", env={}, is_macos_trusted=False
    ) == "macos_permissions"


def test_macos_does_not_warn_when_input_access_is_trusted():
    assert keyboard_input_notice(
        system="Darwin", env={}, is_macos_trusted=True
    ) is None


def test_wayland_warns_about_limited_global_input():
    assert keyboard_input_notice(
        system="Linux",
        env={"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"},
    ) == "wayland_limited"


def test_linux_without_x_server_warns():
    assert keyboard_input_notice(system="Linux", env={}) == "x_server_missing"


def test_x11_linux_needs_no_special_notice():
    assert keyboard_input_notice(system="Linux", env={"DISPLAY": ":0"}) is None


def test_windows_needs_no_special_notice():
    assert keyboard_input_notice(system="Windows", env={}) is None
