"""The medal refresh commits what the site sends, so it checks it first."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
import importlib.util
import json
from pathlib import Path
import subprocess

import pytest
import yaml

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


def test_the_refresh_runs_every_other_monday(tmp_path: Path) -> None:
    """Also over new year, when week 53 is followed by week 1."""
    root = Path(__file__).parents[1]
    workflow = yaml.safe_load(
        (root / ".github" / "workflows" / "refresh-medals.yml").read_text()
    )
    script = workflow["jobs"]["refresh"]["steps"][0]["run"]
    script = script.replace("${{ github.event_name }}", "schedule")
    assert "$(date -u +%s)" in script

    def runs(monday: date) -> bool:
        # GitHub often starts it hours late.
        now = datetime.combine(monday, time(17), UTC)
        output = tmp_path / monday.isoformat()
        output.touch()
        subprocess.run(
            [
                "bash",
                "-ec",
                script.replace("$(date -u +%s)", str(int(now.timestamp()))),
            ],
            check=True,
            capture_output=True,
            env={"GITHUB_OUTPUT": str(output)},
        )
        return "run=true" in output.read_text()

    first = date(2026, 12, 21)
    assert [runs(first + timedelta(weeks=n)) for n in range(60)] == [True, False] * 30
