"""Print the SQL that carries reviews across to an entry's new version. It runs nothing.

    python scripts/carry_reviews.py list.json      ("-" reads the list from standard input)
    python scripts/carry_reviews.py pairs old.json new.json > list.json

"pairs" makes the list from the site's /data/kb.json, saved before and after publishing.

The list: [{"key": "met", "old_hash": "…", "new_hash": "…"}, …]. A key is an integration's
domain, or domain@region for another region's policy.

Used once, when the fixed questions were added (docs/DECISIONS.md, 2026-12-30). Only
reviews that count and agree are carried. Disputes and held reviews stay with the wording
they were about. A review already carried isn't carried again, and nobody ends up with two.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys

KEY = re.compile(r"[a-z0-9_]{1,64}(@(eu|gb|us|ca|au))?")
HASH = re.compile(r"[0-9a-f]{16}")


def check(items: object) -> list[dict]:
    """Stop at anything that isn't a plain key and two versions: it goes into SQL."""
    if not isinstance(items, list):
        raise SystemExit("Expected a list")
    seen = set()
    for item in items:
        if not isinstance(item, dict) or set(item) != {"key", "old_hash", "new_hash"}:
            raise SystemExit(f"Needs key, old_hash and new_hash: {item!r}")
        key, old, new = (str(item[k]) for k in ("key", "old_hash", "new_hash"))
        if not KEY.fullmatch(key) or not HASH.fullmatch(old) or not HASH.fullmatch(new):
            raise SystemExit(f"Not an entry and two versions: {item!r}")
        if old == new:
            raise SystemExit(f"{key}: the versions are the same")
        if key in seen:
            raise SystemExit(f"{key} is listed twice")
        seen.add(key)
    return items


def sql(item: dict) -> str:
    key, old, new = item["key"], item["old_hash"], item["new_hash"]
    return f"""UPDATE reviews SET entry_hash = '{new}', carried_from = '{old}'
WHERE domain = '{key}' AND entry_hash = '{old}' AND status = 'confirmed' AND carried_from IS NULL
  AND answers NOT LIKE '%:"no"%' AND answers NOT LIKE '%:"missing"%'
  AND NOT EXISTS (SELECT 1 FROM reviews n WHERE n.domain = '{key}' AND n.entry_hash = '{new}'
    AND n.reviewer_hash = reviews.reviewer_hash AND n.status IN ('confirmed', 'held'));"""


def pairs(old: dict, new: dict) -> list[dict]:
    """Every entry whose version changed. Entries without a review are harmless: nothing matches."""
    return [
        {"key": k, "old_hash": old[k]["hash"], "new_hash": new[k]["hash"]}
        for k in sorted(old)
        if k in new and old[k]["hash"] != new[k]["hash"]
    ]


def main(args: list[str]) -> int:
    if len(args) == 3 and args[0] == "pairs":
        old, new = (json.loads(Path(a).read_text()) for a in args[1:])
        print(json.dumps(check(pairs(old, new)), indent=1))
        return 0
    if len(args) != 1:
        print(__doc__)
        return 2
    text = sys.stdin.read() if args[0] == "-" else Path(args[0]).read_text()
    for item in check(json.loads(text)):
        print(sql(item))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
