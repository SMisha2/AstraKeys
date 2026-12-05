import json

from astrakeys_platform.recordings import RecordingIndexStore


def test_store_loads_and_normalizes_recording_index(tmp_path):
    index_path = tmp_path / "recordings_index.json"
    index_path.write_text(
        json.dumps(
            [
                {
                    "name": "  Moonlight  ",
                    "json_file": "moonlight.json",
                    "midi_file": "moonlight.mid",
                    "date": "2026-12-05T12:00:00",
                    "favorite": 1,
                    "duration": "12.5",
                },
                {
                    "name": "Duplicate",
                    "json_file": "MOONLIGHT.JSON",
                    "duration": 8,
                },
                {
                    "name": "Unsafe",
                    "json_file": "../outside.json",
                    "midi_file": "../outside.mid",
                },
                {
                    "name": "Bad duration",
                    "json_file": "bad.json",
                    "midi_file": "../bad.mid",
                    "duration": float("nan"),
                },
                "not-an-entry",
            ]
        ),
        encoding="utf-8",
    )
    store = RecordingIndexStore(index_path)

    entries = store.load()

    assert len(entries) == 2
    assert entries[0] == {
        "name": "Moonlight",
        "json_file": "moonlight.json",
        "midi_file": "moonlight.mid",
        "date": "2026-12-05T12:00:00",
        "favorite": True,
        "duration": 12.5,
    }
    assert entries[1]["json_file"] == "bad.json"
    assert entries[1]["midi_file"] is None
    assert entries[1]["duration"] == 0.0


def test_store_load_missing_index_returns_empty_list(tmp_path):
    store = RecordingIndexStore(tmp_path / "missing.json")

    assert store.load() == []
    assert store.entries == []


def test_store_backs_up_corrupt_index_and_starts_empty(tmp_path):
    index_path = tmp_path / "recordings_index.json"
    original = "{ not valid json"
    index_path.write_text(original, encoding="utf-8")
    store = RecordingIndexStore(index_path)

    assert store.load() == []
    backups = list(tmp_path.glob("recordings_index.json.corrupt-*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == original


def test_store_saves_atomically_and_can_be_reloaded(tmp_path):
    index_path = tmp_path / "recordings_index.json"
    store = RecordingIndexStore(index_path)
    store.entries = [
        {
            "name": "Song",
            "json_file": "song.json",
            "midi_file": None,
            "date": "2026-12-05",
            "favorite": False,
            "duration": 2.5,
        }
    ]

    assert store.save() is True
    assert not list(tmp_path.glob("*.tmp"))
    assert RecordingIndexStore(index_path).load() == store.entries


def test_store_generates_case_insensitive_unique_names(tmp_path):
    store = RecordingIndexStore(tmp_path / "recordings_index.json")
    store.entries = [
        {"name": "Moonlight"},
        {"name": "Moonlight (2)"},
    ]

    assert store.unique_name(" moonlight ") == "moonlight (3)"
    assert store.unique_name("New Song") == "New Song"
