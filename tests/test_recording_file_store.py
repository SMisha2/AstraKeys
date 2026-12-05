from __future__ import annotations

import json

from astrakeys_platform.recording_files import RecordingFileStore
from astrakeys_platform.recordings import RecordingIndexStore


def _events():
    return [
        {"time": 0.0, "key": "q", "action": "press", "ctrl": False},
        {"time": 0.25, "key": "q", "action": "release", "ctrl": False},
    ]


def _make_store(tmp_path):
    recording_dir = tmp_path / "recordings"
    index_store = RecordingIndexStore(tmp_path / "recordings_index.json")
    return RecordingFileStore(recording_dir, index_store), index_store, recording_dir


def test_file_store_saves_json_and_updates_index(tmp_path):
    store, index, directory = _make_store(tmp_path)

    saved_name = store.save("Moonlight", _events(), metadata={"mode": 1})

    assert saved_name == "Moonlight"
    assert len(index.entries) == 1
    entry = index.entries[0]
    assert entry["name"] == "Moonlight"
    assert entry["duration"] == 0.25
    assert (directory / entry["json_file"]).is_file()
    assert entry["midi_file"] is None
    data = json.loads((directory / entry["json_file"]).read_text(encoding="utf-8"))
    assert data["song_name"] == "Moonlight"
    assert data["mode"] == 1
    assert data["events"] == _events()


def test_file_store_saves_midi_sidecar_through_injected_exporter(tmp_path):
    store, index, directory = _make_store(tmp_path)

    def export(events, path):
        with open(path, "wb") as output:
            output.write(b"midi")
        return True

    assert store.save("Song", _events(), midi_exporter=export) == "Song"
    entry = index.entries[0]
    assert entry["midi_file"]
    assert (directory / entry["midi_file"]).read_bytes() == b"midi"


def test_file_store_updates_recording_and_midi_sidecar_transaction(tmp_path):
    store, index, directory = _make_store(tmp_path)

    def export(events, path):
        with open(path, "wb") as output:
            output.write(b"midi:" + str(len(events)).encode("ascii"))
        return True

    assert store.save("Song", _events(), midi_exporter=export) == "Song"
    entry = index.entries[0]
    json_path = directory / entry["json_file"]
    midi_path = directory / entry["midi_file"]
    updated_events = _events() + [
        {"time": 0.5, "key": "w", "action": "press", "ctrl": False}
    ]

    assert store.update(entry["json_file"], updated_events, midi_exporter=export)
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["events"] == updated_events
    assert data["edited_at"]
    assert midi_path.read_bytes() == b"midi:3"
    assert entry["duration"] == 0.5


def test_file_store_detaches_stale_midi_when_no_encoder_is_available(tmp_path):
    store, index, directory = _make_store(tmp_path)

    def export(events, path):
        with open(path, "wb") as output:
            output.write(b"midi")
        return True

    store.save("Song", _events(), midi_exporter=export)
    entry = index.entries[0]
    midi_path = directory / entry["midi_file"]

    assert store.update(entry["json_file"], _events())
    assert entry["midi_file"] is None
    assert not midi_path.exists()


def test_file_store_rolls_back_json_midi_and_index_if_index_save_fails(tmp_path):
    store, index, directory = _make_store(tmp_path)

    def export(events, path):
        with open(path, "wb") as output:
            output.write(b"original-midi")
        return True

    store.save("Song", _events(), midi_exporter=export)
    entry = index.entries[0]
    json_path = directory / entry["json_file"]
    midi_path = directory / entry["midi_file"]
    original_json = json_path.read_bytes()
    original_midi = midi_path.read_bytes()
    original_entry = dict(entry)
    original_save = index.save
    index.save = lambda: False

    def update_export(events, path):
        with open(path, "wb") as output:
            output.write(b"new-midi")
        return True

    try:
        assert not store.update(entry["json_file"], _events(), midi_exporter=update_export)
    finally:
        index.save = original_save

    assert json_path.read_bytes() == original_json
    assert midi_path.read_bytes() == original_midi
    assert entry == original_entry


def test_file_store_rejects_unsafe_and_missing_recording_names(tmp_path):
    store, _index, _directory = _make_store(tmp_path)

    assert not store.update("../outside.json", _events())
    assert not store.update("missing.json", _events())
    assert store.save("Invalid", [{"time": -1, "key": "q", "action": "press"}]) is None
