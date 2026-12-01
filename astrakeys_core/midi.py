"""Pure conversion from AstraKeys recording events to MIDI note tuples."""

from .notes import key_to_midi


def recording_events_to_midi_notes(events):
    """Return (pitch, start_seconds, duration_seconds, velocity) tuples.

    Supports press/release recordings and older release-only recordings.
    Times are shifted so the earliest note begins at zero, matching the
    historical exporter. Notes left pressed at the end receive a short tail.
    """
    if not events:
        return []

    valid_events = []
    for event in events:
        if not isinstance(event, dict):
            continue
        action = event.get("action")
        if action not in ("press", "release"):
            continue
        try:
            event_time = float(event["time"])
        except (KeyError, TypeError, ValueError):
            continue
        valid_events.append((max(0.0, event_time), event))

    if not valid_events:
        return []

    valid_events.sort(key=lambda item: item[0])
    has_press = any(event["action"] == "press" for _, event in valid_events)

    if has_press:
        min_time = min(t for t, event in valid_events if event["action"] == "press")
        pending = {}
        result = []
        for event_time, event in valid_events:
            relative_time = round(max(0.0, event_time - min_time), 4)
            chord = event.get("key", "")
            if not isinstance(chord, str) or not chord:
                continue
            pitches = [key_to_midi(char) for char in chord]
            pitches = [pitch for pitch in pitches if pitch is not None]
            if event.get("ctrl"):
                pitches = [min(127, pitch + 1) for pitch in pitches]
            if not pitches:
                continue

            if event["action"] == "press":
                # Close repeated presses of the same chord instead of silently
                # losing the duration of the first one.
                if chord in pending:
                    start_time, previous_pitches = pending.pop(chord)
                    duration = round(max(0.05, relative_time - start_time), 4)
                    result.extend(
                        (pitch, start_time, duration, 100)
                        for pitch in previous_pitches
                    )
                pending[chord] = (relative_time, pitches)
            elif chord in pending:
                start_time, pressed_pitches = pending.pop(chord)
                duration = round(max(0.05, relative_time - start_time), 4)
                result.extend(
                    (pitch, start_time, duration, 100)
                    for pitch in pressed_pitches
                )

        for start_time, pitches in pending.values():
            result.extend((pitch, start_time, 0.25, 100) for pitch in pitches)
        return sorted(result, key=lambda item: (item[1], item[0]))

    release_events = [
        (event_time, event)
        for event_time, event in valid_events
        if event["action"] == "release"
    ]
    if not release_events:
        return []

    def legacy_duration(event):
        try:
            duration = float(event.get("duration", 0.2))
        except (TypeError, ValueError):
            duration = 0.2
        return round(max(0.05, duration), 4)

    min_time = min(
        max(0.0, event_time - legacy_duration(event))
        for event_time, event in release_events
    )
    result = []
    for event_time, event in release_events:
        chord = event.get("key", "")
        if not isinstance(chord, str):
            continue
        duration = legacy_duration(event)
        start_time = round(max(0.0, event_time - duration - min_time), 4)
        for char in chord:
            pitch = key_to_midi(char)
            if pitch is not None:
                if event.get("ctrl"):
                    pitch = min(127, pitch + 1)
                result.append((pitch, start_time, duration, 100))
    return sorted(result, key=lambda item: (item[1], item[0]))
