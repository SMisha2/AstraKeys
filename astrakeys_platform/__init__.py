"""Platform integration adapters for AstraKeys desktop builds."""

from .keyboard import KeyboardBackend, PynputKeyboardBackend

__all__ = ["KeyboardBackend", "PynputKeyboardBackend"]
