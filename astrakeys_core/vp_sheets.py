"""Helpers for importing VP Sheets from the official website page."""

from __future__ import annotations

import html
import re
from collections.abc import Iterator
from typing import Any

from .notes import TIMED_MARKER, TRANSPOSE_END, TRANSPOSE_START, sanitize_note_text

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
    r"<(script|style)\b[^>]*>.*?</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TRANSPOSE_TEXT_RE = re.compile(
    r"\b\w*trans\w*\b"
    r"(?:\s+(?:by|amount|shift|value|semitones|is))?"
    r"[\s:：=,;|(){}\[\].]{0,24}([+-]?\s*\d+)\b",
    re.IGNORECASE,
)
_TRANSPOSE_DISPLAY_RE = re.compile(r"\*?[⟨〈<]\s*([+-]?\s*\d+)\s*[⟩〉>]\*?")
_TRANSPOSE_INTERNAL_RE = re.compile(
    re.escape(TRANSPOSE_START) + r"\s*([+-]?\d+)\s*" + re.escape(TRANSPOSE_END)
)
_METADATA_LINE_RE = re.compile(
    r"^(?:title|song|artist|author|creator|uploaded by|source|tempo|bpm|"
    r"difficulty|level|shift|transpose)\s*[:：|—–-]",
    re.IGNORECASE,
)


def _key(value: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).casefold())


def _plain_text(value: str) -> str:
    text = html.unescape(value)
    text = _SCRIPT_STYLE_RE.sub(" ", text)
    text = _BR_RE.sub("\n", text)
    text = _TAG_RE.sub(" ", text)
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _safe_transpose(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        if isinstance(value, float) and not value.is_integer():
            return None
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        if "%" in str(value):
            return None
        match = re.search(r"[+-]?\s*\d+", str(value))
        if not match:
            return None
        try:
            parsed = int(match.group(0).replace(" ", ""))
        except ValueError:
            return None
    return max(-24, min(24, parsed))



def _find_title(payload: dict[str, Any], fallback: str) -> str:
    for key, value in payload.items():
        if _key(key) in _TITLE_KEYS and isinstance(value, str) and value.strip():
            return value.strip()[:160]
    return fallback


def _find_artist(payload: dict[str, Any]) -> str:
    for key, value in payload.items():
        if _key(key) not in {
            "artist", "artists", "author", "authors", "creator",
            "uploadedby", "submittedby", "composer",
        }:
            continue
        if isinstance(value, str) and value.strip():
            return value.strip()[:160]
        if isinstance(value, list):
            names = [
                str(item).strip()
                for item in value[:3]
                if isinstance(item, str) and str(item).strip()
            ]
            if names:
                return " & ".join(names)[:160]
    return ""


def _find_transpose(payload: dict[str, Any]) -> int | None:
    for key, value in payload.items():
        if _key(key) not in {
            "transpose", "transposition", "transposeby",
            "transposeamount", "semitoneshift",
        }:
            continue
        if isinstance(value, dict):
            for nested_key, nested_value in value.items():
                if _key(nested_key) in {"value", "amount", "by", "semitones"}:
                    parsed = _safe_transpose(nested_value)
                    if parsed is not None:
                        return parsed
        parsed = _safe_transpose(value)
        if parsed is not None:
            return parsed
    return None


def _fingerprint(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def _strip_separators(value: str) -> str:
    return re.sub(r"^[\s:：|•·—–-]+", "", value)


def _strip_song_metadata(raw: str, title: str, artist: str) -> str:
    text = raw.strip()
    title = title.strip()
    artist = artist.strip()

    prefixes = []
    if title and artist:
        for separator in (" - ", " — ", " – ", " | ", ": ", " "):
            prefixes.append(f"{title}{separator}{artist}")
            prefixes.append(f"{artist}{separator}{title}")
        prefixes.extend((f"{title}{artist}", f"{artist}{title}"))

    for prefix in sorted(prefixes, key=len, reverse=True):
        if text.casefold().startswith(prefix.casefold()):
            return _strip_separators(text[len(prefix):])

    if title and text.casefold().startswith(title.casefold()):
        text = _strip_separators(text[len(title):])
        if artist and text.casefold().startswith(artist.casefold()):
            text = _strip_separators(text[len(artist):])

    kept = []
    title_keys = {_fingerprint(title)} if title else set()
    artist_keys = {_fingerprint(artist)} if artist else set()
    combined_keys = {
        _fingerprint(f"{title} {artist}"),
        _fingerprint(f"{title} - {artist}"),
        _fingerprint(f"{title} — {artist}"),
    } if title and artist else set()
    for index, line in enumerate(text.splitlines()):
        line = line.strip()
        if not line:
            if kept:
                kept.append("")
            continue
        fingerprint = _fingerprint(line)
        if fingerprint in title_keys | artist_keys | combined_keys:
            continue
        if index < 3 and _METADATA_LINE_RE.match(line):
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def _normalize_notes(
    value: str,
    *,
    title: str = "",
    artist: str = "",
    transpose: int | None = None,
) -> tuple[str, float]:
    raw = str(value or "")
    if not raw.strip():
        return "", 0.0
    if raw.startswith(TIMED_MARKER):
        return raw, 1.0

    transpose_values: list[int] = []

    def remove_transpose_text(match: re.Match[str]) -> str:
        parsed = _safe_transpose(match.group(1).replace(" ", ""))
        if parsed is not None:
            transpose_values.append(parsed)
        return " "

    raw = _TRANSPOSE_TEXT_RE.sub(remove_transpose_text, raw.replace("−", "-"))

    def convert_display_marker(match: re.Match[str]) -> str:
        parsed = _safe_transpose(match.group(1).replace(" ", ""))
        if parsed is None:
            return " "
        return f"{TRANSPOSE_START}{parsed}{TRANSPOSE_END}"

    raw = _TRANSPOSE_DISPLAY_RE.sub(convert_display_marker, raw)
    raw = _plain_text(raw)
    raw = _strip_song_metadata(raw, title, artist)

    early_markers = []

    def notes_before(position: int) -> int:
        return len(re.findall(r"[A-Za-z0-9]", raw[:position]))

    for match in list(_TRANSPOSE_INTERNAL_RE.finditer(raw)):
        if notes_before(match.start()) <= 5:
            parsed = _safe_transpose(match.group(1))
            if parsed is not None:
                early_markers.append(parsed)
            raw = raw[:match.start()] + " " + raw[match.end():]

    notes = sanitize_note_text(raw).strip()
    if not notes:
        return "", 0.0
    ratio = min(1.0, len(notes) / max(1, len(raw)))

    detected = (
        transpose_values[0] if transpose_values
        else early_markers[0] if early_markers
        else transpose
    )
    if detected is not None:
        marker = f"{TRANSPOSE_START}{detected}{TRANSPOSE_END}"
        if not notes.startswith(marker):
            notes = marker + " " + notes.lstrip()

    return notes, ratio


def normalize_vp_sheet_notes(
    value: str,
    *,
    title: str = "",
    artist: str = "",
    transpose: int | None = None,
) -> str:
    """Normalize clipboard/imported VP Sheets notation and preserve transpose."""
    notes, _ratio = _normalize_notes(
        value,
        title=title,
        artist=artist,
        transpose=transpose,
    )
    return notes



def _walk_payload(
    value: Any,
    *,
    fallback_name: str,
    fallback_artist: str = "",
    fallback_transpose: int | None = None,
    depth: int = 0,
) -> Iterator[tuple[str, str, str, str, int | None]]:
    if depth > 12:
        return

    if isinstance(value, dict):
        name = _find_title(value, fallback_name)
        artist = _find_artist(value) or fallback_artist
        transpose = _find_transpose(value)
        if transpose is None:
            transpose = fallback_transpose
        for key, child in value.items():
            normalized_key = _key(key)
            if isinstance(child, str) and normalized_key in _CONTENT_KEYS:
                if normalized_key not in _SKIP_KEYS:
                    yield name, child, normalized_key, artist, transpose
            elif isinstance(child, (dict, list)):
                yield from _walk_payload(
                    child,
                    fallback_name=name,
                    fallback_artist=artist,
                    fallback_transpose=transpose,
                    depth=depth + 1,
                )
    elif isinstance(value, list):
        for child in value[:500]:
            if isinstance(child, (dict, list)):
                yield from _walk_payload(
                    child,
                    fallback_name=fallback_name,
                    fallback_artist=fallback_artist,
                    fallback_transpose=fallback_transpose,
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

    def add(
        name: object,
        raw: object,
        priority: int,
        *,
        artist: str = "",
        transpose: int | None = None,
    ) -> None:
        if not isinstance(raw, str) or not raw.strip():
            return
        title = str(name).strip() if name else "VP Sheets"
        notes, ratio = _normalize_notes(
            raw,
            title=title,
            artist=artist,
            transpose=transpose,
        )
        if len(notes) < 3 or (ratio < 0.52 and len(notes) < 40):
            return
        score = priority + min(len(notes), 5000) // 500
        found.append((score, title[:160] or "VP Sheets", notes))

    document_title = str(snapshot.get("documentTitle") or "").strip()
    sheet_title = str(snapshot.get("sheetTitle") or "").strip()
    candidate_title = sheet_title or document_title or "VP Sheets"
    add(candidate_title, snapshot.get("selectedText"), 120)
    add(candidate_title, snapshot.get("activeValue"), 110)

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
            add(label or document_title, element.get("value"), priority + 4)
            add(label or document_title, element.get("text"), priority)

    network = snapshot.get("network", [])
    if isinstance(network, list):
        for response in network[-40:]:
            if not isinstance(response, dict):
                continue
            payload = response.get("data")
            for name, raw, field_name, artist, transpose in _walk_payload(
                payload,
                fallback_name=candidate_title,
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
                add(
                    name,
                    raw,
                    priority,
                    artist=artist,
                    transpose=transpose,
                )

    unique: dict[str, tuple[int, str, str]] = {}
    for item in found:
        score, name, notes = item
        key = notes.replace("\\n", " ").strip()
        previous = unique.get(key)
        if previous is None or score > previous[0]:
            unique[key] = item

    ordered = sorted(unique.values(), key=lambda item: item[0], reverse=True)
    return [(name, notes) for _score, name, notes in ordered[:30]]




VP_SHEETS_URL = "https://vp-sheets.arijan.dev/"

# Runs before the site's own JavaScript. Capturing the official page's JSON
# responses avoids hard-coding undocumented endpoint paths or request formats.
VP_RESPONSE_CAPTURE_SCRIPT = r"""
(() => {
    if (window.__astraVpCaptureInstalled) return;
    window.__astraVpCaptureInstalled = true;
    window.__astraVpResponses = [];

    const remember = (url, data) => {
        try {
            const serialized = JSON.stringify(data);
            if (!serialized || serialized.length > 1500000) return;
            window.__astraVpResponses.push({url: String(url || ""), data});
            if (window.__astraVpResponses.length > 40) {
                window.__astraVpResponses.splice(0, window.__astraVpResponses.length - 40);
            }
        } catch (_) {}
    };

    if (typeof window.fetch === "function") {
        const originalFetch = window.fetch;
        window.fetch = function (...args) {
            return originalFetch.apply(this, args).then((response) => {
                try {
                    const contentType = response.headers.get("content-type") || "";
                    if (contentType.toLowerCase().includes("json")) {
                        response.clone().json().then((data) => {
                            remember(response.url || args[0], data);
                        }).catch(() => {});
                    }
                } catch (_) {}
                return response;
            });
        };
    }

    const originalOpen = XMLHttpRequest.prototype.open;
    const originalSend = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function (method, url) {
        this.__astraVpUrl = url;
        return originalOpen.apply(this, arguments);
    };
    XMLHttpRequest.prototype.send = function () {
        this.addEventListener("load", () => {
            try {
                const contentType = this.getResponseHeader("content-type") || "";
                let data = null;
                if (this.responseType === "json") {
                    data = this.response;
                } else if (
                    !this.responseType ||
                    this.responseType === "text"
                ) {
                    if (
                        contentType.toLowerCase().includes("json") ||
                        String(this.responseText || "").trim().startsWith("{") ||
                        String(this.responseText || "").trim().startsWith("[")
                    ) {
                        data = JSON.parse(this.responseText);
                    }
                }
                if (data !== null) {
                    remember(this.responseURL || this.__astraVpUrl, data);
                }
            } catch (_) {}
        }, {once: true});
        return originalSend.apply(this, arguments);
    };
})();
"""

VP_CAPTURE_PAGE_SCRIPT = r"""
(() => {
    const visible = (element) => {
        if (!element || !element.getBoundingClientRect) return false;
        const rect = element.getBoundingClientRect();
        const style = window.getComputedStyle(element);
        return rect.width > 0 && rect.height > 0 &&
            style.display !== "none" && style.visibility !== "hidden";
    };

    const selectedText = window.getSelection
        ? String(window.getSelection()).trim()
        : "";
    const heading = document.querySelector("main h1, article h1, h1");
    const sheetTitle = heading
        ? String(heading.innerText || heading.textContent || "").trim().slice(0, 160)
        : "";
    const active = document.activeElement;
    let activeValue = "";
    if (active && visible(active)) {
        const tag = active.tagName.toLowerCase();
        const hint = [
            active.id,
            active.className,
            active.getAttribute("name"),
            active.getAttribute("aria-label"),
            active.getAttribute("placeholder")
        ].join(" ").toLowerCase();
        if (
            tag === "textarea" ||
            active.isContentEditable ||
            /sheet|note|notepad|editor/.test(hint)
        ) {
            activeValue = String(active.value || active.innerText || active.textContent || "").trim();
        }
    }

    const elements = [];
    const selector = [
        "textarea",
        "pre",
        "code",
        "[contenteditable='true']",
        "[class*='sheet' i]",
        "[id*='sheet' i]",
        "[class*='notepad' i]",
        "[id*='notepad' i]",
        "[class*='editor' i]",
        "[id*='editor' i]",
        "[class*='notes' i]",
        "[id*='notes' i]"
    ].join(",");
    for (const element of document.querySelectorAll(selector)) {
        if (!visible(element) || elements.length >= 100) continue;
        const tag = element.tagName.toLowerCase();
        const value = tag === "textarea"
            ? String(element.value || "")
            : String(element.innerText || element.textContent || "");
        if (value.trim().length < 3) continue;
        const hint = [
            tag,
            element.id,
            element.className,
            element.getAttribute("name"),
            element.getAttribute("aria-label"),
            element.getAttribute("placeholder")
        ].join(" ").slice(0, 300);
        elements.push({
            selector: hint,
            label: String(
                element.getAttribute("aria-label") ||
                element.getAttribute("placeholder") ||
                element.getAttribute("name") ||
                element.id ||
                ""
            ).slice(0, 160),
            value: tag === "textarea" || element.isContentEditable ? value.slice(0, 250000) : "",
            text: tag === "textarea" || element.isContentEditable ? "" : value.slice(0, 250000)
        });
    }

    return {
        documentTitle: String(document.title || ""),
        sheetTitle,
        selectedText: selectedText.slice(0, 250000),
        activeValue: activeValue.slice(0, 250000),
        elements,
        network: (window.__astraVpResponses || []).slice(-40)
    };
})()
"""
