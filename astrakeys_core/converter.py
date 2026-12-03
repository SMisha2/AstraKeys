"""MIDI-to-Roblox-keyboard conversion engine used by AstraKeys."""

from __future__ import annotations

import logging
import math
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path

import mido

from .notes import TIMED_GRID_STEP_MS

logger = logging.getLogger(__name__)

CTRL_PREFIX = "~"
G0_KEYS = "1234567890qwertyuiopasdfghjklzxcvbnm"
G1_LOW = "1234567890qwert"
G1_HIGH = "yuiopasdfghj"
SHIFT_DIGITS = dict(zip("1234567890", "!@#$%^&*()"))
NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def build_layout() -> tuple[dict[int, str], dict[int, str]]:
    """Build the standard and extended AstraKeys keyboard layouts."""
    white = [
        12 * (octave + 1) + semitone
        for octave in range(2, 7)
        for semitone in (0, 2, 4, 5, 7, 9, 11)
    ]
    white.append(96)
    base = dict(zip(white, G0_KEYS))
    standard = dict(base)

    for pitch, key in base.items():
        if pitch + 1 not in base:
            standard[pitch + 1] = SHIFT_DIGITS.get(key, key.upper())

    extended = dict(standard)
    for pitch, key in zip(range(21, 36), G1_LOW):
        extended[pitch] = CTRL_PREFIX + key
    for pitch, key in zip(range(97, 109), G1_HIGH):
        extended.setdefault(pitch, CTRL_PREFIX + key)

    return standard, extended


TOK_MAIN, TOK_FULL = build_layout()


def midi_to_name(note: int) -> str:
    if not 0 <= note <= 127:
        raise ValueError(f"MIDI note must be in 0..127, got {note}")
    return f"{NOTE_NAMES[note % 12]}{note // 12 - 1}"


def fold_pitch(pitch: int) -> int:
    """Fold a pitch into the standard keyboard range C2..C7."""
    while pitch < 36:
        pitch += 12
    while pitch > 97:
        pitch -= 12
    return pitch


def _is_recoverable_data_byte_error(error: Exception) -> bool:
    return "data byte must be in range 0..127" in str(error).casefold()


def read_midi(
    path: str | Path,
    include_drums: bool = False,
    respect_sustain: bool = False,
    _clip_invalid_data_bytes: bool = False,
) -> list[tuple[float, float, int, int]]:
    """Read MIDI note pairs and optionally extend notes with sustain pedal CC64.

    mido's merged iterator converts tick deltas to seconds and applies tempo
    changes across tracks. Repeated notes of the same pitch are paired FIFO.
    Sustain is opt-in to preserve the historical note-off behavior by default.
    Files with out-of-range data bytes get one conservative recovery attempt
    using Mido's clip mode; unrelated parse errors are never bypassed.
    """
    midi_path = Path(path)
    try:
        midi = mido.MidiFile(
            str(midi_path),
            clip=_clip_invalid_data_bytes,
        )
    except (OSError, EOFError, ValueError) as exc:
        if (
            not _clip_invalid_data_bytes
            and _is_recoverable_data_byte_error(exc)
        ):
            logger.warning(
                "Recovering malformed MIDI data bytes with Mido clip mode: %s",
                midi_path,
            )
            return read_midi(
                midi_path,
                include_drums=include_drums,
                respect_sustain=respect_sustain,
                _clip_invalid_data_bytes=True,
            )
        raise ValueError(f"Не удалось прочитать MIDI-файл: {exc}") from exc

    if midi.type == 2:
        raise ValueError("MIDI type 2 contains independent patterns and is not supported.")

    active: dict[tuple[int, int], deque[tuple[float, int]]] = defaultdict(deque)
    pedal_down: dict[int, bool] = defaultdict(bool)
    sustained: dict[int, list[tuple[float, int, int]]] = defaultdict(list)
    notes: list[tuple[float, float, int, int]] = []
    current_time = 0.0
    end_time = 0.0

    try:
        for message in midi:
            current_time += float(message.time)
            end_time = current_time
            if message.is_meta or not hasattr(message, "channel"):
                continue
            if message.channel == 9 and not include_drums:
                continue

            if message.type == "control_change" and message.control in {120, 121, 123}:
                channel = message.channel
                if message.control == 121 and respect_sustain:
                    # Reset All Controllers resets the sustain pedal to off.
                    pedal_down[channel] = False
                    for start, pitch, velocity in sustained.pop(channel, []):
                        notes.append(
                            (start, max(start, current_time), pitch, velocity)
                        )
                elif message.control in {120, 123}:
                    # All Sound Off closes every voice immediately. All Notes
                    # Off behaves like individual note_off events and therefore
                    # still honors a currently held sustain pedal.
                    immediate = message.control == 120
                    for active_key, queue in list(active.items()):
                        active_channel, pitch = active_key
                        if active_channel != channel:
                            continue
                        while queue:
                            start, velocity = queue.popleft()
                            if (
                                message.control == 123
                                and respect_sustain
                                and pedal_down[channel]
                            ):
                                sustained[channel].append((start, pitch, velocity))
                            else:
                                notes.append(
                                    (start, max(start, current_time), pitch, velocity)
                                )
                        active.pop(active_key, None)
                    if immediate:
                        for start, pitch, velocity in sustained.pop(channel, []):
                            notes.append(
                                (start, max(start, current_time), pitch, velocity)
                            )
            elif (
                respect_sustain
                and message.type == "control_change"
                and message.control == 64
            ):
                channel = message.channel
                was_down = pedal_down[channel]
                is_down = message.value >= 64
                pedal_down[channel] = is_down
                if was_down and not is_down:
                    for start, pitch, velocity in sustained.pop(channel, []):
                        notes.append(
                            (start, max(start, current_time), pitch, velocity)
                        )
            elif message.type == "note_on" and message.velocity > 0:
                active[(message.channel, message.note)].append(
                    (current_time, int(message.velocity))
                )
            elif message.type == "note_off" or (
                message.type == "note_on" and message.velocity == 0
            ):
                queue = active.get((message.channel, message.note))
                if queue:
                    start, velocity = queue.popleft()
                    if respect_sustain and pedal_down[message.channel]:
                        sustained[message.channel].append(
                            (start, message.note, velocity)
                        )
                    else:
                        notes.append(
                            (start, max(start, current_time), message.note, velocity)
                        )
    except (IndexError, TypeError, ValueError) as exc:
        raise ValueError(f"Повреждён MIDI-файл: {exc}") from exc

    for (_, pitch), queue in active.items():
        while queue:
            start, velocity = queue.popleft()
            notes.append((start, max(end_time, start), pitch, velocity))

    # If a file ends with sustain held, close sustained notes at the final
    # event time instead of leaving them open indefinitely.
    for pending in sustained.values():
        for start, pitch, velocity in pending:
            notes.append((start, max(end_time, start), pitch, velocity))

    notes.sort(key=lambda item: (item[0], item[2], item[1]))
    return notes


def best_phase(times: list[float], step: float, samples: int = 96) -> float:
    if not times:
        return 0.0
    if step <= 0 or not math.isfinite(step):
        raise ValueError("Grid step must be a positive finite number.")
    if not isinstance(samples, int) or samples < 1:
        raise ValueError("Phase sample count must be a positive integer.")
    if any(not math.isfinite(float(timestamp)) for timestamp in times):
        raise ValueError("Note start times must be finite numbers.")

    if len(times) > 20_000:
        stride = len(times) // 20_000 + 1
        times = times[::stride]

    best_error = float("inf")
    best_phase = 0.0
    for sample in range(samples):
        phase = step * sample / samples
        error = 0.0
        for timestamp in times:
            remainder = (timestamp - phase) % step
            error += min(remainder, step - remainder)
        if error < best_error:
            best_error = error
            best_phase = phase
    return best_phase


def quantize(
    notes: list[tuple[float, float, int, int]],
    step: float,
    chord_window: float,
) -> tuple[dict[int, dict[int, tuple[int, float]]], dict[str, float]]:
    """Quantize note starts and group nearby notes into chords."""
    if step <= 0 or not math.isfinite(step):
        raise ValueError("Шаг сетки должен быть больше нуля.")
    if not math.isfinite(chord_window) or chord_window < 0:
        raise ValueError("Окно аккорда должно быть конечным и неотрицательным.")

    ordered = sorted(notes, key=lambda item: item[0])
    window = min(chord_window, step / 2)
    clusters: list[tuple[float, list[tuple[float, float, int, int]]]] = []
    index = 0

    while index < len(ordered):
        first_time = ordered[index][0]
        next_index = index + 1
        while next_index < len(ordered) and ordered[next_index][0] - first_time <= window:
            next_index += 1
        group = ordered[index:next_index]
        center = sum(item[0] for item in group) / len(group)
        clusters.append((center, group))
        index = next_index

    phase = best_phase([cluster[0] for cluster in clusters], step)
    slots: dict[int, dict[int, tuple[int, float]]] = defaultdict(dict)
    error_sum = 0.0
    error_max = 0.0
    event_count = 0

    for timestamp, group in clusters:
        slot_index = round((timestamp - phase) / step)
        grid_time = phase + slot_index * step
        for start, end, pitch, velocity in group:
            error = abs(start - grid_time)
            error_sum += error
            error_max = max(error_max, error)
            event_count += 1
            duration = max(0.0, end - start)
            previous = slots[slot_index].get(pitch)
            if previous is None:
                slots[slot_index][pitch] = (velocity, duration)
            else:
                slots[slot_index][pitch] = (
                    max(previous[0], velocity),
                    max(previous[1], duration),
                )

    return dict(slots), {
        "err_mean": error_sum / max(event_count, 1),
        "err_max": error_max,
        "phase": phase,
    }


def trim_chord(items: dict[int, tuple[int, float]], limit: int) -> list[int]:
    pitches = sorted(items)
    if limit <= 0 or len(pitches) <= limit:
        return pitches

    keep = {pitches[-1]}
    if limit >= 2:
        keep.add(pitches[0])
    remaining = sorted(
        (pitch for pitch in pitches if pitch not in keep),
        key=lambda pitch: items[pitch][0] * (0.25 + min(items[pitch][1], 1.0)),
        reverse=True,
    )
    for pitch in remaining:
        if len(keep) >= limit:
            break
        keep.add(pitch)
    return sorted(keep)


def render_tokens(
    slots: dict[int, dict[int, tuple[int, float]]],
    table: dict[int, str],
    rests: bool = False,
    max_rests: int = 16,
    max_chord: int = 0,
) -> tuple[list[str], int, int]:
    tokens: list[str] = []
    previous_slot: int | None = None
    trimmed = 0
    chords = 0

    for slot in sorted(slots):
        if rests and previous_slot is not None and slot - previous_slot > 1:
            tokens.extend(["|"] * min(slot - previous_slot - 1, max_rests))
        previous_slot = slot

        items = slots[slot]
        pitches = trim_chord(items, max_chord)
        trimmed += len(items) - len(pitches)

        missing = [pitch for pitch in pitches if pitch not in table]
        if missing:
            raise ValueError(f"Keyboard layout does not contain MIDI pitches: {missing}")

        keys = "".join(table[pitch] for pitch in pitches)
        if len(pitches) > 1:
            chords += 1
            keys = f"[{keys}]"
        tokens.append(keys)

    return tokens, trimmed, chords


@dataclass(frozen=True)
class ConversionOptions:
    bpm: float = 120.0
    subdivisions: int = 4
    chord_window_ms: float = 30.0
    max_chord: int = 0
    range_mode: str = "ctrl"
    wrap: int = 0
    rests: bool = False
    timing_mode: str = "pedal_grid"
    min_velocity: int = 0
    min_duration_ms: float = 0.0
    include_drums: bool = False
    respect_sustain: bool = False

    def validate(self) -> None:
        float_fields = (
            ("bpm", "BPM"),
            ("chord_window_ms", "Окно аккорда"),
            ("min_duration_ms", "Минимальная длительность"),
        )
        for field, label in float_fields:
            value = getattr(self, field)
            if isinstance(value, bool):
                raise TypeError(f"{label} должно быть числом.")
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"{label} должно быть числом.") from exc
            if not math.isfinite(number):
                raise ValueError(f"{label} должно быть конечным числом.")
            object.__setattr__(self, field, number)

        integer_fields = (
            ("subdivisions", "Делений на долю"),
            ("max_chord", "Максимум нот в аккорде"),
            ("wrap", "Перенос строк"),
            ("min_velocity", "Velocity"),
        )
        for field, label in integer_fields:
            value = getattr(self, field)
            if isinstance(value, bool):
                raise TypeError(f"{label} должно быть целым числом.")
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"{label} должно быть целым числом.") from exc
            if not math.isfinite(number) or not number.is_integer():
                raise ValueError(f"{label} должно быть целым числом.")
            object.__setattr__(self, field, int(number))

        if not 20 <= self.bpm <= 400:
            raise ValueError("BPM должен быть в диапазоне 20–400.")
        if not 1 <= self.subdivisions <= 16:
            raise ValueError("Делений на долю должно быть от 1 до 16.")
        if not 0 <= self.chord_window_ms <= 500:
            raise ValueError("Окно аккорда должно быть от 0 до 500 мс.")
        if not 0 <= self.max_chord <= 10:
            raise ValueError("Максимум нот в аккорде должно быть от 0 до 10.")
        if not isinstance(self.range_mode, str) or self.range_mode not in {"ctrl", "fold", "drop"}:
            raise ValueError("Неизвестный режим обработки диапазона.")
        if not isinstance(self.timing_mode, str) or self.timing_mode not in {
            "grid", "exact", "pedal_grid"
        }:
            raise ValueError("Неизвестный режим сохранения таймингов.")
        if not 0 <= self.wrap <= 500:
            raise ValueError("Перенос строк должен быть от 0 до 500 токенов.")
        if not 0 <= self.min_velocity <= 127:
            raise ValueError("Velocity должна быть от 0 до 127.")
        if not 0 <= self.min_duration_ms <= 5000:
            raise ValueError("Минимальная длительность должна быть от 0 до 5000 мс.")


@dataclass
class ConversionResult:
    text: str
    stats: str
    slots: dict[int, dict[int, tuple[int, float]]]
    step_seconds: float
    input_notes: int
    output_notes: int
    chords: int
    trimmed_notes: int


def render_timed_tokens(
    notes: list[tuple[float, float, int, int]],
    table: dict[int, str],
    grid_step_ms: float | None = None,
) -> tuple[list[str], int]:
    """Render note-on/note-off events on an optional integer time grid.

    Without grid_step_ms this keeps the legacy millisecond notation.
    With a grid step, each event is written as an integer cell index (g),
    so playback can reconstruct the event timeline without quantizing it to
    a guessed BPM. A minimum one-cell hold prevents zero-length key presses.
    """
    if not notes:
        return [], 0
    if grid_step_ms is not None:
        grid_step_ms = float(grid_step_ms)
        if not math.isfinite(grid_step_ms) or grid_step_ms <= 0:
            raise ValueError("Grid step must be a positive finite number.")

    origin = min(item[0] for item in notes)
    unit = "ms" if grid_step_ms is None else "g"

    def to_units(timestamp: float) -> int:
        milliseconds = max(0.0, (timestamp - origin) * 1000.0)
        if grid_step_ms is None:
            return round(milliseconds)
        return round(milliseconds / grid_step_ms)

    notes_by_pitch: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for start, end, pitch, _velocity in notes:
        start_units = to_units(start)
        end_units = max(start_units + 1, to_units(end))
        notes_by_pitch[pitch].append((start_units, end_units))

    events: list[tuple[int, int, int, str, str]] = []
    starts_per_time: dict[int, int] = defaultdict(int)
    for pitch, pitch_notes in notes_by_pitch.items():
        pitch_notes.sort()
        merged: list[tuple[int, int]] = []
        for start_ms, end_ms in pitch_notes:
            if merged and merged[-1][0] == start_ms:
                previous_start, previous_end = merged[-1]
                merged[-1] = (previous_start, max(previous_end, end_ms))
            else:
                merged.append((start_ms, end_ms))

        key = table[pitch]
        for index, (start_ms, note_end_ms) in enumerate(merged):
            # One physical keyboard key cannot represent overlapping copies
            # of the same pitch. End the earlier press when the next begins.
            if index + 1 < len(merged):
                note_end_ms = min(note_end_ms, merged[index + 1][0])
            end_ms = max(start_ms + 1, note_end_ms)
            starts_per_time[start_ms] += 1
            # Release before a new press at the same timestamp.
            events.append((end_ms, 0, pitch, key, "release"))
            events.append((start_ms, 1, pitch, key, "press"))

    events.sort(key=lambda item: (item[0], item[1], item[2]))
    tokens = [
        f"{key} {{{timestamp}{unit} {action}}}"
        for timestamp, _priority, _pitch, key, action in events
    ]
    chords = sum(1 for count in starts_per_time.values() if count > 1)
    return tokens, chords


def convert_notes(
    notes: list[tuple[float, float, int, int]],
    options: ConversionOptions | None = None,
) -> ConversionResult:
    """Convert parsed MIDI notes to AstraKeys/Roblox keyboard notation."""
    options = options or ConversionOptions()
    options.validate()
    if not notes:
        raise ValueError("В MIDI не найдено ни одной ноты.")

    table = TOK_FULL if options.range_mode == "ctrl" else TOK_MAIN
    min_duration = options.min_duration_ms / 1000.0
    prepared: list[tuple[float, float, int, int]] = []
    dropped_filter = 0
    dropped_range = 0

    for raw_note in notes:
        if not isinstance(raw_note, (tuple, list)) or len(raw_note) != 4:
            raise ValueError("Каждая MIDI-нота должна содержать start, end, pitch и velocity.")
        raw_start, raw_end, raw_pitch, raw_velocity = raw_note
        try:
            start = float(raw_start)
            end = float(raw_end)
            pitch_number = float(raw_pitch)
            velocity_number = float(raw_velocity)
        except (TypeError, ValueError) as exc:
            raise ValueError("MIDI-нота содержит некорректные числовые данные.") from exc

        if not all(math.isfinite(value) for value in (start, end, pitch_number, velocity_number)):
            raise ValueError("MIDI-нота содержит бесконечное или неопределённое значение.")
        if end < start:
            raise ValueError("В MIDI-ноте время окончания не может быть раньше начала.")
        if not pitch_number.is_integer() or not velocity_number.is_integer():
            raise ValueError("MIDI pitch и velocity должны быть целыми числами.")

        pitch = int(pitch_number)
        velocity = int(velocity_number)
        if not 0 <= pitch <= 127:
            dropped_range += 1
            continue
        if not 0 <= velocity <= 127:
            raise ValueError("Velocity должна быть в диапазоне 0–127.")
        if velocity < options.min_velocity or (end - start) < min_duration:
            dropped_filter += 1
            continue
        if pitch not in table:
            if options.range_mode == "fold":
                pitch = fold_pitch(pitch)
            else:
                dropped_range += 1
                continue
        prepared.append((start, end, pitch, velocity))

    if not prepared:
        raise ValueError("После применения фильтров не осталось нот.")

    step = 60.0 / (options.bpm * options.subdivisions)
    if options.timing_mode in {"exact", "pedal_grid"}:
        # Timed modes keep every note-on and note-off. The pedal grid is a
        # 0.1 ms integer timebase, not BPM quantization, so tempo changes,
        # swing and deliberately off-grid notes remain intact.
        slots = {}
        if options.timing_mode == "pedal_grid":
            tokens, chords = render_timed_tokens(
                prepared, table, grid_step_ms=TIMED_GRID_STEP_MS
            )
            step = TIMED_GRID_STEP_MS / 1000.0
        else:
            tokens, chords = render_timed_tokens(prepared, table)
        trimmed = 0
    else:
        slots, quantize_stats = quantize(
            prepared, step, options.chord_window_ms / 1000.0
        )
        tokens, trimmed, chords = render_tokens(
            slots,
            table,
            rests=options.rests,
            max_rests=16,
            max_chord=options.max_chord,
        )

    if options.wrap > 0:
        output = "\n".join(
            " ".join(tokens[index:index + options.wrap])
            for index in range(0, len(tokens), options.wrap)
        )
    else:
        output = " ".join(tokens)

    if options.timing_mode == "pedal_grid":
        stats = (
            f"Нот: {len(prepared)} из {len(notes)} "
            f"(фильтр {dropped_filter}, вне диапазона {dropped_range}) · "
            f"Аккордов: {chords} · "
            "Педальная сетка: шаг 0,1 мс; начала и отпускания сохранены"
        )
    elif options.timing_mode == "exact":
        stats = (
            f"Нот: {len(prepared)} из {len(notes)} "
            f"(фильтр {dropped_filter}, вне диапазона {dropped_range}) · "
            f"Аккордов: {chords} · "
            "Точный тайминг в миллисекундах: начала и длительности сохранены"
        )
    else:
        stats = (
            f"Нот: {len(prepared)} из {len(notes)} "
            f"(фильтр {dropped_filter}, вне диапазона {dropped_range}) · "
            f"Аккордов: {chords} (срезано {trimmed}) · "
            f"Шаг сетки: {step * 1000:.1f} мс · "
            f"Сдвиг: средний {quantize_stats['err_mean'] * 1000:.1f} мс, "
            f"макс {quantize_stats['err_max'] * 1000:.1f} мс"
        )

    return ConversionResult(
        text=output,
        stats=stats,
        slots=slots,
        step_seconds=step,
        input_notes=len(notes),
        output_notes=len(prepared),
        chords=chords,
        trimmed_notes=trimmed,
    )


def convert_midi_file(
    path: str | Path,
    options: ConversionOptions | None = None,
) -> ConversionResult:
    """Read and convert a MIDI/KAR file."""
    options = options or ConversionOptions()
    notes = read_midi(
        path,
        include_drums=options.include_drums,
        respect_sustain=options.respect_sustain,
    )
    return convert_notes(notes, options)
