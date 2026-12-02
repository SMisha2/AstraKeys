"""Safe, pair-aware operations for recorded note events."""

from __future__ import annotations

import math
from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from typing import Any

from .notes import is_valid_key

MAX_RECORDING_EVENTS = 2_000_000
MIN_NOTE_DURATION = 0.005
MAX_EVENT_TIME = 24 * 60 * 60


def normalize_recording_events(events: object) -> list[dict[str, Any]]:
    """Validate, normalize and stably sort recording events without dropping data."""
    if not isinstance(events, (list, tuple)):
        raise TypeError("Recording events must be a list.")
    if len(events) > MAX_RECORDING_EVENTS:
        raise ValueError("Recording contains too many events.")

    normalized: list[tuple[int, dict[str, Any]]] = []
    for index, raw_event in enumerate(events):
        if not isinstance(raw_event, Mapping):
            raise TypeError(f"Recording event {index + 1} is not an object.")

        try:
            event_time = float(raw_event.get("time"))
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"Recording event {index + 1} has an invalid time.") from exc
        if not math.isfinite(event_time) or not 0 <= event_time <= MAX_EVENT_TIME:
            raise ValueError(f"Recording event {index + 1} has an out-of-range time.")

        action = raw_event.get("action")
        if not isinstance(action, str) or action not in {"press", "release"}:
            raise ValueError(f"Recording event {index + 1} has an invalid action.")

        key = raw_event.get("key")
        if (
            not isinstance(key, str)
            or not key
            or len(key) > 64
            or not all(is_valid_key(char) for char in key)
        ):
            raise ValueError(f"Recording event {index + 1} has an invalid key or chord.")

        event = dict(raw_event)
        event["time"] = round(max(0.0, event_time), 3)
        event["key"] = key
        event["action"] = action
        if "ctrl" in event:
            event["ctrl"] = bool(event["ctrl"])

        # Equal-time events keep their original sequence. In particular,
        # a press and release captured within the same millisecond must not
        # be reordered into a stray release followed by an unclosed press.
        normalized.append((index, event))

    normalized.sort(key=lambda item: (item[1]["time"], item[0]))
    result = [event for _index, event in normalized]
    return result


def reconstruct_legacy_recording_events(events: object) -> list[dict[str, Any]]:
    """Convert legacy release-only events with duration fields to press/release pairs."""
    normalized = normalize_recording_events(events)
    if not normalized or any(event["action"] == "press" for event in normalized):
        return normalized

    reconstructed: list[dict[str, Any]] = []
    for event in normalized:
        if event["action"] != "release":
            continue
        try:
            duration = float(event.get("duration", 0.2))
        except (TypeError, ValueError, OverflowError):
            duration = 0.2
        if not math.isfinite(duration):
            duration = 0.2
        duration = min(MAX_EVENT_TIME, max(0.05, duration))
        end = event["time"]
        start = max(0.0, end - duration)
        press = {key: value for key, value in event.items() if key != "action"}
        press.update({"time": round(start, 3), "action": "press"})
        release = {key: value for key, value in event.items() if key != "action"}
        release.update({"time": round(end, 3), "action": "release"})
        reconstructed.extend((press, release))
    return normalize_recording_events(reconstructed)


def pair_recording_events(events: Sequence[Mapping[str, Any]]) -> dict[int, int]:
    """Map each matched press and release index to its partner index."""
    pending: dict[str, deque[int]] = defaultdict(deque)
    pairs: dict[int, int] = {}
    for index, event in enumerate(events):
        key = event.get("key")
        action = event.get("action")
        if not isinstance(key, str):
            continue
        if action == "press":
            pending[key].append(index)
        elif action == "release" and pending[key]:
            press_index = pending[key].popleft()
            pairs[press_index] = index
            pairs[index] = press_index
    return pairs


def _assert_no_overlapping_same_key_notes(
    events: Sequence[Mapping[str, Any]],
) -> None:
    """Reject same-key intervals that could cancel one another during playback."""
    pairs = pair_recording_events(events)
    intervals: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for index, event in enumerate(events):
        if event.get("action") != "press":
            continue
        release_index = pairs.get(index)
        if release_index is None:
            continue
        release = events[release_index]
        if release.get("action") != "release":
            continue
        for key in set(event["key"]):
            intervals[key].append((
                float(event["time"]),
                float(release["time"]),
            ))

    for key, notes in intervals.items():
        notes.sort(key=lambda item: (item[0], item[1]))
        previous_end = -1.0
        for start, end in notes:
            if start < previous_end - 0.001:
                raise ValueError(
                    f"Repeated '{key}' notes would overlap. Adjust the timing "
                    "or choose a finer quantize grid."
                )
            previous_end = max(previous_end, end)


def finalize_recording_events(
    events: object,
    end_time: float,
    *,
    min_duration: float = MIN_NOTE_DURATION,
) -> list[dict[str, Any]]:
    """Close repeated and still-held notes at their real next-press/stop time."""
    normalized = normalize_recording_events(events)
    if not normalized:
        return []

    try:
        final_time = float(end_time)
    except (TypeError, ValueError, OverflowError):
        final_time = max(event["time"] for event in normalized)
    if not math.isfinite(final_time):
        final_time = max(event["time"] for event in normalized)
    final_time = max(0.0, final_time)

    pending: dict[str, deque[int]] = defaultdict(deque)
    result: list[dict[str, Any]] = []
    for event in normalized:
        key = event["key"]
        if event["action"] == "press":
            # A repeated key-down means the previous key-down no longer owns
            # the physical key. Close it before recording the new press.
            if pending[key]:
                previous_index = pending[key].popleft()
                previous = result[previous_index]
                result.append({
                    "time": max(previous["time"], event["time"]),
                    "key": key,
                    "action": "release",
                })
            pending[key].append(len(result))
            result.append(dict(event))
        elif pending[key]:
            press_index = pending[key].popleft()
            press = result[press_index]
            release = dict(event)
            release["time"] = round(
                max(
                    release["time"],
                    press["time"] + max(MIN_NOTE_DURATION, float(min_duration)),
                ),
                3,
            )
            result.append(release)
        # Unmatched key-up events are stale listener events; they cannot create
        # a note and are intentionally excluded from newly finalized captures.

    for key, indexes in pending.items():
        while indexes:
            press_index = indexes.popleft()
            press = result[press_index]
            release_time = max(
                final_time,
                press["time"] + max(MIN_NOTE_DURATION, float(min_duration)),
            )
            result.append({
                "time": round(release_time, 3),
                "key": key,
                "action": "release",
            })

    return normalize_recording_events(result)


def shift_recording_events(events: object, offset_seconds: float) -> list[dict[str, Any]]:
    """Shift a recording as a unit, preserving every interval and non-negative time."""
    normalized = normalize_recording_events(events)
    if not normalized:
        return []
    try:
        offset = float(offset_seconds)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("The time offset must be a finite number.") from exc
    if not math.isfinite(offset):
        raise ValueError("The time offset must be a finite number.")

    earliest = min(event["time"] for event in normalized)
    applied_offset = max(offset, -earliest)
    shifted = []
    for event in normalized:
        copied = dict(event)
        copied["time"] = round(event["time"] + applied_offset, 3)
        shifted.append(copied)
    return normalize_recording_events(shifted)


def quantize_recording_events(
    events: object,
    grid_seconds: float,
) -> list[dict[str, Any]]:
    """Snap note starts to a grid while preserving each paired note's duration."""
    normalized = normalize_recording_events(events)
    try:
        grid = float(grid_seconds)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("The quantize grid must be a positive finite number.") from exc
    if not math.isfinite(grid) or grid <= 0:
        raise ValueError("The quantize grid must be a positive finite number.")

    pairs = pair_recording_events(normalized)
    quantized = [dict(event) for event in normalized]
    handled: set[int] = set()

    for index, event in enumerate(normalized):
        if index in handled:
            continue
        paired_index = pairs.get(index)
        if event["action"] == "press" and paired_index is not None:
            old_start = event["time"]
            new_start = round(round(old_start / grid) * grid, 3)
            new_start = max(0.0, new_start)
            delta = new_start - old_start
            release_time = normalized[paired_index]["time"] + delta
            quantized[index]["time"] = new_start
            quantized[paired_index]["time"] = round(
                max(new_start + MIN_NOTE_DURATION, release_time), 3
            )
            handled.update((index, paired_index))
            continue

        quantized[index]["time"] = round(
            max(0.0, round(event["time"] / grid) * grid), 3
        )
        handled.add(index)

    result = normalize_recording_events(quantized)
    _assert_no_overlapping_same_key_notes(result)
    return result


def delete_recording_note(events: object, event_index: int) -> list[dict[str, Any]]:
    """Delete a selected event and its paired key-down/key-up event."""
    normalized = normalize_recording_events(events)
    if not 0 <= int(event_index) < len(normalized):
        raise IndexError("The selected recording event does not exist.")
    pairs = pair_recording_events(normalized)
    partner = pairs.get(int(event_index))
    removed = {int(event_index)}
    if partner is not None:
        removed.add(partner)
    return [
        dict(event)
        for index, event in enumerate(normalized)
        if index not in removed
    ]


def edit_recording_note(
    events: object,
    event_index: int,
    *,
    new_key: str | None = None,
    new_start_time: float | None = None,
) -> list[dict[str, Any]]:
    """Edit one note's key/chord and start time without changing its duration."""
    normalized = normalize_recording_events(events)
    index = int(event_index)
    if not 0 <= index < len(normalized):
        raise IndexError("The selected recording event does not exist.")

    pairs = pair_recording_events(normalized)
    event = normalized[index]
    press_index = index
    if event["action"] == "release":
        partner = pairs.get(index)
        if partner is None:
            raise ValueError("The selected release event has no matching note press.")
        press_index = partner
    press_event = normalized[press_index]
    release_index = pairs.get(press_index)

    key = press_event["key"] if new_key is None else new_key
    if (
        not isinstance(key, str)
        or not key
        or len(key) > 64
        or not all(is_valid_key(char) for char in key)
    ):
        raise ValueError("Enter a valid piano key or chord.")

    if new_start_time is None:
        start_time = press_event["time"]
    else:
        try:
            start_time = float(new_start_time)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("The note start time must be finite.") from exc
        if not math.isfinite(start_time) or not 0 <= start_time <= MAX_EVENT_TIME:
            raise ValueError("The note start time is outside the allowed range.")

    edited = [dict(item) for item in normalized]
    old_start = press_event["time"]
    delta = round(start_time, 3) - old_start
    edited[press_index]["key"] = key
    edited[press_index]["time"] = round(start_time, 3)

    if release_index is not None:
        edited[release_index]["key"] = key
        edited[release_index]["time"] = round(
            max(start_time + MIN_NOTE_DURATION, normalized[release_index]["time"] + delta),
            3,
        )
    elif index != press_index:
        edited[index]["key"] = key
        edited[index]["time"] = round(start_time, 3)

    result = normalize_recording_events(edited)
    _assert_no_overlapping_same_key_notes(result)
    return result
