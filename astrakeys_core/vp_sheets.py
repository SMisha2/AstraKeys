"""Helpers for importing VP Sheets from the official website page."""

from __future__ import annotations

import html
import re
from collections.abc import Iterator
from typing import Any

from .notes import TIMED_MARKER, sanitize_note_text

_CONTENT_KEYS = {
    "content",
    "sheet",
    "sheettext",
    "notes",
    "notetext",
    "qwerty",
    "notation",
    "sequence",
    "sheetdata",
    "songdata",
    "value",
    "text",
    "body",
}
_TITLE_KEYS = {
    "title",
    "name",
    "songname",
    "sheetname",
    "trackname",
    "label",
}
_SKIP_KEYS = {
    "description",
    "summary",
    "author",
    "artist",
    "url",
    "link",
    "image",
    "thumbnail",
    "html",
    "script",
    "style",
}
_TAG_RE = re.compile(r"<[^>]{1,300}>")
_SCRIPT_STYLE_RE = re.compile(
    r"<(script|style)\\b[^>]*>.*?</\\1\\s*>",
    re.IGNORECASE | re.DOTALL,
)
_BR_RE = re.compile(r"<br\\s*/?>", re.IGNORECASE)


def _key(value: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).casefold())


def _plain_text(value: str) -> str:
    text = html.unescape(value)
    text = _SCRIPT_STYLE_RE.sub(" ", text)
    text = _BR_RE.sub("\\n", text)
    text = _TAG_RE.sub(" ", text)
    return text.replace("\\r\\n", "\\n").replace("\\r", "\\n").strip()


def _normalize_notes(value: str) -> tuple[str, float]:
    raw = _plain_text(value)
    if not raw:
        return "", 0.0
    if raw.startswith(TIMED_MARKER):
        return raw, 1.0

    notes = sanitize_note_text(raw).strip()
    if not notes:
        return "", 0.0
    ratio = min(1.0, len(notes) / max(1, len(raw)))
    return notes, ratio


def _find_title(payload: dict[str, Any], fallback: str) -> str:
    for key, value in payload.items():
        if _key(key) in _TITLE_KEYS and isinstance(value, str) and value.strip():
            return value.strip()[:160]
    return fallback


def _walk_payload(
    value: Any,
    *,
    fallback_name: str,
    depth: int = 0,
) -> Iterator[tuple[str, str, str]]:
    if depth > 12:
        return

    if isinstance(value, dict):
        name = _find_title(value, fallback_name)
        for key, child in value.items():
            normalized_key = _key(key)
            if isinstance(child, str) and normalized_key in _CONTENT_KEYS:
                if normalized_key not in _SKIP_KEYS:
                    yield name, child, normalized_key
            elif isinstance(child, (dict, list)):
                yield from _walk_payload(
                    child,
                    fallback_name=name,
                    depth=depth + 1,
                )
    elif isinstance(value, list):
        for child in value[:500]:
            if isinstance(child, (dict, list)):
                yield from _walk_payload(
                    child,
                    fallback_name=fallback_name,
                    depth=depth + 1,
                )


def extract_vp_sheet_candidates(snapshot: object) -> list[tuple[str, str]]:
    """Extract likely QWERTY note strings from captured page and API data.

    The official VP Sheets website does not publish a stable API contract. AstraKeys
    therefore captures JSON responses made by the official page and inspects
    visible/selected page text, without guessing undocumented endpoint URLs.
    """
    if not isinstance(snapshot, dict):
        return []

    found: list[tuple[int, str, str]] = []

    def add(name: object, raw: object, priority: int) -> None:
        if not isinstance(raw, str) or not raw.strip():
            return
        notes, ratio = _normalize_notes(raw)
        if len(notes) < 3 or (ratio < 0.52 and len(notes) < 40):
            return
        title = str(name).strip() if name else "VP Sheets"
        score = priority + min(len(notes), 5000) // 500
        found.append((score, title[:160] or "VP Sheets", notes))

    document_title = str(snapshot.get("documentTitle") or "").strip()
    add(document_title, snapshot.get("selectedText"), 120)
    add(document_title, snapshot.get("activeValue"), 110)

    elements = snapshot.get("elements", [])
    if isinstance(elements, list):
        for element in elements[:100]:
            if not isinstance(element, dict):
                continue
            selector = str(element.get("selector") or "").casefold()
            label = str(element.get("label") or "").strip()
            priority = 75 if re.search(
                r"sheet|note|notepad|editor|textarea|pre|code",
                selector,
            ) else 45
            add(
                label or document_title,
                element.get("value"),
                priority + 4,
            )
            add(
                label or document_title,
                element.get("text"),
                priority,
            )

    network = snapshot.get("network", [])
    if isinstance(network, list):
        for response in network[-40:]:
            if not isinstance(response, dict):
                continue
            payload = response.get("data")
            for name, raw, field_name in _walk_payload(
                payload,
                fallback_name=document_title or "VP Sheets",
            ):
                priority = 100 if field_name in {
                    "sheet",
                    "sheettext",
                    "qwerty",
                    "notation",
                    "content",
                    "notes",
                    "notetext",
                } else 70
                add(name, raw, priority)

    unique: dict[str, tuple[int, str, str]] = {}
    for item in found:
        score, name, notes = item
        key = notes.replace("\\n", " ").strip()
        previous = unique.get(key)
        if previous is None or score > previous[0]:
            unique[key] = item

    ordered = sorted(unique.values(), key=lambda item: item[0], reverse=True)
    return [(name, notes) for _score, name, notes in ordered[:30]]
