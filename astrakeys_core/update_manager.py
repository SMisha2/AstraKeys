"""Release and edition selection for AstraKeys' self-updater."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import unquote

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


def parse_release_catalog(releases: object) -> list[dict[str, Any]]:
    """Return stable releases that contain a complete self-updatable edition."""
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
            if not executable_url or not checksum_url:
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
            "html_url": str(release.get("html_url") or ""),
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


def parse_release_atom_feed(payload: str | bytes) -> list[dict[str, Any]]:
    """Parse GitHub's public Releases Atom feed into stable semantic versions."""
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        raise ValueError("GitHub returned an invalid Releases Atom feed.") from exc

    releases: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", ATOM_NAMESPACE):
        links = [
            str(link.get("href") or "").strip()
            for link in entry.findall("atom:link", ATOM_NAMESPACE)
        ]
        tag_link = next((link for link in links if "/releases/tag/" in link), "")
        if not tag_link:
            continue
        tag = unquote(tag_link.rsplit("/releases/tag/", 1)[-1].split("?", 1)[0])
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


def fetch_release_catalog(
    owner: str = "SMisha2",
    repo: str = "AstraKeys",
    timeout: tuple[float, float] = (5.0, 15.0),
) -> list[dict[str, Any]]:
    """Fetch compatible releases; fall back to Atom when GitHub API is rate-limited.

    Atom contains release tags, not asset metadata. In fallback mode, the
    checksum sidecars are checked directly before a release edition is offered.
    """
    base_url = f"https://github.com/{owner}/{repo}"
    api_url = f"https://api.github.com/repos/{owner}/{repo}/releases?per_page=50"
    api_error: Exception | None = None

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
        return parse_release_catalog(response.json())
    except (requests.RequestException, TypeError, ValueError) as exc:
        api_error = exc

    try:
        atom_response = requests.get(
            f"{base_url}/releases.atom",
            timeout=timeout,
            headers={
                "Accept": "application/atom+xml, application/xml;q=0.9",
                "User-Agent": "AstraKeys-updater",
                "Cache-Control": "no-cache",
            },
        )
        atom_response.raise_for_status()
        atom_releases = parse_release_atom_feed(atom_response.content)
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
                        headers={
                            "User-Agent": "AstraKeys-updater",
                            "Cache-Control": "no-cache",
                        },
                    )
                    checksum_response.raise_for_status()
                    digest = parse_checksum_file(checksum_response.text, names["executable"])
                except (requests.RequestException, ValueError):
                    continue

                assets.extend([
                    {
                        "name": names["executable"],
                        "browser_download_url": executable_url,
                        "size": None,
                        "digest": f"sha256:{digest}",
                    },
                    {"name": names["checksum"], "browser_download_url": checksum_url},
                ])

            if assets:
                verified_releases.append({**release, "assets": assets})

        catalog = parse_release_catalog(verified_releases)
        if catalog:
            return catalog
        raise RuntimeError(
            "The Releases Atom feed loaded, but no release has a valid "
            "Full or Lite executable checksum."
        )
    except Exception as atom_error:
        raise RuntimeError(
            "Could not load AstraKeys updates. GitHub Releases API failed "
            f"({api_error}); the Atom fallback also failed ({atom_error})."
        ) from atom_error
