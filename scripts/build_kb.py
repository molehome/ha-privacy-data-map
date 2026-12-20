"""Validate kb/*.yaml and bundle them into the integration as kb.json.

Run from the repository root:  python scripts/build_kb.py [--check]
With --check it exits non-zero if the bundled file is out of date.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import jsonschema
import yaml

ROOT = Path(__file__).resolve().parents[1]
KB_DIR = ROOT / "kb"
OUT = ROOT / "custom_components" / "privacy_data_map" / "kb.json"


def load_entries() -> dict[str, dict]:
    """Load and validate every entry, keyed by domain."""
    schema = json.loads((KB_DIR / "schema.json").read_text())
    validator = jsonschema.Draft202012Validator(schema)
    entries: dict[str, dict] = {}
    errors: list[str] = []
    for path in sorted(KB_DIR.glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        entry = yaml.safe_load(path.read_text())
        for error in validator.iter_errors(entry):
            where = "/".join(str(p) for p in error.absolute_path) or "(root)"
            errors.append(f"{path.name}: {where}: {error.message}")
        if isinstance(entry, dict) and entry.get("domain") != path.stem:
            errors.append(f"{path.name}: domain must match the file name")
        if isinstance(entry, dict):
            entries[path.stem] = entry
    if errors:
        raise SystemExit("\n".join(errors))
    return entries


MEDALS = KB_DIR / "medals.json"


def load_medals() -> dict:
    """Snapshot of review medals from privacydatamap.org (see scripts/update_medals.py)."""
    if not MEDALS.exists():
        return {"as_of": None, "entries": {}}
    return json.loads(MEDALS.read_text())


def render(entries: dict[str, dict], medals: dict | None = None) -> str:
    """Serialise deterministically."""
    medals = medals or {"as_of": None, "entries": {}}
    return (
        json.dumps(
            {"version": 1, "entries": entries, "medals": medals},
            indent=1,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text = render(load_entries(), load_medals())
    if args.check:
        if not OUT.exists() or OUT.read_text() != text:
            print(
                "kb.json is out of date: run python scripts/build_kb.py",
                file=sys.stderr,
            )
            return 1
        print("kb.json is up to date")
        return 0
    OUT.write_text(text)
    print(f"Wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
