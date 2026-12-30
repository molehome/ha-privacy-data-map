"""Help with disputed reviews: check an analysis, and publish accepted wording.

    python scripts/disputes.py fields <key>            the entry's statements, as fields to edit
    python scripts/disputes.py find <page.txt> <quote.txt>   is this text on the page?
    python scripts/disputes.py check <analysis.json>   stop if an analysis breaks the rules
    python scripts/disputes.py apply <accepted.json>   put accepted wording into kb/, print new versions

How it fits together: docs/DISPUTES.md. A key is an integration's domain, or
domain@region for another region's policy.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime
import importlib.util
import json
from pathlib import Path
import re
import sys
import unicodedata

import yaml

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "kb"


def _module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build = _module("site_build", ROOT / "site" / "build.py")
build_kb = _module("build_kb", ROOT / "scripts" / "build_kb.py")

VIEWS = {"reviewer_right", "partly", "entry_right", "cant_tell"}
SURE = {"high", "medium", "low"}
FOUND = {"page", "elsewhere", "not_found", "none"}
# Statement ids start with the field they are in. These hold a list, with these parts.
LISTS = {
    "controllers": ("name", "country", "role"),
    "retention": ("data", "period"),
    "user_controls": ("statement",),
}
SINGLE = tuple(build.FIELD_LABELS)
# The fixed questions kept in the block "answers", by name, with what can be edited.
ANSWERS = {
    q["field"].partition(".")[2]: ("statement",)
    if q["kind"] == "facts"
    else ("answer", "statement")
    for q in build.QUESTIONS
    if q["field"].startswith("answers.")
}
# The longest statement an entry can hold. The builder refuses anything longer.
LONGEST = json.loads((KB / "schema.json").read_text())["$defs"]["sourced"][
    "properties"
]["statement"]["maxLength"]


class Refused(Exception):
    """Something here needs a person, or another look."""


def parts(sid: str) -> tuple[str, str | None]:
    """A statement id as (field, position). Position is None for a single statement.

    For one of the fixed questions, "answers.sold", it is the question's name.
    """
    field, _, position = sid.partition(".")
    if field == "answers" and position in ANSWERS:
        return field, position
    if field in SINGLE and not position:
        return field, None
    if field in LISTS and (position.isdecimal() or re.fullmatch(r"new\d*", position)):
        return field, position
    raise Refused(f"Not a statement: {sid!r}")


def names(sid: str) -> tuple[str, ...]:
    """The parts of a statement that can be edited."""
    field, position = parts(sid)
    if field == "answers":
        return ANSWERS[position]
    return LISTS.get(field, ("statement",))


def check_answer(sid: str, fields: dict[str, str]) -> None:
    """Refuse an answer that isn't one of the fixed ones, or says two things."""
    if "answer" not in fields:
        return
    allowed = set(build.ANSWER_LABELS)
    if sid != "answers.ai_opt_out":
        allowed.discard("not_applicable")
    if fields["answer"] not in allowed:
        raise Refused(f"{sid}: the answer must be one of {', '.join(sorted(allowed))}")
    silent = fields["statement"].strip() == build_kb.NOT_STATED
    if silent != (fields["answer"] == "not_stated"):
        raise Refused(f'{sid}: "not_stated" and "{build_kb.NOT_STATED}" go together')


def load(key: str) -> tuple[Path, dict, dict]:
    """The file, the entry, and the view of it that this key stands for."""
    domain = key.partition("@")[0]
    if not re.fullmatch(r"[a-z0-9_]{1,64}(@(eu|gb|us|ca|au))?", key):
        raise Refused(f"Not an entry: {key!r}")
    path = KB / f"{domain}.yaml"
    if not path.exists():
        raise Refused(f"No entry for {key}")
    entry = yaml.safe_load(path.read_text())
    for view in build.views(entry):
        if view["key"] == key:
            return path, entry, view
    raise Refused(f"No policy for {key}")


def current(view: dict, sid: str) -> dict | None:
    """What the entry says now, as fields, or None if it has no such statement."""
    field, position = parts(sid)
    value = view["data"].get(field)
    if field == "answers":
        value = (value or {}).get(position)
    elif position is not None:
        if not position.isdecimal():
            return None
        items = value or []
        value = items[int(position)] if int(position) < len(items) else None
    return {n: value[n] for n in names(sid)} if value else None


def squash(text: str) -> str:
    """Text without the differences that copying and pasting makes."""
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"[\W_]+", " ", text).strip()


def find(page: str, quote: str) -> bool:
    """Whether every part of a quote is on the page. "..." separates the parts."""
    page = squash(page)
    pieces = [squash(p) for p in re.split(r"\.{3,}|…|\[[^\]]*\]", quote)]
    pieces = [p for p in pieces if p]
    return bool(pieces) and all(p in page for p in pieces)


def check_statement(s: dict, view: dict, corrected: bool) -> None:
    """Refuse a view on one statement that isn't backed up."""
    sid = s["id"]
    if s["view"] not in VIEWS or s["sure"] not in SURE:
        raise Refused(f"{sid}: unknown view or certainty")
    if s["quote_found"] not in FOUND:
        raise Refused(f"{sid}: say whether the reviewer's text was found")
    for need in ("label", "reviewer", "reason", "against"):
        if not str(s.get(need) or "").strip():
            raise Refused(f"{sid}: {need} is missing")
    if s["view"] != "cant_tell" and not (s.get("policy") or "").strip():
        raise Refused(f"{sid}: a view needs the policy's own words, or cant_tell")
    if s["policy_url"] and not s["policy_url"].startswith("https://"):
        raise Refused(f"{sid}: the policy link must be https")
    if s["current"] != current(view, sid):
        raise Refused(f"{sid}: current isn't what the entry says")
    if set(s["proposed"]) != set(names(sid)):
        raise Refused(f"{sid}: proposed needs {', '.join(names(sid))}")
    check_answer(sid, s["proposed"])
    if (length := len(s["proposed"].get("statement") or "")) > LONGEST:
        raise Refused(f"{sid}: proposed is {length} characters, the most is {LONGEST}")
    right = s["view"] in {"reviewer_right", "partly"}
    # The entry may have been corrected since the review was sent.
    if right and s["proposed"] == s["current"] and not corrected:
        raise Refused(f"{sid}: the reviewer has a point, so propose new wording")
    if not right and s["current"] and s["proposed"] != s["current"]:
        raise Refused(f"{sid}: proposes a change without saying the entry is wrong")


def check(analysis: dict) -> None:
    """Refuse an analysis that skips a disputed statement or doesn't make its case.

    It needs: key, entry_hash (the version compared), the review's own answers and
    entry_hash (as review_hash), summary and statements.
    """
    _, _, view = load(analysis["key"])
    if analysis["entry_hash"] != view["hash"]:
        raise Refused("The entry has changed since: read the new version")
    done = {s["id"] for s in analysis["statements"]}
    if len(done) != len(analysis["statements"]):
        raise Refused("A statement appears twice")
    ids = {s["id"] for s in view["statements"]}
    disputed = {i for i, a in analysis["answers"].items() if a in {"no", "missing"}}
    # A GitHub review disputes the entry as a whole; its comment says where.
    if skipped := (disputed & ids) - done:
        raise Refused(f"No view on: {', '.join(sorted(skipped))}")
    # A comment on a review that agrees may need no change at all.
    if (disputed and not analysis["statements"]) or not analysis["summary"].strip():
        raise Refused("Nothing was analysed")
    for s in analysis["statements"]:
        check_statement(s, view, analysis["review_hash"] != view["hash"])


def write(path: Path, entry: dict) -> None:
    """Save an entry, keeping the comment lines at the top."""
    lines = path.read_text().splitlines()
    top = []
    for line in lines:
        if not line.startswith("#"):
            break
        top.append(line)
    if any(line.lstrip().startswith("#") for line in lines[len(top) :]):
        raise Refused(f"{path.name} has comments inside: edit it by hand")
    body = yaml.safe_dump(entry, sort_keys=False, allow_unicode=True, width=110)
    path.write_text("\n".join([*top, body]))


def keep_records(domain: str, why: str) -> None:
    """Keep Bronze through a change that needs no new reading: kb/readings.json follows."""
    path = KB / "readings.json"
    if not path.exists():
        return
    records = json.loads(path.read_text())
    entry = yaml.safe_load((KB / f"{domain}.yaml").read_text())
    for view in build.views(entry):
        record = records.get(view["key"])
        if record and record["version"] != view["hash"]:
            day = datetime.now(UTC).date().isoformat()
            record |= {"version": view["hash"], "kept": {"day": day, "why": why}}
    text = json.dumps(records, indent=1, sort_keys=True, ensure_ascii=False)
    path.write_text(text + "\n")


def change(key: str, wording: dict[str, dict[str, str]]) -> str:
    """Put accepted wording into an entry. Returns the entry's new version."""
    path, entry, view = load(key)
    block = entry
    if "@" in key:
        block = entry["by_region"][key.partition("@")[2].upper()]
    old = view["hash"]
    source = view["data"]["policies"][0]["url"]
    before = build_kb.question_problems(entry)
    for sid, fields in wording.items():
        field, position = parts(sid)
        if set(fields) != set(names(sid)) or not all(
            isinstance(v, str) and v.strip() for v in fields.values()
        ):
            raise Refused(f"{key} {sid}: needs {', '.join(names(sid))}")
        new = {n: v.strip() for n, v in fields.items()}
        check_answer(sid, new)
        if field == "answers":
            # All the questions are asked of a policy, or none, and each region has its own.
            if not block.get("answers"):
                raise Refused(f"{key} {sid}: this policy hasn't been asked that yet")
            block["answers"][position].update(new)
            continue
        # A regional block may be showing the worldwide text: write its own copy.
        if field not in block and field in view["data"]:
            block[field] = copy.deepcopy(view["data"][field])
        if position is None:
            block[field] = {"source": source, **(block.get(field) or {}), **new}
            block[field] = {
                "statement": block[field].pop("statement"),
                **block[field],
            }
        elif position.isdecimal():
            if int(position) >= len(block.get(field) or []):
                raise Refused(f"{key} {sid}: the entry has no such statement")
            block[field][int(position)].update(new)
        else:
            block.setdefault(field, []).append({**new, "source": source})
    if new_problems := [
        p for p in build_kb.question_problems(entry) if p not in before
    ]:
        raise Refused(f"{key}: {'; '.join(new_problems)}")
    entry["last_checked"] = datetime.now(UTC).date().isoformat()
    write(path, entry)
    version = load(key)[2]["hash"]
    if version == old:
        raise Refused(f"{key}: the wording is what the entry already says")
    # A person accepted it, so the policy keeps its Bronze medal (docs/AI-REVIEW.md).
    keep_records(entry["domain"], "A person accepted a reviewer's correction")
    return version


def apply(accepted: list[dict]) -> list[dict]:
    """Apply every accepted correction, or none.

    Each item: review_id, key, entry_hash (the version it was written for) and wording.
    Empty wording means the entry already says it: the review only moves to this version.
    Two reviews of one entry are applied together, unless they word a statement differently.
    """
    merged: dict[str, dict] = {}
    for item in accepted:
        key = item["key"]
        if load(key)[2]["hash"] != item["entry_hash"]:
            raise Refused(f"{key}: the entry has changed since this was accepted")
        merged.setdefault(key, {})
        for sid, fields in item["wording"].items():
            slot = sid
            if (parts(sid)[1] or "").startswith("new"):
                slot = f"{parts(sid)[0]}.new{len(merged[key])}"
            if merged[key].setdefault(slot, fields) != fields:
                raise Refused(
                    f"{key} {sid}: two accepted reviews word this differently"
                )
    before = {load(key)[0]: load(key)[0].read_text() for key in merged}
    if (records := KB / "readings.json").exists():
        before[records] = records.read_text()
    try:
        for key, wording in merged.items():
            if wording:
                change(key, wording)
        # Another region that shares the changed text has a new version too.
        new = {key: load(key)[2]["hash"] for key in merged}
    except Exception:
        for path, text in before.items():
            path.write_text(text)
        raise
    return [
        {"review_id": i["review_id"], "key": i["key"], "new_hash": new[i["key"]]}
        for i in accepted
    ]


def main(args: list[str]) -> int:
    try:
        match args:
            case ["fields", key]:
                _, _, view = load(key)
                out = {
                    "key": key,
                    "entry_hash": view["hash"],
                    "statements": [
                        {**s, "current": current(view, s["id"])}
                        for s in build.every_statement(view["data"])
                    ],
                }
                print(json.dumps(out, indent=1, ensure_ascii=False))
            case ["find", page, quote]:
                found = find(Path(page).read_text(), Path(quote).read_text())
                print("found" if found else "not found")
            case ["check", path]:
                check(json.loads(Path(path).read_text()))
                print("ok")
            case ["apply", path]:
                print(json.dumps(apply(json.loads(Path(path).read_text())), indent=1))
            case _:
                print(__doc__)
                return 2
    except Refused as err:
        print(f"Refused: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
