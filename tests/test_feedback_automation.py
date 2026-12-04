from __future__ import annotations

from pathlib import Path


def test_feedback_workflow_accepts_the_current_owner_and_legacy_login():
    workflow = Path(".github/workflows/feedback-batch.yml").read_text(
        encoding="utf-8"
    )

    assert 'authorLogin === owner.toLowerCase() || authorLogin === "smisha2"' in workflow
    assert "${owner}/${repo}" in workflow
    assert "legacy login SMisha2" in workflow
