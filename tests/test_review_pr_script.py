"""The check of pull requests that carry reviews, and what happens once one is merged."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
import hashlib
import importlib.util
import json
from pathlib import Path
import re

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / ".github" / "scripts"
_SPEC = importlib.util.spec_from_file_location(
    "review_merged", SCRIPTS / "review_merged.py"
)
merged = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(merged)
rp, rf = merged.review_pr, merged.review_file

REPO = "molehome/ha-privacy-data-map"
HEAD = "a" * 40
MINE = "reviews/alarmdotcom/eu/some-one.yaml"
PASSAGE = "Alarm.com may store it in the United States"


def good(domain="alarmdotcom", region="eu", login="some-one", **changes) -> bytes:
    done = rf.skeleton(rf.entry(domain, region), login) | {
        "tool": "codex",
        "confirmed_by_person": True,
        "not_author": True,
        "servers": {"verdict": "doesnt_fit", "note": "Only a US address."},
    }
    done["answers"] = {k: {"verdict": "matches"} for k in done["answers"]}
    done["answers"]["regions"] = {
        "verdict": "differs",
        "note": "It says something else.",
        "location": {"from": PASSAGE},
    }
    return yaml.safe_dump(done | changes).encode()


def sha(raw: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()


class GitHub:
    """Enough of GitHub's API, holding one pull request."""

    def __init__(self, files: dict, login="Some-One", user_id=7, days=400, **more):
        self.user = {"login": login, "id": user_id, "type": "User"}
        self.account = {
            **self.user,
            "created_at": (datetime.now(UTC) - timedelta(days=days)).isoformat(),
            **more,
        }
        self.files = [
            {"filename": n, "status": f[0]} if isinstance(f, tuple) else {"filename": n, "status": "added"}
            for n, f in files.items()
        ]  # fmt: skip
        self.count = len(self.files)
        self.head = HEAD
        self.trees: dict = {}
        self.blobs: dict = {}
        self.asked: list[str] = []
        root: dict = {}
        for name, f in files.items():
            raw = f[1] if isinstance(f, tuple) else f
            mode = f[2] if isinstance(f, tuple) and len(f) > 2 else "100644"
            if raw is None:
                continue
            node = root
            *folders, last = name.split("/")
            for folder in folders:
                node = node.setdefault(folder, {})
            node[last] = (mode, raw)
        self._tree(root, HEAD)

    def _tree(self, node: dict, name: str) -> None:
        out = []
        for i, (path, item) in enumerate(node.items()):
            if isinstance(item, dict):
                child = hashlib.sha1(f"{name}{i}".encode()).hexdigest()
                self._tree(item, child)
                out.append(
                    {"path": path, "type": "tree", "mode": "040000", "sha": child}
                )
                continue
            mode, raw = item
            kind = "commit" if mode == "160000" else "blob"
            entry = {"path": path, "type": kind, "mode": mode, "sha": sha(raw)}
            out.append(entry | ({"size": len(raw)} if kind == "blob" else {}))
            self.blobs[sha(raw)] = raw
        self.trees[name] = {"tree": out, "truncated": False}

    def __call__(self, path: str, method: str = "GET", data=None):
        self.asked.append(path)
        assert method == "GET", "the check never writes"
        path = path.removeprefix(f"/repos/{REPO}")
        if path == "/pulls/5":
            return {"changed_files": self.count, "head": {"sha": self.head}}
        if path.startswith("/pulls/5/files"):
            return self.files
        if path.startswith("/git/trees/"):
            return self.trees[path.rpartition("/")[2]]
        if path.startswith("/git/blobs/"):
            raw = self.blobs[path.rpartition("/")[2]]
            return {"content": base64.encodebytes(raw).decode()}
        if path.startswith("/users/"):
            return self.account
        raise AssertionError(path)

    def event(self) -> dict:
        return {
            "repository": {
                "full_name": REPO,
                "owner": {"login": "molehome", "id": 1},
            },
            "pull_request": {
                "number": 5,
                "user": self.user,
                "head": {"sha": HEAD},
                "title": "@everyone $(id)",
            },
        }


def pages(text: str = f"<p>{PASSAGE}, he said.</p>", status: int = 200) -> rp.Pages:
    def send(url, address, deadline):
        if url.endswith("/robots.txt"):
            return 404, {}, b""
        return status, {"content-type": "text/html; charset=utf-8"}, text.encode()

    return rp.Pages(send, lambda host: "93.184.216.34")


def run(files: dict, page: rp.Pages | None = None, **more) -> tuple[dict, str]:
    hub = GitHub(files, **more)
    report = rp.check(hub.event(), hub, page or pages())
    # As the second job gets it.
    return report, rp.render(json.loads(json.dumps(report)))


def everything(report: dict) -> str:
    return " ".join(
        [*report["problems"], *(p for f in report["files"] for p in f["problems"])]
    )


def test_a_good_review_passes_and_says_so() -> None:
    report, text = run({MINE: good()})
    assert rp.passed(report)
    assert report["files"][0]["places"]["found"] == ["regions"]
    assert "passed the automatic checks" in text
    assert "1 differ" in text


def test_the_servers_verdict_is_not_repeated() -> None:
    _, text = run({MINE: good()})
    assert not re.search("server|fit", text)


def test_a_passage_that_is_not_there_or_not_readable_is_no_failure() -> None:
    report, text = run({MINE: good()}, pages("<p>Something else.</p>"))
    assert rp.passed(report)
    assert "Couldn't find the passage for: regions" in text
    report, text = run({MINE: good()}, pages(status=403))
    assert rp.passed(report)
    assert "Couldn't confirm" in text


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({"reviews/alarmdotcom/eu/other.yaml": good(login="other")}, "isn't your GitHub name"),
        ({MINE: good(), "scripts/evidence.py": b"x"}, "isn't a review file"),
        ({MINE: good(), ".github/workflows/x.yml": b"x"}, "isn't a review file"),
        ({MINE: good(), "reviews/PROMPT.md": b"x"}, "isn't a review file"),
        ({"reviews/../kb/some-one.yaml": b"x"}, "isn't a review file"),
        ({"reviews/alarmdotcom/eu/../eu/some-one.yaml": b"x"}, "isn't a review file"),
        ({"Reviews/alarmdotcom/eu/some-one.yaml": good()}, "isn't a review file"),
        ({MINE: ("renamed", good())}, "renamed or copied"),
        ({MINE: ("copied", good())}, "renamed or copied"),
        ({MINE: ("added", b"../../../../etc/passwd", "120000")}, "ordinary file"),
        ({MINE: ("added", good(), "120000")}, "ordinary file"),
        ({MINE: ("added", good(), "160000")}, "ordinary file"),
        ({MINE: ("added", good(), "100755")}, "ordinary file"),
        ({MINE: b"x" * 70000}, "too big"),
        ({MINE: b"a: &a [x]\nb: *a"}, "anchors"),
        ({MINE: good(reviewer="other")}, "isn't the one in the file's name"),
        ({MINE: good(entry_version="0" * 16)}, "have changed since"),
        ({"reviews/nothing_here/main/some-one.yaml": good()}, "no such entry"),
        ({f"reviews/alarmdotcom/{r}/some-one.yaml": good() for r in ("eu", "gb")}, "isn't the one of its folder"),
        ({"reviews/privacy_data_map/main/some-one.yaml": b"[]"}, "isn't a review"),
        ({"reviews": ("added", good(), "160000")}, "isn't a review file"),
    ],
)  # fmt: skip
def test_what_does_not_pass(files: dict, expected: str) -> None:
    report, text = run(files)
    assert expected in everything(report)
    assert not rp.passed(report)
    assert "needs fixing" in text


def test_eleven_files_are_not_even_listed() -> None:
    hub = GitHub({f"reviews/ring{i}/main/some-one.yaml": good() for i in range(11)})
    report = rp.check(hub.event(), hub, pages())
    assert "more than 10 files" in everything(report)
    assert len(hub.asked) == 1


def test_a_link_in_place_of_a_folder() -> None:
    """reviews/alarmdotcom is a link: the listing shows the path, the tree shows what it is."""
    hub = GitHub({MINE: good()})
    top = next(t for t in hub.trees[HEAD]["tree"] if t["path"] == "reviews")
    folder = hub.trees[top["sha"]]["tree"][0]
    folder |= {"type": "blob", "mode": "120000"}
    assert "ordinary folders" in everything(rp.check(hub.event(), hub, pages()))


@pytest.mark.parametrize(
    ("more", "expected"),
    [
        ({"days": 3}, "at least 30 days old"),
        ({"days": 29}, "at least 30 days old"),
        ({"id": 8}, "a different account"),
        ({"type": "Bot"}, "person's own"),
        ({"login": "evil[bot]"}, "person's own"),
        ({"login": "a/../../repos"}, "person's own"),
    ],
)
def test_accounts(more: dict, expected: str) -> None:
    report, _ = run({MINE: good()}, **more)
    assert expected in everything(report)


def test_authors_and_the_maintainer() -> None:
    path = "reviews/alarmdotcom/eu/jabone.yaml"
    report, _ = run({path: good(login="jabone")}, login="JaBone")
    assert "Authors can't review" in everything(report)
    ours = {"reviews/privacy_data_map/main/molehome.yaml": good("privacy_data_map", "main", "molehome")}  # fmt: skip
    report, _ = run(ours, login="molehome", user_id=1)
    assert "its maintainer can't review it" in everything(report)
    # The same account after a change of name.
    renamed = {"reviews/privacy_data_map/main/newname.yaml": good("privacy_data_map", "main", "newname")}  # fmt: skip
    report, _ = run(renamed, login="newname", user_id=1)
    assert "its maintainer can't review it" in everything(report)


def test_deleting_your_own_review_is_fine_but_not_someone_elses() -> None:
    report, text = run({MINE: ("removed", None)})
    assert rp.passed(report)
    assert "withdraws the review" in text
    report, _ = run({"reviews/alarmdotcom/eu/other.yaml": ("removed", None)})
    assert "isn't your GitHub name" in everything(report)


def test_a_newer_push_stops_this_run() -> None:
    hub = GitHub({MINE: good()})
    hub.head = "b" * 40
    assert rp.check(hub.event(), hub, pages()) is None


def test_a_file_that_is_not_what_git_says_stops_the_run() -> None:
    hub = GitHub({MINE: good()})
    hub.blobs = dict.fromkeys(hub.blobs, b"something else")
    with pytest.raises(rp.ApiError):
        rp.check(hub.event(), hub, pages())


def test_nothing_hostile_reaches_the_comment() -> None:
    evil = "@everyone [x](https://evil.example) <img src=x> `#1` **b**\n# T"
    raw = yaml.safe_dump({evil: evil, "answers": {evil: {"verdict": evil}}}).encode()
    for files in ({MINE: raw}, {f"reviews/{evil}/x.yaml": raw}):
        _, text = run(files)
        assert "@" not in text and "evil" not in text and "<img" not in text
    # And if something did get into the report, it could only be plain text.
    report = {"sha": evil, "problems": [evil], "files": [{"path": evil, "problems": [evil], "removed": False,
        "counts": {"matches": 1, "differs": 0, "not_found": 0}, "places": {"unread": [evil]}}]}  # fmt: skip
    text = rp.render(report).replace(rp.MARKER, "").replace("<sub>", "")
    assert not re.search(r"[@<\[\]#]|://", text.replace("</sub>", ""))
    assert "\n# T" not in text


def test_an_unfinished_check_is_not_blamed_on_the_reviewer() -> None:
    assert "isn't your fault" in rp.render(None)
    assert not rp.passed(None)


# ---------------------------------------------------------------- pages


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.0.0.8", "169.254.169.254", "192.168.1.1", "100.64.0.1", "0.0.0.0", "224.0.0.1"],
)  # fmt: skip
def test_only_public_addresses(address: str, monkeypatch) -> None:
    def found(*addresses):
        return lambda *a, **k: [(2, 1, 6, "", (x, 443)) for x in addresses]

    monkeypatch.setattr(rp.socket, "getaddrinfo", found(address))
    with pytest.raises(rp.Unread):
        rp.public_address("vendor.example")
    monkeypatch.setattr(rp.socket, "getaddrinfo", found("93.184.216.34", address))
    with pytest.raises(rp.Unread):
        rp.public_address("vendor.example")
    monkeypatch.setattr(rp.socket, "getaddrinfo", found("93.184.216.34"))
    assert rp.public_address("vendor.example") == "93.184.216.34"


@pytest.mark.parametrize(
    "target",
    [
        "https://inside.example/",
        "http://vendor.example/",
        "https://vendor.example:8443/",
        "https://user:pw@vendor.example/",
        "file:///etc/passwd",
        "https://[bad/",
        "https://vendor.example:x/",
        "",
    ],
)
def test_redirects_that_are_not_followed(target: str) -> None:
    asked = []

    def resolve(host):
        if host == "inside.example":
            raise rp.Unread("not a public address")
        return "93.184.216.34"

    def send(url, address, deadline):
        asked.append(url)
        if url.endswith("robots.txt"):
            return 404, {}, b""
        return 302, {"location": target}, b""

    assert rp.Pages(send, resolve).text("https://vendor.example/privacy") is None
    assert all(u.startswith("https://vendor.example/") for u in asked)


def test_robots_txt_is_respected_on_every_host() -> None:
    def send(url, address, deadline):
        if url == "https://b.example/robots.txt":
            return 200, {}, b"User-agent: *\nDisallow: /legal"
        if url.endswith("robots.txt"):
            return 404, {}, b""
        if url.startswith("https://a.example"):
            return 301, {"location": "https://b.example/legal"}, b""
        raise AssertionError("asked for a page robots.txt keeps out")

    assert rp.Pages(send, lambda h: "x").text("https://a.example/") is None
    down = rp.Pages(lambda *a: (503, {}, b""), lambda h: "x")
    assert down.text("https://a.example/") is None


def test_pages_are_limited_and_read_once() -> None:
    asked = []

    def send(url, address, deadline):
        asked.append(url)
        return 404 if "robots" in url else 200, {"content-type": "text/plain"}, b"hi"

    some = rp.Pages(send, lambda h: "x")
    for i in range(20):
        some.text(f"https://a.example/{i}#part")
        some.text(f"https://a.example/{i}")
    assert len(asked) == rp.MAX_PAGES + 1


def test_only_pages_of_our_own_entry_are_opened() -> None:
    asked = []

    def send(url, address, deadline):
        asked.append(url)
        return 404, {}, b""

    raw = yaml.safe_load(good())
    raw["answers"]["regions"]["location"]["section"] = "https://evil.example/"
    run({MINE: yaml.safe_dump(raw).encode()}, rp.Pages(send, lambda h: "x"))
    assert set(asked) == {
        "https://m.alarm.com/robots.txt",
        "https://m.alarm.com/legal/eea-policy",
    }


def test_words_on_a_page() -> None:
    html = "<h1>A</h1><p>We <b>never</b> se<i>ll</i> it.<br>Ever</p><script>no()</script><style>x</style>"
    assert rp.page_text(html).split() == ["A", "We", "never", "sell", "it.", "Ever"]


# ---------------------------------------------------------------- comments and workflows


def test_one_comment_changed_not_repeated() -> None:
    calls = []
    theirs = {"id": 1, "user": {"login": "mallory"}, "body": rp.MARKER}
    ours = {"id": 2, "user": {"login": "github-actions[bot]"}, "body": rp.MARKER}

    def hub(existing):
        def call(path, method="GET", data=None):
            calls.append((method, path))
            return existing

        return call

    rp.upsert_comment(REPO, 5, rp.MARKER, "x", hub([theirs, ours]))
    assert calls[-1] == ("PATCH", f"/repos/{REPO}/issues/comments/2")
    rp.upsert_comment(REPO, 5, rp.MARKER, "x", hub([theirs]))
    assert calls[-1] == ("POST", f"/repos/{REPO}/issues/5/comments")


def test_the_workflow_never_touches_the_pull_requests_files() -> None:
    text = (ROOT / ".github" / "workflows" / "review-pr.yml").read_text()
    flow = yaml.safe_load(text)
    assert flow["permissions"] == {}
    assert flow["jobs"]["check"]["permissions"] == {"contents": "read", "pull-requests": "read"}  # fmt: skip
    assert flow["jobs"]["comment"]["permissions"] == {"contents": "read", "pull-requests": "write"}  # fmt: skip
    for job in flow["jobs"].values():
        for step in job["steps"]:
            assert "${{" not in step.get("run", "")
            if "checkout" in step.get("uses", ""):
                assert step["with"] == {"ref": "${{ github.sha }}", "persist-credentials": False}  # fmt: skip
            assert "uses" not in step or re.search(r"@[0-9a-f]{40}$", step["uses"])
    code = text.split("\non:")[1]
    assert not re.search(r"head\.(sha|ref|repo)|github\.head_ref|secrets\.", code)


def test_no_other_workflow_runs_with_our_rights_on_a_strangers_work() -> None:
    """GitHub's block on pull_request_target is lifted for the whole repository, not for one file."""
    found = set()
    for path in (ROOT / ".github" / "workflows").iterdir():
        if path.suffix not in {".yml", ".yaml"}:
            continue
        on = yaml.safe_load(path.read_text())[True]
        events = {on} if isinstance(on, str) else set(on)
        if "pull_request_target" in events:
            found.add(path.name)
    assert found == {"review-pr.yml"}


def test_the_workflow_after_a_merge() -> None:
    """The site trusts this file by name, so its name and trigger are part of the agreement."""
    path = ROOT / ".github" / "workflows" / "review-merged.yml"
    flow = yaml.safe_load(path.read_text())
    assert flow[True] == {"push": {"branches": ["main"], "paths": ["reviews/**"]}}
    assert flow["permissions"] == {}
    assert flow["jobs"]["send"]["permissions"] == {"contents": "read", "id-token": "write", "pull-requests": "write"}  # fmt: skip
    worker = (ROOT / "site" / "worker" / "index.js").read_text()
    assert "/.github/workflows/review-merged.yml@refs/heads/main" in worker


def test_limits_match_the_site() -> None:
    worker = (ROOT / "site" / "worker" / "index.js").read_text()
    assert f"MIN_ACCOUNT_AGE_DAYS = {rp.MIN_ACCOUNT_AGE_DAYS};" in worker
    assert f'OWN_DOMAIN = "{rp.OWN_DOMAIN}"' in worker
    assert f"MAX_COMMENT = {rf.MAX_COMMENT};" in worker


# ---------------------------------------------------------------- after the merge


def pull(login="Some-One", user_id=7, **changes) -> dict:
    return {
        "number": 5,
        "merged_at": "2026-12-30T10:00:00Z",
        "user": {"login": login, "id": user_id},
        "base": {"ref": "main", "repo": {"full_name": REPO}},
    } | changes


def after(tmp_path, monkeypatch, raw: bytes | None, pulls: list, answer: dict):
    """What handle() says and sends for one file."""
    monkeypatch.setattr(merged, "ROOT", tmp_path)
    file = tmp_path / MINE
    file.parent.mkdir(parents=True)
    if raw is not None:
        file.write_bytes(raw)
    sent = []

    def get(path):
        if "/commits?" in path:
            return [{"sha": HEAD}]
        if path.endswith("/pulls"):
            return pulls
        return {"id": 7, "created_at": "2020-01-01T00:00:00Z"}

    def post(payload):
        sent.append(payload)
        return 200, answer

    return merged.handle(MINE, REPO, HEAD, get, post), sent


def test_a_merged_review_is_sent(tmp_path, monkeypatch) -> None:
    (number, text), sent = after(
        tmp_path, monkeypatch, good(), [pull()], {"status": "held"}
    )
    assert number == 5
    assert "A person looks at it" in text and "server" not in text
    assert sent[0]["path"] == "alarmdotcom/eu/some-one.yaml"
    assert sent[0]["user_id"] == 7
    assert sent[0]["answers"]["regions"] == "no"
    assert sent[0]["answers"]["recipients"] == "yes"
    assert sent[0]["servers"]["verdict"] == "doesnt_fit"
    assert sent[0]["comment"] == "regions: It says something else."


@pytest.mark.parametrize(
    "pulls",
    [
        [],
        [pull(login="mallory")],
        [pull(merged_at=None)],
        [pull(base={"ref": "main", "repo": {"full_name": "mallory/fork"}})],
        [pull(base={"ref": "other", "repo": {"full_name": REPO}})],
    ],
)
def test_a_review_from_anywhere_else_is_not_sent(tmp_path, monkeypatch, pulls) -> None:
    (_, text), sent = after(tmp_path, monkeypatch, good(), pulls, {})
    assert not sent
    assert "couldn't be counted" in text


@pytest.mark.parametrize(
    ("pulls", "by_maintainer"),
    [([pull()], False), ([pull(login="molehome")], True), ([], True)],
)
def test_a_deleted_file_withdraws(tmp_path, monkeypatch, pulls, by_maintainer) -> None:
    _, sent = after(tmp_path, monkeypatch, None, pulls, {"status": "withdrawn"})
    assert sent == [
        {
            "action": "withdraw",
            "path": "alarmdotcom/eu/some-one.yaml",
            "by_maintainer": by_maintainer,
        }
    ]


def test_an_old_or_linked_file_is_not_sent(tmp_path, monkeypatch) -> None:
    _, sent = after(tmp_path, monkeypatch, good(entry_version="0" * 16), [pull()], {})
    assert not sent
    file = tmp_path / MINE
    file.unlink()
    file.symlink_to("/etc/passwd")
    _, text = merged.handle(
        MINE, REPO, HEAD, lambda p: [{"sha": HEAD}] if "?" in p else [pull()], None
    )
    assert "a link" in text


def test_waits_for_the_site_to_catch_up() -> None:
    answers = iter([{"status": "stale"}, {"status": "stale"}, {"status": "counted"}])
    waits = []
    got = merged.send({}, lambda p: (200, next(answers)), waits.append)
    assert got == {"status": "counted"}
    assert len(waits) == 2
    with pytest.raises(RuntimeError):
        merged.send({}, lambda p: (200, {"status": "stale"}), lambda s: None)
    with pytest.raises(RuntimeError):
        merged.send({}, lambda p: (401, {}))


def test_what_a_push_changed(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(merged, "ROOT", tmp_path)
    merged.git("init", "-q", "-b", "main")

    def commit(message: str) -> str:
        merged.git("add", "-A")
        merged.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", message)  # fmt: skip
        return merged.git("rev-parse", "HEAD").strip()

    file = tmp_path / MINE
    file.parent.mkdir(parents=True)
    file.write_text("a")
    (tmp_path / "reviews" / "README.md").write_text("a")
    first = commit("one")
    file.rename(file.with_name("other.yaml"))
    (tmp_path / "reviews" / "README.md").write_text("b")
    second = commit("two")
    # A rename is one gone and one added, and other files are left out.
    assert merged.changed(first, second) == ["reviews/alarmdotcom/eu/other.yaml", MINE]
    for bad in ("0" * 40, "--output=/tmp/x", "main"):
        with pytest.raises(SystemExit):
            merged.changed(bad, second)
