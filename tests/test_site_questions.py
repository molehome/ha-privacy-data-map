"""The fixed questions on privacydatamap.org: what is shown, asked and counted."""

import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).parents[1]
FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build = _load("site_build", ROOT / "site" / "build.py")
build_kb = _load("build_kb", ROOT / "scripts" / "build_kb.py")
before = _load("site_before", FIXTURES / "site_build_before_questions.py")

ENTRIES = build.load()
OLD = {
    "domain": "old",
    "name": "Old",
    "vendor": "Vendor",
    "status": "draft",
    "last_checked": "2026-12-20",
    "checked_by": "Claude (AI draft)",
    "scope": ["GB"],
    "policies": [{"title": "Policy", "url": "https://v.example/", "version": "1"}],
    "stated_data": {"statement": "Readings.", "source": "https://v.example/"},
    "training": {"statement": "Not used.", "source": "https://v.example/"},
    "user_controls": [{"statement": "Delete history.", "source": "https://v.example/"}],
    "by_region": {
        "US": {
            "policies": [{"title": "US", "url": "https://v.example/", "version": "1"}]
        }
    },
}


@pytest.fixture
def asked(monkeypatch) -> dict:
    """The invented entry that has been asked the questions, with its evidence."""
    monkeypatch.setattr(build, "KB", FIXTURES / "kb")
    [entry] = build.load()
    return entry


def test_the_invented_entry_is_a_valid_one() -> None:
    """All but its US policy, which leaves the questions out on purpose."""
    entry = yaml.safe_load((FIXTURES / "kb" / "asked.yaml").read_text())
    assert build_kb.question_problems(entry) == ["US: has no answers"]


def test_entries_not_asked_yet_keep_their_reviews() -> None:
    """Same version and same statements as the site before the questions gave them."""
    entries = [e for e in ENTRIES if "answers" not in e]
    plain = [{k: v for k, v in e.items() if k[0] != "_"} for e in entries]
    for entry in [*plain, OLD, {**OLD, "scope": ["global"]}]:
        if any("answers" in b for b in (entry.get("by_region") or {}).values()):
            continue
        new, old = build.views(entry), before.views(entry)
        for key in ("key", "hash", "statements"):
            assert [v[key] for v in new] == [v[key] for v in old], entry["domain"]


def test_statements_follow_the_questions(asked) -> None:
    """Every question, in order, in its words. What wasn't checked isn't reviewed."""
    ids = [s["id"] for s in asked["_statements"]]
    order = [q["field"] for q in build.QUESTIONS] + ["user_controls"]
    fields = [i if i.startswith("answers.") else i.split(".")[0] for i in ids]
    assert fields == sorted(fields, key=order.index)
    assert set(order) - set(fields) == {"answers.complain"}
    assert {"controllers.0", "retention.0", "retention.1", "user_controls.0"} <= {*ids}
    said = {s["id"]: s for s in asked["_statements"]}
    assert said["answers.sold"]["label"] == "Is your data sold?"
    assert said["answers.sold"]["text"] == "No. It says it doesn't sell personal data."
    assert said["answers.advertising"]["text"].startswith("Only in some cases. ")
    assert said["answers.automated_decisions"]["text"] == "Not stated in the policy."
    assert said["answers.automated_decisions"]["silent"]
    assert not said["answers.access"]["silent"]


def test_a_region_never_shows_anothers_answers(asked) -> None:
    us = asked["_views"][1]
    assert us["key"] == "asked@us"
    assert "answers" not in us["data"]
    page = build.view_panel(asked, us)
    assert "sell personal data" not in page
    asking = page.split('<h3 class="group">Your rights</h3>')[1].split("</dl>")[0]
    assert "<dt>Not yet asked</dt>" in asking
    assert "Can you delete it?" in asking
    # A worldwide policy is everyone's, as before.
    entry = yaml.safe_load((FIXTURES / "kb" / "asked.yaml").read_text())
    entry["scope"] = ["global"]
    assert "answers" in build.views(entry)[1]["data"]


def test_the_older_ai_field_is_under_its_question() -> None:
    ai = next(g for g in build.sections(OLD) if g["group"] == "AI")
    assert [s["text"] for s in ai["questions"][0]["statements"]] == ["Not used."]
    assert build.sections(OLD)[-1]["group"] == "Your controls"


def test_a_source_opens_at_its_passage(asked) -> None:
    main = asked["_views"][0]
    where = {s["id"]: build.place(main, s) for s in build.every_statement(main["data"])}
    url, says = where["answers.sold"]
    assert url == (
        "https://lumenfold.example/privacy#:~:text=We%20do%20not%20sell,to%20third%2Dparty%20buyers"
    )
    assert says == "Opens at: Sharing"
    assert where["retention.1"] == (
        "https://lumenfold.example/retention.pdf",
        "Look under: Usage",
    )
    # Nothing to point at.
    for sid in ("transfers", "answers.object_or_limit", "answers.ai_opt_out"):
        assert where[sid] == ("https://lumenfold.example/privacy", "")
    page = build.entry_page(asked)
    assert "Opens at: Your rights" in page
    assert "never%20be%20linked" not in page


def test_inherited_statements_open_in_the_worldwide_policy(asked) -> None:
    entry = {k: v for k, v in asked.items() if k[0] != "_"} | {"scope": ["global"]}
    entry["_views"] = build.views(entry)
    build.add_evidence(entry)
    places = entry["_views"][1]["evidence"]
    assert places["recipients"]["section"] == "Sharing"
    assert "controllers.0" not in places  # it has its own


def test_entry_page(asked) -> None:
    page = build.entry_page(asked)
    assert "AI checked 30 December 2026" in page
    assert "It doesn't mean you lack the right" in page.replace("&#x27;", "'")
    assert '<strong class="ans">Couldn&#x27;t check</strong>' in page
    for group in dict.fromkeys(q["group"] for q in build.QUESTIONS):
        assert f">{group}</h3>" in page
    assert ">Product settings</h3>" in page


def test_review_page_asks_one_thing_at_a_time(asked) -> None:
    main = asked["_views"][0]
    page = build.review_page(asked, main)
    shown = re.findall(r'<fieldset class="check" data-statement="([^"]+)"', page)
    assert shown == [s["id"] for s in main["statements"]]
    assert "answers.complain" not in shown
    assert "about complaints didn" in page  # but it is mentioned
    quiet = page.split('data-statement="answers.object_or_limit"')[1]
    assert "Yes, the page doesn&#x27;t say" in quiet.split("</fieldset>")[0]
    follows = page.split('data-statement="answers.ai_opt_out"')[1].split("</fieldset>")
    assert 'value="missing"' not in follows[0]
    # Every group of radio buttons has its own name.
    names = set(re.findall(r'name="(s:[^"]+)"', page))
    assert names == {f"s:{i}" for i in shown}


def test_every_quote_fits_in_one_review(asked) -> None:
    """Disputing everything at full length is still under the Worker's limit."""
    worker = (ROOT / "site/worker/index.js").read_text()
    limit = int(re.search(r"^const MAX_BODY = (\d+) \* 1024;", worker, re.M)[1]) * 1024
    count = max(len(asked["_statements"]), 30)
    assert limit > count * (build.MAX_QUOTE + 80) + build.MAX_COMMENT + 4096


def test_the_most_used_come_first() -> None:
    entries = ENTRIES
    installs = json.loads((ROOT / "site/data/integrations.json").read_text())
    page = build.kb_index(entries, {}, installs)
    table = page.split("<tbody>")[1]
    rows = re.findall(r'data-domain="([^"]+)".*?class="used">([^<]+)<', table, re.S)
    assert len(rows) == len(entries)
    figures = [int(n.replace(",", "")) for _, n in rows if n != "no figure"]
    assert figures == sorted(figures, reverse=True)
    last = rows[len(figures) :]
    assert last and all(n == "no figure" for _, n in last)
    names = {x["domain"]: x["name"].lower() for x in entries}
    assert [names[d] for d, _ in last] == sorted(names[d] for d, _ in last)
    houses = re.findall(r'data-house="([^" ]+)', page)
    assert houses == [d for d, _ in rows[:20]]
    assert "a ranking, not a total" in page


def test_evidence_in_the_knowledge_base_is_in_order() -> None:
    asked = {x["domain"] for x in ENTRIES if "answers" in x}
    for domain in asked | {p.stem for p in (ROOT / "kb/evidence").glob("*.yaml")}:
        assert build.evidence.problems(domain) == []


def test_builds_as_cloudflare_builds_it(tmp_path) -> None:
    """From inside site/, with PyYAML and nothing else."""
    for name in ("kb", "site", "scripts"):
        shutil.copytree(
            ROOT / name,
            tmp_path / name,
            ignore=shutil.ignore_patterns("node_modules", "dist"),
        )
    code = (
        "import sys, runpy\n"
        "class Only:\n"
        "    def find_spec(self, name, *_):\n"
        "        if name.split('.')[0] in {'jsonschema', 'homeassistant', 'requests'}:\n"
        "            raise ImportError(name)\n"
        "sys.meta_path.insert(0, Only())\n"
        "runpy.run_path('build.py', run_name='__main__')\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path / "site",
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "site/dist/kb/index.html").exists()


def test_nobody_is_asked_to_review_an_unread_page() -> None:
    """A page that couldn't be read is shown as "Couldn't check", and isn't a statement."""
    entries = build.load()
    for entry in entries:
        for view in entry["_views"]:
            for s in view["statements"]:
                assert "couldn't be" not in s["text"], (entry["domain"], s["id"])
