"""From what homes agree on to a release, with nobody checking in between."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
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
    [("0.2.0", "0.2.1"), ("0.2.9", "0.2.10"), ("1.3.4", "1.3.5"), ("0.2.0b11", None)],
)
def test_next_version(version: str, following: str | None) -> None:
    """Only the last number, and never from a beta."""
    assert answers.next_version(version) == following


class Repo:
    """A small copy of the repository, to release from."""

    def __init__(self, path: Path) -> None:
        self.path = path
        for name in (answers.ENDPOINTS, answers.KNOWLEDGE, answers.MANIFEST):
            (path / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, path / name)
        for folder in ("endpoints", "docs/releases"):
            (path / folder).mkdir(parents=True)
        (path / "endpoints/observed.json").write_text("{}\n")
        (path / answers.COMPONENT / "code.py").write_text("one\n")
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=self.path,
            check=True,
            capture_output=True,
        )

    @property
    def version(self) -> str:
        return json.loads((self.path / answers.MANIFEST).read_text())["version"]

    def publish(self, version: str) -> None:
        path = self.path / answers.MANIFEST
        path.write_text(
            json.dumps({**json.loads(path.read_text()), "version": version}, indent=2)
        )
        self.git("add", "-A")
        self.git("commit", "-qm", version)
        self.git("tag", f"v{version}")

    def new_address(self) -> None:
        path = self.path / answers.ENDPOINTS
        data = json.loads(path.read_text())
        path.write_text(json.dumps({**data, "observed": {"new.com": "hue"}}))
        listed = json.dumps(decide(lead()))
        (self.path / "endpoints/observed.json").write_text(listed)

    def new_entry(self, domain: str) -> None:
        path = self.path / answers.KNOWLEDGE
        data = json.loads(path.read_text())
        data["entries"][domain] = {"name": f"The {domain}"}
        path.write_text(json.dumps(data))

    def notes(self) -> str:
        return (self.path / f"docs/releases/v{self.version}.md").read_text()


@pytest.fixture(name="repo")
def repo_fixture(tmp_path: Path, monkeypatch) -> Repo:
    monkeypatch.setattr(answers, "ROOT", tmp_path)
    monkeypatch.setattr(answers, "OBSERVED", tmp_path / "endpoints/observed.json")
    return Repo(tmp_path)


def test_data_releases_raise_the_last_number(repo: Repo) -> None:
    now = datetime.now(UTC).date()
    repo.publish("0.2.0")
    assert answers.release(now) is None  # nothing new
    repo.new_address()
    repo.new_entry("first")
    # The first one after the maintainer's own release needn't wait two weeks.
    assert answers.release(now) == repo.version == "0.2.1"
    assert "- The first" in repo.notes()
    assert "- `new.com`: `hue`" in repo.notes()
    # Prepared but not published yet: don't skip a version.
    assert answers.release(now) is None
    repo.publish("0.2.1")
    repo.new_entry("second")
    assert answers.release(now + timedelta(days=7)) is None
    assert answers.release(now + timedelta(days=14)) == "0.2.2"
    assert "The second" in repo.notes()
    assert "The first" not in repo.notes()


def test_a_beta_is_left_to_the_maintainer(repo: Repo) -> None:
    repo.publish("0.2.0b11")
    repo.new_address()
    assert answers.release() is None
    assert repo.version == "0.2.0b11"


def test_unfinished_code_is_never_released(repo: Repo) -> None:
    repo.publish("0.2.0")
    repo.new_address()
    (repo.path / answers.COMPONENT / "code.py").write_text("two\n")
    assert answers.release() is None
    assert repo.version == "0.2.0"


def test_only_new_data_goes_out_without_approval(repo: Repo) -> None:
    now = datetime.now(UTC).date()
    repo.publish("0.2.0")
    assert "first of its kind" in answers.not_data()
    repo.new_entry("first")
    assert answers.release(now) == "0.2.1"
    repo.git("add", "-A")
    repo.git("commit", "-qm", "data")
    assert answers.not_data() == ""

    # Code, what the Marketplace installs, or another setting in the manifest.
    for name in (f"{answers.COMPONENT}/code.py", "hacs.json"):
        (repo.path / name).write_text("two\n")
        repo.git("add", "-A")
        assert name in answers.not_data()
        repo.git("reset", "-q", "--hard")
    path = repo.path / answers.MANIFEST
    path.write_text(json.dumps({**json.loads(path.read_text()), "requirements": ["x"]}))
    assert "More than the version" in answers.not_data()


@pytest.mark.parametrize("version", ["0.2.0b3", "0.3.0", "0.2.2", "0.2.1rc1"])
def test_anything_unclear_waits_for_approval(repo: Repo, version: str) -> None:
    """A beta, a new x.y.0, or a number that skips one."""
    repo.publish("0.2.0")
    path = repo.path / answers.MANIFEST
    path.write_text(json.dumps({**json.loads(path.read_text()), "version": version}))
    assert answers.not_data()


def test_every_release_asks_for_approval() -> None:
    """A fixed name: nothing that is worked out can lead around the approval."""
    import yaml

    jobs = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text())["jobs"]
    assert set(jobs["release"]["needs"]) == {"checks", "kind", "blueprints"}
    assert jobs["release"]["environment"] == "feature-release"
    # Nothing before the approval can publish.
    assert jobs["kind"]["permissions"] == {"contents": "read"}
    assert jobs["checks"]["permissions"] == {"contents": "read"}
    assert jobs["blueprints"]["permissions"] == {"contents": "read"}


def test_the_workflow_opens_no_issue_and_the_tests_cannot_write() -> None:
    import yaml

    flow = yaml.safe_load((ROOT / ".github/workflows/share-leads.yml").read_text())
    jobs = flow["jobs"]
    assert flow["permissions"] == {}
    assert all("issues" not in job["permissions"] for job in jobs.values())
    assert jobs["test"]["permissions"] == {"contents": "read"}
