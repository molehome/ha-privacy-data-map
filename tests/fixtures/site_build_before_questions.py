"""How site/build.py versioned entries before the fixed questions (30 December 2026).

Copied unchanged from that version, so that a test can tell whether an entry without
answers would lose its reviews. Never edit it.
"""

from __future__ import annotations

import hashlib
import json
import re

FIELD_LABELS = {
    "stated_data": "What is collected",
    "recipients": "Who else receives it",
    "regions": "Where it is kept",
    "transfers": "Transfers abroad",
    "training": "Use for AI training",
}

# Our own notes about an entry, not something a reviewer checks. A recheck that finds
# nothing new changes only these, and must not cost an entry its medal.
BOOKKEEPING = frozenset({"last_checked", "checked_by", "reviewed_by", "status"})


def entry_hash(entry: dict) -> str:
    """Identity of the entry's content. Reviews count only for the content they checked."""
    canonical = json.dumps(entry, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


SILENT = re.compile(r"(?:not|none) stated(?: in the policy)?\.?", re.I)


def is_silent(text: str) -> bool:
    """Whether a statement's whole finding is that the source says nothing.

    Such a statement is right when the reviewer finds nothing, so the review form has to
    ask about it the other way round. One that says something as well ("Not stated;
    processors may be anywhere") is an ordinary statement.
    """
    return SILENT.fullmatch(text.strip()) is not None


def statements(entry: dict) -> list[dict]:
    """Every checkable statement, with a stable id."""
    out = []
    for i, c in enumerate(entry.get("controllers") or []):
        out.append(
            {
                "id": f"controllers.{i}",
                "label": "Company responsible",
                "text": f"{c['name']} ({c['country']}): {c['role']}",
                "source": c["source"],
            }
        )
    for key, label in FIELD_LABELS.items():
        item = entry.get(key)
        if item:
            out.append(
                {
                    "id": key,
                    "label": label,
                    "text": item["statement"],
                    "source": item["source"],
                    "silent": is_silent(item["statement"]),
                }
            )
    for i, r in enumerate(entry.get("retention") or []):
        out.append(
            {
                "id": f"retention.{i}",
                "label": "How long it is kept",
                "text": f"{r['data']}: {r['period']}",
                "source": r["source"],
                "silent": is_silent(r["period"]),
            }
        )
    for i, u in enumerate(entry.get("user_controls") or []):
        out.append(
            {
                "id": f"user_controls.{i}",
                "label": "Your controls",
                "text": u["statement"],
                "source": u["source"],
            }
        )
    return out


REGION_NAMES = {
    "global": "Worldwide",
    "EU": "EU/EEA",
    "GB": "UK",
    "US": "US",
    "CA": "Canada",
    "AU": "Australia",
}
REGIONAL_FIELDS = (
    "policies",
    "controllers",
    "stated_data",
    "recipients",
    "regions",
    "transfers",
    "training",
    "retention",
    "user_controls",
    "notes",
    "gaps",
)


def views(entry: dict) -> list[dict]:
    """The entry as it applies in each region it covers.

    The main block covers ``scope``; each ``by_region`` block is merged over it.
    Each view is reviewed and earns a medal on its own: its key is the domain for
    the main block and ``domain@<region>`` (lower case) for a regional block.
    """
    domain = entry["domain"]
    scope = entry.get("scope") or ["global"]
    out = [{"key": domain, "regions": scope, "data": entry}]
    for region, block in (entry.get("by_region") or {}).items():
        # Inherit from the main block only when it is a worldwide policy: never show one
        # region's statements as another's.
        base = (
            dict(entry)
            if "global" in scope
            else {k: v for k, v in entry.items() if k not in REGIONAL_FIELDS}
        )
        merged = {**base, **{k: block[k] for k in REGIONAL_FIELDS if k in block}}
        out.append(
            {"key": f"{domain}@{region.lower()}", "regions": [region], "data": merged}
        )
    for i, v in enumerate(out):
        v["label"] = ", ".join(REGION_NAMES.get(r, r) for r in v["regions"])
        if i == 0:
            # What a reviewer checks: not our bookkeeping, nor other regions' policies.
            # Any change to the rest makes it a new version, without the old reviews.
            v["hash"] = entry_hash(
                {
                    k: val
                    for k, val in entry.items()
                    if k not in {"scope", "by_region", *BOOKKEEPING}
                    and not k.startswith("_")
                }
            )
        else:
            content = {
                k: v["data"].get(k)
                for k in ("policies", *REGIONAL_FIELDS, "categories")
            }
            v["hash"] = entry_hash(
                {"domain": domain, "regions": v["regions"], **content}
            )
        v["statements"] = statements(v["data"])
        v["review_path"] = f"/review/{domain}/" + (
            "" if v["key"] == domain else f"{v['regions'][0].lower()}/"
        )
    return out
