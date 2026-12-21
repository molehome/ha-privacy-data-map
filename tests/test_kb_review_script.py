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
