"""The list of policy pages, and noticing when one changes (scripts/policy_pages.py). Opens nothing."""

from __future__ import annotations

from pathlib import Path
import re
import sys

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

import policy_pages as pp

URL = "https://gadget.example/privacy"
TEXT = (
    "Last updated: 3 April 2026. "
    + "We share your account details with our partners in several other countries. "
    + "We keep your recordings for as long as you have an account with us. "
    + " ".join(
        f"Sentence number {n} says something else about how the gadget works at home."
        for n in range(30)
    )
)


class Fake:
    def __init__(self, text: str | None, why: str = URL) -> None:
        self.answer = (text, why)

    def text(self, url: str) -> tuple[str | None, str]:
        return self.answer


@pytest.fixture
def one_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    page = {"way": "download", "varies": "no"}
    use = pp.Use(
        "gadget",
        "recipients",
        {"from": "We share your account details", "to": "several other countries"},
    )
    monkeypatch.setattr(pp, "SAVED", tmp_path / "pages.json")
    monkeypatch.setattr(pp, "listing", lambda: {URL: page})
    monkeypatch.setattr(pp, "cited", lambda: {URL: [use]})
    return page


def go(command: str, text: str | None, why: str = URL, where: str = "US") -> int:
    return pp.run(command, [], where, Fake(text, why))


def test_the_list_has_every_page_we_cite_and_no_other() -> None:
    assert pp.list_problems(pp.listing(), pp.cited()) == []


def test_saved_pages_hold_no_text() -> None:
    for url, page in pp.before().items():
        assert url in pp.listing()
        assert set(page) <= {"checked", "date", "from", "sentences", "words", "ends_at"}
        assert re.fullmatch(r"([0-9a-f]{6})*", page["sentences"])
        assert len(page["date"]) <= 30


def test_the_same_page_is_the_same(
    one_page: dict, capsys: pytest.CaptureFixture
) -> None:
    assert go("save", TEXT) == 0
    capsys.readouterr()
    assert go("check", TEXT) == 0
    assert "1 the same" in capsys.readouterr().out


def test_notices_what_was_added_though_every_passage_is_there(
    one_page: dict, capsys: pytest.CaptureFixture
) -> None:
    go("save", TEXT)
    added = TEXT + " We now estimate how old you are with a scan of your face."
    assert go("check", added) == 1
    out = capsys.readouterr().out
    assert "1 sentences new or changed, 0 gone" in out
    assert "scan of your face" in out
    assert "scan of your face" not in pp.SAVED.read_text()


def test_notices_a_new_date_and_a_lost_passage(
    one_page: dict, capsys: pytest.CaptureFixture
) -> None:
    go("save", TEXT)
    other = TEXT.replace("3 April 2026", "1 May 2027").replace(
        "We share your account details", "We may pass on details"
    )
    assert go("check", other) == 1
    out = capsys.readouterr().out
    assert "the date was 3 April 2026, now 1 May 2027" in out
    assert "passage gone: gadget: recipients" in out


def test_a_page_without_our_passage_cant_be_saved(one_page: dict) -> None:
    go("save", TEXT)
    kept = pp.SAVED.read_text()
    assert (
        go("save", TEXT.replace("We share your account", "We sell your account")) == 1
    )
    assert pp.SAVED.read_text() == kept


def test_numbers_that_change_on_every_visit_are_ignored(one_page: dict) -> None:
    line = " This help page has the number {} in its menu for no reason at all."
    go("save", TEXT + line.format(15476679606838338618))
    assert go("check", TEXT + line.format(10293201907335867989)) == 0
    assert go("check", TEXT + line.format(18)) == 1


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"way": "person", "why": "x"}, (TEXT, "doesn't allow automated readers")),
        ({"from": "GB", "varies": "visitor"}, (TEXT, "opened from GB")),
        ({}, (None, "robots.txt doesn't allow it")),
    ],
)
def test_an_unopened_page_is_named_and_never_the_same(
    one_page: dict,
    capsys: pytest.CaptureFixture,
    change: dict,
    said: tuple[str | None, str],
) -> None:
    one_page.update(change)
    text, why = said
    go("check", text, why)
    out = capsys.readouterr().out
    assert URL in out and why in out and "1 not opened" in out
    assert "the same" not in out


def test_another_countrys_policy_isnt_looked_for_here(
    one_page: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    here = pp.Use("gadget", "recipients", {"from": "We share your account details"})
    there = pp.Use(
        "gadget@gb", "answers.complain", {"from": "You can complain to the regulator"}
    )
    monkeypatch.setattr(pp, "cited", lambda: {URL: [here, there]})
    assert go("save", TEXT) == 1
    one_page["policies"] = ["gadget"]
    assert go("save", TEXT) == 0


def test_chinese_is_found_whatever_the_tags_do() -> None:
    passage = {"from": "您的网络日志信息", "to": "不得少于六个月"}
    assert pp.there("您的网络日志 信息保存时间不得少于六个月", passage)
    assert not pp.there("您的信息", passage)


def test_a_page_with_almost_no_text_wasnt_read() -> None:
    class Pages:
        def _page(self, url: str) -> str:
            return "Please turn on JavaScript"

    text, why = pp.Reader(Pages()).text(URL)
    assert text is None
    assert "needs a browser" in why
