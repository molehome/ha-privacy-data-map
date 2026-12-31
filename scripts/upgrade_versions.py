"""Update an invented home from every published version to this checkout, and back.

    python scripts/upgrade_versions.py /tmp/upgrades              # every version, about ten minutes
    python scripts/upgrade_versions.py /tmp/upgrades v0.1.2 ...   # only these

Run it before every normal release, in the test environment, with all tags fetched. The folder must be new.
It uses what is in custom_components now, committed or not. For each version it checks that nothing that was
accepted is lost, no alert is raised, every entity stays, settings stay and nothing is logged. Then it goes back
to the old version. It runs twice: with everything off, and with what that version could have turned on.

The Home Assistant is the one the tests are pinned to. Try the newest with demo_home.py as well.
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
PYTEST = '[tool.pytest.ini_options]\nasyncio_mode = "auto"\nasyncio_default_fixture_loop_scope = "function"\naddopts = "-p no:respx"\npythonpath = ["."]\n'
OFF = {"data": {}, "options": {}}
MEDALS = {"data": {}, "options": {"live_medals": True}}
# From 0.2.0b21: one switch for sharing, and a DNS server. Port 9 answers nothing, and the tests open no connection.
ALL = {
    "data": {"dns_token": "invented"},
    "options": {
        "live_medals": True,
        "live_medals_days": 7,
        "share_dns": True,
        "dns": {
            "url": "http://127.0.0.1:9",
            "addresses": ["192.168.1.10"],
            "detected": ["192.168.1.10"],
            "verify_ssl": True,
            "learn_from_history": True,
            "server": "telltale",
        },
    },
}


def order(tag: str) -> tuple[int, ...]:
    """v0.2.0b9 comes before v0.2.0b10, and both before v0.2.0."""
    first, second, last, beta = re.fullmatch(
        r"v(\d+)\.(\d+)\.(\d+)(?:b(\d+))?", tag
    ).groups()
    return int(first), int(second), int(last), int(beta) if beta else 10**6


def turned_on(tag: str) -> dict:
    return ALL if order(tag) >= order("v0.2.0b21") else MEDALS


def place(folder: Path, tag: str | None) -> None:
    """One version with the home beside it. No tag: this checkout."""
    if tag:
        packed = subprocess.run(
            ["git", "archive", tag, "custom_components"],
            cwd=ROOT,
            check=True,
            capture_output=True,
        ).stdout
        with tarfile.open(fileobj=io.BytesIO(packed)) as tar:
            tar.extractall(folder, filter="data")
    else:
        shutil.copytree(ROOT / "custom_components", folder / "custom_components")
    (folder / "tests").mkdir()
    (folder / "tests" / "__init__.py").touch()
    (folder / "pyproject.toml").write_text(PYTEST)
    shutil.copy(ROOT / "scripts" / "upgrade_home.py", folder / "tests/test_stage.py")


def start(folder: Path, out: Path, before: Path | None, setup: dict) -> dict:
    env = {**os.environ, "OUT": str(out), "SETUP": json.dumps(setup)}
    env.pop("IN", None)
    if before:
        env["IN"] = str(before)
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"],
        cwd=folder,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if run.returncode:
        raise RuntimeError("\n".join(run.stdout.splitlines()[-15:]))
    return json.loads(out.read_text())


def problems(old: dict, new: dict, back: dict) -> list[str]:
    def ids(home: dict) -> set[tuple[str, str]]:
        return {(e["unique_id"], e["entity_id"]) for e in home["entities"]}

    out = []
    if lost := set(old["acknowledged"]) - set(new["acknowledged"]):
        out.append(f"asks again about {sorted(lost)}")
    if old["pending"] != new["pending"]:
        out.append(f"waiting changed: {old['pending']} to {new['pending']}")
    if new["alerts"]:
        out.append(f"{len(new['alerts'])} new alerts")
    if gone := ids(old) - ids(new):
        out.append(f"entities lost: {sorted(gone)}")
    if dead := [
        e["entity_id"]
        for e in new["entities"]
        if e["state"] in (None, "unavailable")
        and not e["entity_id"].startswith("event.")
    ]:
        out.append(f"entities unavailable: {dead}")
    if not old["entry"]["options"].items() <= new["entry"]["options"].items():
        out.append("settings changed")
    if new["log"]:
        out.append(f"logged: {new['log'][:3]}")
    if back["alerts"] or back["log"]:
        out.append(f"going back: {len(back['alerts'])} alerts, log {back['log'][:3]}")
    return out


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    work = Path(argv[0]).resolve()
    work.mkdir(parents=True)
    listed = subprocess.run(
        ["git", "tag", "--list", "v*"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    tags = argv[1:] or sorted(listed, key=order)
    if not tags:
        print("No versions here: run git fetch --tags first.")
        return 2
    place(work / "new", None)
    failed = 0
    for tag in tags:
        place(work / tag, tag)
        for name, setup in (("off", OFF), ("on", turned_on(tag))):
            files = [work / f"{tag}-{name}-{n}.json" for n in (1, 2, 3)]
            try:
                old = start(work / tag, files[0], None, setup)
                new = start(work / "new", files[1], files[0], setup)
                back = start(work / tag, files[2], files[1], setup)
                found = problems(old, new, back)
            except (RuntimeError, subprocess.TimeoutExpired) as err:
                found = [str(err)]
            failed += bool(found)
            print(f"{tag} ({name}): {'; '.join(found) or 'fine'}", flush=True)
    print(f"{len(tags)} versions, {failed} problems")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
