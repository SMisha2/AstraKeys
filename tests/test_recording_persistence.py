from __future__ import annotations

import json

import AstraKeys


def _recording_bot(tmp_path, monkeypatch):
    recordings_dir = tmp_path / "recordings"
    recordings_dir.mkdir()
    index_path = tmp_path / "recordings_index.json"
    monkeypatch.setattr(AstraKeys, "RECORDINGS_DIR", str(recordings_dir))
    monkeypatch.setattr(AstraKeys, "RECORDINGS_INDEX", str(index_path))
    monkeypatch.setattr(AstraKeys, "HAS_MIDI", False)

    bot = AstraKeys.RobloxPianoBot.__new__(AstraKeys.RobloxPianoBot)
    bot.recordings_index = [{
        "name": "Original",
        "json_file": "recording.json",
        "midi_file": None,
        "date": "2026-12-03T00:00:00",
        "favorite": False,
        "duration": 0.3,
    }]
    data = {
        "song_name": "Original",
        "events": [
            {"time": 0.0, "key": "q", "action": "press"},
            {"time": 0.3, "key": "q", "action": "release"},
        ],
    }
    (recordings_dir / "recording.json").write_text(
        json.dumps(data), encoding="utf-8"
    )
    index_path.write_text(json.dumps(bot.recordings_index), encoding="utf-8")
    return bot, recordings_dir, index_path, data


def test_editing_a_recording_updates_the_original_file_without_adding_a_duplicate(
    tmp_path, monkeypatch
):
    bot, recordings_dir, index_path, old_data = _recording_bot(tmp_path, monkeypatch)
    updated_events = [
        {"time": 0.2, "key": "w", "action": "press"},
        {"time": 0.7, "key": "w", "action": "release"},
    ]

    assert bot.update_recording_events("recording.json", updated_events) is True
    saved = json.loads((recordings_dir / "recording.json").read_text(encoding="utf-8"))
    index = json.loads(index_path.read_text(encoding="utf-8"))
    assert saved["events"] == updated_events
    assert len(index) == 1
    assert index[0]["json_file"] == "recording.json"
    assert index[0]["duration"] == 0.7
    assert saved["song_name"] == old_data["song_name"]


def test_failed_index_write_rolls_back_recording_file_and_index(
    tmp_path, monkeypatch
):
    bot, recordings_dir, index_path, old_data = _recording_bot(tmp_path, monkeypatch)
    original_entry = dict(bot.recordings_index[0])
    bot.save_recordings_index = lambda: False
    changed = [
        {"time": 0.4, "key": "e", "action": "press"},
        {"time": 0.9, "key": "e", "action": "release"},
    ]

    assert bot.update_recording_events("recording.json", changed) is False
    saved = json.loads((recordings_dir / "recording.json").read_text(encoding="utf-8"))
    assert saved["events"] == old_data["events"]
    assert bot.recordings_index[0] == original_entry
    assert json.loads(index_path.read_text(encoding="utf-8"))[0] == original_entry



def test_corrupt_recording_index_is_backed_up_before_reset(tmp_path, monkeypatch):
    recordings_dir = tmp_path / "recordings"
    recordings_dir.mkdir()
    index_path = tmp_path / "recordings_index.json"
    index_path.write_text("{ broken json", encoding="utf-8")
    monkeypatch.setattr(AstraKeys, "RECORDINGS_DIR", str(recordings_dir))
    monkeypatch.setattr(AstraKeys, "RECORDINGS_INDEX", str(index_path))

    bot = AstraKeys.RobloxPianoBot.__new__(AstraKeys.RobloxPianoBot)
    bot.recordings_index = []
    bot.load_recordings_index()

    backups = list(tmp_path.glob("recordings_index.json.corrupt-*.bak"))
    assert bot.recordings_index == []
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{ broken json"


def test_editing_without_midi_support_detaches_and_removes_stale_sidecar(
    tmp_path, monkeypatch
):
    bot, recordings_dir, index_path, _old_data = _recording_bot(tmp_path, monkeypatch)
    stale_midi = recordings_dir / "recording.mid"
    stale_midi.write_bytes(b"old MIDI data")
    bot.recordings_index[0]["midi_file"] = stale_midi.name
    index_path.write_text(json.dumps(bot.recordings_index), encoding="utf-8")

    changed = [
        {"time": 0.2, "key": "w", "action": "press"},
        {"time": 0.7, "key": "w", "action": "release"},
    ]

    assert bot.update_recording_events("recording.json", changed) is True

    saved_index = json.loads(index_path.read_text(encoding="utf-8"))
    saved_recording = json.loads(
        (recordings_dir / "recording.json").read_text(encoding="utf-8")
    )
    assert saved_index[0]["midi_file"] is None
    assert saved_recording["events"] == changed
    assert not stale_midi.exists()


def test_failed_edit_keeps_existing_midi_sidecar_when_index_commit_fails(
    tmp_path, monkeypatch
):
    bot, recordings_dir, index_path, old_data = _recording_bot(tmp_path, monkeypatch)
    stale_midi = recordings_dir / "recording.mid"
    original_midi = b"original MIDI data"
    stale_midi.write_bytes(original_midi)
    bot.recordings_index[0]["midi_file"] = stale_midi.name
    index_path.write_text(json.dumps(bot.recordings_index), encoding="utf-8")
    original_entry = dict(bot.recordings_index[0])
    bot.save_recordings_index = lambda: False

    changed = [
        {"time": 0.4, "key": "e", "action": "press"},
        {"time": 0.9, "key": "e", "action": "release"},
    ]

    assert bot.update_recording_events("recording.json", changed) is False

    saved_recording = json.loads(
        (recordings_dir / "recording.json").read_text(encoding="utf-8")
    )
    assert saved_recording["events"] == old_data["events"]
    assert bot.recordings_index[0] == original_entry
    assert stale_midi.read_bytes() == original_midi
