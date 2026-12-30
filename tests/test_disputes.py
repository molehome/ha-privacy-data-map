"""Disputed reviews: a fair analysis, and corrections that change only what was accepted."""

import importlib.util
import json
from pathlib import Path

import pytest
import yaml

_SPEC = importlib.util.spec_from_file_location(
    "disputes", Path(__file__).parent.parent / "scripts" / "disputes.py"
)
disputes = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(disputes)

FIXTURES = Path(__file__).parent / "fixtures" / "kb"
URL = "https://vendor.example/privacy"
ENTRY = {
    "domain": "thing",
    "name": "Thing",
    "vendor": "Vendor",
    "status": "draft",
    "last_checked": "2026-12-20",
    "checked_by": "Someone",
    "policies": [{"title": "Policy", "url": URL}],
    "scope": ["global"],
    "controllers": [
        {"name": "Vendor", "country": "NO", "role": "controller", "source": URL}
    ],
    "stated_data": {"statement": "Readings.", "source": URL},
    "recipients": {"statement": "Processors.", "source": URL},
    "retention": [{"data": "Account", "period": "Not stated.", "source": URL}],
    "by_region": {
        "US": {
            "policies": [{"title": "US policy", "url": f"{URL}/us"}],
            "stated_data": {"statement": "US readings.", "source": f"{URL}/us"},
        }
    },
}


@pytest.fixture(autouse=True)
def kb(tmp_path, monkeypatch) -> Path:
    """An invented entry in a folder of its own."""
    monkeypatch.setattr(disputes, "KB", tmp_path)
    text = yaml.safe_dump(ENTRY, sort_keys=False)
    (tmp_path / "thing.yaml").write_text(f"# Top line.\n{text}")
    return tmp_path


def version(key: str) -> str:
    return disputes.load(key)[2]["hash"]


def accepted(key: str, wording: dict, review_id: str = "r1") -> dict:
    return {
        "review_id": review_id,
        "key": key,
        "entry_hash": version(key),
        "wording": wording,
    }


def analysis(**changes) -> dict:
    statement = {
        "id": "recipients",
        "label": "Who else receives it",
        "reviewer": "Resellers are missing.",
        "quote_found": "page",
        "policy": "a reseller may be able to view",
        "policy_url": URL,
        "view": "reviewer_right",
        "sure": "high",
        "reason": "The policy names them.",
        "against": "Only if bought from one.",
        "current": {"statement": "Processors."},
        "proposed": {"statement": "Processors and resellers."},
        **changes,
    }
    return {
        "key": "thing",
        "entry_hash": version("thing"),
        "review_hash": version("thing"),
        "answers": {"recipients": "no", "stated_data": "yes"},
        "summary": "Right.",
        "statements": [statement],
    }


def test_a_correction_changes_only_that_statement(kb) -> None:
    old = version("thing")
    [done] = disputes.apply(
        [accepted("thing", {"recipients": {"statement": "Processors: resellers."}})]
    )
    assert done["new_hash"] == version("thing") != old
    text = (kb / "thing.yaml").read_text()
    assert text.startswith("# Top line.\n")
    entry = yaml.safe_load(text)
    assert entry.pop("last_checked") != ENTRY["last_checked"]
    want = {
        **ENTRY,
        "recipients": {"statement": "Processors: resellers.", "source": URL},
    }
    want.pop("last_checked")
    assert entry == want
    assert entry["controllers"][0]["country"] == "NO"  # not a YAML "no"


def test_lists_can_be_edited_and_added_to(kb) -> None:
    disputes.apply(
        [
            accepted(
                "thing",
                {
                    "retention.0": {"data": "Account", "period": "Two years"},
                    "user_controls.new": {"statement": "You can opt out."},
                    "regions": {"statement": "In Norway."},
                },
            )
        ]
    )
    entry = yaml.safe_load((kb / "thing.yaml").read_text())
    assert entry["retention"][0]["period"] == "Two years"
    assert entry["user_controls"] == [{"statement": "You can opt out.", "source": URL}]
    assert entry["regions"] == {"statement": "In Norway.", "source": URL}


def test_a_region_gets_its_own_text(kb) -> None:
    """The US policy was showing the worldwide text. Correcting it leaves that alone."""
    worldwide = version("thing")
    disputes.apply(
        [accepted("thing@us", {"recipients": {"statement": "US partners."}})]
    )
    entry = yaml.safe_load((kb / "thing.yaml").read_text())
    assert entry["recipients"] == ENTRY["recipients"]
    assert entry["by_region"]["US"]["recipients"]["statement"] == "US partners."
    assert version("thing") == worldwide


def test_two_reviews_of_one_entry_are_applied_together(kb) -> None:
    one = accepted("thing", {"recipients": {"statement": "Resellers."}}, "a")
    two = accepted("thing", {"stated_data": {"statement": "Readings, name."}}, "b")
    done = disputes.apply([one, two])
    assert {d["new_hash"] for d in done} == {version("thing")}


def test_a_review_of_an_entry_already_corrected_only_moves(kb) -> None:
    before = (kb / "thing.yaml").read_text()
    [done] = disputes.apply([accepted("thing", {})])
    assert done["new_hash"] == version("thing")
    assert (kb / "thing.yaml").read_text() == before


@pytest.mark.parametrize(
    "wording",
    [
        {"recipients": {"statement": "Processors."}},  # no change
        {"recipients": {"statement": " "}},
        {"recipients": {"statement": "x", "source": "https://evil.example"}},
        {"policies": {"statement": "x"}},
        {"retention.7": {"data": "x", "period": "y"}},
    ],
)
def test_bad_wording_changes_nothing(kb, wording) -> None:
    before = (kb / "thing.yaml").read_text()
    with pytest.raises(disputes.Refused):
        disputes.apply([accepted("thing", wording)])
    assert (kb / "thing.yaml").read_text() == before


def test_conflicts_and_old_versions_are_refused(kb) -> None:
    before = (kb / "thing.yaml").read_text()
    one = accepted("thing", {"recipients": {"statement": "A."}}, "a")
    two = accepted("thing", {"recipients": {"statement": "B."}}, "b")
    with pytest.raises(disputes.Refused, match="differently"):
        disputes.apply([one, two])
    with pytest.raises(disputes.Refused, match="changed"):
        disputes.apply([{**one, "entry_hash": "old"}])
    with pytest.raises(disputes.Refused, match="Not an entry"):
        disputes.apply([{**one, "key": "../thing"}])
    assert (kb / "thing.yaml").read_text() == before


def test_an_analysis_has_to_make_its_case() -> None:
    disputes.check(analysis())
    same = {"statement": "Processors."}
    disputes.check(analysis(view="entry_right", proposed=same))
    disputes.check({**analysis(proposed=same), "review_hash": "older"})
    disputes.check(analysis(view="cant_tell", policy="", proposed=same))
    for bad in (
        {"against": ""},
        {"policy": ""},
        {"proposed": same},
        {"view": "entry_right"},
        {"quote_found": None},
        {"current": {"statement": "Something else."}},
        {"id": "stated_data", "current": {"statement": "Readings."}},
    ):
        with pytest.raises(disputes.Refused):
            disputes.check(analysis(**bad))


def test_proposed_wording_has_to_fit_in_an_entry() -> None:
    longest = disputes.LONGEST
    disputes.check(analysis(proposed={"statement": "x" * longest}))
    with pytest.raises(disputes.Refused, match=f"{longest + 1} characters"):
        disputes.check(analysis(proposed={"statement": "x" * (longest + 1)}))


def test_a_comment_can_need_no_change() -> None:
    nothing = {**analysis(), "statements": []}
    with pytest.raises(disputes.Refused):
        disputes.check({**nothing, "answers": {"github": "no"}})
    disputes.check({**nothing, "answers": {"recipients": "yes"}})


def test_a_pasted_quote_is_found_despite_copying() -> None:
    page = "We don\u2019t sell data.\n  Resellers may be\nable to view it — sometimes."
    assert disputes.find(page, "we don't sell data... able to view it - sometimes")
    assert not disputes.find(page, "we sell data")
    assert not disputes.find(page, " ... ")


def test_every_real_entry_survives_being_saved(tmp_path, monkeypatch) -> None:
    """Saving an entry changes how it is laid out, never what it says."""
    for path in sorted((disputes.ROOT / "kb").glob("[a-z]*.yaml")):
        copy = tmp_path / path.name
        copy.write_text(path.read_text())
        entry = yaml.safe_load(path.read_text())
        try:
            disputes.write(copy, entry)
        except disputes.Refused:
            continue
        assert yaml.safe_load(copy.read_text()) == entry, path.name
        assert json.dumps(yaml.safe_load(copy.read_text())) == json.dumps(entry)


@pytest.fixture
def asked(kb) -> Path:
    """An invented entry with answers to the fixed questions."""
    path = kb / "asked.yaml"
    path.write_text((FIXTURES / "asked.yaml").read_text())
    return path


def test_an_answer_to_a_fixed_question_can_be_corrected(asked) -> None:
    new = {
        "answer": "some",
        "statement": "It may share data in a way a law calls a sale.",
    }
    old = yaml.safe_load(asked.read_text())
    [done] = disputes.apply(
        [
            accepted(
                "asked",
                {
                    "answers.sold": new,
                    "answers.requests": {"statement": "Through a web form."},
                },
            )
        ]
    )
    assert done["new_hash"] == version("asked")
    entry = yaml.safe_load(asked.read_text())
    assert entry["answers"]["sold"] == {**old["answers"]["sold"], **new}
    assert entry["answers"]["requests"]["statement"] == "Through a web form."
    assert entry["by_region"] == old["by_region"]
    for name in entry["answers"].keys() - {"sold", "requests"}:
        assert entry["answers"][name] == old["answers"][name]


@pytest.mark.parametrize(
    ("key", "wording"),
    [
        ("asked", {"answers.sold": {"statement": "No answer given."}}),
        ("asked", {"answers.sold": {"answer": "maybe", "statement": "x"}}),
        ("asked", {"answers.sold": {"answer": "not_applicable", "statement": "x"}}),
        ("asked", {"answers.sold": {"answer": "not_stated", "statement": "x"}}),
        (
            "asked",
            {
                "answers.sold": {
                    "answer": "no",
                    "statement": "Not stated in the policy.",
                }
            },
        ),
        ("asked", {"answers.purposes": {"answer": "yes", "statement": "x"}}),
        ("asked", {"answers.nonsense": {"answer": "yes", "statement": "x"}}),
        # The opt-out "doesn't apply" only while the policy rules out all use of AI.
        ("asked", {"answers.ai_training": {"answer": "yes", "statement": "It does."}}),
        ("asked", {"training": {"statement": "The older field."}}),
        # Not asked of these policies yet.
        ("asked@us", {"answers.sold": {"answer": "yes", "statement": "It does."}}),
        ("thing", {"answers.sold": {"answer": "yes", "statement": "It does."}}),
    ],
)
def test_a_bad_answer_changes_nothing(kb, asked, key, wording) -> None:
    before = {p: p.read_text() for p in kb.glob("*.yaml")}
    with pytest.raises(disputes.Refused):
        disputes.apply([accepted(key, wording)])
    assert {p: p.read_text() for p in kb.glob("*.yaml")} == before


def test_an_analysis_of_an_answer(asked) -> None:
    said = {"answer": "no", "statement": "It says it doesn't sell personal data."}
    good = {
        **analysis(
            id="answers.sold",
            current=said,
            proposed={"answer": "some", "statement": "In California, yes."},
        ),
        "key": "asked",
        "entry_hash": version("asked"),
        "review_hash": version("asked"),
        "answers": {"answers.sold": "no"},
    }
    disputes.check(good)
    good["statements"][0]["proposed"] = {"answer": "not_stated", "statement": "Hm."}
    with pytest.raises(disputes.Refused, match="go together"):
        disputes.check(good)


def test_fields_show_what_could_not_be_checked_too(asked, capsys) -> None:
    assert disputes.main(["fields", "asked"]) == 0
    shown = {s["id"]: s for s in json.loads(capsys.readouterr().out)["statements"]}
    assert shown["answers.sold"]["current"]["answer"] == "no"
    assert shown["answers.complain"]["current"]["answer"] == "not_checked"
