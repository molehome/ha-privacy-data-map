"""Checks for the DNS endpoint data (kb/endpoints, endpoints/decisions.yaml).

scripts/build_endpoints.py bundles this data as endpoints.json for DNS lookups.
"""

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
KB = ROOT / "kb"
ENDPOINTS = KB / "endpoints"
DECISIONS = ROOT / "endpoints" / "decisions.yaml"

KINDS = {"vendor", "auth", "shared", "telemetry", "web", "optional", "selectable"}
COVERAGE = {"code", "partial", "depends", "none"}
ENTRIES = {p.stem for p in KB.glob("*.yaml") if not p.name.startswith("_")}
FILES = sorted(ENDPOINTS.glob("*.yaml"))
NO_ENTRY = set(yaml.safe_load((DECISIONS.parent / "no-entry.yaml").read_text()))


def test_every_entry_has_endpoints():
    assert not NO_ENTRY & ENTRIES
    assert {p.stem for p in FILES} == ENTRIES | NO_ENTRY


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_endpoint_file(path):
    data = yaml.safe_load(path.read_text())
    assert data["domain"] == path.stem
    assert data["coverage"] in COVERAGE
    seen = set()
    for host in data["hosts"]:
        assert host["kind"] in KINDS, (
            f"{host['host']}: {host['kind']} (still to decide?)"
        )
        assert host["match"] in {"exact", "suffix"}
        assert host["sources"], host["host"]
        assert host["host"] not in seen, f"duplicate {host['host']}"
        seen.add(host["host"])
    if data["coverage"] == "none":
        assert data.get("note"), "explain why nothing was found"


def test_decisions_name_real_integrations():
    decisions = yaml.safe_load(DECISIONS.read_text())
    unknown = set(decisions) - ENTRIES - NO_ENTRY - {"*"}
    assert not unknown, f"decisions for integrations not in the KB: {sorted(unknown)}"
    for domain, rules in decisions.items():
        for key, kind in rules.items():
            if key.startswith("_"):
                continue
            assert kind in KINDS | {"drop"}, f"{domain}: {key}: {kind}"
