"""Bundle the DNS hostname data into the integration as endpoints.json.

    python scripts/build_endpoints.py [--check]
    python scripts/build_endpoints.py --update-suffixes   (needs tldextract)

Reads kb/endpoints/*.yaml, endpoints/homeassistant.yaml and endpoints/observed.json. With --check it exits
non-zero if the bundled file is out of date.
"""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "kb" / "endpoints"
OWN = ROOT / "endpoints" / "homeassistant.yaml"
# Written by scripts/shared_answers.py: what ten or more homes agree on.
OBSERVED = ROOT / "endpoints" / "observed.json"
COMPONENT = ROOT / "custom_components" / "privacy_data_map"
OUT = COMPONENT / "endpoints.json"
SUFFIXES = COMPONENT / "public_suffixes.txt"
# The integration never attributes a lookup to itself.
SKIP = {"privacy_data_map"}


def shared_suffixes() -> list[str]:
    """SHARED_SUFFIXES from curate_endpoints.py, read without importing it."""
    tree = ast.parse((ROOT / "scripts" / "curate_endpoints.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "SHARED_SUFFIXES" for t in node.targets
        ):
            return sorted(ast.literal_eval(node.value))
    raise SystemExit("SHARED_SUFFIXES not found in curate_endpoints.py")


def render() -> str:
    """Serialise deterministically. A host maps to "kind" or "kind suffix"."""
    integrations = {}
    for path in sorted(SOURCE.glob("*.yaml")):
        if path.stem in SKIP:
            continue
        data = yaml.safe_load(path.read_text())
        integrations[path.stem] = {
            "vendor_domains": sorted(data.get("vendor_domains") or []),
            "hosts": {
                h["host"]: h["kind"] + (" suffix" if h["match"] == "suffix" else "")
                for h in data["hosts"]
            },
        }
    own = {}
    for group in yaml.safe_load(OWN.read_text()).values():
        for host, match in group["hosts"].items():
            own[host] = {"purpose": group["purpose"], "suffix": match == "suffix"}
    return (
        json.dumps(
            {
                "version": 1,
                "homeassistant": own,
                "integrations": integrations,
                "observed": {
                    domain: item["integration"]
                    for domain, item in json.loads(OBSERVED.read_text()).items()
                },
                "shared": shared_suffixes(),
            },
            indent=0,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    )


def update_suffixes() -> None:
    """Copy the Public Suffix List snapshot that ships with tldextract."""
    import tldextract

    source = Path(tldextract.__file__).parent / ".tld_set_snapshot"
    text = source.read_text(encoding="utf-8")
    version = next(x for x in text.splitlines() if x.startswith("// VERSION"))
    public, _, private = text.partition("===BEGIN PRIVATE DOMAINS===")

    def rules(section: str) -> list[str]:
        lines = (x.strip() for x in section.splitlines())
        return sorted({x for x in lines if x and not x.startswith("//")})

    header = [
        "// Rules from the Public Suffix List (https://publicsuffix.org/list/), sorted,",
        "// comments removed. Subject to the Mozilla Public License, v. 2.0:",
        "// https://mozilla.org/MPL/2.0/",
        version,
    ]
    # Names below the marker belong to companies (s3.amazonaws.com), not registries.
    lines = [*header, *rules(public), "// PRIVATE", *rules(private)]
    SUFFIXES.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--update-suffixes", action="store_true")
    args = parser.parse_args()
    if args.update_suffixes:
        update_suffixes()
        print(f"Wrote {SUFFIXES.relative_to(ROOT)}")
        return 0
    text = render()
    if args.check:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print(
                "endpoints.json is out of date: run python scripts/build_endpoints.py",
                file=sys.stderr,
            )
            return 1
        print("endpoints.json is up to date")
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"Wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
