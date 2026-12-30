"""The record behind every Bronze medal: kb/readings.json. The standard is docs/AI-REVIEW.md.

    python scripts/readings.py check
    python scripts/readings.py record <key> <first.json> <second.json> --read saved|web
    python scripts/readings.py keep <key> "<why no new reading is needed>"
    python scripts/readings.py drop <key> "<why>"

A key is an integration's domain, or domain@region for another region's policy.

"record" compares two sets of answers, and gives the policy Bronze: it writes `settled` in the entry
and the record. The files hold {"sold": "no", …}, or {"sold": {"answer": "no"}, …}, for each question with
a fixed answer. Run it after the differences were settled in the entry.
"keep" is for a change that says nothing new about the policy, or wording a person accepted.
"""

from __future__ import annotations

import argparse
from datetime import UTC, date, datetime
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
WAYS = {"saved", "web"}


_SPEC = importlib.util.spec_from_file_location(
    "disputes", ROOT / "scripts" / "disputes.py"
)
disputes = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(disputes)
FIXED = frozenset(k for k, fields in disputes.ANSWERS.items() if "answer" in fields)
OWN = disputes.build_kb.OWN_DOMAIN


def load(kb: Path) -> dict[str, dict]:
    path = kb / "readings.json"
    return json.loads(path.read_text()) if path.exists() else {}


def save(kb: Path, records: dict[str, dict]) -> None:
    text = json.dumps(records, indent=1, sort_keys=True, ensure_ascii=False)
    (kb / "readings.json").write_text(text + "\n")


def today() -> str:
    return datetime.now(UTC).date().isoformat()


def record_problems(record: dict, view: dict) -> list[str]:
    """What is wrong with one record, for a policy that has `settled`."""
    if set(record) - {"kept"} != {"settled", "read", "agreed", "of", "version"}:
        return ["needs settled, read, agreed, of and version"]
    out = []
    if record["settled"] != view["settled"]:
        out.append("the day isn't the one in the entry")
    if record["read"] not in WAYS:
        out.append("read must be saved or web")
    if record["of"] != len(FIXED) or not 0 <= record["agreed"] <= record["of"]:
        out.append(f"agreed must be out of {len(FIXED)}")
    if record["version"] != view["hash"]:
        out.append(
            "the entry says something else now. Read the policy again, twice, or say why that "
            "isn't needed: docs/AI-REVIEW.md"
        )
    return out


def problems(entries: list[dict], records: dict[str, dict]) -> list[str]:
    """Bronze without a record, a record without Bronze, or one for another version."""
    views = {v["key"]: v for x in entries for v in x["_views"] if v["settled"]}
    out = [f"{k}: settled, but no record" for k in sorted(views.keys() - records)]
    out += [
        f"{k}: a record, but not settled" for k in sorted(records.keys() - views.keys())
    ]
    for key in sorted(views.keys() & records.keys()):
        out += [f"{key}: {p}" for p in record_problems(records[key], views[key])]
    return out


def answers(path: Path) -> dict[str, str]:
    """One reader's answers. Every question, and nothing else."""
    said = json.loads(path.read_text())
    said = {k: v["answer"] if isinstance(v, dict) else v for k, v in said.items()}
    said = {k: v for k, v in said.items() if k in FIXED}
    if missing := FIXED - said.keys():
        raise SystemExit(f"{path.name}: no answer to {', '.join(sorted(missing))}")
    return said


def block_of(entry: dict, key: str) -> dict:
    region = key.partition("@")[2].upper()
    return entry["by_region"][region] if region else entry


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check", "record", "keep", "drop"))
    parser.add_argument("rest", nargs="*")
    parser.add_argument("--read", choices=sorted(WAYS))
    args = parser.parse_args()
    kb = disputes.KB
    if args.command == "check":
        out = problems(disputes.build.load(), load(kb))
        print("\n".join(out) or f"{len(load(kb))} policies have a complete record")
        return 1 if out else 0
    if args.command in {"keep", "drop"}:
        key, why = args.rest
        if len(why.split()) < 3:
            raise SystemExit("Say why, in a sentence")
        if args.command == "keep":
            disputes.keep_records(key.partition("@")[0], why)
            return 0
        path, entry, _ = disputes.load(key)
        block_of(entry, key).pop("settled", None)
        disputes.write(path, entry)
        records = load(kb)
        records.pop(key, None)
        save(kb, records)
        print(f"{key}: no medal from AI now. {why}")
        return 0
    key, *files = args.rest
    if key.partition("@")[0] == OWN:
        raise SystemExit("We don't give our own policy a medal")
    if not args.read or len(files) != 2 or len(set(files)) != 2:
        raise SystemExit("Needs two different files of answers, and --read")
    first, second = (answers(Path(f)) for f in files)
    path, entry, _ = disputes.load(key)
    block_of(entry, key)["settled"] = date.fromisoformat(today()).isoformat()
    disputes.write(path, entry)
    records = load(kb)
    records[key] = {
        "settled": today(),
        "read": args.read,
        "agreed": sum(first[k] == second[k] for k in FIXED),
        "of": len(FIXED),
        "version": disputes.load(key)[2]["hash"],
    }
    save(kb, records)
    print(f"{key}: agreed on {records[key]['agreed']} of {len(FIXED)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
