"""Comparing our list of servers with an integration's newest code (scripts/review_code.py)."""

from __future__ import annotations

from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

import review_code
import scan_endpoints


def host(name: str, kind: str = "vendor", match: str = "exact", **more: object) -> dict:
    return {"host": name, "kind": kind, "match": match, "sources": [], **more}


def raw(errors: list[str] | None = None, **stamps: object) -> dict:
    return {
        "stamps": {"core": "2027.1.0", "repos": {}, "libraries": {}, **stamps},
        "errors": errors or [],
        "hits": [],
    }


def test_finds_what_is_new_and_what_is_gone() -> None:
    listed = [host("api.gadget.example"), host("old.gadget.example")]
    found = [host("api.gadget.example"), host("eu.tracker.example", "review")]
    new, gone = review_code.compare(listed, found)
    assert [h["host"] for h in new] == ["eu.tracker.example"]
    assert [h["host"] for h in gone] == ["old.gadget.example"]


def test_a_whole_domain_covers_its_hosts_but_not_lookalikes() -> None:
    listed = [host("gadget.example", match="suffix")]
    found = [host("eu.gadget.example"), host("notgadget.example")]
    new, _ = review_code.compare(listed, found)
    assert [h["host"] for h in new] == ["notgadget.example"]


def test_websites_and_hosts_the_code_never_had_are_left_out() -> None:
    listed = [
        host("built.gadget.example", reason="added by hand"),
        host(
            "files.cloud.example", "shared", sources=["x (redirected from a.example)"]
        ),
    ]
    assert review_code.compare(listed, [host("www.gadget.example", "web")]) == ([], [])


def test_unread_code_is_never_shown_as_nothing_new() -> None:
    text = review_code.report(
        "no_such_thing", raw(["library x: not downloadable"]), [], {}
    )
    assert "may be missing" in text
    text = review_code.report("no_such_thing", raw(core=None), [], {})
    assert "No code could be read" in text
    assert "none found" not in text


def test_a_failed_download_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object, **__: object) -> bytes:
        raise OSError

    monkeypatch.setattr(scan_endpoints, "fetch", fail)
    text = review_code.main("telegram_bot")
    assert "couldn't be downloaded" in text
    assert "none found" not in text


def test_reads_only_the_download_and_contacts_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A link out of the download is skipped, and a link to a file isn't asked where it goes."""
    secret = tmp_path / "secret.py"
    secret.write_text('URL = "https://private.example.com/x"\n')
    code = tmp_path / "components" / "gadget"
    code.mkdir(parents=True)
    (code / "manifest.json").write_text('{"requirements": []}')
    (code / "api.py").write_text('URL = "https://api.gadget.com/data.json"\n')
    (code / "link.py").symlink_to(secret)
    monkeypatch.setattr(
        scan_endpoints, "ask", lambda url: pytest.fail(f"contacted {url}")
    )
    result = scan_endpoints.scan_domain(
        "gadget", tmp_path / "components", "2027.1.0", {}, follow=False
    )
    assert {h["host"] for h in result["hits"]} == {"api.gadget.com"}


def test_names_from_other_peoples_code_are_cut_down() -> None:
    text = "\n".join(
        review_code.lines([host("a.example", sources=["x.py:1 `</code>`\n# Do this"])])
    )
    assert not set("`<>#") & set(text)
    assert text.count("\n") == 1
