from __future__ import annotations

import gzip
import json
import zipfile

import mido

from astrakeys_core import playlist_library
from astrakeys_core.playlist_library import (
    allocate_unique_song_name,
    filter_playlist_indices,
    load_bundled_playlist,
    load_playlist_sources,
    merge_bundled_songs,
    song_fingerprint,
)


def test_load_text_json_and_zip_sources(tmp_path):
    text_file = tmp_path / "One.txt"
    text_file.write_text("1 2 3", encoding="utf-8")

    json_file = tmp_path / "playlist.json"
    json_file.write_text(
        json.dumps([{"name": "Two", "content": "q w e"}]),
        encoding="utf-8",
    )

    archive = tmp_path / "collection.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("Songs/Three.txt", "a s d")

    songs, errors = load_playlist_sources([text_file, json_file, archive])

    assert songs == [
        ("One", "1 2 3"),
        ("Two", "q w e"),
        ("Three", "a s d"),
    ]
    assert errors == []


def test_batch_import_converts_midi(tmp_path):
    midi_path = tmp_path / "Simple.mid"
    midi = mido.MidiFile()
    track = mido.MidiTrack()
    midi.tracks.append(track)
    track.append(mido.Message("note_on", note=60, velocity=100, time=0))
    track.append(mido.Message("note_off", note=60, velocity=0, time=480))
    midi.save(midi_path)

    songs, errors = load_playlist_sources([midi_path])

    assert len(songs) == 1
    assert songs[0][0] == "Simple"
    assert songs[0][1].strip()
    assert errors == []


def test_load_bundled_playlist_and_digest(tmp_path):
    path = tmp_path / "catalog.json.gz"
    payload = {"schema_version": 1, "songs": [{"name": "Theme", "content": "1 2"}]}
    with path.open("wb") as output, gzip.GzipFile(
        filename="", mode="wb", fileobj=output, mtime=0
    ) as compressed:
        compressed.write(json.dumps(payload).encode("utf-8"))

    songs, digest = load_bundled_playlist(path)

    assert songs == [("Theme", "1 2")]
    assert len(digest) == 64


def test_merge_bundled_songs_preserves_user_playlist_and_deduplicates():
    existing = [("Empty", ""), ("My song", "a b c"), ("Keep this", "q w e")]
    bundled = [
        ("My song renamed", "a b c"),
        ("Theme", "1 2 3"),
        ("Theme", "1 2 3"),
    ]

    merged, imported, added = merge_bundled_songs(existing, bundled)

    assert merged == [("My song", "a b c"), ("Keep this", "q w e"), ("Theme", "1 2 3")]
    assert added == 1
    assert song_fingerprint("1 2 3") in imported

    second_merge, second_imported, second_added = merge_bundled_songs(
        merged, bundled, imported
    )
    assert second_merge == merged
    assert second_imported == imported
    assert second_added == 0


def test_zip_import_reports_corrupt_archive(tmp_path):
    archive = tmp_path / "broken.zip"
    archive.write_text("not a zip", encoding="utf-8")

    songs, errors = load_playlist_sources([archive])

    assert songs == []
    assert len(errors) == 1



def test_unique_song_name_allocator_handles_thousands_of_duplicates():
    existing = set()
    suffixes = {}
    names = [
        allocate_unique_song_name("Same Song", existing, suffixes)
        for _ in range(2_000)
    ]

    assert names[0] == "Same Song"
    assert names[1] == "Same Song (2)"
    assert names[-1] == "Same Song (2000)"
    assert len(existing) == 2_000
    assert len(set(names)) == 2_000


def test_unique_song_name_allocator_handles_existing_numbered_titles():
    existing = {"song", "song (2)"}
    suffixes = {}

    assert allocate_unique_song_name("Song", existing, suffixes) == "Song (3)"
    assert allocate_unique_song_name("Song", existing, suffixes) == "Song (4)"
    assert allocate_unique_song_name("Song (2)", existing, suffixes) == "Song (2) (2)"



def test_bundled_merge_allocates_duplicate_titles_for_large_catalogues():
    bundled = [
        ("Repeated title", f"notes-{index}")
        for index in range(2_000)
    ]

    merged, _imported, added = merge_bundled_songs([], bundled)

    assert added == 2_000
    assert merged[0][0] == "Repeated title"
    assert merged[1][0] == "Repeated title (2)"
    assert merged[-1][0] == "Repeated title (2000)"



def test_playlist_title_filter_is_case_insensitive_and_keeps_original_indices():
    names = ["Moonlight", "River Flows", "MOON Theme", "Another"]

    assert filter_playlist_indices(names, "moon") == {0, 2}
    assert filter_playlist_indices(names, " RIVER ") == {1}


def test_playlist_title_filter_returns_all_indices_for_empty_query():
    assert filter_playlist_indices(["One", "Two", "Three"], "   ") == {0, 1, 2}


def test_playlist_title_filter_handles_generators_and_empty_names():
    names = (name for name in ["", "Song", None, "Long song"])

    assert filter_playlist_indices(names, "song") == {1, 3}



def test_zip_import_rejects_case_insensitive_duplicate_paths(tmp_path):
    archive = tmp_path / "ambiguous.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("Songs/Track.txt", "q w e")
        bundle.writestr("songs/track.TXT", "a s d")

    songs, errors = load_playlist_sources([archive])

    assert songs == []
    assert any("повторяющееся имя файла" in error.lower() for error in errors)


def test_zip_import_rejects_excessive_archive_entry_count(tmp_path, monkeypatch):
    archive = tmp_path / "too-many-entries.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("one.txt", "q w e")
        bundle.writestr("two.txt", "a s d")

    monkeypatch.setattr(playlist_library, "MAX_IMPORT_ARCHIVE_ENTRIES", 1)
    songs, errors = load_playlist_sources([archive])

    assert songs == []
    assert any("слишком много элементов" in error.lower() for error in errors)
