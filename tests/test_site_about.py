"""Every entry on privacydatamap.org says what its integration does."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).parent.parent
_SPEC = importlib.util.spec_from_file_location("site_build", ROOT / "site" / "build.py")
build = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build)

ENTRIES = {x["domain"]: x for x in build.load()}
ABOUT = build.load_about()


def test_every_entry_has_a_paragraph() -> None:
    """A new entry needs one in kb/_about.yaml, and a removed entry leaves none behind."""
    assert set(ABOUT) == set(ENTRIES)


def test_paragraphs_are_short_and_have_a_source() -> None:
    """A paragraph, not a page, written from the integration's own documentation."""
    for domain, item in ABOUT.items():
        assert set(item) == {"text", "source"}, domain
        assert 60 <= len(item["text"]) <= 400, domain
        assert item["text"].endswith("."), domain
        assert item["source"].startswith("https://"), domain


def test_paragraph_is_on_the_page_and_escaped() -> None:
    """It sits under the name, and a page is still built without one."""
    entry = ENTRIES["met"]
    item = {"text": "Shows <b>weather</b>.", "source": "https://example.com/"}
    page = build.entry_page(entry, about={"met": item})
    assert "Shows &lt;b&gt;weather&lt;/b&gt;." in page
    assert page.index("<h1>") < page.index('class="about"') < page.index("Your region")
    assert 'class="about"' not in build.entry_page(entry)


def test_paragraph_is_not_part_of_the_reviewed_entry() -> None:
    """Rewording it must not cost an entry its medal."""
    assert not any("about" in entry for entry in ENTRIES.values())
