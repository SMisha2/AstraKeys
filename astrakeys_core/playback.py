"""Per-note timing helpers for the live keyboard playback engine."""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import TypeVar

T = TypeVar("T")


WHITE_KEY_ORDER = "1234567890qwertyuiopasdfghjklzxcvbnm"
WHITE_KEY_ROWS = (
    ("1234567890", 0.0),
    ("qwertyuiop", 0.25),
    ("asdfghjkl", 0.75),
    ("zxcvbnm", 1.25),
)
_WHITE_KEY_POSITIONS = {
    key: (row_index, row_offset + column)
    for row_index, (row, row_offset) in enumerate(WHITE_KEY_ROWS)
    for column, key in enumerate(row)
}
_WHITE_KEY_ORDER_INDEX = {
    key: index for index, key in enumerate(WHITE_KEY_ORDER)
}


def white_key_neighbors(key: str) -> tuple[str, ...]:
    """Return horizontal and stagger-aware vertical neighbours of a white key."""
    if not isinstance(key, str) or key not in _WHITE_KEY_POSITIONS:
        return ()

    row_index, x_position = _WHITE_KEY_POSITIONS[key]
    row = WHITE_KEY_ROWS[row_index][0]
    column = row.index(key)
    neighbors = set()

    if column > 0:
        neighbors.add(row[column - 1])
    if column + 1 < len(row):
        neighbors.add(row[column + 1])

    # Adjacent rows are staggered. A key can overlap one or two keys above
    # or below; the 0.75-key threshold models those nearby physical positions.
    for adjacent_row_index in (row_index - 1, row_index + 1):
        if not 0 <= adjacent_row_index < len(WHITE_KEY_ROWS):
            continue
        adjacent_row, adjacent_offset = WHITE_KEY_ROWS[adjacent_row_index]
        for adjacent_column, adjacent_key in enumerate(adjacent_row):
            adjacent_x = adjacent_offset + adjacent_column
            if abs(adjacent_x - x_position) <= 0.75:
                neighbors.add(adjacent_key)

    return tuple(sorted(neighbors, key=_WHITE_KEY_ORDER_INDEX.__getitem__))


def choose_keyboard_mistake_keys(
    key: str,
    percent: float,
    *,
    enabled: bool = True,
    rng: random.Random | None = None,
) -> tuple[str, ...]:
    """Choose one or two neighbouring white keys for a probabilistic mis-hit.

    Black keys and disabled/zero-percent settings always return the original
    key. A mistake replaces the intended key; the original is not included.
    """
    if not enabled or not isinstance(key, str) or key not in _WHITE_KEY_POSITIONS:
        return (key,)

    try:
        probability = float(percent)
    except (TypeError, ValueError):
        probability = 0.0
    if not math.isfinite(probability):
        probability = 0.0
    probability = max(0.0, min(100.0, probability))
    if probability <= 0.0:
        return (key,)

    source = rng if rng is not None else random
    if source.random() * 100.0 >= probability:
        return (key,)

    neighbors = white_key_neighbors(key)
    if not neighbors:
        return (key,)
    count = min(max(1, int(source.choice((1, 2)))), len(neighbors))
    return tuple(source.sample(neighbors, count))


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




@dataclass(frozen=True)
class ScheduledPlaybackEvent:
    """One validated event on the shared playback clock."""

    deadline_seconds: float
    key: str
    action: str
    ctrl: bool = False


def build_timed_playback_schedule(
    events: Iterable[Mapping[str, object]],
    *,
    speed: float = 1.0,
    start_index: int = 0,
    limit_seconds: float = 0.0,
) -> list[ScheduledPlaybackEvent]:
    """Build a stable, speed-adjusted schedule for timed note events.

    The selected event starts at t=0, even when playback begins from the
    middle of a song. Events with equal timestamps retain their source order.
    A positive limit is measured on the song timeline after speed adjustment.
    Invalid event data is rejected before the playback thread presses keys.
    """
    try:
        playback_speed = float(speed)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Playback speed must be a positive finite number.") from exc
    if not math.isfinite(playback_speed) or playback_speed <= 0:
        raise ValueError("Playback speed must be a positive finite number.")
    playback_speed = max(0.1, playback_speed)

    try:
        first_index = max(0, int(start_index))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Playback start index must be an integer.") from exc

    try:
        playback_limit = float(limit_seconds)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Playback limit must be a finite non-negative number.") from exc
    if not math.isfinite(playback_limit) or playback_limit < 0:
        raise ValueError("Playback limit must be a finite non-negative number.")

    source_events = list(events)
    if first_index >= len(source_events):
        return []

    prepared: list[tuple[float, int, str, str, bool]] = []
    for order, event in enumerate(source_events[first_index:]):
        if not isinstance(event, Mapping):
            raise ValueError("Playback events must be mappings.")

        try:
            event_time = float(event.get("time"))
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Playback event time must be a finite non-negative number.") from exc
        if not math.isfinite(event_time) or event_time < 0:
            raise ValueError("Playback event time must be a finite non-negative number.")

        action = str(event.get("action", "")).strip().casefold()
        if action not in {"press", "release"}:
            raise ValueError("Playback event action must be 'press' or 'release'.")

        key = event.get("key")
        if not isinstance(key, str) or not key.strip():
            raise ValueError("Playback event key must be a non-empty string.")

        if playback_limit and event_time / playback_speed > playback_limit:
            continue

        prepared.append((event_time, order, key, action, bool(event.get("ctrl", False))))

    # Stable sorting protects playback from malformed ordering without changing
    # the original order of simultaneous press/release events.
    prepared.sort(key=lambda item: (item[0], item[1]))
    if not prepared:
        return []

    origin = prepared[0][0]
    return [
        ScheduledPlaybackEvent(
            deadline_seconds=(event_time - origin) / playback_speed,
            key=key,
            action=action,
            ctrl=ctrl,
        )
        for event_time, _order, key, action, ctrl in prepared
    ]

def normalize_bpm(value: object, default: int = 120) -> int:
    """Return a usable BPM value; legacy zero values fall back to the default."""
    try:
        bpm = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if bpm <= 0:
        return default
    return min(1000, bpm)



NO_PEDAL_TAP_SECONDS = 0.035


def no_pedal_timing(bpm: object, speed: object = 1.0) -> tuple[float, float]:
    """Return (interval between notes, short key-down pulse) for no-pedal mode."""
    normalized_bpm = normalize_bpm(bpm)
    try:
        playback_speed = float(speed)
    except (TypeError, ValueError, OverflowError):
        playback_speed = 1.0
    if not math.isfinite(playback_speed) or playback_speed <= 0:
        playback_speed = 1.0
    playback_speed = max(0.1, playback_speed)

    interval = 60.0 / normalized_bpm / playback_speed
    return interval, min(NO_PEDAL_TAP_SECONDS, interval)



def should_wait_for_timed_event(
    action: str,
    *,
    auto_play_no_pedal: bool,
    pedal_down: bool,
    playback_paused: bool = False,
    frozen: bool = False,
) -> bool:
    """Return whether a timed-note event must wait for transport or pedal input.

    In pedal mode, note-on waits for pedal-down and note-off waits for pedal-up.
    Pause and freeze always suspend the event timeline, regardless of pedal mode.
    """
    if playback_paused or frozen:
        return True
    if auto_play_no_pedal:
        return False

    normalized_action = str(action or "").strip().casefold()
    if normalized_action == "press":
        return not bool(pedal_down)
    if normalized_action == "release":
        return bool(pedal_down)
    return False

def should_show_bpm_controls(play_with_pedal: bool) -> bool:
    """Tempo controls belong to no-pedal playback, not pedal playback."""
    return not bool(play_with_pedal)
