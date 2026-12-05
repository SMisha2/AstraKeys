"""Thread-safe capture session for timestamped keyboard performance events."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RecordingCapture:
    """Immutable snapshot returned when an active capture session stops."""

    events: list[dict[str, Any]]
    end_time: float
    song_name: str


class RecordingSession:
    """Capture timestamped key press/release edges without UI or device code.

    Time values are monotonic seconds from the beginning of a recording.
    Event timestamps are rounded to milliseconds to preserve AstraKeys'
    existing recording file format.
    """

    def __init__(self, *, clock: Callable[[], float] | None = None):
        self._clock = clock or time.perf_counter
        self._lock = threading.RLock()
        self._is_recording = False
        self._events: list[dict[str, Any]] = []
        self._start_time: float | None = None
        self._song_name = ""

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._is_recording

    @property
    def events(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(event) for event in self._events]

    @property
    def start_time(self) -> float | None:
        with self._lock:
            return self._start_time

    @property
    def song_name(self) -> str:
        with self._lock:
            return self._song_name

    def start(self, song_name: str) -> bool:
        """Begin a fresh capture; return False if a session is already active."""
        with self._lock:
            if self._is_recording:
                return False
            self._events = []
            self._start_time = float(self._clock())
            self._song_name = str(song_name or "")
            self._is_recording = True
            return True

    def append(self, key: str, action: str, *, ctrl: bool = False) -> bool:
        """Append one key edge and return whether it was accepted."""
        if not isinstance(key, str) or not key:
            return False
        if action not in {"press", "release"}:
            return False

        with self._lock:
            if not self._is_recording or self._start_time is None:
                return False
            elapsed = max(0.0, float(self._clock()) - self._start_time)
            self._events.append(
                {
                    "time": round(elapsed, 3),
                    "key": key,
                    "action": action,
                    "ctrl": bool(ctrl),
                }
            )
            return True

    def stop(self) -> RecordingCapture | None:
        """Finish capture and atomically return its events and duration."""
        with self._lock:
            if not self._is_recording:
                return None

            end_time = (
                max(0.0, float(self._clock()) - self._start_time)
                if self._start_time is not None
                else 0.0
            )
            capture = RecordingCapture(
                events=[dict(event) for event in self._events],
                end_time=end_time,
                song_name=self._song_name,
            )
            self._is_recording = False
            self._events = []
            self._start_time = None
            return capture
