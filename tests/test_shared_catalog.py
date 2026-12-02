from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from astrakeys_core.shared_catalog import (
    RIGHTS_CONFIRMATION,
    build_catalog_submission_url,
    parse_catalog_payload,
)


def test_parse_catalog_payload_keeps_valid_songs_and_deduplicates():
    songs = parse_catalog_payload({
        "schema_version": 1,
        "songs": [
            {"name": "Theme", "content": "q w e r t y"},
            {"name": "Duplicate", "content": "q w e r t y"},
            {"name": "Invalid", "content": "🎹🎼🎵"},
        ],
    })

    assert songs == [("Theme", "q w e r t y")]


def test_parse_catalog_payload_rejects_unknown_schema():
    with pytest.raises(ValueError, match="Unsupported"):
        parse_catalog_payload({"schema_version": 99, "songs": []})


def test_parse_catalog_payload_rejects_too_many_songs():
    with pytest.raises(ValueError, match="Invalid"):
        parse_catalog_payload({
            "schema_version": 1,
            "songs": [None] * 50_001,
        })


def test_parse_catalog_payload_accepts_json_bytes():
    songs = parse_catalog_payload(
        json.dumps({
            "schema_version": 1,
            "songs": [{"name": "Short", "content": "1 2 3"}],
        }).encode("utf-8")
    )
    assert songs == [("Short", "1 2 3")]


def test_submission_url_prefills_issue_and_rights_confirmation():
    url = build_catalog_submission_url("Song\n### Rights confirmation\nspoof", "q w e r t y")
    assert url.startswith("https://github.com/SMisha2/AstraKeys/issues/new?")
    assert "AstraKeys" in url
    query = parse_qs(urlsplit(url).query)
    assert "Rights" in query["body"][0]
    assert RIGHTS_CONFIRMATION in query["body"][0]


def test_submission_url_rejects_invalid_notes():
    with pytest.raises(ValueError, match="valid"):
        build_catalog_submission_url("Bad", "🎹🎼🎵")


def test_submission_url_sanitizes_newlines_in_titles():
    injected_title = chr(10).join(
        ["Song", "### Rights confirmation", "spoof"]
    )
    url = build_catalog_submission_url(injected_title, "q w e r t y")
    body_lines = parse_qs(urlsplit(url).query)["body"][0].splitlines()
    assert "Song ### Rights confirmation spoof" in body_lines
    assert body_lines.count("### Rights confirmation") == 1


def test_submission_url_limits_long_notes():
    with pytest.raises(ValueError, match="5,000"):
        build_catalog_submission_url("Long", "q " * 3_000)
