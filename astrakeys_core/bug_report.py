"""Safe, prefilled GitHub issue links for user-submitted bug reports."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path
from urllib.parse import urlencode

GITHUB_ISSUES_URL = "https://github.com/sqeuka/AstraKeys/issues/new"
MAX_TITLE_CHARS = 120
MAX_DESCRIPTION_CHARS = 4000
MAX_LOG_FILE_BYTES = 512 * 1024
MAX_LOG_ATTACHMENT_CHARS = 12000

_BINARY_SIGNATURES = (
    b"MZ",                 # Windows PE / executable
    b"\x7fELF",             # ELF executable
    b"PK\x03\x04",          # ZIP / Office / many packaged binaries
    b"\x1f\x8b",             # gzip
    b"%PDF-",
    b"\x89PNG\r\n\x1a\n",
    b"GIF87a",
    b"GIF89a",
    b"\xff\xd8\xff",        # JPEG
)
_SECRET_PATTERNS = (
    (re.compile(r"(?i)(authorization\s*[:=]\s*)(?:bearer|basic|token|oauth|digest)\s+[^\s,;]+"), r"\1[REDACTED]"),
    (re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"), "[REDACTED_JWT]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"(?i)(\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|id[_-]?token|auth[_-]?token|session[_-]?token|jwt|client[_-]?secret|password|passwd|secret)\s*[:=]\s*)[^\s,;&]+"), r"\1[REDACTED]"),
    (re.compile(r"(?is)-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----"), "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"(?i)(/(?:home|Users)/)[^\r\n]+"), r"\1[REDACTED_PATH]"),
    (re.compile(r"(?i)(\b(?:cookie|set-cookie|x-api-key|x-auth-token)\s*[:=]\s*)[^\r\n]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)([?&](?:access_token|refresh_token|token|api_key|key|secret|password|sessionid)=)[^&#\s]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)([a-z]:[\\/]+Users[\\/]+)[^\r\n]+"), r"\1[REDACTED_PATH]"),
)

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



def read_safe_log_attachment(path: str | os.PathLike[str]) -> tuple[str, str]:
    """Read a small plain-text log without trusting its filename or MIME type.

    Binary formats and non-text payloads are rejected. The returned content is
    redacted and bounded before it can be added to a public issue draft.
    """
    candidate = Path(path)
    if candidate.suffix.casefold() not in {".log", ".txt"}:
        raise ValueError("Only .log and .txt attachments are supported.")
    if candidate.is_symlink():
        raise ValueError("Symbolic links cannot be attached.")
    try:
        info = candidate.stat()
    except OSError as exc:
        raise ValueError("The selected log file cannot be read.") from exc
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Only regular text files can be attached.")
    if info.st_size <= 0:
        raise ValueError("The selected log file is empty.")
    if info.st_size > MAX_LOG_FILE_BYTES:
        raise ValueError("The selected log file is larger than 512 KB.")

    try:
        raw = candidate.read_bytes()
    except OSError as exc:
        raise ValueError("The selected log file cannot be read.") from exc

    if any(raw.startswith(signature) for signature in _BINARY_SIGNATURES):
        raise ValueError("The file content looks like a binary file, not a text log.")
    if b"\x00" in raw:
        raise ValueError("The file contains binary data and cannot be attached.")

    try:
        content = raw.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as exc:
        raise ValueError("The log must be valid UTF-8 text.") from exc

    if any(ord(char) < 32 and char not in "\r\n\t" for char in content):
        raise ValueError("The log contains unsupported control characters.")

    safe_content = content.replace("\r\n", "\n").replace("\r", "\n")
    for pattern, replacement in _SECRET_PATTERNS:
        safe_content = pattern.sub(replacement, safe_content)

    if len(safe_content) > MAX_LOG_ATTACHMENT_CHARS:
        safe_content = (
            "[Earlier log content omitted for size safety. Showing the most recent lines.]\n"
            + safe_content[-MAX_LOG_ATTACHMENT_CHARS:]
        )

    safe_name = candidate.name.replace("\r", "_").replace("\n", "_")[:100]
    return safe_name, safe_content.strip()

def build_bug_report_url(
    summary: str,
    details: str,
    *,
    report_type: str = "bug",
    include_diagnostics: bool = True,
    diagnostics: dict[str, object] | None = None,
    log_filename: str | None = None,
    log_attachment: str | None = None,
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

    if log_attachment:
        safe_log = str(log_attachment).strip()
        if len(safe_log) > MAX_LOG_ATTACHMENT_CHARS + 120:
            raise ValueError("The sanitized log attachment is too large.")
        for pattern, replacement in _SECRET_PATTERNS:
            safe_log = pattern.sub(replacement, safe_log)
        safe_log = safe_log.replace("~~~", "˷˷˷")
        safe_name = Path(str(log_filename or "application.log")).name
        safe_name = re.sub(r"[^A-Za-z0-9._ -]", "_", safe_name)[:100]
        body += (
            f"\n\n## Sanitized log attachment: {safe_name}\n\n"
            f"~~~text\n{safe_log}\n~~~\n"
        )

    return GITHUB_ISSUES_URL + "?" + urlencode({"title": title, "body": body})
