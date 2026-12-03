from __future__ import annotations

import json
import zipfile

import pytest

from astrakeys_core import recordings
from astrakeys_core.recordings import (
    _read_recordings_archive,
    atomic_write_json,
    write_recordings_archive,
)


def test_atomic_write_json_replaces_existing_file_without_a_temp_remnant(tmp_path):
    target = tmp_path / "recordings_index.json"
    target.write_text('{"old": true}', encoding="utf-8")

    assert atomic_write_json(target, {"new": "запись"})
    assert json.loads(target.read_text(encoding="utf-8")) == {"new": "запись"}
    assert not list(tmp_path.glob(".recordings_index.json.*.tmp"))


def test_recordings_export_uses_the_stable_archive_layout_and_round_trips(tmp_path):
    index_path = tmp_path / "recordings_index.json"
    recordings_dir = tmp_path / "recordings"
    recordings_dir.mkdir()
    target = tmp_path / "portable.zip"

    recording_data = {
        "song_name": "demo",
        "events": [
            {"time": 0.0, "key": "q", "action": "press"},
            {"time": 0.3, "key": "q", "action": "release"},
        ],
    }
    index = [{
        "name": "demo",
        "json_file": "demo.json",
        "midi_file": None,
        "date": "2026-12-03",
        "favorite": False,
        "duration": 0.3,
    }]
    index_path.write_text(json.dumps(index), encoding="utf-8")
    (recordings_dir / "demo.json").write_text(
        json.dumps(recording_data), encoding="utf-8"
    )
    (recordings_dir / "unrelated.txt").write_text("skip", encoding="utf-8")
    (recordings_dir / "orphan.json").write_text(
        '{"not": "referenced by the index"}', encoding="utf-8"
    )

    write_recordings_archive(target, index_path, recordings_dir)

    with zipfile.ZipFile(target) as archive:
        assert archive.namelist() == [
            "recordings_index.json",
            "recordings/demo.json",
        ]

    imported = _read_recordings_archive(target)
    assert len(imported) == 1
    assert imported[0]["name"] == "demo"
    assert json.loads(imported[0]["json_bytes"])["events"] == recording_data["events"]



def test_atomic_write_json_keeps_the_old_file_when_new_data_is_invalid(tmp_path):
    target = tmp_path / "settings.json"
    target.write_text('{"keep": true}', encoding="utf-8")

    import pytest

    with pytest.raises(ValueError):
        atomic_write_json(target, {"not_finite": float("nan")})

    assert json.loads(target.read_text(encoding="utf-8")) == {"keep": True}
    assert not list(tmp_path.glob(".settings.json.*.tmp"))



def test_recordings_archive_normalizes_legacy_release_only_events(tmp_path):
    archive_path = tmp_path / "legacy.zip"
    index = [{
        "name": "legacy",
        "json_file": "legacy.json",
        "midi_file": None,
        "date": "2026-12-03",
        "favorite": False,
        "duration": 0.5,
    }]
    recording = {
        "song_name": "legacy",
        "events": [
            {"time": 0.5, "key": "q", "action": "release", "duration": 0.25}
        ],
    }
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("recordings_index.json", json.dumps(index))
        archive.writestr("recordings/legacy.json", json.dumps(recording))

    imported = _read_recordings_archive(archive_path)
    normalized = json.loads(imported[0]["json_bytes"].decode("utf-8"))

    assert [(event["action"], event["time"]) for event in normalized["events"]] == [
        ("press", 0.25),
        ("release", 0.5),
    ]


def test_recordings_archive_rejects_invalid_note_events(tmp_path):
    archive_path = tmp_path / "invalid-events.zip"
    index = [{
        "name": "invalid",
        "json_file": "invalid.json",
        "midi_file": None,
    }]
    recording = {
        "song_name": "invalid",
        "events": [{"time": 0.0, "key": "🎹", "action": "press"}],
    }
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("recordings_index.json", json.dumps(index))
        archive.writestr("recordings/invalid.json", json.dumps(recording))

    with pytest.raises(ValueError, match="events are invalid"):
        _read_recordings_archive(archive_path)


def test_recordings_archive_rejects_case_insensitive_duplicate_members(tmp_path):
    archive_path = tmp_path / "duplicates.zip"
    index = [{
        "name": "song",
        "json_file": "song.json",
        "midi_file": None,
    }]
    recording = {"song_name": "song", "events": [
        {"time": 0.0, "key": "q", "action": "press"},
        {"time": 0.2, "key": "q", "action": "release"},
    ]}
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("recordings_index.json", json.dumps(index))
        archive.writestr("recordings/song.json", json.dumps(recording))
        archive.writestr("recordings/SONG.JSON", json.dumps(recording))

    with pytest.raises(ValueError, match="duplicate filenames"):
        _read_recordings_archive(archive_path)


def test_recordings_export_preserves_previous_file_when_zip_creation_fails(
    tmp_path, monkeypatch
):
    recordings_dir = tmp_path / "recordings"
    recordings_dir.mkdir()
    index_path = tmp_path / "recordings_index.json"
    index = [{
        "name": "demo",
        "json_file": "demo.json",
        "midi_file": None,
        "duration": 0.2,
    }]
    index_path.write_text(json.dumps(index), encoding="utf-8")
    (recordings_dir / "demo.json").write_text(
        json.dumps({"events": [
            {"time": 0.0, "key": "q", "action": "press"},
            {"time": 0.2, "key": "q", "action": "release"},
        ]}),
        encoding="utf-8",
    )
    target = tmp_path / "existing.zip"
    target.write_bytes(b"previous good archive")

    def fail_zip_creation(*_args, **_kwargs):
        raise OSError("simulated disk failure")

    monkeypatch.setattr(recordings.zipfile, "ZipFile", fail_zip_creation)

    with pytest.raises(OSError, match="simulated disk failure"):
        write_recordings_archive(target, index_path, recordings_dir)

    assert target.read_bytes() == b"previous good archive"
    assert not list(tmp_path.glob(".existing.zip.*.tmp"))
