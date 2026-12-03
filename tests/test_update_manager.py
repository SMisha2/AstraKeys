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


def _asset(name: str, version: str):
    return {
        "name": name,
        "browser_download_url": (
            f"https://github.com/SMisha2/AstraKeys/releases/download/v{version}/{name}"
        ),
        "size": 120 if name.endswith("-full.exe") else 30 if name.endswith("-lite.exe") else 85,
        "digest": "",
    }


def _release(version: str, *, flavors=("full", "lite"), **extra):
    assets = []
    for flavor in flavors:
        names = asset_names(flavor)
        assets.extend([
            _asset(names["executable"], version),
            _asset(names["checksum"], version),
            _asset(names["build_info"], version),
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
            "assets": [_asset("AstraKeys.exe", "1.8.0")],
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


def test_fetch_release_catalog_prefers_atom_and_never_uses_rate_limited_api(monkeypatch):
    from astrakeys_core import update_manager

    update_manager._RELEASE_CATALOG_CACHE.clear()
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
        def __init__(self, *, content=b"", text=""):
            self.content, self.text = content, text
        def raise_for_status(self):
            return None

    def fake_get(url, **kwargs):
        calls.append(url)
        if url.endswith("/releases.atom"):
            return FakeResponse(content=atom)
        if "api.github.com" in url:
            raise AssertionError("Updater should not call the REST API on a normal check")
        return FakeResponse(text=checksums[url.rsplit("/", 1)[-1]])

    monkeypatch.setattr(update_manager.requests, "get", fake_get)
    releases = fetch_release_catalog()

    assert releases[0]["version"] == "1.4.7"
    assert set(releases[0]["variants"]) == {"full", "lite"}
    assert releases[0]["variants"]["full"]["size"] is None
    assert releases[0]["variants"]["lite"]["digest"] == "sha256:" + "b" * 64
    assert calls[0].endswith("/releases.atom")
    assert not any("api.github.com" in url for url in calls)


def test_fetch_release_catalog_caches_the_verified_atom_result(monkeypatch):
    from astrakeys_core import update_manager

    update_manager._RELEASE_CATALOG_CACHE.clear()
    atom = b"""<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry><title>AstraKeys v1.4.7</title>
        <link rel="alternate" href="https://github.com/SMisha2/AstraKeys/releases/tag/v1.4.7"/>
        <published>2026-12-02T13:05:41Z</published>
      </entry>
    </feed>"""
    calls = []

    class FakeResponse:
        def __init__(self, *, content=b"", text=""):
            self.content, self.text = content, text
        def raise_for_status(self):
            return None

    def fake_get(url, **kwargs):
        calls.append(url)
        if url.endswith("/releases.atom"):
            return FakeResponse(content=atom)
        filename = url.rsplit("/", 1)[-1]
        digest = "a" * 64 if "full" in filename else "b" * 64
        return FakeResponse(text=f"{digest}  {filename[:-7]}\n")

    monkeypatch.setattr(update_manager.requests, "get", fake_get)
    first = fetch_release_catalog()
    call_count = len(calls)
    second = fetch_release_catalog()

    assert first == second
    assert len(calls) == call_count


def test_fetch_release_catalog_uses_rest_only_when_atom_is_unavailable(monkeypatch):
    from astrakeys_core import update_manager

    update_manager._RELEASE_CATALOG_CACHE.clear()
    release = _release("1.4.7")
    calls = []

    class FakeResponse:
        def __init__(self, *, status=200, payload=None):
            self.status, self.payload = status, payload
        def raise_for_status(self):
            if self.status >= 400:
                raise requests.HTTPError(f"HTTP {self.status}")
        def json(self):
            return self.payload

    def fake_get(url, **kwargs):
        calls.append(url)
        if url.endswith("/releases.atom"):
            raise requests.ConnectionError("Atom unavailable")
        return FakeResponse(payload=[release])

    monkeypatch.setattr(update_manager.requests, "get", fake_get)
    releases = fetch_release_catalog()

    assert releases[0]["version"] == "1.4.7"
    assert calls[0].endswith("/releases.atom")
    assert any("api.github.com" in url for url in calls)



@pytest.mark.parametrize(
    "unsafe_url",
    [
        "https://evil.invalid/releases/download/v1.5.0/AstraKeys-full.exe",
        "http://github.com/SMisha2/AstraKeys/releases/download/v1.5.0/AstraKeys-full.exe",
        "https://github.com.attacker.invalid/SMisha2/AstraKeys/releases/download/v1.5.0/AstraKeys-full.exe",
        "https://github.com/SMisha2/OtherRepo/releases/download/v1.5.0/AstraKeys-full.exe",
        "https://github.com/SMisha2/AstraKeys/releases/download/v1.4.9/AstraKeys-full.exe",
    ],
)
def test_catalog_rejects_untrusted_or_mismatched_release_asset_urls(unsafe_url):
    release = _release("1.5.0")
    release["assets"] = [
        {**asset, "browser_download_url": unsafe_url}
        if asset["name"] == "AstraKeys-full.exe"
        else asset
        for asset in release["assets"]
    ]

    parsed = parse_release_catalog([release])

    assert len(parsed) == 1
    assert set(parsed[0]["variants"]) == {"lite"}


def test_atom_feed_ignores_external_release_links():
    atom = b"""<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry><title>Lookalike v9.9.9</title>
        <link rel="alternate" href="https://github.attacker.invalid/SMisha2/AstraKeys/releases/tag/v9.9.9"/>
      </entry>
    </feed>"""

    assert parse_release_atom_feed(atom) == []
