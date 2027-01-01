"""Review files (scripts/review_file.py), including ones made to do harm."""

from __future__ import annotations

from datetime import date
import importlib.util
from pathlib import Path
import sys
import time

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "review_file", ROOT / "scripts" / "review_file.py"
)
rf = importlib.util.module_from_spec(_SPEC)
sys.modules["review_file"] = rf
_SPEC.loader.exec_module(rf)

PATH = "reviews/alarmdotcom/eu/some-one.yaml"
TODAY = date(2026, 12, 30)


def review(**changes) -> dict:
    """A complete review of a real entry."""
    out = rf.skeleton(rf.entry("alarmdotcom", "eu"), "Some-One")
    out |= {
        "reviewed": "2026-12-30",
        "tool": "by hand",
        "confirmed_by_person": True,
        "not_author": True,
        "servers": {"verdict": "fits"},
    }
    out["answers"] = {k: {"verdict": "matches"} for k in out["answers"]}
    return out | changes


def problems(data: object, path: str = PATH) -> list[str]:
    raw = data if isinstance(data, bytes) else yaml.safe_dump(data).encode()
    return rf.check(raw, path, TODAY).problems


def test_a_complete_review_is_in_order() -> None:
    done = review()
    done["answers"]["recipients"] = {
        "verdict": "differs",
        "note": "It names one more: an analytics company 👩‍💻.",
        "location": {"section": "Sharing", "from": "We share it", "to": "with others"},
    }
    result = rf.check(yaml.safe_dump(done).encode(), PATH, TODAY)
    assert (result.problems, result.stale) == ([], False)
    assert rf.comment_of(result.review).startswith("recipients: It names one more")


def test_a_new_file_is_never_ready_to_send(tmp_path: Path) -> None:
    """Nothing is confirmed for the reviewer."""
    raw = yaml.safe_dump(rf.skeleton(rf.entry("alarmdotcom", "eu"), "x")).encode()
    found = " ".join(problems(raw, "reviews/alarmdotcom/eu/x.yaml"))
    assert "confirmed_by_person has to be true" in found
    assert "not_author has to be true" in found
    assert "answers / verdict" in found
    assert "servers / verdict" in found


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"reviewer": "other"}, "isn't the one in the file's name"),
        ({"region": "gb"}, "isn't the one of its folder"),
        ({"reviewed": "2027-02-01"}, "in the future"),
        ({"reviewed": "2026-02-31"}, "isn't a real date"),
        ({"confirmed_by_person": False}, "has to be true"),
        ({"confirmed_by_person": "true"}, "has to be true"),
        ({"not_author": False}, "has to be true"),
        ({"extra": 1}, "doesn't belong"),
        (
            {"answers": {"regions": {"verdict": "matches"}}},
            "Not answered: controllers.0",
        ),
        ({"servers_version": "0" * 16}, "list of servers has changed"),
        ({"servers": {"verdict": "maybe"}}, "isn't one of the choices"),
        ({"tool": "a\nb"}, "one line"),
        ({"tool": "a\u202eb"}, "hidden direction marks"),
    ],
)
def test_what_is_refused(changes: dict, expected: str) -> None:
    assert expected in " ".join(problems(review(**changes)))


def test_limits_on_text() -> None:
    done = review()
    done["answers"]["regions"]["note"] = "x" * 1001
    assert "over the limit of 1000" in " ".join(problems(done))
    done = review()
    for item in done["answers"].values():
        item["note"] = "x" * 900
    assert "over 5000 characters together" in " ".join(problems(done))
    done = review()
    place = {"from": "one two three four five six seven eight"}
    done["answers"]["regions"]["location"] = place
    assert not problems(done)
    place["to"] = place["from"] + " nine"
    assert "more than 8 words" in " ".join(problems(done))


def test_older_versions_are_said_to_be_old() -> None:
    result = rf.check(
        yaml.safe_dump(review(entry_version="0" * 16)).encode(), PATH, TODAY
    )
    assert result.stale
    assert not result.problems


def test_not_stated_cannot_be_not_found() -> None:
    """Finding nothing agrees with "Not stated", as on the website."""
    e = rf.entry("alarmdotcom", "eu")
    silent = [{**e.statements[0], "silent": True}, *e.statements[1:]]
    done = review()
    done["answers"]["controllers.0"]["verdict"] = "not_found"
    assert "that matches" in " ".join(rf._answers(done, e._replace(statements=silent)))


def test_no_servers_means_cant_tell() -> None:
    e = rf.entry("alarmdotcom", "eu")._replace(servers=[])
    assert "cant_tell" in " ".join(rf._answers(review(), e))
    assert not rf._answers(review(servers={"verdict": "cant_tell"}), e)


@pytest.mark.parametrize(
    "path",
    [
        "reviews/../kb/alarmdotcom.yaml",
        "reviews/alarmdotcom/eu/../../../x.yaml",
        "reviews/alarmdotcom/eu/some-one.yaml\n",
        "reviews/alarmdotcom/eu/Some-One.yaml",
        "reviews/alarmdotcom/mars/some-one.yaml",
        "reviews/_about/main/some-one.yaml",
        "/reviews/alarmdotcom/eu/some-one.yaml",
        "kb/alarmdotcom/eu/some-one.yaml",
        "reviews/alarmdotcom/eu/some-one.yml",
        "reviews/alarmdotcom/eu/-x.yaml",
    ],
)
def test_paths_that_are_not_reviews(path: str) -> None:
    assert "isn't at reviews/" in problems(review(), path)[0]
    assert rf.entry("../kb/ring") is None
    assert rf.entry("_about") is None


BOMB = "a: &a [x,x,x,x,x,x,x,x,x]\n" + "".join(
    f"{c}: &{c} [{','.join(['*' + p] * 9)}]\n"
    for p, c in zip("abcdefgh", "bcdefghi", strict=True)
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (BOMB.encode(), "anchors"),
        (b"a: !!python/object/apply:os.system ['id']", "tags"),
        (b"a: !!str x", "tags"),
        (b"[" * 60000, "nested too deeply"),
        (b"- " * 30000, "nested too deeply"),
        (b"x" * (rf.MAX_BYTES + 1), "too big"),
        (b"a: 1\na: 2", "valid YAML"),
        (b"{[a]: b}", "valid YAML"),
        (b"\xff\xfe\x00", "valid YAML"),
        (b"a: \x00", "valid YAML"),
        (b"--- a\n--- b", "one plain YAML document"),
        (b"%YAML 1.1\n---\na: b", "one plain YAML document"),
        (b"", "isn't a review"),
        (b"- a", "isn't a review"),
        (b"../../../etc/passwd", "isn't a review"),
        (b"a: b: c", "valid YAML"),
    ],
)
def test_hostile_files(raw: bytes, expected: str) -> None:
    start = time.monotonic()
    assert expected in problems(raw)[0]
    assert time.monotonic() - start < 5


def test_names_that_look_like_other_things_stay_text() -> None:
    """123, no, on and 2026-12-30 are all names or text here."""
    data, problem = rf.parse(b"a: 123\nb: no\nc: 2026-12-30\nd: true\ne: null\nf: 0x1F")
    assert problem is None
    assert data == {
        "a": "123", "b": "no", "c": "2026-12-30", "d": True, "e": None, "f": "0x1F",
    }  # fmt: skip


def test_messages_repeat_nothing_from_the_file() -> None:
    """They are posted on pull requests."""
    evil = "@everyone [x](https://evil.example) <img src=x>"
    done = review(tool=evil * 9, region=evil, reviewer=evil, **{evil: evil})
    done["answers"][evil] = {"verdict": evil, evil: evil}
    done["servers"] = {"verdict": evil, "note": 7}
    found = " ".join(problems(done))
    assert found
    assert "evil" not in found and "@" not in found and "<" not in found


def test_links_are_not_followed(tmp_path: Path) -> None:
    real = tmp_path / "reviews" / "alarmdotcom" / "eu" / "some-one.yaml"
    real.parent.mkdir(parents=True)
    real.write_text(yaml.safe_dump(review()))
    assert not rf.check_file(real).problems
    link = tmp_path / "reviews" / "alarmdotcom" / "gb"
    link.symlink_to(real.parent)
    assert "a link" in rf.check_file(link / "some-one.yaml").problems[0]
    other = real.with_name("else.yaml")
    other.symlink_to(real)
    assert "a link" in rf.check_file(other).problems[0]


def test_check_finds_strays_and_allows_old_reviews(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    folder = tmp_path / "reviews"
    monkeypatch.setattr(rf, "all_files", lambda: sorted(folder.rglob("*.yaml")))
    old = folder / "alarmdotcom" / "eu" / "some-one.yaml"
    old.parent.mkdir(parents=True)
    old.write_text(yaml.safe_dump(review(entry_version="0" * 16)))
    monkeypatch.setattr(sys, "argv", ["x", "check"])
    assert rf.main() == 0
    assert "1 of an older version" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["x", "check", str(old)])
    assert rf.main() == 1
    (folder / "stray.yaml").write_text("a: b")
    monkeypatch.setattr(sys, "argv", ["x", "check"])
    assert rf.main() == 1


def test_new_writes_once_and_starts_again_when_old(tmp_path: Path, monkeypatch) -> None:
    args = ["x", "new", "alarmdotcom", "EU", "--login", "Some-One", "--write"]
    monkeypatch.setattr(sys, "argv", [*args, "--into", str(tmp_path)])
    assert rf.main() == 0
    made = tmp_path / PATH
    assert made.exists()
    with pytest.raises(SystemExit, match="already there"):
        rf.main()
    made.write_text(yaml.safe_dump(review(entry_version="0" * 16)))
    assert rf.main() == 0
    assert "verdict: null" in made.read_text()


def test_regions_people_name() -> None:
    assert rf.find_region("alarmdotcom", "UK") == "gb"
    assert rf.find_region("alarmdotcom", "us") == "main"  # its scope
    assert rf.find_region("privacy_data_map", "eu") == "main"  # worldwide
    assert rf.find_region("alarmdotcom", "mars") is None
    assert rf.find_region("nothing_here", "eu") is None


def test_show_has_every_statement_and_server() -> None:
    e = rf.entry("alarmdotcom", "eu")
    text = rf.show(e)
    assert all(f"[{s['id']}]" in text for s in e.statements)
    assert "www.alarm.com (vendor, exact)" in text
    assert "const.py:17" in text
    assert "telus" not in text  # optional, so not asked about


def test_server_version_ignores_line_numbers(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "endpoints").mkdir()
    monkeypatch.setattr(rf, "KB", tmp_path)
    file = tmp_path / "endpoints" / "x.yaml"

    def version(host="a.example", kind="vendor", line=1) -> str:
        one = {"host": host, "match": "exact", "kind": kind, "region": None}
        file.write_text(yaml.safe_dump({"hosts": [{**one, "sources": [f"f:{line}"]}]}))
        return rf.servers("x")[1]

    assert version() == version(line=9) != version(host="b.example")
    assert version(kind="web") == rf.servers("nothing")[1]


@pytest.mark.parametrize(
    ("checked_by", "login", "expected"),
    [
        ("Claude (AI draft), from a submission by jabone", "JaBone", True),
        ("Claude (AI draft), from a submission by jabone", "bone", False),
        ("@someone", "someone", True),
        ("Claude (AI draft)", "claude", False),
        ("Claude (AI draft)", "draft", False),
    ],
)
def test_who_wrote_an_entry(checked_by: str, login: str, expected: bool) -> None:
    assert rf.is_author(checked_by, login) is expected


def test_every_review_here_is_in_order() -> None:
    for path in rf.all_files():
        assert not rf.check_file(path).problems, path


def test_reviewers_are_sent_to_the_prompt_first() -> None:
    """CLAUDE.md tells the maintainer's Claude to push to main. A reviewer's must never get that far."""
    for name in ("CLAUDE.md", "AGENTS.md"):
        text = (ROOT / name).read_text()
        first = text.split("\n## ")[1]
        assert first.startswith("Are you here to review an entry?"), name
        assert "reviews/PROMPT.md) and nothing below" in first, name


def test_show_says_which_policy_was_read() -> None:
    """One address can show another policy in each country, so a reviewer compares these first."""
    e = rf.entry("telegram_bot", "gb")
    text = rf.show(e)
    for policy in e.policies:
        for part in ("title", "version", "url"):
            assert policy[part] in text
    assert text.index(e.policies[0]["version"]) < text.index("[controllers.0]")
