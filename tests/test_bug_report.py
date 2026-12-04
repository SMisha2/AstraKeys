from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest

from astrakeys_core.bug_report import (
    MAX_LOG_FILE_BYTES,
    build_bug_report_url,
    read_safe_log_attachment,
)


def test_bug_report_url_prefills_a_clear_issue_without_sending_it():
    url = build_bug_report_url(
        "Editor stops saving",
        "1. Open a recording. 2. Change a note. 3. Click Save. The old file remains.",
        diagnostics={
            "app_version": "1.4.7",
            "edition": "full",
            "operating_system": "Windows",
            "python_version": "3.13",
            "song_text": "PRIVATE SONG CONTENT",
            "local_path": "C:/Users/private",
            "log": "SECRET TOKEN",
        },
    )
    query = parse_qs(urlsplit(url).query)
    assert url.startswith("https://github.com/sqeuka/AstraKeys/issues/new?")
    assert query["title"] == ["[Bug] Editor stops saving"]
    assert "App Version: 1.4.7" in query["body"][0]
    assert "PRIVATE SONG CONTENT" not in query["body"][0]
    assert "C:/Users/private" not in query["body"][0]
    assert "SECRET TOKEN" not in query["body"][0]


def test_bug_report_can_omit_all_diagnostics():
    url = build_bug_report_url(
        "Crash on opening",
        "The application exits after the main window appears.",
        report_type="crash",
        include_diagnostics=False,
        diagnostics={"app_version": "secret"},
    )
    query = parse_qs(urlsplit(url).query)
    assert query["title"] == ["[Crash] Crash on opening"]
    assert "diagnostics" not in query["body"][0].lower()
    assert "secret" not in query["body"][0]


@pytest.mark.parametrize(
    ("summary", "details"),
    [("", "A sufficiently long description"), ("Title", "short")],
)
def test_bug_report_requires_a_title_and_useful_description(summary, details):
    with pytest.raises(ValueError):
        build_bug_report_url(summary, details)



def test_log_attachment_accepts_text_and_redacts_secrets_and_user_paths(tmp_path):
    log_path = tmp_path / "application.log"
    log_path.write_text(
        "Authorization: Bearer abcdef-secret-token\n"
        "github_pat_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789\n"
        "password=hunter2\n"
        r"File: C:\Users\private-user\AppData\Local\AstraKeys\app.log"
        "\nordinary diagnostic line\n",
        encoding="utf-8",
    )

    name, safe = read_safe_log_attachment(log_path)

    assert name == "application.log"
    assert "ordinary diagnostic line" in safe
    assert "abcdef-secret-token" not in safe
    assert "github_pat_" not in safe
    assert "hunter2" not in safe
    assert "private-user" not in safe
    assert "[REDACTED_PATH]" in safe


@pytest.mark.parametrize(
    "payload",
    [
        b"MZ" + b"\x00" * 24,
        b"\x7fELF" + b"\x00" * 24,
        b"PK\x03\x04" + b"\x00" * 24,
        b"%PDF-1.7\nnot a log",
        b"plain text\x00with a binary null",
        b"\xff\xfe\x00\x00",
    ],
)
def test_log_attachment_rejects_binary_payload_even_when_named_log(tmp_path, payload):
    log_path = tmp_path / "renamed-file.log"
    log_path.write_bytes(payload)

    with pytest.raises(ValueError):
        read_safe_log_attachment(log_path)


def test_log_attachment_rejects_non_log_extensions_and_oversized_files(tmp_path):
    executable = tmp_path / "renamed.txt.exe"
    executable.write_text("not a supported attachment", encoding="utf-8")
    with pytest.raises(ValueError, match="Only .log and .txt"):
        read_safe_log_attachment(executable)

    large_log = tmp_path / "large.log"
    large_log.write_bytes(b"x" * (MAX_LOG_FILE_BYTES + 1))
    with pytest.raises(ValueError, match="512 KB"):
        read_safe_log_attachment(large_log)


def test_bug_report_url_includes_only_the_sanitized_log_as_public_text():
    url = build_bug_report_url(
        "Playback freezes",
        "1. Import a song. 2. Press F1. The UI stops responding.",
        log_filename="app.log",
        log_attachment="line one\n[REDACTED_GITHUB_TOKEN]\nline three",
    )
    query = parse_qs(urlsplit(url).query)
    body = query["body"][0]

    assert "Sanitized log attachment: app.log" in body
    assert "line one" in body
    assert "[REDACTED_GITHUB_TOKEN]" in body
    assert "~~~text" in body
    assert "<details>" not in body


def test_bug_report_url_rejects_an_oversized_log_attachment():
    with pytest.raises(ValueError, match="too large"):
        build_bug_report_url(
            "Playback freezes",
            "A sufficiently long description for the report.",
            log_attachment="x" * 13000,
        )

def test_log_attachment_redacts_standard_windows_and_forward_slash_user_paths(tmp_path):
    log_path = tmp_path / "paths.log"
    log_path.write_text(
        "windows: C:\\Users\\alice\\AppData\\AstraKeys\\app.log\n"
        r"escaped: C:\\Users\\bob\\AppData\\AstraKeys\\app.log" + "\n"
        "forward: C:/Users/carol/AppData/AstraKeys/app.log\n"
        "linux: /home/dave/.config/AstraKeys/app.log\n",
        encoding="utf-8",
    )

    _name, safe = read_safe_log_attachment(log_path)

    for username in ("alice", "bob", "carol", "dave"):
        assert username not in safe
    assert "AppData" not in safe
    assert ".config" not in safe
    assert "app.log" not in safe
    assert safe.count("[REDACTED_PATH]") == 4


def test_log_attachment_redacts_basic_auth_cookie_headers_and_url_tokens(tmp_path):
    log_path = tmp_path / "credentials.log"
    log_path.write_text(
        "Authorization: Basic dXNlcjpwYXNzd29yZA==\n"
        "Cookie: sessionid=private-session; theme=dark\n"
        "X-API-Key: private-api-key\n"
        "GET /callback?access_token=private-access&state=public-state\n"
        "GET /file?token=private-query-token\n",
        encoding="utf-8",
    )

    _name, safe = read_safe_log_attachment(log_path)

    for secret in (
        "dXNlcjpwYXNzd29yZA==",
        "private-session",
        "private-api-key",
        "private-access",
        "private-query-token",
    ):
        assert secret not in safe
    assert "public-state" in safe


def test_bug_report_url_redacts_unsanitized_url_tokens_again():
    url = build_bug_report_url(
        "Login fails",
        "Open the login page and the request fails after redirect.",
        log_filename="auth.log",
        log_attachment="GET /callback?token=do-not-publish-this-value",
    )
    body = parse_qs(urlsplit(url).query)["body"][0]

    assert "do-not-publish-this-value" not in body
    assert "[REDACTED]" in body

def test_log_attachment_redacts_token_authorization_and_jwt_values(tmp_path):
    log_path = tmp_path / "jwt.log"
    jwt_value = (
        "eyJhbGciOiJIUzI1NiJ9."
        "eyJzdWIiOiJwcml2YXRlLXVzZXIifQ."
        "signature0123456789"
    )
    log_path.write_text(
        "Authorization: token private-auth-token\\n"
        "id_token=private-id-token\\n"
        f"JWT={jwt_value}\\n",
        encoding="utf-8",
    )

    _name, safe = read_safe_log_attachment(log_path)

    for secret in ("private-auth-token", "private-id-token", jwt_value):
        assert secret not in safe
    assert "[REDACTED_JWT]" in safe
