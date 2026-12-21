"""Build docs/KB-QUEUE.md: which of the top N integrations still need an entry.

Run from the repository root, with Home Assistant installed (requirements_test.txt):
    python scripts/kb_queue.py [--top 500]

Sources: Home Assistant's public analytics (opt-in installs, so a ranking, not a total),
the installed Home Assistant's manifests for built-in integrations, and each custom
integration's manifest on GitHub (found through the HACS default list).
Integrations that need the maintainer (a site that needs approval or a sign-in, or no
findable policy) are listed in docs/kb-needs-you.yaml, by hand, with the reason.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
from datetime import UTC, datetime
import json
from pathlib import Path
import urllib.request

from homeassistant import components
import yaml

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "KB-QUEUE.md"
NEEDS_YOU = ROOT / "docs" / "kb-needs-you.yaml"
NO_VENDOR = ROOT / "docs" / "kb-no-vendor.yaml"
OVERRIDES = ROOT / "docs" / "kb-iot-overrides.yaml"
ANALYTICS = "https://analytics.home-assistant.io/data.json"
CUSTOM = "https://analytics.home-assistant.io/custom_integrations.json"
HACS = "https://data-v2.hacs.xyz/integration/data.json"
SKIP_TYPES = {"virtual", "system", "entity", "helper", "hardware"}


def fetch(url: str) -> dict:
    req = urllib.request.Request(url, headers={"user-agent": "privacydatamap-queue"})
    with urllib.request.urlopen(req, timeout=120) as res:
        return json.loads(res.read())


def custom_iot(domain: str, repo: str | None) -> str | None:
    if not repo:
        return None
    url = f"https://raw.githubusercontent.com/{repo}/HEAD/custom_components/{domain}/manifest.json"
    try:
        return fetch(url).get("iot_class") or "not declared"
    except Exception:
        return None


def resolved_iot(iot: str | None, override: dict | None) -> str | None:
    """Use the hand-checked connection type when the manifest declares none."""
    if iot and iot != "not declared":
        return iot
    return (override or {}).get("iot_class", iot)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--top", type=int, default=500)
    top_n = parser.parse_args().top
    installs = fetch(ANALYTICS)["current"]["integrations"]
    custom = fetch(CUSTOM)
    hacs = {v.get("domain"): v for v in fetch(HACS).values() if v.get("domain")}
    kb = {p.stem for p in (ROOT / "kb").glob("*.yaml") if not p.name.startswith("_")}
    needs_you = (
        yaml.safe_load(NEEDS_YOU.read_text()) if NEEDS_YOU.exists() else None
    ) or {}
    no_vendor = (
        yaml.safe_load(NO_VENDOR.read_text()) if NO_VENDOR.exists() else None
    ) or {}
    overrides = (
        yaml.safe_load(OVERRIDES.read_text()) if OVERRIDES.exists() else None
    ) or {}

    rows: dict[str, dict] = {}
    for path in Path(components.__file__).parent.glob("*/manifest.json"):
        m = json.loads(path.read_text())
        if m.get("integration_type", "hub") in SKIP_TYPES:
            continue
        rows[m["domain"]] = {
            "name": m.get("name", m["domain"]),
            "n": installs.get(m["domain"], 0),
            "kind": "built-in",
            "iot": m.get("iot_class"),
        }
    for domain, info in custom.items():
        if domain not in rows:
            h = hacs.get(domain) or {}
            rows[domain] = {
                "name": h.get("manifest_name") or domain,
                "n": info.get("total", 0),
                "kind": "custom",
                "repo": h.get("full_name"),
                "iot": None,
            }
    top = sorted(rows.items(), key=lambda kv: -kv[1]["n"])[:top_n]
    unknown = [(d, r) for d, r in top if r["kind"] == "custom" and d not in kb]
    with cf.ThreadPoolExecutor(16) as ex:
        for (_d, r), iot in zip(
            unknown,
            ex.map(lambda x: custom_iot(x[0], x[1].get("repo")), unknown),
            strict=True,
        ):
            r["iot"] = iot
    _ = [r.update(iot=resolved_iot(r["iot"], overrides.get(d))) for d, r in top]

    groups: dict[str, list] = {
        "done": [],
        "you": [],
        "todo": [],
        "unclear": [],
        "local": [],
        "none": [],
    }
    for rank, (d, r) in enumerate(top, 1):
        row = (rank, d, r)
        if d in kb:
            groups["done"].append(row)
        elif d in no_vendor:
            groups["none"].append(row)
        elif d in needs_you:
            groups["you"].append(row)
        elif r["iot"] is None or r["iot"] == "not declared":
            groups["unclear"].append(row)
        elif str(r["iot"]).startswith("cloud"):
            groups["todo"].append(row)
        else:
            groups["local"].append(row)

    def table(rows: list, extra: str | None = None) -> str:
        head = "| Rank | Integration | Domain | Type | Installs |" + (
            f" {extra} |" if extra else ""
        )
        sep = "| --- | --- | --- | --- | --- |" + (" --- |" if extra else "")
        lines = [head, sep]
        for rank, d, r in rows:
            cell = f" {needs_you.get(d, '')} |" if extra else ""
            lines.append(
                f"| {rank} | {r['name']} | `{d}` | {r['kind']} | {r['n']:,} |{cell}"
            )
        return "\n".join(lines)

    text = f"""# Knowledge-base queue: top {top_n} integrations

Generated {datetime.now(UTC).date().isoformat()} by `scripts/kb_queue.py` from Home Assistant's public analytics
(opt-in installs, so a ranking rather than a total). Regenerate it after adding entries.

| | Count |
| --- | --- |
| Already in the knowledge base | {len(groups["done"])} |
| **Needs you** (approval, sign-in, or no findable policy) | {len(groups["you"])} |
| Cloud, still to write | {len(groups["todo"])} |
| Custom, connection type not declared or not found | {len(groups["unclear"])} |
| Local or internal: no entry needed (shown from the manifest) | {len(groups["local"])} |
| No single vendor (server or provider you choose; `docs/kb-no-vendor.yaml`) | {len(groups["none"])} |

## Needs you

These need the maintainer at a computer: a site that only opens after you approve it, a policy behind a sign-in,
or a vendor whose policy couldn't be found. Reasons are kept in `docs/kb-needs-you.yaml`.

{table(groups["you"], "Why")}

## Cloud, still to write

{table(groups["todo"])}

## Connection type unclear

Custom integrations whose manifest declares no `iot_class`, or couldn't be read. Check each one's code.

{table(groups["unclear"])}
"""
    OUT.write_text(text)
    print({k: len(v) for k, v in groups.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
