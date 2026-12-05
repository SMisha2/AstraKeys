from __future__ import annotations

import subprocess

from astrakeys_core.platform_input import (
    activate_roblox_application,
    keyboard_input_notice,
)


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



def test_linux_prefers_wmctrl_for_window_activation():
    calls = []

    def fake_run(arguments, **kwargs):
        calls.append((arguments, kwargs))
        return subprocess.CompletedProcess(arguments, 0, stdout="", stderr="")

    assert activate_roblox_application(
        system="Linux",
        which=lambda name: f"/usr/bin/{name}" if name == "wmctrl" else None,
        run=fake_run,
    )
    assert calls[0][0] == ["/usr/bin/wmctrl", "-a", "Roblox"]
    assert calls[0][1]["timeout"] == 4


def test_linux_falls_back_to_xdotool_when_wmctrl_cannot_activate():
    calls = []

    def fake_run(arguments, **kwargs):
        calls.append(arguments)
        if arguments[1:3] == ["search", "--onlyvisible"]:
            return subprocess.CompletedProcess(
                arguments, 0, stdout="123\n456\n", stderr=""
            )
        if arguments[1:2] == ["-a"]:
            return subprocess.CompletedProcess(arguments, 1, stdout="", stderr="no match")
        return subprocess.CompletedProcess(arguments, 0, stdout="", stderr="")

    assert activate_roblox_application(
        system="Linux",
        which=lambda name: f"/usr/bin/{name}",
        run=fake_run,
    )
    assert calls == [
        ["/usr/bin/wmctrl", "-a", "Roblox"],
        ["/usr/bin/xdotool", "search", "--onlyvisible", "--name", "Roblox"],
        ["/usr/bin/xdotool", "windowactivate", "--sync", "123"],
    ]


def test_linux_activation_fails_when_no_focus_tool_is_installed():
    assert not activate_roblox_application(
        system="Linux", which=lambda _name: None, run=lambda *_args, **_kwargs: None
    )


def test_macos_uses_osascript_to_activate_roblox():
    calls = []

    def fake_run(arguments, **kwargs):
        calls.append(arguments)
        return subprocess.CompletedProcess(arguments, 0, stdout="", stderr="")

    assert activate_roblox_application(
        system="Darwin",
        which=lambda name: "/usr/bin/osascript" if name == "osascript" else None,
        run=fake_run,
    )
    assert calls == [
        ["/usr/bin/osascript", "-e", 'tell application "Roblox" to activate']
    ]


def test_macos_activation_fails_when_automation_is_not_available():
    assert not activate_roblox_application(
        system="Darwin", which=lambda _name: None, run=lambda *_args, **_kwargs: None
    )


def test_activation_returns_false_when_the_os_command_fails():
    def fake_run(arguments, **kwargs):
        return subprocess.CompletedProcess(arguments, 1, stdout="", stderr="denied")

    assert not activate_roblox_application(
        system="Darwin",
        which=lambda _name: "/usr/bin/osascript",
        run=fake_run,
    )
