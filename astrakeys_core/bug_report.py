"""Safe, prefilled GitHub issue links for user-submitted bug reports."""

from __future__ import annotations

from urllib.parse import urlencode

GITHUB_ISSUES_URL = "https://github.com/SMisha2/AstraKeys/issues/new"
MAX_TITLE_CHARS = 120
MAX_DESCRIPTION_CHARS = 4000

_SAFE_DIAGNOSTIC_KEYS = (
    "app_version",
    "edition",
    "operating_system",
    "python_version",
    "embedded_browser",
    "audio",
    "midi_library",
    "midi_output",
)
_TITLE_PREFIXES = {
    "bug": "[Bug]",
    "crash": "[Crash]",
    "other": "[Suggestion]",
}


def build_bug_report_url(
    summary: str,
    details: str,
    *,
    report_type: str = "bug",
    include_diagnostics: bool = True,
    diagnostics: dict[str, object] | None = None,
) -> str:
    """Build a user-reviewed public issue URL with only allow-listed diagnostics."""
    clean_summary = str(summary or "").strip()[:MAX_TITLE_CHARS]
    clean_details = str(details or "").strip()[:MAX_DESCRIPTION_CHARS]
    if not clean_summary or len(clean_details) < 10:
        raise ValueError("A title and at least 10 characters of details are required.")

    prefix = _TITLE_PREFIXES.get(str(report_type), _TITLE_PREFIXES["bug"])
    title = f"{prefix} {clean_summary}"
    body = (
        "## Description\n\n"
        f"{clean_details}\n\n"
        "## Reproduction details\n\n"
        "Please include exact steps and the result you expected. "
        "Do not include passwords, tokens, private messages or personal data.\n"
    )

    if include_diagnostics:
        safe = diagnostics or {}
        lines = []
        for key in _SAFE_DIAGNOSTIC_KEYS:
            value = safe.get(key)
            if value is None:
                continue
            text = str(value).replace("\r", " ").replace("\n", " ").strip()
            if text:
                lines.append(f"- {key.replace('_', ' ').title()}: {text[:160]}")
        if lines:
            body += "\n## Basic diagnostics\n\n" + "\n".join(lines) + "\n"

    return GITHUB_ISSUES_URL + "?" + urlencode({"title": title, "body": body})
