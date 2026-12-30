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


NOT_STATED = "Not stated in the policy."


OWN_DOMAIN = "privacy_data_map"
# Of the 13 with a fixed answer (docs/AI-REVIEW.md).
BRONZE_MIN_ANSWERS = 7


def settled_problems(entry: dict, blocks: dict[str, dict]) -> list[str]:
    """`settled` gives a policy its Bronze medal, so it needs something to have been settled."""
    out = []
    for name, block in blocks.items():
        if "settled" not in block:
            continue
        if entry.get("domain") == OWN_DOMAIN:
            out.append(f"{name}: we don't give our own policy a medal")
        given = block.get("answers")
        given = given.values() if isinstance(given, dict) else ()
        said = [a["answer"] for a in given if isinstance(a, dict) and "answer" in a]
        if sum(a != "not_checked" for a in said) < BRONZE_MIN_ANSWERS:
            out.append(
                f"{name}: settled, but fewer than {BRONZE_MIN_ANSWERS} questions were answered"
            )
    return out


def question_problems(entry: dict) -> list[str]:
    """What the schema can't say about the fixed questions (kb/_questions.yaml)."""
    blocks = {"main": entry, **(entry.get("by_region") or {})}
    asked = [name for name, block in blocks.items() if "answers" in block]
    out = settled_problems(entry, blocks)
    if not asked:
        return out
    out += [f"{n}: has no answers" for n in blocks if n not in asked]
    for name in asked:
        block, answers = blocks[name], blocks[name]["answers"]
        if not isinstance(answers, dict):
            continue
        if "training" in block:
            out.append(f"{name}: training is now answers.ai_training")
        for field in (
            "controllers",
            "stated_data",
            "recipients",
            "regions",
            "transfers",
            "retention",
        ):
            if not block.get(field):
                out.append(f"{name}: {field} is missing")
        for key, item in answers.items():
            if not isinstance(item, dict) or "answer" not in item:
                continue
            silent = item.get("statement") == NOT_STATED
            if silent != (item["answer"] == "not_stated"):
                out.append(
                    f'{name}: answers.{key}: "not_stated" and "{NOT_STATED}" go together'
                )
        if (answers.get("ai_opt_out") or {}).get("answer") == "not_applicable" and any(
            (answers.get(k) or {}).get("answer") != "no"
            for k in ("ai_training", "ai_processing", "ai_companies")
        ):
            out.append(
                f"{name}: ai_opt_out applies unless the policy rules out all AI use"
            )
    return out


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
            errors += [f"{path.name}: {p}" for p in question_problems(entry)]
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
