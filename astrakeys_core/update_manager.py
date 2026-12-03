"""Release and edition selection for AstraKeys' self-updater."""

from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import unquote, urlsplit

import requests

VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
FLAVORS = ("full", "lite")
MAX_UPDATE_ASSET_BYTES = 512 * 1024 * 1024
MAX_ATOM_RELEASES = 20
ATOM_NAMESPACE = {"atom": "http://www.w3.org/2005/Atom"}


def version_tuple(version: str) -> tuple[int, int, int]:
    match = VERSION_RE.fullmatch(str(version).strip())
    if not match:
        raise ValueError(f"Unsupported AstraKeys version: {version!r}")
    return tuple(int(part) for part in match.groups())


def asset_names(flavor: str) -> dict[str, str]:
    if flavor not in FLAVORS:
        raise ValueError(f"Unsupported AstraKeys edition: {flavor!r}")
    executable = f"AstraKeys-{flavor}.exe"
    return {
        "executable": executable,
        "checksum": f"{executable}.sha256",
        "build_info": f"AstraKeys-{flavor}-build.json",
    }


def _asset_index(assets: Iterable[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {
        str(asset.get("name", "")): asset
        for asset in assets
        if isinstance(asset, Mapping) and asset.get("name")
    }


def _is_trusted_release_asset_url(
    url: object,
    owner: str,
    repo: str,
    tag: str,
    filename: str,
) -> bool:
    """Accept only the exact HTTPS download URL for this repo, tag and asset."""
    try:
        parsed = urlsplit(str(url or "").strip())
    except ValueError:
        return False
    expected_path = f"/{owner}/{repo}/releases/download/{tag}/{filename}"
    return (
        parsed.scheme == "https"
        and parsed.netloc.lower() == "github.com"
        and parsed.path == expected_path
        and not parsed.query
        and not parsed.fragment
    )


def parse_release_catalog(
    releases: object,
    owner: str = "SMisha2",
    repo: str = "AstraKeys",
) -> list[dict[str, Any]]:
    """Return stable releases that contain verified official self-update assets."""
    if not isinstance(releases, list):
        raise TypeError("GitHub releases response must be a list.")

    parsed: list[dict[str, Any]] = []
    seen_versions: set[tuple[int, int, int]] = set()
    for release in releases:
        if not isinstance(release, Mapping):
            continue
        if release.get("draft") or release.get("prerelease"):
            continue

        tag = str(release.get("tag_name") or "").strip()
        try:
            numeric_version = version_tuple(tag)
        except ValueError:
            continue
        if numeric_version in seen_versions:
            continue

        raw_assets = release.get("assets", [])
        if not isinstance(raw_assets, list):
            continue
        indexed = _asset_index(raw_assets)
        variants: dict[str, dict[str, Any]] = {}
        for flavor in FLAVORS:
            names = asset_names(flavor)
            executable = indexed.get(names["executable"])
            checksum = indexed.get(names["checksum"])
            if not executable or not checksum:
                continue
            executable_url = str(executable.get("browser_download_url") or "").strip()
            checksum_url = str(checksum.get("browser_download_url") or "").strip()
            if not (
                _is_trusted_release_asset_url(
                    executable_url, owner, repo, tag, names["executable"]
                )
                and _is_trusted_release_asset_url(
                    checksum_url, owner, repo, tag, names["checksum"]
                )
            ):
                continue

            raw_size = executable.get("size")
            if raw_size in (None, ""):
                executable_size = None
            else:
                try:
                    executable_size = int(raw_size)
                except (TypeError, ValueError, OverflowError):
                    continue
                if not 0 < executable_size <= MAX_UPDATE_ASSET_BYTES:
                    continue

            variants[flavor] = {
                "filename": names["executable"],
                "url": executable_url,
                "size": executable_size,
                "digest": str(executable.get("digest") or "").strip().lower(),
                "checksum_url": checksum_url,
                "build_info": indexed.get(names["build_info"]),
            }

        if not variants:
            continue

        seen_versions.add(numeric_version)
        parsed.append({
            "version": ".".join(str(part) for part in numeric_version),
            "version_tuple": numeric_version,
            "tag_name": tag,
            "name": str(release.get("name") or f"AstraKeys {tag}"),
            "published_at": str(release.get("published_at") or ""),
            "html_url": f"https://github.com/{owner}/{repo}/releases/tag/{tag}",
            "variants": variants,
        })

    parsed.sort(key=lambda item: item["version_tuple"], reverse=True)
    return parsed


def select_release(
    releases: list[dict[str, Any]],
    flavor: str,
    version: str | None = None,
) -> dict[str, Any] | None:
    """Select the newest compatible release or an exact requested version."""
    if flavor not in FLAVORS:
        raise ValueError(f"Unsupported AstraKeys edition: {flavor!r}")
    wanted = version_tuple(version) if version else None
    for release in releases:
        if flavor not in release.get("variants", {}):
            continue
        if wanted is None or release.get("version_tuple") == wanted:
            return release
    return None


def parse_checksum_file(content: str, expected_filename: str) -> str:
    """Parse a sha256sum-style sidecar and ensure it names the expected EXE."""
    lines = [line.strip() for line in str(content).splitlines() if line.strip()]
    if not lines:
        raise ValueError("The release checksum file is empty.")
    parts = lines[0].split()
    if not parts or not SHA256_RE.fullmatch(parts[0].lower()):
        raise ValueError("The release checksum file contains an invalid SHA-256.")
    if len(parts) > 1:
        filename = parts[-1].lstrip("*")
        if filename != expected_filename:
            raise ValueError("The release checksum does not match the selected edition.")
    return parts[0].lower()


def parse_release_atom_feed(
    payload: str | bytes,
    owner: str = "SMisha2",
    repo: str = "AstraKeys",
) -> list[dict[str, Any]]:
    """Parse only this repository's stable semantic-version Releases Atom entries."""
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        raise ValueError("GitHub returned an invalid Releases Atom feed.") from exc

    releases: list[dict[str, Any]] = []
    expected_prefix = f"/{owner}/{repo}/releases/tag/"
    for entry in root.findall("atom:entry", ATOM_NAMESPACE):
        tag_link = ""
        for link in entry.findall("atom:link", ATOM_NAMESPACE):
            candidate = str(link.get("href") or "").strip()
            try:
                parsed_link = urlsplit(candidate)
            except ValueError:
                continue
            if (
                parsed_link.scheme == "https"
                and parsed_link.netloc.lower() == "github.com"
                and parsed_link.path.startswith(expected_prefix)
                and not parsed_link.query
                and not parsed_link.fragment
            ):
                tag_link = candidate
                break
        if not tag_link:
            continue

        parsed_link = urlsplit(tag_link)
        tag = unquote(parsed_link.path[len(expected_prefix):])
        if not tag or "/" in tag:
            continue
        try:
            numeric_version = version_tuple(tag)
        except ValueError:
            continue

        title_node = entry.find("atom:title", ATOM_NAMESPACE)
        published_node = entry.find("atom:published", ATOM_NAMESPACE)
        updated_node = entry.find("atom:updated", ATOM_NAMESPACE)
        published_at = (
            (published_node.text or "").strip()
            if published_node is not None
            else (updated_node.text or "").strip()
            if updated_node is not None
            else ""
        )
        releases.append({
            "tag_name": tag,
            "name": (
                (title_node.text or "").strip()
                if title_node is not None
                else f"AstraKeys {tag}"
            ),
            "published_at": published_at,
            "html_url": tag_link,
            "version_tuple": numeric_version,
        })

    releases.sort(key=lambda item: item["version_tuple"], reverse=True)
    return releases


def _fetch_atom_release_catalog(
    owner: str,
    repo: str,
    timeout: tuple[float, float],
) -> list[dict[str, Any]]:
    """Read public release tags from Atom, then verify executable checksums."""
    base_url = f"https://github.com/{owner}/{repo}"
    atom_response = requests.get(
        f"{base_url}/releases.atom",
        timeout=timeout,
        headers={
            "Accept": "application/atom+xml, application/xml;q=0.9",
            "User-Agent": "AstraKeys-updater",
        },
    )
    atom_response.raise_for_status()
    atom_releases = parse_release_atom_feed(
        atom_response.content, owner=owner, repo=repo
    )
    verified_releases: list[dict[str, Any]] = []

    for release in atom_releases[:MAX_ATOM_RELEASES]:
        tag = release["tag_name"]
        assets: list[dict[str, Any]] = []
        for flavor in FLAVORS:
            names = asset_names(flavor)
            executable_url = f"{base_url}/releases/download/{tag}/{names['executable']}"
            checksum_url = f"{base_url}/releases/download/{tag}/{names['checksum']}"
            try:
                checksum_response = requests.get(
                    checksum_url,
                    timeout=timeout,
                    headers={"User-Agent": "AstraKeys-updater"},
                )
                checksum_response.raise_for_status()
                digest = parse_checksum_file(
                    checksum_response.text, names["executable"]
                )
            except (requests.RequestException, ValueError):
                continue

            assets.extend([
                {
                    "name": names["executable"],
                    "browser_download_url": executable_url,
                    "size": None,
                    "digest": f"sha256:{digest}",
                },
                {
                    "name": names["checksum"],
                    "browser_download_url": checksum_url,
                },
            ])

        if assets:
            verified_releases.append({**release, "assets": assets})

    catalog = parse_release_catalog(verified_releases, owner=owner, repo=repo)
    if not catalog:
        raise RuntimeError(
            "The public Releases feed loaded, but no Full or Lite executable "
            "has a valid SHA-256 checksum."
        )
    return catalog


def _copy_release_catalog(
    releases: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return a shallow defensive copy of cached release metadata."""
    copied: list[dict[str, Any]] = []
    for release in releases:
        variants = {
            flavor: dict(variant)
            for flavor, variant in release.get("variants", {}).items()
        }
        copied.append({**release, "variants": variants})
    return copied


RELEASE_CATALOG_CACHE_SECONDS = 600.0
_RELEASE_CATALOG_CACHE: dict[
    tuple[str, str], tuple[float, list[dict[str, Any]]]
] = {}


def fetch_release_catalog(
    owner: str = "SMisha2",
    repo: str = "AstraKeys",
    timeout: tuple[float, float] = (5.0, 15.0),
    *,
    force_refresh: bool = False,
) -> list[dict[str, Any]]:
    """Fetch updates without normally querying the rate-limited GitHub REST API.

    GitHub's public Releases Atom feed is preferred. It does not consume the
    REST API request quota. Each offered EXE is paired with its published
    SHA-256 sidecar. A short in-memory cache avoids repeated catalogue loads.
    """
    cache_key = (str(owner), str(repo))
    now = time.monotonic()
    cached = _RELEASE_CATALOG_CACHE.get(cache_key)
    if (
        not force_refresh
        and cached is not None
        and now - cached[0] < RELEASE_CATALOG_CACHE_SECONDS
    ):
        return _copy_release_catalog(cached[1])

    atom_error: Exception | None = None
    try:
        catalog = _fetch_atom_release_catalog(owner, repo, timeout)
        _RELEASE_CATALOG_CACHE[cache_key] = (time.monotonic(), catalog)
        return _copy_release_catalog(catalog)
    except Exception as exc:  # noqa: BLE001 - attempt the REST fallback below
        atom_error = exc

    # Last-resort compatibility path for networks that block the Atom feed.
    api_url = f"https://api.github.com/repos/{owner}/{repo}/releases?per_page=20"
    try:
        response = requests.get(
            api_url,
            timeout=timeout,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "AstraKeys-updater",
            },
        )
        response.raise_for_status()
        catalog = parse_release_catalog(response.json(), owner=owner, repo=repo)
        if not catalog:
            raise RuntimeError("GitHub returned no compatible AstraKeys releases.")
        _RELEASE_CATALOG_CACHE[cache_key] = (time.monotonic(), catalog)
        return _copy_release_catalog(catalog)
    except (requests.RequestException, TypeError, ValueError, RuntimeError) as api_error:
        raise RuntimeError(
            "Could not load AstraKeys updates. The public Releases feed failed "
            f"({atom_error}); the REST API fallback failed ({api_error}). "
            "Try again later or open the GitHub Releases page in a browser."
        ) from api_error
