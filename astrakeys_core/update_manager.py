"""Release and edition selection for AstraKeys' self-updater."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
FLAVORS = ("full", "lite")
MAX_UPDATE_ASSET_BYTES = 512 * 1024 * 1024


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
            try:
                executable_size = int(executable.get("size", 0))
            except (TypeError, ValueError):
                continue
            if (
                not executable_url
                or not checksum_url
                or not 0 < executable_size <= MAX_UPDATE_ASSET_BYTES
            ):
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
