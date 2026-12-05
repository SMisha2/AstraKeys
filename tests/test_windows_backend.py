from types import SimpleNamespace

from astrakeys_platform.windows import WindowsKeyStateBackend, WindowsWindowBackend


class FakeWin32Gui:
    def __init__(self):
        self.windows = {
            1: {"title": "Roblox", "visible": True, "minimized": False, "bounds": (0, 0, 900, 600), "class": "Game"},
            2: {"title": "Roblox Studio", "visible": True, "minimized": False, "bounds": (0, 0, 900, 600), "class": "Game"},
            3: {"title": "AstraKeys", "visible": True, "minimized": False, "bounds": (0, 0, 500, 500), "class": "Qt"},
            4: {"title": "Hidden", "visible": False, "minimized": False, "bounds": (0, 0, 100, 100), "class": "App"},
            5: {"title": "", "visible": True, "minimized": False, "bounds": (0, 0, 100, 100), "class": "App"},
            6: {"title": "Desktop", "visible": True, "minimized": False, "bounds": (0, 0, 100, 100), "class": "Progman"},
        }
        self.activated = []

    def EnumWindows(self, callback, extra):
        for handle in self.windows:
            callback(handle, extra)

    def IsWindowVisible(self, handle):
        return self.windows[handle]["visible"]

    def IsWindow(self, handle):
        return handle in self.windows

    def IsIconic(self, handle):
        return self.windows[handle]["minimized"]

    def GetWindowText(self, handle):
        return self.windows[handle]["title"]

    def GetClassName(self, handle):
        return self.windows[handle]["class"]

    def GetWindowRect(self, handle):
        return self.windows[handle]["bounds"]

    def ShowWindow(self, handle, command):
        self.activated.append(("restore", handle, command))

    def SetForegroundWindow(self, handle):
        self.activated.append(("focus", handle))


class FakeUser32:
    def __init__(self, pressed=()):
        self.pressed = set(pressed)
        self.calls = []

    def VkKeyScanA(self, char_code):
        return char_code & 0xFF

    def GetAsyncKeyState(self, virtual_key):
        self.calls.append(virtual_key)
        return 0x8000 if virtual_key in self.pressed else 0


def test_window_backend_is_safely_unavailable_off_windows():
    backend = WindowsWindowBackend(platform_name="Linux")

    assert backend.available is False
    assert backend.list_visible_windows() == []
    assert backend.find_roblox_window() is None
    assert backend.activate_window(1) is False


def test_window_backend_lists_only_visible_named_external_windows():
    gui = FakeWin32Gui()
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        platform_name="Windows",
    )

    windows = backend.list_visible_windows(exclude_handles={3})

    assert windows == [("Roblox", 1), ("Roblox Studio", 2)]


def test_window_backend_finds_roblox_player_but_not_studio():
    gui = FakeWin32Gui()
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        platform_name="Windows",
    )

    assert backend.find_roblox_window() == 1


def test_window_backend_resolves_and_reports_target_window():
    gui = FakeWin32Gui()
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        platform_name="Windows",
    )

    assert backend.resolve_window("Roblox", preferred_handle=1) == 1
    assert backend.resolve_window("Roblox", preferred_handle=2) == 1
    state = backend.get_window_state(1)

    assert state is not None
    assert state.title == "Roblox"
    assert state.visible is True
    assert state.minimized is False
    assert state.bounds == (0, 0, 900, 600)


def test_window_backend_activates_selected_window():
    gui = FakeWin32Gui()
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        platform_name="Windows",
    )

    assert backend.activate_window(1) is True
    assert gui.activated == [("restore", 1, 9), ("focus", 1)]


def test_physical_key_backend_is_safely_unavailable_off_windows():
    backend = WindowsKeyStateBackend(platform_name="Linux")

    assert backend.available is False
    assert backend.any_pressed({"-"}) is False


def test_physical_key_backend_maps_keys_and_detects_pressed_state():
    user32 = FakeUser32(pressed={0xBD, ord("A")})
    backend = WindowsKeyStateBackend(user32=user32, platform_name="Windows")

    assert backend.available
    assert backend.any_pressed({"-", "a"}) is True
    assert set(user32.calls) == {0xBD, ord("A")}


def test_physical_key_backend_returns_false_when_no_configured_key_is_down():
    user32 = FakeUser32()
    backend = WindowsKeyStateBackend(user32=user32, platform_name="Windows")

    assert backend.any_pressed({"-", "a", "1"}) is False
