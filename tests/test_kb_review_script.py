"""Parser for GitHub review issues (.github/scripts/kb_review.py)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "kb_review", Path(__file__).parents[1] / ".github" / "scripts" / "kb_review.py"
)
kb_review = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(kb_review)

BODY = """### Integration domain

`Hive`

### Result

Every statement matches its source

### Details

_No response_

### Confirmation

- [X] I opened every source link and checked every statement myself.
- [X] I didn't write this entry.
"""


def test_parses_a_complete_review() -> None:
    assert kb_review.parse(BODY) == {
        "domain": "hive",
        "all_match": True,
        "details": "",
        "checked_all": True,
        "not_author": True,
    }


def test_dispute_and_unticked_boxes() -> None:
    body = (
        BODY.replace(
            "Every statement matches its source",
            "Some statements don't match, or I couldn't find them",
        )
        .replace("- [X] I didn't", "- [ ] I didn't")
        .replace("_No response_", "Retention is 3 years, not 2.")
    )
    parsed = kb_review.parse(body)
    assert parsed["all_match"] is False
    assert parsed["not_author"] is False
    assert parsed["details"] == "Retention is 3 years, not 2."


def test_hostile_body_is_just_text() -> None:
    parsed = kb_review.parse("### Integration domain\n\n$(rm -rf /); `id`\n")
    assert parsed["domain"] == "$(rm -rf /); `id"
    assert parsed["checked_all"] is False


def test_messages() -> None:
    assert "2 points" in kb_review.message(
        "al", "hive", {"status": "counted", "medal": "silver"}
    )
    assert "Silver" in kb_review.message(
        "al", "hive", {"status": "counted", "medal": "silver"}
    )
    assert "Disputed" in kb_review.message("al", "hive", {"status": "disputed"})
    assert "doesn't count" in kb_review.message(
        "al", "hive", {"status": "rejected", "reason": "x."}
    )


def test_withdrawn_message_needs_no_domain() -> None:
    """Closing a review as not planned says it no longer counts (found in the 2026-12-21 end-to-end test)."""
    assert kb_review.message("someone", "", {"status": "withdrawn"}) == (
        "This review no longer counts."
    )


def event(action: str, *, sender: int = 7, **issue) -> dict:
    return {
        "action": action,
        "sender": {"id": sender},
        "issue": {
            "number": 1,
            "state": "open",
            "body": BODY,
            "user": {"id": 7, "login": "reviewer"},
            **issue,
        },
    }


def test_edits_to_a_closed_issue_are_ignored() -> None:
    """Otherwise its author could bring back a review a maintainer withdrew."""
    assert kb_review.payload_for(event("edited", state="closed"), None) is None
    assert kb_review.payload_for(event("edited"), None)["reopened"] is False
    assert kb_review.payload_for(event("reopened"), None)["reopened"] is True


def test_withdrawal_says_who_closed_the_issue() -> None:
    closed = {"state": "closed", "state_reason": "not_planned"}
    by_author = kb_review.payload_for(event("closed", **closed), None)
    by_other = kb_review.payload_for(event("closed", sender=1, **closed), None)
    assert (by_author["action"], by_author["by_maintainer"]) == ("withdraw", False)
    assert (by_other["action"], by_other["by_maintainer"]) == ("withdraw", True)
    done = event("closed", state="closed", state_reason="completed")
    assert kb_review.payload_for(done, None) is None


def test_held_review_is_explained() -> None:
    text = kb_review.message("reviewer", "hive", {"status": "held"})
    assert "waits for a maintainer" in text


def test_reads_the_label_of_either_form() -> None:
    new = BODY.replace("### Integration domain", "### Integration")
    assert kb_review.parse(new) == kb_review.parse(BODY)
