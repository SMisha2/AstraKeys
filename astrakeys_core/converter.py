"""MIDI-to-Roblox-keyboard conversion engine used by AstraKeys."""

from __future__ import annotations

import math
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path

import mido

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


def read_midi(path: str | Path, include_drums: bool = False) -> list[tuple[float, float, int, int]]:
    """Read note-on/note-off pairs as (start, end, pitch, velocity).

    mido's merged iterator converts tick deltas to seconds and applies tempo
    changes across tracks. Repeated notes of the same pitch are paired FIFO.
    """
    midi_path = Path(path)
    try:
        midi = mido.MidiFile(str(midi_path))
    except (OSError, EOFError, ValueError) as exc:
        raise ValueError(f"Не удалось прочитать MIDI-файл: {exc}") from exc

    if midi.type == 2:
        raise ValueError("MIDI type 2 contains independent patterns and is not supported.")

    active: dict[tuple[int, int], deque[tuple[float, int]]] = defaultdict(deque)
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

            if message.type == "note_on" and message.velocity > 0:
                active[(message.channel, message.note)].append(
                    (current_time, int(message.velocity))
                )
            elif message.type == "note_off" or (
                message.type == "note_on" and message.velocity == 0
            ):
                queue = active.get((message.channel, message.note))
                if queue:
                    start, velocity = queue.popleft()
                    notes.append((start, max(start, current_time), message.note, velocity))
    except (IndexError, TypeError, ValueError) as exc:
        raise ValueError(f"Повреждён MIDI-файл: {exc}") from exc

    for (_, pitch), queue in active.items():
        while queue:
            start, velocity = queue.popleft()
            notes.append((start, max(end_time, start), pitch, velocity))

    notes.sort(key=lambda item: (item[0], item[2], item[1]))
    return notes


def best_phase(times: list[float], step: float, samples: int = 96) -> float:
    if not times:
        return 0.0
    if step <= 0 or not math.isfinite(step):
        raise ValueError("Grid step must be a positive finite number.")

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
    if chord_window < 0:
        raise ValueError("Окно аккорда не может быть отрицательным.")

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
    min_velocity: int = 0
    min_duration_ms: float = 0.0
    include_drums: bool = False

    def validate(self) -> None:
        if not 20 <= self.bpm <= 400:
            raise ValueError("BPM должен быть в диапазоне 20–400.")
        if not 1 <= self.subdivisions <= 16:
            raise ValueError("Делений на долю должно быть от 1 до 16.")
        if not 0 <= self.chord_window_ms <= 500:
            raise ValueError("Окно аккорда должно быть от 0 до 500 мс.")
        if not 0 <= self.max_chord <= 10:
            raise ValueError("Максимум нот в аккорде должен быть от 0 до 10.")
        if self.range_mode not in {"ctrl", "fold", "drop"}:
            raise ValueError("Неизвестный режим обработки диапазона.")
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

    for start, end, pitch, velocity in notes:
        if not 0 <= pitch <= 127:
            dropped_range += 1
            continue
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
    notes = read_midi(path, include_drums=options.include_drums)
    return convert_notes(notes, options)
