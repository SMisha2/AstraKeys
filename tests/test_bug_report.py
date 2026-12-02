from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest

from astrakeys_core.bug_report import build_bug_report_url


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
    assert url.startswith("https://github.com/SMisha2/AstraKeys/issues/new?")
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
