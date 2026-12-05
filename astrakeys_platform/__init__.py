"""Platform integration adapters for AstraKeys desktop builds."""

from .audio import AUDIO_AVAILABLE, AudioNotePlayer
from .keyboard import KeyboardBackend, PynputKeyboardBackend
from .midi import MidiOutputService
from .recording_files import RecordingFileStore
from .recordings import RecordingIndexStore
from .windows import WindowsKeyStateBackend, WindowState, WindowsWindowBackend

__all__ = [
    "AUDIO_AVAILABLE",
    "AudioNotePlayer",
    "KeyboardBackend",
    "MidiOutputService",
    "PynputKeyboardBackend",
    "RecordingFileStore",
    "RecordingIndexStore",
    "WindowState",
    "WindowsKeyStateBackend",
    "WindowsWindowBackend",
]
