from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from astrakeys_core.shared_catalog import (
    CATALOG_MIRROR_URLS,
    RIGHTS_CONFIRMATION,
    build_catalog_submission_url,
    load_shared_catalog,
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


def test_shared_catalog_retries_a_mirror_after_primary_network_failure(monkeypatch):
    from astrakeys_core import shared_catalog

    payload = json.dumps({
        "schema_version": 1,
        "songs": [{"name": "Mirror song", "content": "q w e r t y"}],
    }).encode("utf-8")
    calls = []

    class FakeResponse:
        def __init__(self):
            self.headers = {"content-length": str(len(payload))}
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return False
        def raise_for_status(self):
            return None
        def iter_content(self, chunk_size):
            yield payload

    def fake_get(url, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            raise requests.ConnectionError("primary unavailable")
        return FakeResponse()

    monkeypatch.setattr(shared_catalog.requests, "get", fake_get)
    songs = load_shared_catalog(url="https://primary.invalid/catalog.json")
    assert songs == [("Mirror song", "q w e r t y")]
    assert calls[1] == CATALOG_MIRROR_URLS[0]


def test_shared_catalog_does_not_fallback_after_oversized_manifest(monkeypatch):
    from astrakeys_core import shared_catalog

    class FakeResponse:
        def __init__(self):
            self.headers = {"content-length": str(shared_catalog.MAX_CATALOG_BYTES + 1)}
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return False
        def raise_for_status(self):
            return None
        def iter_content(self, chunk_size):
            return iter(())

    calls = []
    def fake_get(url, **kwargs):
        calls.append(url)
        return FakeResponse()

    monkeypatch.setattr(shared_catalog.requests, "get", fake_get)
    with pytest.raises(ValueError, match="too large"):
        load_shared_catalog(url="https://primary.invalid/catalog.json")
    assert len(calls) == 1
