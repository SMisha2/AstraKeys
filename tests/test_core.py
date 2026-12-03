import json
import zipfile
from pathlib import Path

import pytest

from astrakeys_core.audio import synthesize_audio_block
from astrakeys_core.midi import recording_events_to_midi_notes
from astrakeys_core.notes import (
    TIMED_MARKER,
    analyze_song_range,
    get_keyboard_parts,
    is_timed_note_text,
    is_valid_key,
    key_to_midi,
    parse_timed_note_text,
    sanitize_note_text,
    suggest_transpose,
)
from astrakeys_core.recordings import (
    _allocate_import_filename,
    _read_recordings_archive,
)
from scripts.release_metadata import read_app_version


def test_timed_format_emits_explicit_release_only_once():
    events = parse_timed_note_text("q {0ms press} q {300ms release}")
    assert events is not None
    assert [(event["action"], event["key"]) for event in events] == [
        ("press", "q"),
        ("release", "q"),
    ]


def test_timed_chord_release_matches_the_whole_chord():
    events = parse_timed_note_text("[qwe] {0ms press} [qwe] {300ms release}")
    assert events is not None
    assert [(event["action"], event["key"]) for event in events] == [
        ("press", "qwe"),
        ("release", "qwe"),
    ]


def test_partial_chord_release_does_not_release_full_chord():
    events = parse_timed_note_text("[qwe] {0ms press} [qw] {300ms release}")
    assert events is not None
    assert events[0]["action"] == "press"
    assert events[0]["key"] == "qwe"
    assert sum(e["action"] == "release" and e["key"] == "qwe" for e in events) == 1
    assert sum(e["action"] == "release" and e["key"] == "qw" for e in events) == 1


def test_note_without_explicit_release_gets_implicit_release():
    events = parse_timed_note_text("q {100ms press}")
    assert events is not None
    assert [(event["action"], event["time"]) for event in events] == [
        ("press", 0.1),
        ("release", 0.22),
    ]


def test_timed_format_detection():
    value = "q {0ms press} w {100ms press} e {200ms press}"
    assert is_timed_note_text(value)
    assert sanitize_note_text(value) == TIMED_MARKER + value


def test_single_timed_press_survives_note_text_sanitization():
    value = "q {100ms press}"

    cleaned = sanitize_note_text(value)

    assert cleaned == TIMED_MARKER + value
    events = parse_timed_note_text(value)
    assert events is not None
    assert [(event["action"], event["time"]) for event in events] == [
        ("press", 0.1),
        ("release", 0.22),
    ]


def test_ampersand_sharp_key_is_preserved():
    assert is_valid_key("&")
    assert key_to_midi("&") == 48
    assert sanitize_note_text("&") == "&"


def test_keyboard_key_conversion():
    assert get_keyboard_parts("Q") == ("q", True)
    assert get_keyboard_parts("q") == ("q", False)
    assert get_keyboard_parts("!") == ("1", True)
    assert key_to_midi("1") == 36
    assert key_to_midi("!") == 37


def test_transpose_markers_are_normalized():
    assert sanitize_note_text("Transpose by: +3 q") == "\x013\x02 q"
    assert analyze_song_range("1 2 3") == (36, 40)
    assert suggest_transpose("1 2 3") is not None


def test_safe_recordings_archive_is_read_without_extracting_paths(tmp_path):
    archive_path = tmp_path / "recordings.zip"
    recording = {"song_name": "demo", "events": [{"time": 0.0, "key": "q", "action": "press"}]}
    index = [{
        "name": "demo",
        "json_file": "demo.json",
        "midi_file": None,
        "date": "2026-12-01",
        "favorite": False,
        "duration": 1.0,
    }]
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("recordings_index.json", json.dumps(index))
        archive.writestr("recordings/demo.json", json.dumps(recording))
        archive.writestr("notes.txt", "This unrelated file is ignored.")

    imported = _read_recordings_archive(str(archive_path))
    assert len(imported) == 1
    assert imported[0]["name"] == "demo"
    assert json.loads(imported[0]["json_bytes"])["song_name"] == "demo"


def test_recordings_archive_rejects_traversal_in_index(tmp_path):
    archive_path = tmp_path / "bad.zip"
    index = [{"name": "bad", "json_file": "../playlist.json"}]
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("recordings_index.json", json.dumps(index))

    with pytest.raises(ValueError, match="paths are not allowed"):
        _read_recordings_archive(str(archive_path))


def test_recordings_archive_rejects_unsafe_recording_member(tmp_path):
    archive_path = tmp_path / "bad_member.zip"
    index = [{"name": "bad", "json_file": "good.json"}]
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("recordings_index.json", json.dumps(index))
        archive.writestr("recordings/../good.json", json.dumps({"events": []}))

    with pytest.raises(ValueError, match="unsafe path"):
        _read_recordings_archive(str(archive_path))


def test_recordings_archive_filename_collision_is_case_insensitive():
    used = {"song.json"}
    assert _allocate_import_filename("Song.json", used) == "Song_import2.json"


def test_sanitize_legacy_and_timed_text():
    assert sanitize_note_text("q w [e r]") == "q w [e r]"
    assert sanitize_note_text("[é😊]") == "[]"
    assert sanitize_note_text(TIMED_MARKER + "abc") == TIMED_MARKER + "abc"


def test_midi_export_from_press_release_events():
    notes = recording_events_to_midi_notes([
        {"time": 3.0, "key": "q", "action": "press"},
        {"time": 3.5, "key": "q", "action": "release"},
    ])
    assert notes == [(53, 0.0, 0.5, 100)]


def test_midi_export_expands_chords_into_notes():
    notes = recording_events_to_midi_notes([
        {"time": 5.0, "key": "qw", "action": "press"},
        {"time": 5.2, "key": "qw", "action": "release"},
    ])
    assert notes == [(53, 0.0, 0.2, 100), (55, 0.0, 0.2, 100)]


def test_midi_export_keeps_legacy_release_only_recordings():
    notes = recording_events_to_midi_notes([
        {"time": 1.5, "key": "q", "action": "release", "duration": 0.5},
    ])
    assert notes == [(53, 0.0, 0.5, 100)]


def test_midi_export_closes_unreleased_notes():
    notes = recording_events_to_midi_notes([
        {"time": 0.25, "key": "Q", "action": "press"},
    ])
    assert notes == [(54, 0.0, 0.25, 100)]


def test_audio_synthesizer_returns_finite_stereo_samples():
    import numpy as np

    voices = {
        69: {
            "freq": 440.0,
            "start_frame": 0,
            "release_frame": None,
            "velocity": 0.8,
        }
    }
    block, removed = synthesize_audio_block(
        voices, current_frame=0, frames=512, sample_rate=44100, volume=0.7, np=np
    )
    assert block.shape == (512, 2)
    assert block.dtype == np.float32
    assert np.isfinite(block).all()
    assert np.max(np.abs(block)) <= 0.9
    assert np.array_equal(block[:, 0], block[:, 1])
    assert removed == []


def test_audio_synthesizer_marks_finished_release_voices():
    import numpy as np

    voices = {
        60: {
            "freq": 261.63,
            "start_frame": 0,
            "release_frame": 0,
            "velocity": 1.0,
        }
    }
    block, removed = synthesize_audio_block(
        voices, current_frame=44100, frames=512, sample_rate=44100, volume=1.0, np=np
    )
    assert np.isfinite(block).all()
    assert removed == [60]


def test_application_module_imports_without_starting_gui():
    import AstraKeys

    assert AstraKeys.CURRENT_VERSION == read_app_version(Path(AstraKeys.__file__))
    assert AstraKeys.IS_PACKAGED_EXECUTABLE is False
    assert callable(AstraKeys.parse_timed_note_text)
    assert callable(AstraKeys.recording_events_to_midi_notes)
    assert callable(AstraKeys.convert_notes)
    from astrakeys_converter import ConverterDialog
    assert ConverterDialog.__name__ == "ConverterDialog"


def test_midi_export_writes_a_readable_standard_midi_file(tmp_path):
    from mido import MidiFile

    import AstraKeys

    if not AstraKeys.HAS_MIDI:
        pytest.skip("midiutil is not installed")

    bot = AstraKeys.RobloxPianoBot.__new__(AstraKeys.RobloxPianoBot)
    target = tmp_path / "roundtrip.mid"
    bot.export_recording_to_midi(
        [
            {"time": 0.0, "key": "q", "action": "press"},
            {"time": 0.4, "key": "q", "action": "release"},
        ],
        str(target),
    )

    assert target.exists()
    parsed = MidiFile(str(target))
    messages = [
        message
        for track in parsed.tracks
        for message in track
        if not message.is_meta
    ]
    assert any(message.type == "note_on" and message.note == 53 for message in messages)
    assert any(message.type == "note_off" and message.note == 53 for message in messages)


def test_midi_export_preserves_ctrl_pitch_offset_for_each_recorded_note():
    notes = recording_events_to_midi_notes([
        {"time": 0.0, "key": "q", "action": "press", "ctrl": True},
        {"time": 0.1, "key": "q", "action": "release"},
        {"time": 0.0, "key": "w", "action": "press", "ctrl": False},
        {"time": 0.1, "key": "w", "action": "release"},
    ])

    assert notes == [
        (54, 0.0, 0.1, 100),
        (55, 0.0, 0.1, 100),
    ]




def test_updater_download_uses_release_size_when_content_length_is_missing(
    tmp_path, monkeypatch
):
    import AstraKeys

    class Response:
        def __init__(self):
            self.headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            assert chunk_size == 65536
            yield b"1234"
            yield b"5678"

    monkeypatch.setattr(
        AstraKeys.requests, "get", lambda *_args, **_kwargs: Response()
    )
    target = tmp_path / "update.exe"
    progress = []

    success, error = AstraKeys.download_asset_to_file(
        "https://example.invalid/update.exe",
        str(target),
        progress_callback=progress.append,
        expected_size=8,
        max_retries=1,
    )

    assert success
    assert error is None
    assert target.read_bytes() == b"12345678"
    assert progress[-1] == 100


def test_updater_download_rejects_truncated_file_without_content_length(
    tmp_path, monkeypatch
):
    import AstraKeys

    class Response:
        def __init__(self):
            self.headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

        def iter_content(self, _chunk_size):
            yield b"1234"

    monkeypatch.setattr(
        AstraKeys.requests, "get", lambda *_args, **_kwargs: Response()
    )
    target = tmp_path / "partial.exe"

    success, error = AstraKeys.download_asset_to_file(
        "https://example.invalid/update.exe",
        str(target),
        expected_size=8,
        max_retries=1,
    )

    assert not success
    assert "expected 8" in error
    assert not target.exists()


def test_updater_download_rejects_oversized_file_and_removes_partial(
    tmp_path, monkeypatch
):
    import AstraKeys

    class Response:
        def __init__(self):
            self.headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

        def iter_content(self, _chunk_size):
            yield b"123456789"

    monkeypatch.setattr(
        AstraKeys.requests, "get", lambda *_args, **_kwargs: Response()
    )
    target = tmp_path / "oversized.exe"

    success, error = AstraKeys.download_asset_to_file(
        "https://example.invalid/update.exe",
        str(target),
        expected_size=8,
        max_retries=1,
    )

    assert not success
    assert "exceeds" in error
    assert not target.exists()



def test_updater_download_rejects_zero_content_length(tmp_path, monkeypatch):
    import AstraKeys

    class Response:
        def __init__(self):
            self.headers = {"content-length": "0"}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

        def iter_content(self, _chunk_size):
            yield from ()

    monkeypatch.setattr(
        AstraKeys.requests, "get", lambda *_args, **_kwargs: Response()
    )
    target = tmp_path / "empty.exe"

    success, error = AstraKeys.download_asset_to_file(
        "https://example.invalid/update.exe",
        str(target),
        expected_size=None,
        max_retries=1,
    )

    assert not success
    assert "Content-Length" in error
    assert not target.exists()
