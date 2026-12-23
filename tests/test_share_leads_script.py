"""From what homes agree on to a release, with nobody checking in between."""

from __future__ import annotations

from datetime import date
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).parents[1]


def load(path: str):
    spec = importlib.util.spec_from_file_location(Path(path).stem, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ask = load(".github/scripts/share_leads.py")
answers = load("scripts/shared_answers.py")

TODAY = date(2027, 2, 6)
BUNDLE = {
    "integrations": {
        "hue": {"vendor_domains": ["meethue.com"], "hosts": {}},
        "hive": {"vendor_domains": [], "hosts": {"api.hivehome.com": "vendor"}},
    },
    "shared": ["amazonaws.com"],
}


def lead(domain="new.com", integration="hue", homes=12, since="2027-01-20") -> dict:
    return dict(domain=domain, integration=integration, homes=homes, since=since)


def decide(*leads: dict, listed: dict | None = None) -> dict:
    return answers.decide(list(leads), listed or {}, BUNDLE, TODAY)


def owners(result: dict) -> dict:
    return {d: item["integration"] for d, item in result.items()}


def test_ten_homes_are_enough() -> None:
    assert decide(lead()) == {
        "new.com": {"integration": "hue", "homes": 10, "added": "2027-02-06"}
    }
    # An integration without a knowledge-base entry works the same.
    assert owners(decide(lead(integration="unknown_one"))) == {"new.com": "unknown_one"}


@pytest.mark.parametrize(
    "bad",
    [
        lead(homes=9),
        lead(since="2027-02-01"),  # named less than a week ago
        lead(domain="x.amazonaws.com"),
        lead(domain="meethue.com"),
        lead(domain="hivehome.com", integration="hive"),
    ],
)
def test_not_added(bad: dict) -> None:
    assert decide(bad) == {}


def test_disagreement_removes_a_listing() -> None:
    listed = decide(lead())
    rival = lead(integration="hive", homes=11)
    assert decide(lead(), rival) == {}
    assert decide(lead(), rival, listed=listed) == {}
    # One far ahead of the other settles it, and can replace a wrong listing.
    assert owners(decide(lead(homes=60), rival, listed=listed)) == {"new.com": "hue"}
    winner = lead(integration="hive", homes=70)
    assert owners(decide(lead(), winner, listed=listed)) == {"new.com": "hive"}


def test_listings_stay_until_the_data_covers_them() -> None:
    """Homes stop counting after 100 days, which isn't evidence against a name."""
    listed = decide(lead(homes=55))
    assert listed["new.com"]["homes"] == 50
    assert decide(listed=listed) == listed
    assert decide(lead(homes=12), listed=listed) == listed
    stale = {"meethue.com": {"integration": "hue", "homes": 10, "added": "2027-01-01"}}
    assert decide(listed=stale) == {}


def test_a_flood_is_held_back() -> None:
    result = decide(*(lead(domain=f"d{i}.com", homes=10 + i) for i in range(50)))
    assert len(result) == answers.MAX_NEW
    assert "d49.com" in result


def test_only_well_formed_leads_are_used() -> None:
    good = {**lead(), "status": "lead"}
    bad = [
        {**good, "domain": "bad`domain"},
        {**good, "domain": "new.com\n"},
        {**good, "domain": "$(x).com"},
        {**good, "integration": "Hue!"},
        {**good, "since": "today"},
    ]
    assert ask.clean([good, *bad]) == [lead()]


@pytest.mark.parametrize(
    ("version", "following"),
    [
        ("0.2.0b9", "0.2.0b10"),
        ("0.2.0b11", "0.2.0b12"),
        ("0.2.0", "0.2.1"),
        ("1.0.9", "1.0.10"),
    ],
)
def test_next_version(version: str, following: str) -> None:
    assert answers.next_version(version) == following


@pytest.fixture(name="repo")
def repo_fixture(tmp_path: Path, monkeypatch):
    """A small copy of the repository, released as 0.2.0b11."""
    for name in (answers.ENDPOINTS, answers.MANIFEST, "endpoints/observed.json"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    (tmp_path / "docs/releases").mkdir(parents=True)
    (tmp_path / answers.COMPONENT / "code.py").write_text("one\n")
    (tmp_path / "endpoints/observed.json").write_text("{}\n")
    manifest = json.loads((tmp_path / answers.MANIFEST).read_text())
    manifest["version"] = "0.2.0b11"
    (tmp_path / answers.MANIFEST).write_text(json.dumps(manifest, indent=2))
    monkeypatch.setattr(answers, "ROOT", tmp_path)
    monkeypatch.setattr(answers, "OBSERVED", tmp_path / "endpoints/observed.json")

    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "x")
    git("tag", "v0.2.0b11")
    return tmp_path


def change_data(repo: Path) -> None:
    path = repo / answers.ENDPOINTS
    data = json.loads(path.read_text())
    data["observed"] = {"new.com": "hue"}
    path.write_text(json.dumps(data))
    (repo / "endpoints/observed.json").write_text(json.dumps(decide(lead())))


def test_release_with_only_data(repo: Path) -> None:
    assert answers.release() is None  # nothing new
    change_data(repo)
    assert answers.release() == "0.2.0b12"
    assert json.loads((repo / answers.MANIFEST).read_text())["version"] == "0.2.0b12"
    notes = (repo / "docs/releases/v0.2.0b12.md").read_text()
    assert notes.startswith("**Beta.**")
    assert "- `new.com`: `hue`" in notes
    # Prepared but not released yet: don't skip a version.
    assert answers.release() is None


def test_unfinished_code_is_never_released(repo: Path) -> None:
    change_data(repo)
    (repo / answers.COMPONENT / "code.py").write_text("two\n")
    assert answers.release() is None
    assert json.loads((repo / answers.MANIFEST).read_text())["version"] == "0.2.0b11"


def test_the_workflow_opens_no_issue_and_the_tests_cannot_write() -> None:
    import yaml

    flow = yaml.safe_load((ROOT / ".github/workflows/share-leads.yml").read_text())
    jobs = flow["jobs"]
    assert flow["permissions"] == {}
    assert all("issues" not in job["permissions"] for job in jobs.values())
    assert jobs["test"]["permissions"] == {"contents": "read"}
