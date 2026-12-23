"""Turn what homes agree on into data for every home, with nobody in between.

    python scripts/shared_answers.py update leads.json   write endpoints/observed.json
    python scripts/shared_answers.py release             prepare a data-only release, if one is due

share-leads.yml runs both every Saturday. Answers can be faked, so what this can do is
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
# Data files. A release made here never carries a change to anything else.
DATA = {ENDPOINTS, f"{COMPONENT}/kb.json"}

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


def next_version(version: str) -> str:
    """0.2.0b11 -> 0.2.0b12, and 0.2.0 -> 0.2.1."""
    match = re.fullmatch(r"(\d+\.\d+\.(?:\d+(?:a|b|rc|\.dev))?)(\d+)", version)
    if match is None:
        raise SystemExit(f"Version {version} not understood")
    return f"{match[1]}{int(match[2]) + 1}"


def why_not(changed: set[str], tagged: bool) -> str | None:
    """Why a release can't be made here, or None if one is due."""
    if not tagged:
        return "The version in manifest.json isn't released yet; the data goes with it."
    if ENDPOINTS not in changed:
        return "No new addresses since the last release."
    if other := sorted(changed - DATA):
        return f"Other changes are waiting for their own release: {', '.join(other)}"
    return None


def notes(version: str, old: dict, new: dict, integrations: list[str]) -> str:
    """Release notes. Names are checked before they reach the list."""
    lines = []
    if "b" in version:
        lines += [
            "**Beta.** Only offered to people who turn on beta versions for Privacy Data Map in the Marketplace.",
            "",
        ]
    lines += [
        "New address data, so more DNS lookups are shown by name. No change to how anything works. "
        "This release was made automatically.",
        "",
    ]
    added = [
        d for d in new if new[d]["integration"] != old.get(d, {}).get("integration")
    ]
    if added:
        lines += [
            "## Worked out by homes that share answers",
            "",
            "Shown as Likely, because homes saw it happen and nobody has confirmed it.",
            "",
            *(f"- `{d}`: `{new[d]['integration']}`" for d in added),
            "",
        ]
    if gone := [d for d in old if d not in new]:
        lines += [
            "## No longer listed",
            "",
            "Homes disagree about these, or the main data now covers them.",
            "",
            *(f"- `{d}`" for d in gone),
            "",
        ]
    if integrations:
        lines += [
            "## Updated from their code",
            "",
            ", ".join(f"`{i}`" for i in integrations),
            "",
        ]
    lines.append("The knowledge base is also brought up to date.")
    return "\n".join(lines) + "\n"


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout


def release() -> str | None:
    """Set the next version and write its notes. Returns the version, if one is due."""
    manifest = (ROOT / MANIFEST).read_text()
    version = json.loads(manifest)["version"]
    tag = f"v{version}"
    tagged = tag in git("tag", "--list", tag).split()
    changed = (
        set(git("diff", "--name-only", tag, "--", COMPONENT).split())
        if tagged
        else set()
    )
    if reason := why_not(changed, tagged):
        print(reason, file=sys.stderr)
        return None

    def at_tag(path: str) -> dict:
        found = git("ls-tree", "--name-only", tag, path).strip()
        return json.loads(git("show", f"{tag}:{path}")) if found else {}

    before = at_tag(ENDPOINTS)["integrations"]
    after = json.loads((ROOT / ENDPOINTS).read_text())["integrations"]
    differ = sorted(
        d for d in before.keys() | after.keys() if before.get(d) != after.get(d)
    )
    new = next_version(version)
    text = notes(
        new,
        at_tag("endpoints/observed.json"),
        json.loads(OBSERVED.read_text()),
        differ,
    )
    (ROOT / "docs" / "releases" / f"v{new}.md").write_text(text)
    (ROOT / MANIFEST).write_text(
        manifest.replace(f'"version": "{version}"', f'"version": "{new}"')
    )
    return new


def main() -> int:
    if sys.argv[1:2] == ["update"] and len(sys.argv) == 3:
        changed = update(json.loads(Path(sys.argv[2]).read_text()))
        print("changed" if changed else "unchanged")
        return 0
    if sys.argv[1:] == ["release"]:
        print(release() or "")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
