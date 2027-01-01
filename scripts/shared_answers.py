"""Prepare new data for every home. The maintainer approves each release.

    python scripts/shared_answers.py update leads.json   write endpoints/observed.json
    python scripts/shared_answers.py release             prepare a data-only release, if one is due
    python scripts/shared_answers.py kind                "data" or "feature": what is about to be released

share-leads.yml runs the first two every Saturday. release.yml asks the last, to tell the
maintainer what he is approving: every release waits for him. Only the last of the three version numbers is
ever raised here: the maintainer sets the first two, and betas are never made here.

Answers can be faked, so what this can do is
limited: a name added here is only ever shown as "Likely", never raises the "says it's
local" repair, and gives way to anything a home finds for itself. See docs/SHARING.md.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
OBSERVED = ROOT / "endpoints" / "observed.json"
COMPONENT = "custom_components/privacy_data_map"
ENDPOINTS = f"{COMPONENT}/endpoints.json"
MANIFEST = f"{COMPONENT}/manifest.json"
KNOWLEDGE = f"{COMPONENT}/kb.json"
# Data files. A release made here never carries a change to anything else.
DATA = {ENDPOINTS, KNOWLEDGE}
# Two weeks between automatic releases, less a day for a late start.
BETWEEN = timedelta(days=13)

LISTED_AT = 10  # networks; the consent text says ten, so lowering it needs new consent
CONFIRMED_AT = 50
# Time for homes that see it differently to say so.
WAIT = timedelta(days=7)
# When homes name different integrations, one must be this far ahead of the next.
AHEAD = 5
# A flood of new names is more likely an attack than a discovery. The rest wait a week.
MAX_NEW = 20


def already_covered(domain: str, integration: str, bundle: dict) -> bool:
    """Whether the normal data already ties this domain to this integration."""
    data = bundle["integrations"].get(integration)
    if data is None:
        return False
    names = {h for h, kind in data["hosts"].items() if kind.split()[0] != "shared"}
    names |= set(data["vendor_domains"])
    return any(n == domain or n.endswith("." + domain) for n in names)


def is_shared(domain: str, bundle: dict) -> bool:
    return any(domain == s or domain.endswith("." + s) for s in bundle["shared"])


def decide(leads: list[dict], listed: dict, bundle: dict, today: date) -> dict:
    """The new list: domain -> integration, homes (10 or 50) and the day it was added."""
    out = {
        domain: item
        for domain, item in listed.items()
        if not already_covered(domain, item["integration"], bundle)
    }
    by_domain: dict[str, list[dict]] = {}
    for lead in leads:
        if lead["homes"] >= LISTED_AT:
            by_domain.setdefault(lead["domain"], []).append(lead)
    new = 0
    for domain, rivals in sorted(
        by_domain.items(), key=lambda item: -max(r["homes"] for r in item[1])
    ):
        first, *rest = sorted(rivals, key=lambda r: -r["homes"])
        if rest and first["homes"] < AHEAD * rest[0]["homes"]:
            out.pop(domain, None)  # homes disagree, so say nothing
            continue
        owner = first["integration"]
        if is_shared(domain, bundle) or already_covered(domain, owner, bundle):
            continue
        old = out.get(domain)
        if old is None or old["integration"] != owner:
            if today - date.fromisoformat(first["since"]) < WAIT or new >= MAX_NEW:
                continue
            new += 1
            old = {"integration": owner, "homes": LISTED_AT, "added": today.isoformat()}
        level = CONFIRMED_AT if first["homes"] >= CONFIRMED_AT else LISTED_AT
        out[domain] = {**old, "homes": max(level, old["homes"])}
    return dict(sorted(out.items()))


def update(leads: list[dict]) -> bool:
    before = OBSERVED.read_text()
    bundle = json.loads((ROOT / ENDPOINTS).read_text())
    after = decide(leads, json.loads(before), bundle, datetime.now(UTC).date())
    text = json.dumps(after, indent=2) + "\n"
    OBSERVED.write_text(text)
    return text != before


def next_version(version: str) -> str | None:
    """0.2.0 -> 0.2.1. None for a beta: moving on from one is the maintainer's choice."""
    match = re.fullmatch(r"(\d+\.\d+\.)(\d+)", version)
    return f"{match[1]}{int(match[2]) + 1}" if match else None


def why_not(version: str, changed: set[str], released: date | None, today: date) -> str:
    """Why a release can't be made here, or "" if one is due."""
    if next_version(version) is None:
        return f"{version} is a beta. The maintainer releases until it is over."
    if released is None:
        return f"{version} isn't released yet; the data goes with it."
    if other := sorted(changed - DATA):
        return f"Other changes are waiting for their own release: {', '.join(other)}"
    if not changed:
        return "No new data since the last release."
    # Straight after one of the maintainer's own (x.y.0), there is nothing to space out.
    if not version.endswith(".0") and today - released < BETWEEN:
        return f"{version} is less than two weeks old."
    return ""


def differing(old: dict, new: dict) -> list[str]:
    return sorted(k for k in new if k in old and new[k] != old[k])


def names(items: list[str]) -> str:
    return ", ".join(f"`{i}`" for i in items)


def notes(old: dict, new: dict) -> str:
    """Release notes. Each of old and new holds: entries, endpoints and observed."""
    lines = [
        "New data only: nothing about how Privacy Data Map works has changed. This release was made automatically.",
        "",
    ]
    entries = new["entries"]
    if added := sorted(entries.keys() - old["entries"].keys()):
        titles = [f"- {entries[d]['name']}" for d in added]
        lines += ["## New in the knowledge base", "", *titles, ""]
    if changed := differing(old["entries"], entries):
        titles = [f"- {entries[d]['name']}" for d in changed]
        lines += ["## Updated in the knowledge base", "", *titles, ""]
    if gone := sorted(old["entries"].keys() - entries.keys()):
        lines += ["## Removed from the knowledge base", "", names(gone), ""]
    was, now = old["observed"], new["observed"]
    if found := [
        d for d in now if now[d]["integration"] != was.get(d, {}).get("integration")
    ]:
        lines += [
            "## Addresses worked out by homes that share answers",
            "",
            "Shown as Likely, because homes saw it happen and nobody has confirmed it.",
            "",
            *(f"- `{d}`: `{now[d]['integration']}`" for d in found),
            "",
        ]
    if dropped := [d for d in was if d not in now]:
        lines += [
            "## Addresses no longer listed",
            "",
            "Homes disagree about these, or the main data now covers them.",
            "",
            *(f"- `{d}`" for d in dropped),
            "",
        ]
    if hosts := sorted(
        {*differing(old["endpoints"], new["endpoints"])}
        | (new["endpoints"].keys() - old["endpoints"].keys())
    ):
        lines += ["## Address data updated for", "", names(hosts), ""]
    if len(lines) == 2:
        lines += ["Review medals are brought up to date.", ""]
    return "\n".join(lines[:-1]) + "\n"


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout


def release(today: date | None = None) -> str | None:
    """Set the next version and write its notes. Returns the version, if one is due."""
    today = today or datetime.now(UTC).date()
    manifest = (ROOT / MANIFEST).read_text()
    version = json.loads(manifest)["version"]
    tag = f"v{version}"
    changed: set[str] = set()
    released = None
    if tag in git("tag", "--list", tag).split():
        changed = set(git("diff", "--name-only", tag, "--", COMPONENT).split())
        released = date.fromisoformat(git("log", "-1", "--format=%cs", tag).strip())
    if reason := why_not(version, changed, released, today):
        print(reason, file=sys.stderr)
        return None

    def at_tag(path: str) -> dict:
        found = git("ls-tree", "--name-only", tag, path).strip()
        return json.loads(git("show", f"{tag}:{path}")) if found else {}

    def here(path: str) -> dict:
        return json.loads((ROOT / path).read_text())

    old, new = (
        {
            "entries": read(KNOWLEDGE)["entries"],
            "endpoints": read(ENDPOINTS)["integrations"],
            "observed": read("endpoints/observed.json"),
        }
        for read in (at_tag, here)
    )
    following = next_version(version)
    assert following
    (ROOT / "docs" / "releases" / f"v{following}.md").write_text(notes(old, new))
    (ROOT / MANIFEST).write_text(
        manifest.replace(f'"version": "{version}"', f'"version": "{following}"')
    )
    return following


def not_data() -> str:
    """Why what is about to be released isn't data only, or "" if it is. Anything unclear isn't."""
    here = json.loads((ROOT / MANIFEST).read_text())
    version = here["version"]
    match = re.fullmatch(r"(\d+\.\d+\.)([1-9]\d*)", version)
    if match is None:
        return f"{version} is a beta or the first of its kind."
    tag = f"v{match[1]}{int(match[2]) - 1}"
    if tag not in git("tag", "--list", tag).split():
        return f"There is no {tag} to compare it with."
    # hacs.json tells the Marketplace what to install, so it counts as well.
    changed = set(git("diff", "--name-only", tag, "--", COMPONENT, "hacs.json").split())
    if other := sorted(changed - DATA - {MANIFEST}):
        return f"More than data has changed since {tag}: {', '.join(other)}"
    if json.loads(git("show", f"{tag}:{MANIFEST}")) | {"version": version} != here:
        return f"More than the version has changed in {MANIFEST} since {tag}."
    return ""


def main() -> int:
    if sys.argv[1:2] == ["update"] and len(sys.argv) == 3:
        changed = update(json.loads(Path(sys.argv[2]).read_text()))
        print("changed" if changed else "unchanged")
        return 0
    if sys.argv[1:] == ["release"]:
        print(release() or "")
        return 0
    if sys.argv[1:] == ["kind"]:
        if reason := not_data():
            print(reason, file=sys.stderr)
        print("feature" if reason else "data")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
