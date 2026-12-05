from astrakeys_core.platform_support import (
    app_data_directory,
    is_windows,
    keyboard_input_guidance,
    platform_name,
    should_poll_pedal_with_winapi,
    supports_native_window_tracking,
)


def test_platform_names_are_normalized():
    assert platform_name("win32") == "windows"
    assert platform_name("Windows") == "windows"
    assert platform_name("darwin") == "macos"
    assert platform_name("linux") == "linux"
    assert platform_name("linux2") == "linux"
    assert platform_name("freebsd") == "unknown"


def test_only_windows_uses_native_window_tracking_and_pedal_polling():
    assert is_windows("win32")
    assert supports_native_window_tracking("win32")
    assert should_poll_pedal_with_winapi("win32")
    for system in ("linux", "darwin"):
        assert not supports_native_window_tracking(system)
        assert not should_poll_pedal_with_winapi(system)


def test_windows_data_directory_uses_roaming_appdata_when_available(tmp_path):
    result = app_data_directory(
        system="win32",
        environ={"APPDATA": str(tmp_path / "Roaming")},
        home=tmp_path,
    )
    assert result == tmp_path / "Roaming" / "AstraKeys"


def test_windows_data_directory_has_a_safe_home_fallback(tmp_path):
    assert app_data_directory(
        system="win32", environ={}, home=tmp_path
    ) == tmp_path / "AppData" / "Roaming" / "AstraKeys"


def test_macos_data_directory_uses_application_support(tmp_path):
    assert app_data_directory(
        system="darwin", environ={}, home=tmp_path
    ) == tmp_path / "Library" / "Application Support" / "AstraKeys"


def test_linux_data_directory_prefers_absolute_xdg_data_home(tmp_path):
    xdg = tmp_path / "xdg-data"
    assert app_data_directory(
        system="linux", environ={"XDG_DATA_HOME": str(xdg)}, home=tmp_path
    ) == xdg / "AstraKeys"


def test_linux_data_directory_ignores_relative_xdg_data_home(tmp_path):
    assert app_data_directory(
        system="linux", environ={"XDG_DATA_HOME": "relative/path"}, home=tmp_path
    ) == tmp_path / ".local" / "share" / "AstraKeys"


def test_macos_explains_accessibility_permission():
    guidance = keyboard_input_guidance(system="darwin")
    assert guidance is not None
    assert "Accessibility" in guidance


def test_linux_wayland_without_xwayland_is_explained():
    guidance = keyboard_input_guidance(
        system="linux", display=None, wayland_display="wayland-0"
    )
    assert guidance is not None
    assert "XWayland" in guidance


def test_linux_wayland_with_xwayland_explains_limited_scope():
    guidance = keyboard_input_guidance(
        system="linux", display=":0", wayland_display="wayland-0"
    )
    assert guidance is not None
    assert "limited" in guidance


def test_windows_does_not_show_unix_keyboard_guidance():
    assert keyboard_input_guidance(system="win32") is None


def test_linux_x11_with_display_needs_no_keyboard_guidance():
    assert keyboard_input_guidance(system="linux", display=":0") is None


def test_linux_without_display_explains_keyboard_requirement():
    guidance = keyboard_input_guidance(system="linux", display=None)
    assert guidance is not None
    assert "DISPLAY" in guidance
