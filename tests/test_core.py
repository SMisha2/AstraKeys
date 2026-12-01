import sys
from pathlib import Path

# Ensure the repository root is importable on both local runs and Windows CI.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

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

import json
import zipfile

import pytest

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
    assert sanitize_note_text("Transpose by: +3 q") == "\x01+3\x02 q"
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
