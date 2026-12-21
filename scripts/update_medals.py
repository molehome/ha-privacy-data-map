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
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "kb" / "medals.json"
API = "https://privacydatamap.org/api/medals"


def fetch() -> dict:
    req = urllib.request.Request(
        API,
        headers={"accept": "application/json", "user-agent": "privacydatamap-medals"},
    )
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read())


def main() -> int:
    data = fetch()["entries"]
    # Only the medal level is kept: a 20th review of a Gold entry changes nothing here,
    # so it doesn't cause an update for every Home Assistant that has the integration.
    entries = {
        d: {"medal": v["medal"]}
        for d, v in sorted(data.items())
        if v["medal"] != "none"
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
    print(f"Wrote {OUT.relative_to(ROOT)}: {len(entries)} entries with a medal")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write("changed=true\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
