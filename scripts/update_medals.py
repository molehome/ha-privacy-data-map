"""Refresh kb/medals.json from privacydatamap.org when a medal level has changed.

Run from the repository root:  python scripts/update_medals.py
The snapshot ships inside the integration. Users who turn on live medal updates
(off by default) also get medal levels from /api/live-medals within a day.
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "kb" / "medals.json"
BUNDLE = ROOT / "custom_components" / "privacy_data_map" / "kb.json"
API = "https://privacydatamap.org/api/medals"
LEVELS = frozenset({"gold", "silver", "bronze", "disputed", "none"})
DOMAIN_RE = re.compile(r"[a-z0-9_]{1,64}(@(eu|gb|us|ca|au))?")


def fetch() -> dict:
    req = urllib.request.Request(
        API,
        headers={"accept": "application/json", "user-agent": "privacydatamap-medals"},
    )
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read())


def check(data: dict) -> None:
    """Stop if the site sent anything but known medal levels: this gets committed to main."""
    for domain, value in data.items():
        if not DOMAIN_RE.fullmatch(domain):
            raise SystemExit(f"Not an entry: {domain[:80]!r}")
        if not isinstance(value, dict) or value.get("medal") not in LEVELS:
            raise SystemExit(f"Not a medal level for {domain}")


def bundle(text: str, snapshot: dict) -> str:
    """The integration's kb.json with these medals, and nothing else changed.

    The same bytes that build_kb.py would write, but with no packages to install: this
    runs where it can write to the repository.
    """
    return (
        json.dumps(
            {**json.loads(text), "medals": snapshot},
            indent=1,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    )


def main() -> int:
    data = fetch()["entries"]
    check(data)
    # Only the medal level is kept: a 20th review of a Gold entry changes nothing here,
    # so it doesn't cause an update for every Home Assistant that has the integration.
    entries = {
        d: {"medal": v["medal"]}
        for d, v in sorted(data.items())
        # Bronze comes from AI alone, and is in the entry itself.
        if v["medal"] not in {"none", "bronze"}
    }
    current = json.loads(OUT.read_text()) if OUT.exists() else {"entries": None}
    if current.get("entries") == entries:
        print("Medals unchanged")
        return 0
    snapshot = {
        "as_of": datetime.now(UTC).date().isoformat(),
        "source": API,
        "entries": entries,
    }
    OUT.write_text(json.dumps(snapshot, indent=1, sort_keys=True) + "\n")
    BUNDLE.write_text(bundle(BUNDLE.read_text(), snapshot))
    print(f"Wrote {OUT.relative_to(ROOT)}: {len(entries)} entries with a medal")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write("changed=true\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
