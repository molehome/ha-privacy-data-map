"""Scan real blueprints that other people wrote, and fail if one is slow or can't be read.

    python scripts/try_blueprints.py /tmp/blueprints

Run it in the test environment. The Release workflow does, before it asks for approval.

The homes in our tests are invented, and only hold what we thought of. Issue #24 was a
blueprint with 216 variables that froze Home Assistant. These are downloaded as they are
today, so a popular one that changes is noticed too. Nothing in them is run: they are read
as text, the way Home Assistant loads them, with a likely answer for each question they ask.

On top of its own actions, each gets a message that uses every variable it has. That is the
most work it could ever give us.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from homeassistant.config_entries import ConfigEntries  # noqa: E402
from homeassistant.core import HomeAssistant, callback  # noqa: E402
from homeassistant.helpers import (  # noqa: E402
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.util.yaml import Input, parse_yaml  # noqa: E402

from custom_components.privacy_data_map.adapters import ConfiguredItem  # noqa: E402
from custom_components.privacy_data_map.automation_scan import Scan  # noqa: E402

REPOS = ROOT / "scripts" / "blueprint_repos.txt"
# Seconds, on the machine that runs this. A Raspberry Pi takes several times as long.
SLOW = 0.5
# Fewer than this means the download went wrong, not that all is well.
ENOUGH = 100


def download(repo: str, folder: Path) -> bool:
    """Fetch the YAML files of one repository, and none of its pictures or firmware."""
    url = f"https://github.com/{repo}"
    git = ["git", "-C", str(folder)]
    steps = (
        [
            "git",
            "clone",
            "-q",
            "--depth=1",
            "--filter=blob:none",
            "--no-checkout",
            "--",
            url,
            str(folder),
        ],
        [*git, "sparse-checkout", "set", "--no-cone", "*.yaml", "*.yml"],
        [*git, "checkout", "-q"],
    )
    try:
        for step in steps:
            subprocess.run(step, check=True, timeout=120, stdin=subprocess.DEVNULL)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return False
    return True


def answers(inputs: Any) -> dict[str, Any]:
    """Something likely for each question: the default, or what its selector asks for."""
    found: dict[str, Any] = {}
    for name, about in (inputs or {}).items():
        question = about if isinstance(about, dict) else {}
        if isinstance(question.get("input"), dict):  # A section.
            found |= answers(question["input"])
        elif "default" in question:
            found[name] = question["default"]
        else:
            selector = question.get("selector")
            kind = next(iter(selector), "") if isinstance(selector, dict) else ""
            found[name] = {"action": [], "condition": [], "trigger": []}.get(
                kind, "sensor.chosen"
            )
    return found


def filled_in(node: Any, given: dict[str, Any]) -> Any:
    """The blueprint with the answers in it."""
    if isinstance(node, Input):
        return given.get(node.name)
    if isinstance(node, dict):
        return {key: filled_in(value, given) for key, value in node.items()}
    if isinstance(node, list):
        return [filled_in(value, given) for value in node]
    return node


def variables(node: Any) -> set[str]:
    """Every name it gives to a variable, anywhere."""
    found: set[str] = set()
    if isinstance(node, dict):
        if isinstance(node.get("variables"), dict):
            found |= {str(name) for name in node["variables"]}
        for value in node.values():
            found |= variables(value)
    elif isinstance(node, list):
        for value in node:
            found |= variables(value)
    return found


def load(path: Path) -> ConfiguredItem | None:
    """One blueprint as an automation or script, or None if the file is something else."""
    try:
        text = path.read_text(encoding="utf-8")
        if not re.search(r"^blueprint:", text, re.MULTILINE):
            return None
        data = parse_yaml(text)
    except Exception:
        return None  # Not valid on its own. Home Assistant wouldn't load it either.
    if not isinstance(data, dict) or not isinstance(data.get("blueprint"), dict):
        return None
    about = data["blueprint"]
    kind = about.get("domain")
    if kind not in ("automation", "script"):
        return None
    config = filled_in(
        {key: value for key, value in data.items() if key != "blueprint"},
        answers(about.get("input")),
    )
    names = " ".join(f"{{{{ {name} }}}}" for name in sorted(variables(config)))
    everything = {"action": "notify.someone", "data": {"message": f"Hi {names}"}}
    key = next((k for k in ("sequence", "actions", "action") if k in config), "actions")
    steps = config.get(key) or []
    config[key] = [*(steps if isinstance(steps, list) else [steps]), everything]
    return ConfiguredItem(str(path), kind, f"{kind}.x", path.name, True, config)


async def scan(items: list[ConfiguredItem]) -> list[tuple[float, bool, ConfiguredItem]]:
    """(seconds, could be read, which) for each."""
    with tempfile.TemporaryDirectory() as folder:
        hass = HomeAssistant(folder)
        hass.config_entries = ConfigEntries(hass, {})
        await hass.config_entries.async_initialize()
        dr.async_setup(hass)
        await dr.async_load(hass, load_empty=True)
        await er.async_load(hass, load_empty=True)

        @callback
        def _nothing(_call: Any) -> None:
            """Only has to exist: an action nobody offers isn't read."""

        for item in items:
            for name in {
                str(step.get("action") or step.get("service"))
                for step in everything_in(item.config)
            }:
                domain, _, service = name.lower().partition(".")
                if service and "{" not in name:
                    hass.services.async_register(domain, service, _nothing)
        results = []
        for item in items:
            took = float("inf")
            for _ in range(3):  # A busy machine can be slow once.
                started = time.perf_counter()
                (sender,) = await Scan(hass).async_run([item])
                took = min(took, time.perf_counter() - started)
                if took <= SLOW / 10:
                    break
            results.append((took, sender.fingerprint is not None, item))
        await hass.async_stop(force=True)
    return results


def everything_in(node: Any) -> list[dict[str, Any]]:
    """Every mapping in it."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        found.append(node)
        for value in node.values():
            found += everything_in(value)
    elif isinstance(node, list):
        for value in node:
            found += everything_in(value)
    return found


def main() -> int:
    """Download, scan and report. 1 if a release should wait."""
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    logging.basicConfig(level=logging.ERROR)
    target = Path(sys.argv[1]).resolve()
    target.mkdir(parents=True, exist_ok=True)
    repos = [
        line.strip()
        for line in REPOS.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    items: list[ConfiguredItem] = []
    for repo in repos:
        folder = target / repo.replace("/", "_")
        if not folder.exists() and not download(repo, folder):
            # Gone or renamed. That alone shouldn't hold up a release.
            print(f"::warning::Couldn't download {repo}")
            continue
        files = sorted(p for p in folder.rglob("*.y*ml") if p.is_file())
        here = [item for path in files if (item := load(path))]
        print(f"{repo}: {len(here)}")
        items += here
    results = sorted(asyncio.run(scan(items)), key=lambda r: r[0], reverse=True)
    print(f"\n{len(results)} blueprints. The slowest:")
    for took, _, item in results[:5]:
        print(f"  {took:.3f} s  {Path(item.key).relative_to(target)}")
    bad = [r for r in results if r[0] > SLOW or not r[1]]
    for took, could, item in bad:
        why = f"takes {took:.1f} s" if could else "can't be read"
        print(f"::error::{Path(item.key).relative_to(target)} {why}")
    if len(results) < ENOUGH:
        print(f"::error::Only {len(results)} blueprints were found, not {ENOUGH}")
        return 1
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
