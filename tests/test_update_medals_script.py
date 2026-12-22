"""The medal refresh commits what the site sends, so it checks it first."""

from __future__ import annotations

import importlib.util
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
