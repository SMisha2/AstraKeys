from pathlib import Path

import mido
import pytest


from astrakeys_core.converter import (
    TOK_FULL,
    TOK_MAIN,
    ConversionOptions,
    build_layout,
    convert_midi_file,
    convert_notes,
    fold_pitch,
    midi_to_name,
    quantize,
    read_midi,
    render_tokens,
    trim_chord,
)
from astrakeys_core.notes import (
    is_timed_note_text,
    parse_timed_note_text,
    sanitize_note_text,
)


def test_keyboard_layout_exposes_standard_and_extended_notes():
    standard, extended = build_layout()
    assert standard[60] == "t"
    assert extended[60] == "t"
    assert extended[21] == "~1"
    assert extended[35] == "~t"
    assert TOK_MAIN == standard
    assert TOK_FULL == extended


def test_note_names_and_pitch_folding():
    assert midi_to_name(60) == "C4"
    assert midi_to_name(69) == "A4"
    assert fold_pitch(24) == 36
    assert 36 <= fold_pitch(127) <= 97
    with pytest.raises(ValueError):
        midi_to_name(128)


def test_reads_midi_notes_with_tempo_and_pairs_note_events(tmp_path: Path):
    midi = mido.MidiFile(ticks_per_beat=480)
    tempo_track = mido.MidiTrack()
    note_track = mido.MidiTrack()
    midi.tracks.extend([tempo_track, note_track])
    tempo_track.append(mido.MetaMessage("set_tempo", tempo=500_000, time=0))
    tempo_track.append(mido.MetaMessage("set_tempo", tempo=1_000_000, time=480))
    note_track.append(mido.Message("note_on", note=60, velocity=90, time=0))
    note_track.append(mido.Message("note_off", note=60, velocity=0, time=480))
    note_track.append(mido.Message("note_on", note=64, velocity=100, time=480))
    note_track.append(mido.Message("note_off", note=64, velocity=0, time=480))

    path = tmp_path / "tempo.mid"
    midi.save(path)
    notes = read_midi(path)

    assert len(notes) == 2
    assert notes[0][0] == pytest.approx(0.0)
    assert notes[0][1] == pytest.approx(0.5)
    assert notes[0][2:] == (60, 90)
    assert notes[1][0] == pytest.approx(1.5)
    assert notes[1][1] == pytest.approx(2.5)


def test_drums_are_ignored_unless_explicitly_requested(tmp_path: Path):
    midi = mido.MidiFile()
    track = mido.MidiTrack()
    midi.tracks.append(track)
    track.extend([
        mido.Message("note_on", channel=9, note=36, velocity=100, time=0),
        mido.Message("note_off", channel=9, note=36, velocity=0, time=120),
        mido.Message("note_on", channel=0, note=60, velocity=100, time=0),
        mido.Message("note_off", channel=0, note=60, velocity=0, time=120),
    ])
    path = tmp_path / "drums.mid"
    midi.save(path)

    assert [note[2] for note in read_midi(path)] == [60]
    assert [note[2] for note in read_midi(path, include_drums=True)] == [36, 60]


def test_unclosed_midi_notes_are_closed_at_file_end(tmp_path: Path):
    midi = mido.MidiFile()
    track = mido.MidiTrack()
    midi.tracks.append(track)
    track.append(mido.Message("note_on", note=60, velocity=88, time=0))
    track.append(mido.MetaMessage("end_of_track", time=240))
    path = tmp_path / "open.mid"
    midi.save(path)

    notes = read_midi(path)
    assert len(notes) == 1
    assert notes[0][0] == 0
    assert notes[0][1] == pytest.approx(0.25)


def test_invalid_midi_file_has_a_readable_error(tmp_path: Path):
    path = tmp_path / "not-midi.mid"
    path.write_text("not a midi", encoding="utf-8")
    with pytest.raises(ValueError, match="Не удалось прочитать MIDI"):
        read_midi(path)


def test_quantize_groups_chords_and_returns_error_metrics():
    notes = [
        (0.0, 0.2, 60, 100),
        (0.01, 0.3, 64, 90),
        (0.5, 0.7, 67, 100),
    ]
    slots, metrics = quantize(notes, step=0.25, chord_window=0.03)
    assert len(slots) == 2
    assert any(len(chord) == 2 for chord in slots.values())
    assert metrics["err_mean"] >= 0
    assert metrics["err_max"] >= metrics["err_mean"]


def test_chord_trim_keeps_outer_notes_and_prefers_strong_notes():
    items = {
        60: (80, 0.4),
        62: (127, 0.7),
        64: (40, 0.2),
        67: (90, 0.5),
    }
    assert trim_chord(items, 0) == [60, 62, 64, 67]
    assert trim_chord(items, 2) == [60, 67]
    assert trim_chord(items, 3) == [60, 62, 67]


def test_render_tokens_adds_pause_tokens_and_limits_chords():
    slots = {
        0: {60: (100, 0.2), 64: (90, 0.2)},
        4: {67: (100, 0.2)},
    }
    tokens, trimmed, chords = render_tokens(
        slots, TOK_MAIN, rests=True, max_rests=2, max_chord=1
    )
    assert tokens == ["u", "|", "|", "o"]
    assert trimmed == 1
    assert chords == 0


def test_convert_notes_returns_astrakeys_compatible_notation():
    result = convert_notes([
        (0.0, 0.2, 60, 100),
        (0.01, 0.2, 64, 95),
        (0.5, 0.7, 67, 100),
    ], ConversionOptions(chord_window_ms=30, rests=True, timing_mode="grid"))

    assert result.text
    assert "[" in result.text
    assert "|" in result.text
    assert result.input_notes == 3
    assert result.output_notes == 3
    assert result.chords >= 1
    assert result.step_seconds == pytest.approx(0.125)


def test_conversion_can_fold_high_and_low_pitches():
    result = convert_notes([
        (0.0, 0.25, 24, 100),
        (0.5, 0.75, 120, 100),
    ], ConversionOptions(range_mode="fold"))
    assert result.text
    assert result.output_notes == 2


def test_conversion_drops_out_of_range_notes_when_requested():
    result = convert_notes([
        (0.0, 0.25, 24, 100),
        (0.5, 0.75, 60, 100),
    ], ConversionOptions(range_mode="drop"))
    assert result.input_notes == 2
    assert result.output_notes == 1
    assert "вне диапазона 1" in result.stats


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"bpm": 0}, "BPM"),
        ({"subdivisions": 0}, "Делений"),
        ({"chord_window_ms": 600}, "Окно"),
        ({"range_mode": "unknown"}, "режим"),
        ({"min_velocity": 128}, "Velocity"),
        ({"min_duration_ms": 6000}, "длительность"),
    ],
)
def test_conversion_options_reject_invalid_values(kwargs, message):
    with pytest.raises(ValueError, match=message):
        ConversionOptions(**kwargs).validate()


def test_conversion_options_normalize_numeric_strings_before_conversion():
    options = ConversionOptions(
        bpm="120",
        subdivisions="4",
        chord_window_ms="30",
        max_chord="0",
        wrap="8",
        min_velocity="0",
        min_duration_ms="0",
        timing_mode="grid",
    )

    result = convert_notes([(0.0, 0.25, 60, 100)], options)

    assert options.bpm == 120.0
    assert options.subdivisions == 4
    assert options.max_chord == 0
    assert options.wrap == 8
    assert options.min_velocity == 0
    assert result.text == "t"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("subdivisions", "2.5"),
        ("max_chord", True),
        ("wrap", float("inf")),
        ("min_velocity", "not-a-number"),
    ],
)
def test_conversion_options_reject_fractional_boolean_and_invalid_integer_fields(
    field, value
):
    options = ConversionOptions(**{field: value})
    with pytest.raises((TypeError, ValueError)):
        options.validate()


def test_conversion_rejects_notes_filtered_out_by_options():
    with pytest.raises(ValueError, match="не осталось нот"):
        convert_notes(
            [(0.0, 0.01, 60, 10)],
            ConversionOptions(min_velocity=100),
        )



def test_exact_timing_mode_preserves_note_starts_and_individual_durations():
    notes = [
        (10.0, 10.25, 60, 100),
        (10.0, 10.50, 64, 90),
        (10.125, 10.20, 67, 80),
    ]
    result = convert_notes(
        notes,
        ConversionOptions(timing_mode="exact", chord_window_ms=30),
    )

    assert is_timed_note_text(result.text)
    events = parse_timed_note_text(result.text)
    assert events is not None
    by_key_action = {
        (event["key"], event["action"]): event["time"]
        for event in events
    }
    assert by_key_action[("t", "press")] == pytest.approx(0.0)
    assert by_key_action[("u", "press")] == pytest.approx(0.0)
    assert by_key_action[("o", "press")] == pytest.approx(0.125)
    assert by_key_action[("t", "release")] == pytest.approx(0.25)
    assert by_key_action[("u", "release")] == pytest.approx(0.5)
    assert by_key_action[("o", "release")] == pytest.approx(0.2)
    assert "длительности сохранены" in result.stats


def test_single_note_exact_timing_is_recognized_as_timed_notation():
    result = convert_notes(
        [(4.0, 4.4, 60, 100)],
        ConversionOptions(timing_mode="exact"),
    )

    assert len(parse_timed_note_text(result.text)) == 2
    assert sanitize_note_text(result.text).startswith("\x03TIMED\x03")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"bpm": float("nan")},
        {"bpm": float("inf")},
        {"chord_window_ms": float("nan")},
        {"min_duration_ms": float("inf")},
    ],
)
def test_conversion_options_reject_non_finite_values(kwargs):
    with pytest.raises(ValueError, match="конечным"):
        ConversionOptions(**kwargs).validate()


def test_conversion_rejects_non_finite_note_times():
    with pytest.raises(ValueError, match="бесконечное или неопределённое"):
        convert_notes([(float("nan"), 1.0, 60, 100)])


def test_conversion_rejects_negative_note_duration():
    with pytest.raises(ValueError, match="окончания"):
        convert_notes([(1.0, 0.5, 60, 100)])


def test_conversion_rejects_invalid_timing_mode():
    with pytest.raises(ValueError, match="режим сохранения таймингов"):
        ConversionOptions(timing_mode="guess").validate()



def test_exact_timing_mode_closes_overlapping_repeated_pitch_before_repress():
    result = convert_notes(
        [
            (0.0, 0.5, 60, 100),
            (0.25, 0.75, 60, 100),
        ],
        ConversionOptions(timing_mode="exact"),
    )

    events = parse_timed_note_text(result.text)
    assert events is not None
    assert [(event["time"], event["action"]) for event in events] == [
        (0.0, "press"),
        (0.25, "release"),
        (0.25, "press"),
        (0.75, "release"),
    ]



def test_exact_mode_skips_quantization_phase_search(monkeypatch):
    from astrakeys_core import converter

    def unexpected_quantize(*_args, **_kwargs):
        raise AssertionError("exact timing must not run grid quantization")

    monkeypatch.setattr(converter, "quantize", unexpected_quantize)
    result = convert_notes(
        [(0.0, 0.3, 60, 100), (0.25, 0.5, 64, 100)],
        ConversionOptions(timing_mode="exact"),
    )

    assert result.text
    assert result.slots == {}



def test_midi_sustain_pedal_extends_note_until_pedal_up(tmp_path: Path):
    midi = mido.MidiFile(ticks_per_beat=480)
    track = mido.MidiTrack()
    midi.tracks.append(track)
    track.extend([
        mido.Message("control_change", channel=0, control=64, value=127, time=0),
        mido.Message("note_on", channel=0, note=60, velocity=100, time=0),
        mido.Message("note_off", channel=0, note=60, velocity=0, time=240),
        mido.Message("control_change", channel=0, control=64, value=0, time=240),
    ])
    path = tmp_path / "sustain.mid"
    midi.save(path)

    legacy = read_midi(path)
    sustained = read_midi(path, respect_sustain=True)

    assert legacy[0][1] == pytest.approx(0.25)
    assert sustained[0][1] == pytest.approx(0.5)
    assert sustained[0][0] == pytest.approx(0.0)


def test_midi_sustain_is_independent_per_channel(tmp_path: Path):
    midi = mido.MidiFile(ticks_per_beat=480)
    track = mido.MidiTrack()
    midi.tracks.append(track)
    track.extend([
        mido.Message("control_change", channel=0, control=64, value=127, time=0),
        mido.Message("note_on", channel=0, note=60, velocity=100, time=0),
        mido.Message("note_on", channel=1, note=64, velocity=100, time=0),
        mido.Message("note_off", channel=0, note=60, velocity=0, time=240),
        mido.Message("note_off", channel=1, note=64, velocity=0, time=0),
        mido.Message("control_change", channel=0, control=64, value=0, time=240),
    ])
    path = tmp_path / "sustain-channels.mid"
    midi.save(path)

    notes = read_midi(path, respect_sustain=True)
    by_pitch = {pitch: (start, end) for start, end, pitch, _velocity in notes}

    assert by_pitch[60][1] == pytest.approx(0.5)
    assert by_pitch[64][1] == pytest.approx(0.25)


def test_midi_sustain_held_at_end_closes_at_file_end(tmp_path: Path):
    midi = mido.MidiFile(ticks_per_beat=480)
    track = mido.MidiTrack()
    midi.tracks.append(track)
    track.extend([
        mido.Message("control_change", channel=0, control=64, value=127, time=0),
        mido.Message("note_on", channel=0, note=60, velocity=100, time=0),
        mido.Message("note_off", channel=0, note=60, velocity=0, time=240),
        mido.MetaMessage("end_of_track", time=240),
    ])
    path = tmp_path / "sustain-ended.mid"
    midi.save(path)

    notes = read_midi(path, respect_sustain=True)

    assert notes[0][1] == pytest.approx(0.5)


def test_convert_midi_file_uses_sustain_option(tmp_path: Path):
    midi = mido.MidiFile(ticks_per_beat=480)
    track = mido.MidiTrack()
    midi.tracks.append(track)
    track.extend([
        mido.Message("control_change", control=64, value=127, time=0),
        mido.Message("note_on", note=60, velocity=100, time=0),
        mido.Message("note_off", note=60, velocity=0, time=240),
        mido.Message("control_change", control=64, value=0, time=240),
    ])
    path = tmp_path / "convert-sustain.mid"
    midi.save(path)

    result = convert_midi_file(
        path,
        ConversionOptions(timing_mode="exact", respect_sustain=True),
    )
    events = parse_timed_note_text(result.text)
    assert events is not None
    assert max(event["time"] for event in events) == pytest.approx(0.5)



def test_all_notes_off_respects_held_sustain_pedal(tmp_path: Path):
    midi = mido.MidiFile(ticks_per_beat=480)
    track = mido.MidiTrack()
    midi.tracks.append(track)
    track.extend([
        mido.Message("control_change", control=64, value=127, time=0),
        mido.Message("note_on", note=60, velocity=100, time=0),
        mido.Message("control_change", control=123, value=0, time=240),
        mido.Message("control_change", control=64, value=0, time=240),
    ])
    path = tmp_path / "all-notes-off-sustain.mid"
    midi.save(path)

    legacy = read_midi(path)
    sustained = read_midi(path, respect_sustain=True)

    assert legacy[0][1] == pytest.approx(0.25)
    assert sustained[0][1] == pytest.approx(0.5)


def test_all_sound_off_closes_sustained_notes_immediately(tmp_path: Path):
    midi = mido.MidiFile(ticks_per_beat=480)
    track = mido.MidiTrack()
    midi.tracks.append(track)
    track.extend([
        mido.Message("control_change", control=64, value=127, time=0),
        mido.Message("note_on", note=60, velocity=100, time=0),
        mido.Message("note_off", note=60, velocity=0, time=240),
        mido.Message("control_change", control=120, value=0, time=240),
        mido.Message("control_change", control=64, value=0, time=240),
    ])
    path = tmp_path / "all-sound-off.mid"
    midi.save(path)

    notes = read_midi(path, respect_sustain=True)

    assert len(notes) == 1
    assert notes[0][1] == pytest.approx(0.5)


def test_reset_all_controllers_releases_sustain_held_notes(tmp_path: Path):
    midi = mido.MidiFile(ticks_per_beat=480)
    track = mido.MidiTrack()
    midi.tracks.append(track)
    track.extend([
        mido.Message("control_change", control=64, value=127, time=0),
        mido.Message("note_on", note=60, velocity=100, time=0),
        mido.Message("note_off", note=60, velocity=0, time=240),
        mido.Message("control_change", control=121, value=0, time=240),
        mido.Message("control_change", control=64, value=0, time=240),
    ])
    path = tmp_path / "reset-controllers.mid"
    midi.save(path)

    notes = read_midi(path, respect_sustain=True)

    assert len(notes) == 1
    assert notes[0][1] == pytest.approx(0.5)



def test_midi_reader_recovers_out_of_range_data_bytes_with_clip_mode(
    tmp_path: Path,
):
    import struct

    # A real type-0 MIDI file with a velocity byte of 0xFF (outside 0..127).
    track = bytes([
        0x00, 0x90, 0x3C, 0xFF,
        0x60, 0x80, 0x3C, 0x00,
        0x00, 0xFF, 0x2F, 0x00,
    ])
    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, 480)
    path = tmp_path / "invalid-data-byte.mid"
    path.write_bytes(
        header + b"MTrk" + struct.pack(">I", len(track)) + track
    )

    with pytest.raises(OSError, match="data byte must be in range"):
        mido.MidiFile(str(path))

    notes = read_midi(path)

    assert notes == [(0.0, pytest.approx(0.1), 60, 127)]

def test_midi_reader_does_not_retry_unrelated_parse_errors(monkeypatch):
    from astrakeys_core import converter

    calls = []

    def fake_midi_file(filename, *, clip=False):
        calls.append(clip)
        raise OSError("MThd not found")

    monkeypatch.setattr(converter.mido, "MidiFile", fake_midi_file)

    with pytest.raises(ValueError, match="Не удалось прочитать MIDI"):
        converter.read_midi("broken.mid")

    assert calls == [False]



def test_pedal_grid_mode_round_trips_note_starts_and_releases():
    notes = [
        (10.00004, 10.25006, 60, 100),
        (10.12506, 10.20004, 64, 90),
    ]

    result = convert_notes(notes, ConversionOptions(timing_mode="pedal_grid"))

    assert is_timed_note_text(result.text)
    assert "g press" in result.text
    assert "g release" in result.text
    assert result.step_seconds == pytest.approx(0.0001)
    events = parse_timed_note_text(result.text)
    assert events is not None

    actual = {
        (event["key"], event["action"]): event["time"]
        for event in events
    }
    assert actual[("t", "press")] == pytest.approx(0.0, abs=0.00005)
    assert actual[("t", "release")] == pytest.approx(0.25, abs=0.00005)
    assert actual[("u", "press")] == pytest.approx(0.125, abs=0.00005)
    assert actual[("u", "release")] == pytest.approx(0.2, abs=0.00005)
    assert result.output_notes == 2


def test_pedal_grid_is_the_default_and_legacy_modes_remain_available():
    result = convert_notes(
        [(0.0, 0.125, 60, 100)],
        ConversionOptions(),
    )

    assert "g press" in result.text
    assert ConversionOptions(timing_mode="exact").timing_mode == "exact"
    assert ConversionOptions(timing_mode="grid").timing_mode == "grid"


def test_timed_note_parser_decodes_grid_indices_and_legacy_milliseconds():
    grid_text = "t {1250g press} t {2500g release}"
    ms_text = "u {125ms press} u {250ms release}"

    grid_events = parse_timed_note_text(grid_text)
    ms_events = parse_timed_note_text(ms_text)

    assert grid_events is not None
    assert ms_events is not None
    assert grid_events[0]["time"] == pytest.approx(0.125)
    assert grid_events[1]["time"] == pytest.approx(0.25)
    assert ms_events[0]["time"] == pytest.approx(0.125)
    assert ms_events[1]["time"] == pytest.approx(0.25)


def test_converter_settings_use_shared_platform_data_directory(tmp_path, monkeypatch):
    from astrakeys_converter import _settings_path

    target_dir = tmp_path / "Application Support" / "AstraKeys"
    monkeypatch.setattr(
        "astrakeys_converter.user_data_directory",
        lambda app_name: target_dir if app_name == "AstraKeys" else tmp_path / app_name,
    )

    assert _settings_path() == target_dir / "converter_settings.json"
