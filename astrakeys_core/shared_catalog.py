"""Read-only public community catalogue and GitHub contribution links."""

from __future__ import annotations

import json
from urllib.parse import urlencode

import requests

from .notes import (
    TIMED_MARKER,
    is_timed_note_text,
    parse_timed_note_text,
    sanitize_note_text,
)

CATALOG_URL = (
    "https://raw.githubusercontent.com/SMisha2/AstraKeys/main/"
    "assets/shared_catalog/catalog.json"
)
CATALOG_MIRROR_URLS = (
    "https://cdn.jsdelivr.net/gh/SMisha2/AstraKeys@main/assets/shared_catalog/catalog.json",
    "https://raw.githack.com/SMisha2/AstraKeys/main/assets/shared_catalog/catalog.json",
)
MAX_CATALOG_BYTES = 20 * 1024 * 1024
MAX_CATALOG_SONGS = 50_000
MAX_SONG_CHARS = 250_000
MAX_SUBMISSION_CHARS = 5_000
RIGHTS_CONFIRMATION = (
    "I confirm that this is my own arrangement, public-domain material, "
    "or that I have permission to publish it."
)


def _clean_text(value: object, limit: int, fallback: str = "") -> str:
    text = " ".join(str(value or "").replace("\x00", "").split())
    return text[:limit] if text else fallback


def _clean_notes(value: object) -> str:
    if not isinstance(value, str):
        return ""
    raw = value.strip()
    if not raw or len(raw) > MAX_SONG_CHARS:
        return ""
    if raw.startswith(TIMED_MARKER):
        timed_text = raw[len(TIMED_MARKER):].strip()
        if not is_timed_note_text(timed_text) or not parse_timed_note_text(timed_text):
            return ""
        return raw
    cleaned = sanitize_note_text(raw).strip()
    if cleaned.startswith(TIMED_MARKER):
        timed_text = cleaned[len(TIMED_MARKER):].strip()
        if not is_timed_note_text(timed_text) or not parse_timed_note_text(timed_text):
            return ""
        return cleaned
    if len(cleaned) < 3 or len(cleaned) < len(raw) * 0.65:
        return ""
    return cleaned


def parse_catalog_payload(payload: object) -> list[tuple[str, str]]:
    """Validate untrusted public catalogue JSON and return playable songs."""
    if isinstance(payload, (str, bytes, bytearray)):
        payload = json.loads(payload)

    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValueError("Unsupported shared catalogue format.")

    records = payload.get("songs")
    if not isinstance(records, list) or len(records) > MAX_CATALOG_SONGS:
        raise ValueError("Invalid shared catalogue song list.")

    songs: list[tuple[str, str]] = []
    fingerprints: set[str] = set()
    for record in records:
        if not isinstance(record, dict):
            continue
        name = _clean_text(record.get("name"), 160, "Song")
        notes = _clean_notes(record.get("content"))
        if not notes:
            continue
        fingerprint = notes.casefold()
        if fingerprint in fingerprints:
            continue
        fingerprints.add(fingerprint)
        songs.append((name, notes))
    return songs




def build_catalog_submission_url(
    name: str,
    content: str,
    author: str = "AstraKeys user",
) -> str:
    """Create a pre-filled, moderated GitHub Issue for a user's own song."""
    title = _clean_text(name, 160, "Untitled song")
    notes = _clean_notes(content)
    if not notes:
        raise ValueError("The song does not contain valid Roblox piano notes.")
    if len(notes) > MAX_SUBMISSION_CHARS:
        raise ValueError(
            "This song is too long for the in-app submission form "
            "(maximum 5,000 characters)."
        )

    body = (
        "## AstraKeys community catalogue submission\n\n"
        "### Song title\n"
        f"{title}\n\n"
        "### Contributor\n"
        f"{_clean_text(author, 80, 'AstraKeys user')}\n\n"
        "### Notes\n"
        "```text\n"
        f"{notes}\n"
        "```\n\n"
        "### Source\n"
        "Please describe the source, original work, or permission to share.\n\n"
        "### Rights confirmation\n"
        f"{RIGHTS_CONFIRMATION}\n"
    )
    query = urlencode({"title": f"AstraKeys catalog: {title}", "body": body})
    return f"https://github.com/SMisha2/AstraKeys/issues/new?{query}"


class CatalogTooLargeError(ValueError):
    """Raised when an untrusted catalogue exceeds the configured byte limit."""


def load_shared_catalog(
    url: str | None = None,
    timeout: tuple[float, float] = (5.0, 12.0),
) -> list[tuple[str, str]]:
    """Load the public catalogue, retrying independent CDNs if GitHub Raw fails."""
    urls = list(dict.fromkeys(([url] if url else [CATALOG_URL]) + list(CATALOG_MIRROR_URLS)))
    failures: list[str] = []
    headers = {
        "Accept": "application/json",
        "User-Agent": "AstraKeys",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    }

    for candidate in urls:
        try:
            with requests.get(
                candidate,
                timeout=timeout,
                headers=headers,
                stream=True,
            ) as response:
                response.raise_for_status()
                content_length = response.headers.get("content-length")
                if content_length:
                    try:
                        declared_size = int(content_length)
                    except (TypeError, ValueError):
                        declared_size = 0
                    if declared_size > MAX_CATALOG_BYTES:
                        raise CatalogTooLargeError("Shared catalogue is too large to load safely.")

                payload = bytearray()
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    if not chunk:
                        continue
                    payload.extend(chunk)
                    if len(payload) > MAX_CATALOG_BYTES:
                        raise CatalogTooLargeError("Shared catalogue is too large to load safely.")

            return parse_catalog_payload(bytes(payload))
        except CatalogTooLargeError:
            raise
        except (requests.RequestException, ValueError) as exc:
            failures.append(f"{candidate}: {exc}")

    raise RuntimeError(
        "Could not load the AstraKeys community catalogue from GitHub or its "
        "mirrors. Check the connection and try again. Details: " + " | ".join(failures)
    )
