"""Every Bronze medal has a complete, current record: docs/AI-REVIEW.md."""

import importlib.util
import json
from pathlib import Path
import sys

import pytest
import yaml

ROOT = Path(__file__).parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "readings", ROOT / "scripts" / "readings.py"
)
readings = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(readings)
disputes = readings.disputes


def test_every_bronze_policy_has_its_record() -> None:
    entries = disputes.build.load()
    assert readings.problems(entries, readings.load(disputes.KB)) == []


@pytest.fixture
def kb(tmp_path, monkeypatch) -> Path:
    """A knowledge base of one invented entry, asked every question."""
    entry = yaml.safe_load((ROOT / "tests/fixtures/kb/asked.yaml").read_text())
    entry.pop("settled", None)
    (tmp_path / f"{entry['domain']}.yaml").write_text(
        yaml.safe_dump(entry, sort_keys=False)
    )
    monkeypatch.setattr(disputes, "KB", tmp_path)
    monkeypatch.setattr(disputes.build, "KB", tmp_path)
    for name, change in (("first", {}), ("second", {"sold": "yes"})):
        said = dict.fromkeys(readings.FIXED, "no") | change
        (tmp_path / f"{name}.json").write_text(json.dumps(said))
    return tmp_path


def run(monkeypatch, *args: object) -> int:
    monkeypatch.setattr(sys, "argv", ["readings.py", *map(str, args)])
    return readings.main()


def state(kb: Path) -> list[str]:
    return readings.problems(disputes.build.load(), readings.load(kb))


def test_record_then_change_then_drop(kb, monkeypatch) -> None:
    files = kb / "first.json", kb / "second.json"
    assert run(monkeypatch, "record", "asked", *files, "--read", "saved") == 0
    record = readings.load(kb)["asked"]
    assert (record["agreed"], record["of"]) == (12, 13)
    assert state(kb) == []

    path = kb / "asked.yaml"
    entry = yaml.safe_load(path.read_text())
    entry["stated_data"]["statement"] = "Something else."
    path.write_text(yaml.safe_dump(entry, sort_keys=False))
    assert "says something else now" in state(kb)[0]

    with pytest.raises(SystemExit):
        run(monkeypatch, "keep", "asked", "typo")
    run(monkeypatch, "keep", "asked", "Only a typo was corrected")
    assert state(kb) == []
    assert readings.load(kb)["asked"]["kept"]["why"] == "Only a typo was corrected"

    run(monkeypatch, "drop", "asked", "The company changed its policy")
    assert "settled" not in yaml.safe_load(path.read_text())
    assert readings.load(kb) == {}


def test_a_correction_a_person_accepted_keeps_bronze(kb, monkeypatch) -> None:
    files = kb / "first.json", kb / "second.json"
    run(monkeypatch, "record", "asked", *files, "--read", "web")
    disputes.change("asked", {"stated_data": {"statement": "What the reviewer found."}})
    assert state(kb) == []
    assert "accepted" in readings.load(kb)["asked"]["kept"]["why"]


def test_what_is_refused(kb, monkeypatch) -> None:
    first, second = kb / "first.json", kb / "second.json"
    short = kb / "short.json"
    short.write_text(json.dumps({"sold": "no"}))
    for args in (
        ("asked", first, first, "--read", "saved"),
        ("asked", first, short, "--read", "saved"),
        ("asked", first, second),
        ("privacy_data_map", first, second, "--read", "saved"),
    ):
        with pytest.raises(SystemExit):
            run(monkeypatch, "record", *args)


def test_bronze_needs_enough_answers() -> None:
    build_kb = disputes.build_kb
    said = {k: {"answer": "not_checked"} for k in readings.FIXED}
    block = {"settled": "2026-12-30", "answers": said}
    assert build_kb.settled_problems({"domain": "x"}, {"main": block})
    for key in sorted(said)[: build_kb.BRONZE_MIN_ANSWERS]:
        said[key] = {"answer": "not_stated"}
    assert build_kb.settled_problems({"domain": "x"}, {"main": block}) == []
    ours = build_kb.settled_problems({"domain": "privacy_data_map"}, {"main": block})
    assert ours == ["main: we don't give our own policy a medal"]
