"""Platform integration adapters for AstraKeys desktop builds."""

from .keyboard import KeyboardBackend, PynputKeyboardBackend
from .windows import WindowsKeyStateBackend, WindowsWindowBackend, WindowState

__all__ = [
    "KeyboardBackend",
    "PynputKeyboardBackend",
    "WindowsKeyStateBackend",
    "WindowsWindowBackend",
    "WindowState",
]
