from __future__ import annotations

import json
import zipfile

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
