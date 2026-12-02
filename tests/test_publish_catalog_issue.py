from __future__ import annotations

import json

import pytest

from astrakeys_core.shared_catalog import RIGHTS_CONFIRMATION
from scripts.publish_catalog_issue import parse_submission_event, publish_submission


def _event():
    body = (
        "### Song title\n"
        "Moonlight Theme\n\n"
        "### Contributor\n"
        "Piano maker\n\n"
        "### Notes\n"
        "```text\n"
        "q w e r t y u i o p\n"
        "```\n\n"
        "### Source\n"
        "Original arrangement created by the contributor.\n\n"
        "### Rights confirmation\n"
        f"{RIGHTS_CONFIRMATION}\n"
    )
    return {
        "issue": {
            "title": "AstraKeys catalog: Moonlight Theme",
            "body": body,
            "created_at": "2026-12-02T00:00:00Z",
        },
        "comment": {
            "body": "/catalog approve",
            "author_association": "OWNER",
        },
    }


def test_parse_submission_event_requires_maintainer_approval():
    event = _event()
    event["comment"]["author_association"] = "CONTRIBUTOR"
    with pytest.raises(ValueError, match="maintainer"):
        parse_submission_event(event)


def test_parse_submission_event_requires_rights_confirmation():
    event = _event()
    event["issue"]["body"] = event["issue"]["body"].replace(
        RIGHTS_CONFIRMATION, "I did not confirm."
    )
    with pytest.raises(ValueError, match="rights"):
        parse_submission_event(event)


def test_parse_submission_event_rejects_missing_event_objects():
    with pytest.raises(TypeError, match="Missing"):
        parse_submission_event({"issue": None, "comment": None})


def test_publish_submission_updates_manifest_and_is_idempotent(tmp_path):
    path = tmp_path / "catalog.json"
    song_id = publish_submission(_event(), path)

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["songs"][0]["id"] == song_id
    assert payload["songs"][0]["name"] == "Moonlight Theme"
    assert payload["songs"][0]["content"] == "q w e r t y u i o p"

    with pytest.raises(ValueError, match="already"):
        publish_submission(_event(), path)
