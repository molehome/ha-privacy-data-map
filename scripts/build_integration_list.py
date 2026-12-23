"""Build site/data/integrations.json: the integrations people can ask to have added.

Run from the repository root, with Home Assistant installed (requirements_test.txt):
    python scripts/build_integration_list.py

Sources:
- built-in integrations: the manifests of the installed Home Assistant, leaving
  out plumbing with no data flow of its own (virtual, system, entity, helper,
  hardware) and anything that only calculates inside Home Assistant;
- custom integrations: Home Assistant's public analytics (opt-in installs only,
  so counts are a ranking, not a total), with at least MIN_CUSTOM_INSTALLS.

The request form and the Worker accept only domains in this list, so a request
can't put arbitrary text on the public "Most requested" list or in an issue.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import urllib.request

from homeassistant import components

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "site" / "data" / "integrations.json"
# The same names, for sharing.py: an integration that isn't here is never shared.
BUNDLED = ROOT / "custom_components" / "privacy_data_map" / "public_integrations.txt"
ANALYTICS = "https://analytics.home-assistant.io/data.json"
CUSTOM = "https://analytics.home-assistant.io/custom_integrations.json"
SKIP_TYPES = {"virtual", "system", "entity", "helper", "hardware"}
MIN_CUSTOM_INSTALLS = 25
DOMAIN_RE = re.compile(r"^[a-z0-9_]{1,64}$")


def fetch(url: str) -> dict:
    req = urllib.request.Request(url, headers={"user-agent": "privacydatamap-build"})
    with urllib.request.urlopen(req, timeout=120) as res:
        return json.loads(res.read())


def main() -> int:
    installs = fetch(ANALYTICS)["current"]["integrations"]
    custom = fetch(CUSTOM)
    out: dict[str, list] = {}
    for manifest_path in sorted(
        Path(components.__file__).parent.glob("*/manifest.json")
    ):
        m = json.loads(manifest_path.read_text())
        if (
            m.get("integration_type", "hub") in SKIP_TYPES
            or m.get("iot_class") == "calculated"
        ):
            continue
        domain = m["domain"]
        if not DOMAIN_RE.match(domain):
            continue
        out[domain] = [m.get("name", domain), installs.get(domain, 0), "core"]
    for domain, info in custom.items():
        total = info.get("total", 0) if isinstance(info, dict) else 0
        if total < MIN_CUSTOM_INSTALLS or domain in out or not DOMAIN_RE.match(domain):
            continue
        out[domain] = [domain, total, "custom"]
    ordered = dict(sorted(out.items(), key=lambda kv: (-kv[1][1], kv[0])))
    OUT.write_text(json.dumps(ordered, separators=(",", ":"), ensure_ascii=False))
    BUNDLED.write_text("\n".join(sorted(ordered)) + "\n")
    core = sum(1 for v in ordered.values() if v[2] == "core")
    print(
        f"Wrote {OUT.relative_to(ROOT)}: {core} built-in, {len(ordered) - core} custom"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
