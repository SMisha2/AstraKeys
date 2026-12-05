"""Platform integration adapters for AstraKeys desktop builds."""

from .audio import AUDIO_AVAILABLE, AudioNotePlayer
from .keyboard import KeyboardBackend, PynputKeyboardBackend
from .midi import MidiOutputService
from .windows import WindowsKeyStateBackend, WindowsWindowBackend, WindowState

__all__ = [
    "AUDIO_AVAILABLE",
    "AudioNotePlayer",
    "KeyboardBackend",
    "PynputKeyboardBackend",
    "MidiOutputService",
    "WindowsKeyStateBackend",
    "WindowsWindowBackend",
    "WindowState",
]
