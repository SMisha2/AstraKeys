"""Windows-native window and physical-key APIs for AstraKeys.

The rest of the application imports this module safely on every platform.
Windows-only libraries are loaded lazily and the backend reports unavailable
capabilities instead of leaking Win32 imports into the GUI or playback logic.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Iterable, Mapping


@dataclass(frozen=True)
class WindowState:
    title: str
    visible: bool
    minimized: bool
    bounds: tuple[int, int, int, int]


class WindowsWindowBackend:
    """Optional wrapper around pywin32 and DWM window APIs."""

    def __init__(
        self,
        *,
        win32gui: Any | None = None,
        win32con: Any | None = None,
        platform_name: str | None = None,
    ):
        self._win32gui = win32gui
        self._win32con = win32con
        self.import_error: Exception | None = None

        if self._win32gui is not None and self._win32con is not None:
            return
        if (platform_name or os.name) != "nt":
            return

        try:
            import win32con as native_win32con
            import win32gui as native_win32gui
        except Exception as exc:  # noqa: BLE001 - optional platform dependency
            self.import_error = exc
            return

        self._win32gui = native_win32gui
        self._win32con = native_win32con

    @property
    def available(self) -> bool:
        return self._win32gui is not None and self._win32con is not None

    def list_visible_windows(
        self,
        *,
        exclude_handles: Iterable[int] = (),
    ) -> list[tuple[str, int]]:
        if not self.available:
            return []

        excluded = {int(handle) for handle in exclude_handles}
        windows: list[tuple[str, int]] = []

        def collect(handle: int, _extra: object) -> bool:
            try:
                if handle in excluded or not self._win32gui.IsWindowVisible(handle):
                    return True
                title = self._win32gui.GetWindowText(handle).strip()
                if not title:
                    return True
                try:
                    class_name = self._win32gui.GetClassName(handle)
                    if class_name in {"Shell_TrayWnd", "Progman", "WorkerW"}:
                        return True
                except Exception:
                    pass
                windows.append((title, int(handle)))
            except Exception:
                pass
            return True

        try:
            self._win32gui.EnumWindows(collect, None)
        except Exception:
            return []
        return sorted(windows, key=lambda item: (item[0].casefold(), item[1]))

    def find_roblox_window(self) -> int | None:
        for title, handle in self.list_visible_windows():
            normalized = title.casefold()
            if "roblox" in normalized and "studio" not in normalized:
                return handle
        return None

    def activate_window(self, handle: int | None) -> bool:
        if not self.available or handle is None:
            return False
        try:
            self._win32gui.ShowWindow(handle, self._win32con.SW_RESTORE)
            self._win32gui.SetForegroundWindow(handle)
            return True
        except Exception:
            return False

    def is_window(self, handle: int | None) -> bool:
        if not self.available or handle is None:
            return False
        try:
            return bool(self._win32gui.IsWindow(handle))
        except Exception:
            return False

    def resolve_window(
        self,
        title: str,
        *,
        preferred_handle: int | None = None,
    ) -> int | None:
        if not self.available or not title:
            return None
        if preferred_handle is not None and self.is_window(preferred_handle):
            try:
                if (
                    self._win32gui.IsWindowVisible(preferred_handle)
                    and self._win32gui.GetWindowText(preferred_handle).strip() == title
                ):
                    return preferred_handle
            except Exception:
                pass

        for window_title, handle in self.list_visible_windows():
            if window_title == title:
                return handle
        return None

    def get_window_state(self, handle: int) -> WindowState | None:
        if not self.is_window(handle):
            return None
        try:
            title = self._win32gui.GetWindowText(handle).strip()
            visible = bool(self._win32gui.IsWindowVisible(handle))
            minimized = bool(self._win32gui.IsIconic(handle))
            left, top, right, bottom = self._win32gui.GetWindowRect(handle)
            return WindowState(
                title=title,
                visible=visible,
                minimized=minimized,
                bounds=(int(left), int(top), int(right), int(bottom)),
            )
        except Exception:
            return None

    def set_caption_colors(
        self,
        handle: int,
        *,
        background: tuple[int, int, int],
        text: tuple[int, int, int],
        border: tuple[int, int, int],
    ) -> bool:
        """Apply DWM caption colors; return False when DWM is unavailable."""
        if not self.available:
            return False
        try:
            import ctypes

            dwmapi = ctypes.WinDLL("dwmapi")
            dwmapi.DwmSetWindowAttribute.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint,
                ctypes.c_void_p,
                ctypes.c_uint,
            ]
            dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

            for attribute, rgb in (
                (35, background),
                (36, text),
                (34, border),
            ):
                red, green, blue = (max(0, min(255, int(value))) for value in rgb)
                colorref = red | (green << 8) | (blue << 16)
                value = ctypes.c_uint(colorref)
                dwmapi.DwmSetWindowAttribute(
                    ctypes.c_void_p(int(handle)),
                    attribute,
                    ctypes.byref(value),
                    ctypes.sizeof(value),
                )
            return True
        except Exception:
            return False


class WindowsKeyStateBackend:
    """Poll physical key state through GetAsyncKeyState on Windows."""

    _KNOWN_VK = {
        "-": 0xBD,
        "=": 0xBB,
        "[": 0xDB,
        "]": 0xDD,
        ";": 0xBA,
        "'": 0xDE,
        ",": 0xBC,
        ".": 0xBE,
        "/": 0xBF,
        "\\": 0xDC,
        "`": 0xC0,
    }

    def __init__(
        self,
        *,
        user32: Any | None = None,
        platform_name: str | None = None,
    ):
        self._user32 = user32
        self.import_error: Exception | None = None
        self._cached_keys: frozenset[str] = frozenset()
        self._cached_vk: dict[str, int] = {}

        if self._user32 is not None or (platform_name or os.name) != "nt":
            return
        try:
            import ctypes

            self._user32 = ctypes.windll.user32
        except Exception as exc:  # noqa: BLE001 - unavailable outside Windows
            self.import_error = exc

    @property
    def available(self) -> bool:
        return self._user32 is not None

    def _virtual_key(self, key: str) -> int | None:
        if key in self._KNOWN_VK:
            return self._KNOWN_VK[key]
        if len(key) != 1:
            return None
        normalized = key.lower()
        if "a" <= normalized <= "z":
            return ord(normalized.upper())
        if "0" <= key <= "9":
            return ord(key)
        try:
            value = int(self._user32.VkKeyScanA(ord(key)))
            if value == -1:
                return None
            virtual_key = value & 0xFF
            return virtual_key or None
        except Exception:
            return None

    def any_pressed(self, keys: Iterable[str]) -> bool:
        if not self.available:
            return False

        current_keys = frozenset(str(key) for key in keys if isinstance(key, str))
        if current_keys != self._cached_keys:
            self._cached_vk = {}
            for key in current_keys:
                virtual_key = self._virtual_key(key)
                if virtual_key is not None:
                    self._cached_vk[key] = virtual_key
            self._cached_keys = current_keys

        for virtual_key in self._cached_vk.values():
            try:
                if int(self._user32.GetAsyncKeyState(virtual_key)) & 0x8000:
                    return True
            except Exception:
                continue
        return False
