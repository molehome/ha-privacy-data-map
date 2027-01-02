"""Publishing the team's decisions (.github/scripts/publish_decisions.py), on a copy of the knowledge base."""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
import re
import shutil

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
ID = "00000000-0000-4000-8000-00000000000{}"
NOT_STATED = "Not stated in the policy."


@pytest.fixture(name="repo")
def repo_fixture(tmp_path: Path) -> Path:
    for part in ("kb", "scripts", "endpoints", ".github/scripts", "site/data"):
        shutil.copytree(ROOT / part, tmp_path / part)
    shutil.copy(ROOT / "site" / "build.py", tmp_path / "site" / "build.py")
    component = "custom_components/privacy_data_map"
    (tmp_path / component).mkdir(parents=True)
    for path in (ROOT / component).iterdir():
        if path.is_file():
            shutil.copy(path, tmp_path / component / path.name)
    return tmp_path


@pytest.fixture(name="script")
def script_fixture(repo: Path):
    path = repo / ".github" / "scripts" / "publish_decisions.py"
    spec = importlib.util.spec_from_file_location("publish_decisions", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(name="target")
def target_fixture(script, repo: Path):
    """An entry with a worldwide policy and no comments inside, whichever that is."""
    disputes = script.module("disputes", repo / "scripts" / "disputes.py")
    for path in sorted((repo / "kb").glob("[a-z]*.yaml")):
        entry = yaml.safe_load(path.read_text())
        body = path.read_text().split("domain:", 1)[1]
        if (
            entry.get("scope") == ["global"]
            and "recipients" in entry
            and "\n#" not in body
        ):
            return entry["domain"], disputes.load(entry["domain"])[2]["hash"]
    raise AssertionError("no such entry")


def correction(key: str, version: str, text: str, n: int = 1) -> dict:
    return {
        "id": ID.format(n),
        "kind": "dispute",
        "action": "accept",
        "key": key,
        "reply": "",
        "wording": {"recipients": {"statement": text}},
        "entry_hash": version,
        "issue": None,
    }


def test_a_correction_and_again(script, repo: Path, target) -> None:
    key, version = target
    work = {"decisions": [correction(key, version, "An invented company.")]}
    [first] = script.apply(work)
    assert first["ok"]
    assert first["new_hash"] != version
    entry = yaml.safe_load((repo / "kb" / f"{key}.yaml").read_text())
    assert entry["recipients"]["statement"] == "An invented company."
    # The run before got this far and never reported: the same answer, and no second change.
    text = (repo / "kb" / f"{key}.yaml").read_text()
    assert script.apply(work) == [first]
    assert (repo / "kb" / f"{key}.yaml").read_text() == text


def test_one_that_fails_leaves_the_rest_alone(script, repo: Path, target) -> None:
    key, version = target
    before = (repo / "kb" / f"{key}.yaml").read_text()
    bad = [
        correction(key, "0" * 16, "x", 1),
        correction(key, version, "y" * 401, 2),
        {**correction(key, version, "z", 3), "wording": {"nonsense": {"a": "b"}}},
        {**correction("no_such_entry", version, "z", 4)},
    ]
    results = script.apply({"decisions": bad})
    assert [r["ok"] for r in results] == [False] * 4
    assert all(r["problem"] and "retry" not in r for r in results)
    assert (repo / "kb" / f"{key}.yaml").read_text() == before
    good = script.apply(
        {"decisions": [*bad, correction(key, version, "Another company.", 5)]}
    )
    assert good[-1]["ok"]


def draft(repo: Path) -> dict:
    questions = yaml.safe_load((repo / "kb" / "_questions.yaml").read_text())
    silent = {"statement": NOT_STATED}
    return {
        "policy": {
            "title": "Privacy",
            "url": "https://gadget.example/p",
            "version": "2026",
        },
        "vendor": "Gadget Ltd",
        "about": "Shows invented lights.",
        "about_source": "https://gadget.example/docs",
        "scope": "global",
        "controllers": [{"name": "Gadget Ltd", "country": "GB", "role": "controller"}],
        "stated_data": silent,
        "recipients": {"statement": "Its hosting company."},
        "regions": silent,
        "transfers": silent,
        "retention": [{"data": "Account", "period": NOT_STATED}],
        "answers": {
            q["field"][8:]: {"answer": "not_stated", **silent}
            if q["kind"] == "standard"
            else silent
            for q in questions
            if q["field"].startswith("answers.")
        },
        "evidence": {
            "controllers.0": {"from": "We are Gadget"},
            "recipients": {"from": "We share data", "to": "with our host"},
        },
    }


def new_entry(repo: Path, **more) -> dict:
    kb = {p.stem for p in (repo / "kb").glob("*.yaml")}
    known = json.loads((repo / "site" / "data" / "integrations.json").read_text())
    domain = next(d for d in known if d not in kb)
    return {
        "id": ID.format(1),
        "kind": "new_entry",
        "action": "accept",
        "key": domain,
        "reply": "",
        "issue": 5,
        "draft": draft(repo),
        **more,
    }


def test_a_new_entry(script, repo: Path) -> None:
    decision = new_entry(repo)
    [result] = script.apply({"decisions": [decision]})
    assert result["ok"], result
    domain = decision["key"]
    entry = yaml.safe_load((repo / "kb" / f"{domain}.yaml").read_text())
    assert entry["status"] == "draft"
    assert entry["reviewed_by"] is None
    assert (repo / "kb" / "endpoints" / f"{domain}.yaml").exists()
    assert domain in yaml.safe_load((repo / "kb" / "_about.yaml").read_text())
    bundle = "custom_components/privacy_data_map/{}.json"
    for name in ("kb", "endpoints"):
        assert domain in (repo / bundle.format(name)).read_text()
    assert script.apply({"decisions": [decision]}) == [result]


def test_a_bad_new_entry_leaves_nothing(script, repo: Path) -> None:
    before = script.snapshot()
    broken = new_entry(repo)
    broken["draft"]["answers"]["sold"] = {"answer": "no", "statement": NOT_STATED}
    unproven = new_entry(repo)
    unproven["draft"]["evidence"] = {}
    strange = new_entry(repo, key="not_an_integration_at_all")
    results = script.apply({"decisions": [broken, unproven, strange]})
    assert [r["ok"] for r in results] == [False] * 3
    assert script.snapshot() == before


PR = {
    "state": "OPEN",
    "isDraft": False,
    "baseRefName": "main",
    "author": {"login": "Rita"},
    "headRefOid": "c" * 40,
    "changedFiles": 1,
    "files": [{"path": "reviews/thing/gb/rita.yaml"}],
    "statusCheckRollup": [{"conclusion": "SUCCESS", "workflowName": "Review check"}],
}
APPROVED = {"login": "Rita", "head": "c" * 40}


def test_a_pull_request_is_merged_only_as_it_was_approved(script) -> None:
    assert script.why_not_merge(PR, APPROVED) is None
    for change in (
        {"headRefOid": "d" * 40},
        {"state": "CLOSED"},
        {"isDraft": True},
        {"baseRefName": "other"},
        {"author": {"login": "mallory"}},
        {"files": []},
        {"files": [{"path": "reviews/thing/gb/other.yaml"}]},
        {"files": [{"path": "reviews/thing/gb/rita.yaml/../../../../x.yaml"}]},
        {"files": [*PR["files"], {"path": "scripts/x.py"}], "changedFiles": 2},
        {"changedFiles": 2},
        {"statusCheckRollup": []},
        # The review check never started, so GitHub doesn't list it.
        {"statusCheckRollup": [{"conclusion": "SUCCESS", "workflowName": "Validate"}]},
        {"statusCheckRollup": [{"conclusion": "SUCCESS"}, {"conclusion": "FAILURE"}]},
        {"statusCheckRollup": [{"conclusion": "SUCCESS"}, {"conclusion": None}]},
    ):
        assert script.why_not_merge({**copy.deepcopy(PR), **change}, APPROVED), change


def test_merging_is_off_unless_turned_on(script, monkeypatch) -> None:
    calls = []

    def gh(*args, stdin=None):
        calls.append(args)
        return json.dumps(PR)

    monkeypatch.setattr(script, "gh", gh)
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/thing")
    work = {
        "decisions": [
            {
                "id": ID.format(1),
                "kind": "first_pr",
                "action": "approve",
                "pr": 9,
                **APPROVED,
            }
        ]
    }
    ready = [{"id": ID.format(1), "ok": True}]
    [result] = script.github(work, copy.deepcopy(ready))
    assert not result["ok"]
    assert "Merge it on GitHub" in result["problem"]
    assert not any(a[:2] == ("pr", "merge") for a in calls)
    monkeypatch.setenv("MERGE_REVIEWS", "true")
    assert script.github(work, ready)[0]["ok"]
    assert calls[-1][-2:] == ("--match-head-commit", "c" * 40)


def test_a_yes_is_thanked_once_and_only_when_it_can_be_merged(
    script, monkeypatch
) -> None:
    said, pr = [], copy.deepcopy(PR)

    def gh(*args, stdin=None):
        if args[0] == "api":
            return "\n".join(said)
        if args[:2] == ("issue", "comment"):
            said.append(stdin)
        return json.dumps(pr)

    monkeypatch.setattr(script, "gh", gh)
    yes = {"id": ID.format(1), "action": "approve", "pr": 9, **APPROVED}
    yes |= {"says": "approve_pull", "reply": "Your note on servers helped, @all."}
    pr["statusCheckRollup"] = []
    assert not script.settle_pull(yes, "someone/thing")["ok"]
    assert not said
    pr["statusCheckRollup"] = PR["statusCheckRollup"]
    for _ in range(2):
        script.settle_pull(yes, "someone/thing")
    assert len(said) == 1
    assert said[0].startswith(script.STANDARD["approve_pull"])
    assert "Your note on servers" in said[0]
    assert "@all" not in said[0]
    # Approved by the trusted-reviewer setting: nobody read it, so nobody says so.
    script.settle_pull({**yes, "id": ID.format(2), "says": None}, "someone/thing")
    assert len(said) == 1


def test_replies_once_and_mentions_nobody(script, monkeypatch) -> None:
    said = []

    def gh(*args, stdin=None):
        if args[0] == "api" and "--paginate" in args:
            return "\n".join(said)
        if args[0] == "api":
            return json.dumps({"state": "open", "labels": [{"name": "kb-review"}]})
        if args[:2] == ("issue", "comment"):
            said.append(stdin)
        return ""

    monkeypatch.setattr(script, "gh", gh)
    decision = {
        "id": ID.format(1),
        "kind": "dispute",
        "action": "accept",
        "issue": 5,
        "reply": "Thanks @everyone",
    }
    script.settle_issue(decision, "someone/thing")
    script.settle_issue(decision, "someone/thing")
    assert len(said) == 1
    assert "@everyone" not in said[0]


def test_a_review_that_counts_is_closed_as_completed(script, monkeypatch) -> None:
    """Closed as "not planned", it would be withdrawn."""
    calls = []

    def gh(*args, stdin=None):
        calls.append((args, stdin))
        if args[0] == "api" and "--paginate" not in args:
            return json.dumps({"state": "open", "labels": [{"name": "kb-review"}]})
        return ""

    monkeypatch.setattr(script, "gh", gh)
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/thing")
    one = {"id": ID.format(1), "kind": "accepted", "action": "close", "key": "thing"}
    work = {"decisions": [{**one, "issue": 5, "reply": ""}]}
    [out] = script.github(work, script.apply(work))
    assert out == {"id": ID.format(1), "ok": True}
    assert calls[-1][0][-2:] == ("--reason", "completed")
    assert "reopen the issue first" in calls[-2][1]


@pytest.mark.parametrize("labels", [[], ["bug"], ["knowledge-base", "Security"]])
def test_never_touches_other_issues(script, monkeypatch, labels) -> None:
    """Even if the dashboard asks: a bug or a security report isn't its business."""
    calls = []

    def gh(*args, stdin=None):
        calls.append(args)
        return json.dumps({"state": "open", "labels": [{"name": n} for n in labels]})

    monkeypatch.setattr(script, "gh", gh)
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/thing")
    one = {"id": ID.format(1), "kind": "new_entry", "action": "reject", "issue": 5}
    work = {"decisions": [{**one, "reply": "Look at https://example.com"}]}
    [out] = script.github(work, [{"id": ID.format(1), "ok": True}])
    assert not out["ok"]
    assert all(a[0] == "api" for a in calls)
    # Something that was published stays published.
    [out] = script.github(
        work, [{"id": ID.format(1), "ok": True, "new_hash": "a" * 16}]
    )
    assert out["ok"]


@pytest.mark.parametrize("path", ["README.md", "custom_components/x.py", "kbx/a.yaml"])
def test_never_closes_other_pull_requests(script, monkeypatch, path) -> None:
    calls = []
    files = [{"path": "reviews/thing/main/bob.yaml"}, {"path": path}]

    def gh(*args, stdin=None):
        calls.append(args)
        return json.dumps(
            {"state": "OPEN", "files": files, "changedFiles": 2, "labels": []}
        )

    monkeypatch.setattr(script, "gh", gh)
    decision = {"id": ID.format(1), "action": "reject", "pr": 9, "reply": ""}
    with pytest.raises(script.Problem):
        script.settle_pull(decision, "someone/thing")
    files.pop()
    with pytest.raises(script.Problem):
        script.settle_pull(decision, "someone/thing")  # one file wasn't listed
    assert not any(a[:2] == ("pr", "close") for a in calls)


def test_malformed_wording_goes_back(script, repo: Path, target) -> None:
    bad = {"id": ID.format(1), "kind": "dispute", "action": "accept", "issue": None}
    bad |= {"key": target[0], "entry_hash": "a" * 16, "reply": ""}
    work = {
        "decisions": [{**bad, "wording": w} for w in (["x"], {"a": 1}, {"a": {"b": 2}})]
    }
    assert [r["ok"] for r in script.apply(work)] == [False] * 3
    assert repo / "kb" / "readings.json" in script.snapshot()


def test_a_failed_job_hands_everything_back(script, monkeypatch) -> None:
    sent = []
    monkeypatch.setattr(script, "oidc", lambda: "token")
    monkeypatch.setattr(script, "http", lambda *a: sent.append(a) or {})
    script.report({"lease": "l", "decisions": [{"id": ID.format(1), "key": ""}]}, None)
    assert sent[0][3]["results"][0]["retry"] is True


def test_the_workflow_can_do_no_more_than_it_should() -> None:
    path = ROOT / ".github" / "workflows" / "publish-decisions.yml"
    flow = yaml.safe_load(path.read_text())
    assert flow["permissions"] == {}
    jobs = flow["jobs"]
    assert "vars.PDM_MANAGE_ENABLED == 'true'" in jobs["ask"]["if"]
    for name, job in jobs.items():
        assert "actions" not in job["permissions"], f"{name} could start a release"
        # Everything else runs only after "ask", and so only when it is on.
        assert name == "ask" or "ask" in job["needs"]
        for step in job["steps"]:
            assert "${{" not in step.get("run", ""), "decisions never reach the shell"
            if "uses" in step:
                assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", step["uses"])
    for name in ("test", "ask", "report"):
        assert jobs[name]["permissions"].get("contents") == "read"


def from_page(key: str, version: str, page: dict, evidence: dict) -> dict:
    return {
        **correction(key, version, "An invented company."),
        "kind": "new_entry",
        "source": page,
        "evidence": evidence,
    }


PAGE = {
    "url": "https://example.com/new-policy",
    "title": "New policy",
    "version": "1 January 2027",
}
PASSAGE = {"recipients": {"section": "Sharing", "from": "We share data with"}}


def readings_problems(script, repo: Path) -> list[str]:
    """What the checks say about Bronze after a change."""
    readings = script.module("readings", repo / "scripts" / "readings.py")
    disputes = script.module("disputes", repo / "scripts" / "disputes.py")
    entries = [
        yaml.safe_load(p.read_text()) for p in sorted((repo / "kb").glob("[a-z]*.yaml"))
    ]
    for entry in entries:
        entry["_views"] = disputes.build.views(entry)
    return readings.problems(entries, readings.load(repo / "kb"))


def page_list_problems(script, repo: Path) -> list[str]:
    """Whether every page an entry names is in the list, by the script that the checks use."""
    shutil.copy(ROOT / ".github/scripts/review_pr.py", repo / ".github/scripts")
    pages = script.module("policy_pages_copy", repo / "scripts" / "policy_pages.py")
    return pages.list_problems(pages.listing(), pages.cited())


def test_the_list_of_pages(script, repo: Path) -> None:
    """Each kind of page, once, and the explanation at the top is kept."""
    path = repo / "kb" / "_pages.yaml"
    before = path.read_text()
    listed = yaml.safe_load(before)
    script.list_page(next(iter(listed)))
    assert path.read_text() == before
    closed = next(u for u, p in listed.items() if p["way"] == "person")
    other = closed.split("/", 3)[0] + "//" + closed.split("/", 3)[2] + "/invented"
    for url in ("https://example.com/p", "https://example.com/p.PDF", other, other):
        script.list_page(url)
    now = yaml.safe_load(path.read_text())
    assert now["https://example.com/p"] == {"varies": "unknown", "way": "download"}
    assert now["https://example.com/p.PDF"]["way"] == "pdf"
    assert now[other]["way"] == "person"
    assert now[other]["why"]
    assert len(now) == len(listed) + 3
    assert path.read_text().split("\n\n")[0] == before.split("\n\n")[0]
    assert list(now) == sorted(now)


def test_changes_from_a_new_page(script, repo: Path) -> None:
    """The page is added and cited, and the policy gives up Bronze until it is read twice."""
    disputes = script.module("disputes", repo / "scripts" / "disputes.py")
    key = "pirateweather"
    version = disputes.load(key)[2]["hash"]
    work = {"decisions": [from_page(key, version, PAGE, PASSAGE)]}
    [result] = script.apply(work)
    assert result["ok"], result
    entry = yaml.safe_load((repo / "kb" / f"{key}.yaml").read_text())
    assert entry["policies"][-1] == PAGE
    assert entry["recipients"] == {
        "statement": "An invented company.",
        "source": PAGE["url"],
    }
    assert entry["regions"]["source"] != PAGE["url"]
    assert "settled" not in entry
    assert key not in json.loads((repo / "kb" / "readings.json").read_text())
    places = yaml.safe_load((repo / "kb" / "evidence" / f"{key}.yaml").read_text())
    assert places["policies"]["main"]["recipients"] == PASSAGE["recipients"]
    assert readings_problems(script, repo) == []
    assert page_list_problems(script, repo) == []
    assert script.apply(work) == [result]


def test_changes_from_a_page_we_cite_keep_bronze(script, repo: Path) -> None:
    """Also in another region than the worldwide one."""
    disputes = script.module("disputes", repo / "scripts" / "disputes.py")
    key = "ariston@us"
    view = disputes.load(key)[2]
    page = {"url": view["data"]["policies"][0]["url"]}
    [result] = script.apply(
        {"decisions": [from_page(key, view["hash"], page, PASSAGE)]}
    )
    assert result["ok"], result
    entry = yaml.safe_load((repo / "kb" / "ariston.yaml").read_text())
    assert entry["by_region"]["US"]["settled"]
    assert entry["by_region"]["US"]["recipients"]["statement"] == "An invented company."
    assert entry["recipients"]["statement"] != "An invented company."
    assert readings_problems(script, repo) == []


def test_a_change_without_its_place_goes_back(script, repo: Path) -> None:
    """Otherwise the checks would fail later, for everything in the same run."""
    disputes = script.module("disputes", repo / "scripts" / "disputes.py")
    key = "pirateweather"
    path = repo / "kb" / f"{key}.yaml"
    before = path.read_text()
    bad = correction(key, disputes.load(key)[2]["hash"], "x")
    bad["wording"] = {"regions": {"statement": "In Canada."}}  # not stated until now
    [result] = script.apply({"decisions": [bad]})
    assert not result["ok"]
    assert "regions: no passage given" in result["problem"]
    assert path.read_text() == before


def test_what_the_sender_is_told(script) -> None:
    """A no carries its reason. Anything else can carry a few words."""
    say = script.reply
    no = say({"says": "reject", "reply": "It means its website, @rita."}, "reject")
    assert no.startswith("Thank you for checking")
    assert "Here is why: It means its website, @\u200brita." in no
    assert "{why}" not in no
    bare = say({"says": "reject_held", "reply": ""}, "reject")
    assert "Here is why" not in bare
    assert "{why}" not in bare
    yes = say({"says": None, "reply": "Well found!"}, "accept")
    assert yes.startswith("Thank you for spotting")
    assert yes.endswith("\n\nWell found!")
    assert say({"says": "nonsense", "reply": ""}, "close") == script.STANDARD["close"]


def test_a_dispute_brings_its_place(script, repo: Path) -> None:
    """From "not stated" to something, an addition at the end of a list, and back to silence."""
    disputes = script.module("disputes", repo / "scripts" / "disputes.py")
    key = "pirateweather"
    places = repo / "kb" / "evidence" / f"{key}.yaml"
    count = len(disputes.load(key)[2]["data"]["retention"])
    found = {"from": "Our servers are in"}
    one = correction(key, disputes.load(key)[2]["hash"], "x")
    one["wording"] = {
        "regions": {"statement": "In Canada."},
        "retention.new1": {"data": "Invented", "period": "One day"},
    }
    one["evidence"] = {"regions": found, "retention.new1": {"from": "We delete it"}}
    [result] = script.apply({"decisions": [one]})
    assert result["ok"], result
    now = yaml.safe_load(places.read_text())["policies"]["main"]
    assert now["regions"] == found
    assert now[f"retention.{count}"] == {"from": "We delete it"}
    assert readings_problems(script, repo) == []
    back = correction(key, result["new_hash"], "x", 2)
    back["wording"] = {"regions": {"statement": NOT_STATED}}
    [result] = script.apply({"decisions": [back]})
    assert result["ok"], result
    assert "regions" not in yaml.safe_load(places.read_text())["policies"]["main"]
