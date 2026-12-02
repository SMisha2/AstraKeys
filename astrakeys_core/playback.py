"""Per-note timing helpers for the live keyboard playback engine."""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Iterable
from typing import TypeVar

T = TypeVar("T")


def build_note_delay_schedule(
    notes: Iterable[T],
    min_delay_ms: float,
    max_delay_ms: float,
    *,
    scale: float = 1.0,
    uniform: Callable[[float, float], float] | None = None,
) -> list[tuple[T, float]]:
    """Assign an independent random start offset to every note.

    The returned offsets are seconds from one shared chord start and are
    sorted by deadline. A note is an item, not a chord: every item receives
    its own random draw, including items that belong to the same chord.
    """
    low = float(min_delay_ms)
    high = float(max_delay_ms)
    factor = float(scale)

    if not math.isfinite(low) or not math.isfinite(high):
        raise ValueError("Note delays must be finite numbers.")
    if low < 0 or high < 0:
        raise ValueError("Note delays cannot be negative.")
    if not math.isfinite(factor) or factor < 0:
        raise ValueError("Delay scale must be a non-negative finite number.")
    if low > high:
        low, high = high, low

    draw = uniform or random.uniform
    schedule: list[tuple[T, float]] = []
    for note in notes:
        delay_ms = float(draw(low, high))
        if not math.isfinite(delay_ms):
            raise ValueError("Random note delay must be finite.")
        delay_ms = min(high, max(low, delay_ms))
        schedule.append((note, delay_ms * factor / 1000.0))

    schedule.sort(key=lambda item: item[1])
    return schedule


def build_note_release_schedule(
    note_delays: Iterable[tuple[T, float]],
) -> list[tuple[T, float]]:
    """Schedule each already-pressed note to release after half its own delay."""
    schedule: list[tuple[T, float]] = []
    for note, press_delay_seconds in note_delays:
        delay = float(press_delay_seconds)
        if not math.isfinite(delay) or delay < 0:
            raise ValueError("Per-note delays must be non-negative finite numbers.")
        schedule.append((note, delay / 2.0))
    schedule.sort(key=lambda item: item[1])
    return schedule


def delayed_note_deadlines(
    press_origin: float,
    press_delay_seconds: float,
    release_origin: float | None = None,
) -> tuple[float, float | None] | None:
    """Return absolute key-down/key-up times for one delayed note.

    A note starts at pedal-down + x and ends at pedal-up + x/2.
    If key-up would happen before or exactly when key-down does, the note
    has no positive hold duration and must not be pressed.
    """
    press_start = float(press_origin)
    delay = float(press_delay_seconds)
    if not math.isfinite(press_start):
        raise ValueError("Press origin must be a finite number.")
    if not math.isfinite(delay) or delay < 0:
        raise ValueError("Per-note delays must be non-negative finite numbers.")

    press_deadline = press_start + delay
    if release_origin is None:
        return press_deadline, None

    release_start = float(release_origin)
    if not math.isfinite(release_start):
        raise ValueError("Release origin must be a finite number.")
    release_deadline = release_start + delay / 2.0
    if release_deadline <= press_deadline or math.isclose(
        release_deadline, press_deadline, rel_tol=0.0, abs_tol=1e-9
    ):
        return None
    return press_deadline, release_deadline

