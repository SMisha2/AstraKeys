import sys
from pathlib import Path

# Keep imports stable when pytest collects this file from the tests directory.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import json
import zipfile

import pytest

from AstraKeys import (
    RobloxPianoBot,
    _read_recordings_archive,
    is_valid_key,
    key_to_midi,
    parse_timed_note_text,
)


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


def test_ampersand_sharp_key_is_preserved():
    bot = RobloxPianoBot.__new__(RobloxPianoBot)
    assert is_valid_key("&")
    assert key_to_midi("&") == 48
    assert bot.sanitize_song("&") == "&"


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
