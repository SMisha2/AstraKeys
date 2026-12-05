"""Platform integration adapters for AstraKeys desktop builds."""

from .audio import AUDIO_AVAILABLE, AudioNotePlayer
from .keyboard import KeyboardBackend, PynputKeyboardBackend
from .windows import WindowsKeyStateBackend, WindowsWindowBackend, WindowState

__all__ = [
    "AUDIO_AVAILABLE",
    "AudioNotePlayer",
    "KeyboardBackend",
    "PynputKeyboardBackend",
    "WindowsKeyStateBackend",
    "WindowsWindowBackend",
    "WindowState",
]
