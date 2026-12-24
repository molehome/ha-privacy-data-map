"""The medal refresh commits what the site sends, so it checks it first."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "update_medals", Path(__file__).parents[1] / "scripts" / "update_medals.py"
)
update_medals = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(update_medals)


def test_known_medals_pass() -> None:
    update_medals.check({"hive": {"medal": "gold"}, "ring@us": {"medal": "none"}})


@pytest.mark.parametrize(
    "data",
    [
        {"hive": {"medal": "platinum"}},
        {"hive": {"medal": "<b>gold</b>"}},
        {"hive": {}},
        {"hive": "gold"},
        {"../hive": {"medal": "gold"}},
        {"hive\n": {"medal": "gold"}},
    ],
)
def test_anything_else_stops_the_refresh(data: dict) -> None:
    with pytest.raises(SystemExit):
        update_medals.check(data)


def test_bundle_is_what_the_full_build_writes() -> None:
    """The job that commits installs nothing, so it can't run the full build."""
    root = Path(__file__).parents[1]
    spec = importlib.util.spec_from_file_location(
        "build_kb", root / "scripts" / "build_kb.py"
    )
    build_kb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build_kb)
    text = update_medals.BUNDLE.read_text()
    snapshot = {
        "as_of": "2027-01-04",
        "source": "x",
        "entries": {"hive": {"medal": "gold"}},
    }
    whole = build_kb.render(json.loads(text)["entries"], snapshot)
    assert update_medals.bundle(text, snapshot) == whole
    workflow = (root / ".github" / "workflows" / "refresh-medals.yml").read_text()
    assert "pip install" not in workflow
