"""Validate and publish a reviewed GitHub Issue into the public song catalogue."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from astrakeys_core.notes import TIMED_MARKER, sanitize_note_text  # noqa: E402
from astrakeys_core.shared_catalog import (  # noqa: E402\n    MAX_CATALOG_BYTES,\n    RIGHTS_CONFIRMATION,\n)

CATALOG_PATH = ROOT / "assets" / "shared_catalog" / "catalog.json"
ALLOWED_APPROVERS = {"OWNER", "MEMBER", "COLLABORATOR"}
MAX_NOTE_CHARS = 250_000


def _section(body: str, heading: str) -> str:
    pattern = re.compile(
        rf"(?ms)^### {re.escape(heading)}[ \t]*\r?\n(.*?)(?=^### |\Z)"
    )
    match = pattern.search(body)
    return match.group(1).strip() if match else ""


def _notes_from_section(section: str) -> str:
    fenced = re.fullmatch(r"```(?:text)?[ \t]*\r?\n(.*?)\r?\n```", section, re.DOTALL)
    return (fenced.group(1) if fenced else section).strip()


def _validate_notes(raw: str) -> str:
    raw = raw.strip()
    if not raw or len(raw) > MAX_NOTE_CHARS:
        raise ValueError("Song notes are empty or exceed the size limit.")
    if raw.startswith(TIMED_MARKER):
        cleaned = raw
    else:
        cleaned = sanitize_note_text(raw).strip()
        if len(cleaned) < 3 or len(cleaned) < len(raw) * 0.65:
            raise ValueError("The submitted text does not look like piano notes.")
    return cleaned


def parse_submission_event(event: dict[str, Any]) -> dict[str, str]:
    issue = event.get("issue")
    comment = event.get("comment")
    if not isinstance(issue, dict) or not isinstance(comment, dict):
        raise ValueError("Missing GitHub issue event data.")
    if issue.get("pull_request"):
        raise ValueError("Pull requests cannot be used for song submissions.")
    if comment.get("author_association") not in ALLOWED_APPROVERS:
        raise ValueError("Only a repository maintainer can approve a submission.")
    if comment.get("body", "").strip() != "/catalog approve":
        raise ValueError("Approval command was not found.")
    if not str(issue.get("title", "")).startswith("AstraKeys catalog:"):
        raise ValueError("This is not an AstraKeys catalogue submission.")

    body = str(issue.get("body") or "")
    title = _section(body, "Song title")[:160].strip()
    author = _section(body, "Contributor")[:80].strip() or "AstraKeys user"
    source = _section(body, "Source")[:500].strip()
    rights = _section(body, "Rights confirmation")
    notes = _validate_notes(_notes_from_section(_section(body, "Notes")))

    if not title:
        raise ValueError("Song title is required.")
    if RIGHTS_CONFIRMATION not in rights:
        raise ValueError("The rights-to-publish confirmation is missing.")
    if not source or source.lower().startswith("please describe"):
        raise ValueError("A source or permission statement is required.")

    song_id = hashlib.sha256(
        (title.casefold() + "\n" + notes).encode("utf-8")
    ).hexdigest()[:20]
    return {
        "id": song_id,
        "name": title,
        "content": notes,
        "author": author,
        "source": source,
        "published_at": datetime.now(timezone.utc).isoformat(),
    }


def publish_submission(
    event: dict[str, Any],
    catalog_path: Path = CATALOG_PATH,
) -> str:
    song = parse_submission_event(event)
    catalog_path.parent.mkdir(parents=True, exist_ok=True)

    if catalog_path.exists():
        payload = json.loads(catalog_path.read_text(encoding="utf-8"))
    else:
        payload = {"schema_version": 1, "songs": []}
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValueError("Existing shared catalogue has an unsupported format.")
    songs = payload.setdefault("songs", [])
    if not isinstance(songs, list):
        raise ValueError("Existing shared catalogue song list is invalid.")
    if any(
        isinstance(item, dict)
        and item.get("id") == song["id"]
        for item in songs
    ):
        raise ValueError("This song is already in the shared catalogue.")

    songs.append(song)
    songs.sort(key=lambda item: str(item.get("name", "")).casefold())
    encoded = (
        json.dumps(
            {"schema_version": 1, "songs": songs},
            ensure_ascii=False,
            indent=2,
        ) + "\\n"
    ).encode("utf-8")
    if len(encoded) > MAX_CATALOG_BYTES:
        raise ValueError("The public catalogue reached its size limit.")
    temporary = catalog_path.with_suffix(catalog_path.suffix + ".tmp")
    temporary.write_bytes(encoded)
    temporary.replace(catalog_path)
    return song["id"]


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: publish_catalog_issue.py GITHUB_EVENT_PATH")
    event = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    song_id = publish_submission(event)
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as file:
            file.write(f"song_id={song_id}\n")
    print(f"Published catalogue song {song_id}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
