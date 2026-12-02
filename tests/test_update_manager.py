from __future__ import annotations

import pytest
import requests

from astrakeys_core.update_manager import (
    asset_names,
    fetch_release_catalog,
    parse_checksum_file,
    parse_release_atom_feed,
    parse_release_catalog,
    select_release,
)


def _asset(name: str):
    return {
        "name": name,
        "browser_download_url": f"https://example.invalid/{name}",
        "size": 120 if name.endswith("-full.exe") else 30 if name.endswith("-lite.exe") else 85,
        "digest": "",
    }


def _release(version: str, *, flavors=("full", "lite"), **extra):
    assets = []
    for flavor in flavors:
        names = asset_names(flavor)
        assets.extend([
            _asset(names["executable"]),
            _asset(names["checksum"]),
            _asset(names["build_info"]),
        ])
    return {
        "tag_name": f"v{version}",
        "name": f"AstraKeys v{version}",
        "draft": False,
        "prerelease": False,
        "assets": assets,
        **extra,
    }


def test_catalog_sorts_versions_numerically_and_keeps_both_editions():
    releases = parse_release_catalog([
        _release("1.9.9"),
        _release("1.10.0"),
        _release("1.4.5", flavors=("full",)),
    ])

    assert [item["version"] for item in releases] == ["1.10.0", "1.9.9", "1.4.5"]
    assert set(releases[0]["variants"]) == {"full", "lite"}
    assert releases[0]["variants"]["full"]["size"] == 120
    assert releases[0]["variants"]["lite"]["size"] == 30
    assert set(releases[-1]["variants"]) == {"full"}


def test_catalog_ignores_drafts_prereleases_and_legacy_single_file_releases():
    releases = parse_release_catalog([
        _release("2.0.0", draft=True),
        _release("1.9.0", prerelease=True),
        {
            "tag_name": "v1.8.0",
            "assets": [_asset("AstraKeys.exe")],
        },
    ])

    assert releases == []


def test_catalog_requires_checksum_asset_for_each_edition():
    release = _release("1.5.0")
    release["assets"] = [
        item for item in release["assets"]
        if item["name"] != "AstraKeys-lite.exe.sha256"
    ]

    parsed = parse_release_catalog([release])

    assert set(parsed[0]["variants"]) == {"full"}


def test_select_release_keeps_edition_and_can_choose_specific_version():
    releases = parse_release_catalog([
        _release("1.6.0", flavors=("full",)),
        _release("1.5.0"),
    ])

    assert select_release(releases, "lite")["version"] == "1.5.0"
    assert select_release(releases, "full", "1.6.0")["version"] == "1.6.0"
    assert select_release(releases, "lite", "1.6.0") is None


def test_select_release_rejects_unknown_edition():
    with pytest.raises(ValueError, match="edition"):
        select_release([], "mini")


def test_checksum_file_validates_digest_and_filename():
    digest = "a" * 64
    assert parse_checksum_file(f"{digest}  AstraKeys-lite.exe", "AstraKeys-lite.exe") == digest

    with pytest.raises(ValueError, match="edition"):
        parse_checksum_file(
            f"{digest}  AstraKeys-full.exe",
            "AstraKeys-lite.exe",
        )


def test_checksum_file_rejects_malformed_digest():
    with pytest.raises(ValueError, match="SHA-256"):
        parse_checksum_file("not-a-hash  AstraKeys-full.exe", "AstraKeys-full.exe")



@pytest.mark.parametrize("size", [0, -1, "not-a-size", 512 * 1024 * 1024 + 1])
def test_catalog_rejects_executables_with_invalid_or_oversized_metadata(size):
    release = _release("1.5.0")
    release["assets"] = [
        {**asset, "size": size}
        if asset["name"] == "AstraKeys-full.exe"
        else asset
        for asset in release["assets"]
    ]

    parsed = parse_release_catalog([release])

    assert set(parsed[0]["variants"]) == {"lite"}


def test_catalog_accepts_missing_asset_size_from_atom_fallback():
    release = _release("1.5.0")
    release["assets"] = [
        {**asset, "size": None}
        if asset["name"] == "AstraKeys-full.exe"
        else asset
        for asset in release["assets"]
    ]
    parsed = parse_release_catalog([release])
    assert parsed[0]["variants"]["full"]["size"] is None


def test_parse_release_atom_feed_extracts_only_stable_semver_tags():
    atom = b"""<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry><title>AstraKeys v1.4.7</title>
        <link rel="alternate" href="https://github.com/SMisha2/AstraKeys/releases/tag/v1.4.7"/>
        <published>2026-12-02T13:05:41Z</published>
      </entry>
      <entry><title>Preview</title>
        <link rel="alternate" href="https://github.com/SMisha2/AstraKeys/releases/tag/v1.5.0-rc1"/>
      </entry>
    </feed>"""
    parsed = parse_release_atom_feed(atom)
    assert len(parsed) == 1
    assert parsed[0]["tag_name"] == "v1.4.7"
    assert parsed[0]["published_at"] == "2026-12-02T13:05:41Z"


def test_fetch_release_catalog_falls_back_to_atom_when_api_is_rate_limited(monkeypatch):
    from astrakeys_core import update_manager

    atom = b"""<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry><title>AstraKeys v1.4.7</title>
        <link rel="alternate" href="https://github.com/SMisha2/AstraKeys/releases/tag/v1.4.7"/>
        <published>2026-12-02T13:05:41Z</published>
      </entry>
    </feed>"""
    checksums = {
        "AstraKeys-full.exe.sha256": "a" * 64 + "  AstraKeys-full.exe\n",
        "AstraKeys-lite.exe.sha256": "b" * 64 + "  AstraKeys-lite.exe\n",
    }
    calls = []

    class FakeResponse:
        def __init__(self, *, status=200, content=b"", text=""):
            self.status, self.content, self.text = status, content, text
        def raise_for_status(self):
            if self.status >= 400:
                raise requests.HTTPError(f"HTTP {self.status}")

    def fake_get(url, **kwargs):
        calls.append(url)
        if "api.github.com" in url:
            return FakeResponse(status=403)
        if url.endswith("/releases.atom"):
            return FakeResponse(content=atom)
        return FakeResponse(text=checksums[url.rsplit("/", 1)[-1]])

    monkeypatch.setattr(update_manager.requests, "get", fake_get)
    releases = fetch_release_catalog()
    assert releases[0]["version"] == "1.4.7"
    assert set(releases[0]["variants"]) == {"full", "lite"}
    assert releases[0]["variants"]["full"]["size"] is None
    assert releases[0]["variants"]["lite"]["digest"] == "sha256:" + "b" * 64
    assert calls[0].startswith("https://api.github.com/")
    assert any(url.endswith("/releases.atom") for url in calls)
