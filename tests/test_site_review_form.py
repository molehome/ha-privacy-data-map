"""The review form on privacydatamap.org asks each statement the right question."""

import importlib.util
from pathlib import Path
import re

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "site_build", Path(__file__).parent.parent / "site" / "build.py"
)
build = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build)


def values(html: str) -> list[str]:
    """The answers a piece of the form offers."""
    return re.findall(r'value="(yes|no|missing)"', html)


@pytest.mark.parametrize(
    "text",
    ["Not stated.", "Not stated in the policy.", "None stated", " not stated "],
)
def test_silent(text: str) -> None:
    """The whole finding is that the source says nothing."""
    assert build.is_silent(text)


@pytest.mark.parametrize(
    "text",
    [
        "Not stated; processors may be located anywhere in the world.",
        "None stated; logs stay in Oslo.",
        "Use of your own account content for training is not stated here.",
        "Stored in the EU.",
    ],
)
def test_not_silent(text: str) -> None:
    """There is something on the page to find."""
    assert not build.is_silent(text)


def test_silent_statement_cannot_be_answered_not_found() -> None:
    """Not finding anything agrees with "Not stated", so it must not be a dispute."""
    silent = {"id": "regions", "silent": True}
    assert values(build.review_options(silent)) == ["yes", "no"]
    assert "the page doesn&#x27;t say" in build.review_options(silent)
    assert values(build.review_options({"id": "regions"})) == ["yes", "no", "missing"]


def test_every_entry() -> None:
    """Each statement in the knowledge base gets the answers that fit it."""
    silent = 0
    for entry in build.load():
        for view in entry["_views"]:
            page = build.review_page(entry, view)
            for s in view["statements"]:
                block = page.split(f'data-statement="{s["id"]}"')[1]
                block = block.split("</fieldset>")[0]
                quiet = s.get("silent", False)
                silent += quiet
                two = quiet or s.get("answer") == "not_applicable"
                assert values(block) == ["yes", "no"] + ([] if two else ["missing"])
    assert silent > 100


def test_comment_limit_matches_the_worker() -> None:
    """The page must not accept more than the Worker keeps: it would be cut silently."""
    root = Path(__file__).parents[1] / "site"
    page = re.search(r"^MAX_COMMENT = (\d+)$", (root / "build.py").read_text(), re.M)
    worker = re.search(
        r"^const MAX_COMMENT = (\d+);", (root / "worker/index.js").read_text(), re.M
    )
    assert page and worker
    assert page[1] == worker[1]


ENTRY = {
    "domain": "thing",
    "name": "Thing",
    "vendor": "Vendor",
    "status": "draft",
    "last_checked": "2026-12-20",
    "checked_by": "Someone",
    "reviewed_by": None,
    "scope": ["global"],
    "policies": [{"title": "Policy", "url": "https://vendor.example/privacy"}],
    "regions": {"statement": "In the EU.", "source": "https://vendor.example/privacy"},
    "by_region": {"US": {"regions": {"statement": "In the US.", "source": "x"}}},
}


def hashes(**changes) -> list[str]:
    """The version of the entry, and of its US policy, that reviews count for."""
    return [view["hash"] for view in build.views({**ENTRY, **changes})]


def test_a_recheck_that_finds_nothing_keeps_reviews() -> None:
    """Rechecking 152 entries on 24 December 2026 cost four of them their medals."""
    assert ENTRY.keys() >= build.BOOKKEEPING - {"settled"}
    assert hashes() == hashes(
        last_checked="2027-12-20",
        checked_by="Someone else",
        reviewed_by="A person",
        status="reviewed",
        settled="2027-12-20",
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"regions": {**ENTRY["regions"], "statement": "In the US."}},
        {"regions": {**ENTRY["regions"], "source": "https://vendor.example/other"}},
        {"policies": []},
        {"vendor": "Another vendor"},
        {"training": {"statement": "Trains on your data.", "source": "x"}},
    ],
)
def test_a_changed_fact_needs_new_reviews(changes) -> None:
    """Nobody has checked what it says now."""
    assert hashes(**changes)[0] != hashes()[0]


def test_a_dispute_asks_for_the_text() -> None:
    """Our reading may be the wrong one, so the reviewer can show us the words."""
    silent = build.quote_box({"id": "regions", "silent": True})
    assert "data-ask-no=" in silent
    assert "data-ask-missing=" not in silent
    assert "data-ask-missing=" in build.quote_box({"id": "regions"})
    assert "data-ask-yes=" not in silent
    worker = (Path(__file__).parents[1] / "site/worker/index.js").read_text()
    assert f"const MAX_QUOTE = {build.MAX_QUOTE};" in worker


def test_our_own_policy_can_be_reviewed() -> None:
    """The notice leads to its review form, and only our entry says it is ours."""
    entries = {x["domain"]: x for x in build.load()}
    own = entries[build.OWN_DOMAIN]
    assert f'href="{own["_views"][0]["review_path"]}"' in build.privacy()
    for domain, entry in entries.items():
        for page in (build.entry_page(entry), build.review_page(entry)):
            assert ("This is us." in page) == (domain == build.OWN_DOMAIN), domain


def test_our_own_entry_matches_the_notice() -> None:
    """Same version as the notice, and every source is a section that exists."""
    own = next(x for x in build.load() if x["domain"] == build.OWN_DOMAIN)
    notice = build.privacy()
    dated = re.search(r"Last updated \d+ \w+ \d{4}", notice).group()
    assert own["policies"][0]["version"] == dated
    for s in own["_views"][0]["statements"]:
        assert f'id="{s["source"].partition("#")[2]}"' in notice, s["id"]


def test_only_our_own_entry_lists_disputes_turned_down() -> None:
    """Every statement in it has a label there, and every form asks about authorship."""
    labels = {*build.FIELD_LABELS, *build.LIST_LABELS}
    labels |= {q["field"] for q in build.QUESTIONS}
    for entry in build.load():
        own = entry["domain"] == build.OWN_DOMAIN
        assert ("data-own-decisions" in build.entry_page(entry)) == own
        assert 'name="not_author" required' in build.review_page(entry)
        if own:
            for s in entry["_views"][0]["statements"]:
                assert {s["id"], s["id"].split(".")[0]} & labels, s["id"]
