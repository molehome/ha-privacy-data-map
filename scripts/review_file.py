"""Review files: reviews/<integration>/<region or main>/<github login>.yaml.

    python scripts/review_file.py show <integration> [region]
    python scripts/review_file.py code <integration>
    python scripts/review_file.py new <integration> [region] --login NAME [--write] [--into DIR]
    python scripts/review_file.py check [file ...]

"show" lists each question, our answer, its source and the servers in the code. "code" downloads the newest
code, reads it without running it, and says which servers our list doesn't have. "new" prints a review with
nothing answered. "check" without files checks every review here, and lets old ones be out of date: they
were right for the version they name. A named file has to be of today's version.

What this says about a file is also posted on pull requests, so a message never repeats anything from it.
"""

from __future__ import annotations

import argparse
from datetime import UTC, date, datetime, timedelta
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
from typing import NamedTuple

import jsonschema
import yaml

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "kb"
REVIEWS = ROOT / "reviews"
NOT_REVIEWS = {"README.md", "PROMPT.md", "schema.json"}
REGIONS = ("main", "eu", "gb", "us", "ca", "au")
PATH = re.compile(
    r"reviews/([a-z0-9][a-z0-9_]{0,63})/(main|eu|gb|us|ca|au)/([a-z0-9](?:-?[a-z0-9]){0,38})\.yaml"
)
LOGIN = re.compile(r"[A-Za-z0-9](?:-?[A-Za-z0-9]){0,38}")
MAX_BYTES = 64 * 1024
MAX_DEPTH = 8
MAX_WORDS = 8  # as in scripts/evidence.py
MAX_COMMENT = 5000  # all notes together; as in site/worker/index.js
SERVER_KINDS = ("vendor", "auth", "shared")
VERDICTS = {"matches": "yes", "differs": "no", "not_found": "missing"}
# Characters that can hide or reorder text, or that no note needs.
HIDDEN = re.compile(
    "[\x00-\x08\x0b-\x1f\x7f-\x9f\u200e\u200f\u2028-\u202e\u2066-\u2069]"
)


def site_build():
    """site/build.py, which decides what a version is and which statements it has."""
    spec = importlib.util.spec_from_file_location(
        "site_build", ROOT / "site" / "build.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Entry(NamedTuple):
    """One policy as it is today."""

    name: str
    label: str
    region: str
    version: str
    statements: list[dict]
    author: str
    servers: list[dict]
    servers_version: str
    policies: list[dict]


def servers(domain: str) -> tuple[list[dict], str]:
    """The servers a reviewer is shown, and their version. New line numbers don't change it."""
    path = KB / "endpoints" / f"{domain}.yaml"
    data = yaml.safe_load(path.read_text()) if path.exists() else {}
    hosts = [h for h in data.get("hosts") or [] if h["kind"] in SERVER_KINDS]
    facts = sorted(
        [h["host"], h["match"], h["kind"], h.get("region") or ""] for h in hosts
    )
    return hosts, hashlib.sha256(json.dumps(facts).encode()).hexdigest()[:16]


def entry(domain: str, region: str = "main") -> Entry | None:
    """The policy at reviews/<domain>/<region>/, or None if there is none."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9_]{0,63}", domain):
        return None
    path = KB / f"{domain}.yaml"
    if not path.is_file():
        return None
    data = yaml.safe_load(path.read_text())
    key = domain if region == "main" else f"{domain}@{region}"
    view = next((v for v in site_build().views(data) if v["key"] == key), None)
    if view is None:
        return None
    hosts, servers_version = servers(domain)
    return Entry(
        data["name"],
        view["label"],
        region,
        view["hash"],
        view["statements"],
        str(data.get("checked_by") or ""),
        hosts,
        servers_version,
        view["data"].get("policies") or [],
    )


def find_region(domain: str, wanted: str) -> str | None:
    """The folder for a region people name. A region without its own policy may be covered by the main one."""
    wanted = {"uk": "gb", "eea": "eu"}.get(wanted.lower(), wanted.lower())
    if entry(domain, wanted):
        return wanted
    main = entry(domain)
    if main is None or wanted not in REGIONS:
        return None
    scope = yaml.safe_load((KB / f"{domain}.yaml").read_text()).get("scope")
    return "main" if {"global", wanted.upper()} & set(scope or ["global"]) else None


def is_author(checked_by: str, login: str) -> bool:
    """Whether an entry's checked_by says this account wrote it. Also in site/worker/index.js."""
    m = re.search(r"(?:^@|\bsubmission by @?)([a-z0-9-]+)$", checked_by.strip(), re.I)
    return bool(m) and m[1].lower() == login.lower()


class _Loader(yaml.SafeLoader):
    """Plain data only: everything but true, false and null is text, and no key comes twice."""

    yaml_implicit_resolvers = {}  # noqa: RUF012

    def construct_mapping(self, node, deep=False):
        out = super().construct_mapping(node, deep=deep)
        if len(out) != len(node.value):
            raise yaml.YAMLError("duplicate key")
        return out


for _tag, _pattern, _first in (
    ("bool", r"true|false", "tf"),
    ("null", r"null|~|", ["n", "~", ""]),
):
    _Loader.add_implicit_resolver(
        f"tag:yaml.org,2002:{_tag}", re.compile(rf"(?:{_pattern})\Z"), list(_first)
    )


_OPENS = (
    yaml.BlockMappingStartToken,
    yaml.BlockSequenceStartToken,
    yaml.FlowMappingStartToken,
    yaml.FlowSequenceStartToken,
)
_CLOSES = (yaml.BlockEndToken, yaml.FlowMappingEndToken, yaml.FlowSequenceEndToken)


def _not_plain(text: str) -> str | None:
    """Why a text is more than plain data. Reads it piece by piece, before anything is built from it."""
    depth = 0
    for token in yaml.scan(text, Loader=yaml.SafeLoader):
        if isinstance(token, yaml.AnchorToken | yaml.AliasToken | yaml.TagToken):
            return "The file uses YAML anchors, aliases or tags. Use plain values only."
        if isinstance(token, yaml.DirectiveToken | yaml.DocumentStartToken):
            return "The file has to be one plain YAML document, without --- lines."
        depth += isinstance(token, _OPENS) - isinstance(token, _CLOSES)
        if depth > MAX_DEPTH:
            return "The file is nested too deeply."
    return None


def parse(raw: bytes) -> tuple[dict | None, str | None]:
    """A review file as data, or why not. Safe with any bytes at all."""
    if len(raw) > MAX_BYTES:
        return None, f"The file is too big. The limit is {MAX_BYTES // 1024} KB."
    try:
        text = raw.decode("utf-8")
        if problem := _not_plain(text):
            return None, problem
        data = yaml.load(text, Loader=_Loader)
    except (yaml.YAMLError, ValueError, TypeError, RecursionError):
        return None, "The file isn't valid YAML."
    if not isinstance(data, dict):
        return None, "The file isn't a review."
    return data, None


def comment_of(review: dict) -> str:
    """Every note on an answer as one text, which is how the site keeps them."""
    return "\n".join(
        f"{key}: {item['note']}"
        for key, item in sorted(review["answers"].items())
        if item.get("note")
    )


def _shape(review: dict) -> list[str]:
    """What the schema says, in words that repeat nothing from the file."""
    schema = json.loads((REVIEWS / "schema.json").read_text())
    known = {*schema["required"], "verdict", "note", "location", "section", "from"}
    out = []
    for error in jsonschema.Draft202012Validator(schema).iter_errors(review):
        path = [str(p) for p in error.absolute_path]
        inside = [p for p in path if p in {*known, "to"}]
        where = " / ".join(inside) or "the file"
        kind = error.validator
        if kind == "required":
            missing = [k for k in error.validator_value if k not in error.instance]
            text = f"In {where}, something is missing: {', '.join(missing)}."
        elif kind in ("additionalProperties", "propertyNames"):
            text = f"In {where}, there is a field that doesn't belong."
        elif kind in ("const", "enum") and inside[-1:] == ["verdict"]:
            text = f"In {where}, an answer is missing or isn't one of the choices."
        elif kind == "const":
            text = f"{where} has to be true, and only the reviewer can say so."
        elif kind in ("maxLength", "maxProperties"):
            text = (
                f"In {where}, something is over the limit of {error.validator_value}."
            )
        else:
            text = f"In {where}, something doesn't have the right form."
        out.append(text)
    return out


def _texts(value: object):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _texts(item)


def _rules(review: dict, login: str, region: str, today: date) -> list[str]:
    """What holds for a review of any version, once its shape is right."""
    out = []
    if review["reviewer"].lower() != login:
        out.append("The reviewer isn't the one in the file's name.")
    if review["region"] != region:
        out.append("The region isn't the one of its folder.")
    try:
        # Someone east of here may already be a day ahead.
        if date.fromisoformat(review["reviewed"]) > today + timedelta(days=1):
            out.append("The review date is in the future.")
    except ValueError:
        out.append("The review date isn't a real date.")
    if any(HIDDEN.search(t) for t in _texts(review)):
        out.append("The text has control characters or hidden direction marks.")
    if "\n" in review["tool"]:
        out.append("The name of the tool has to be one line.")
    places = [a["location"] for a in review["answers"].values() if "location" in a]
    if any(
        len(p.get(k, "").split()) > MAX_WORDS for p in places for k in ("from", "to")
    ):
        out.append(f"A location has more than {MAX_WORDS} words in from or to.")
    if len(comment_of(review)) > MAX_COMMENT:
        out.append(f"The notes are over {MAX_COMMENT} characters together.")
    return out


def _answers(review: dict, e: Entry) -> list[str]:
    """Whether the review answers what today's entry says."""
    out = []
    ids = [s["id"] for s in e.statements]
    missing = [i for i in ids if i not in review["answers"]]
    if missing:
        out.append(f"Not answered: {', '.join(missing)}.")
    if set(review["answers"]) - set(ids):
        out.append("There are answers to statements this entry doesn't have.")
    out += [
        f"{s['id']}: our answer is that the policy doesn't say. If you didn't find it either, that matches."
        for s in e.statements
        if s.get("silent")
        and review["answers"].get(s["id"], {}).get("verdict") == "not_found"
    ]
    if review["servers_version"] != e.servers_version:
        out.append("The list of servers has changed since this review. Look again.")
    if not e.servers and review["servers"]["verdict"] != "cant_tell":
        out.append(
            "No servers are listed for this integration, so it has to be cant_tell."
        )
    return out


class Result(NamedTuple):
    """What is wrong with a review file, and whether it is of an older version."""

    review: dict | None
    problems: list[str]
    stale: bool = False


def check(raw: bytes, path: str, today: date | None = None) -> Result:
    """Check one file by what it holds and where it is. path starts with reviews/."""
    m = PATH.fullmatch(path)
    if not m:
        return Result(
            None,
            [
                "The file isn't at reviews/integration/region/login.yaml, all in lower case, with a "
                f"region of {', '.join(REGIONS)}."
            ],
        )
    domain, region, login = m.groups()
    review, problem = parse(raw)
    if review is None:
        return Result(None, [problem or "The file couldn't be read."])
    problems = _shape(review)
    if problems:
        return Result(None, list(dict.fromkeys(problems)))
    problems = _rules(review, login, region, today or datetime.now(UTC).date())
    e = entry(domain, region)
    if e is None or review["entry_version"] != e.version:
        return Result(review, problems, stale=True)
    return Result(review, problems + _answers(review, e))


STALE = "Our answers have changed since this review, or there is no such entry. Start again from the new version."


def check_file(path: Path) -> Result:
    """Check a file on disk, wherever its reviews folder is."""
    path = Path(os.path.abspath(path))
    parts = path.parts[-4:]
    if any(p.is_symlink() for p in (path, *list(path.parents)[:3])):
        return Result(None, ["This is a link, not a file."])
    if not path.is_file():
        return Result(None, ["There is no such file."])
    with path.open("rb") as fh:
        return check(fh.read(MAX_BYTES + 1), "/".join(parts))


def all_files() -> list[Path]:
    """Everything under reviews/ that should be a review, without following links."""
    return sorted(
        Path(folder) / name
        for folder, folders, files in os.walk(REVIEWS)
        for name in files + [f for f in folders if (Path(folder) / f).is_symlink()]
        if not (Path(folder) == REVIEWS and name in NOT_REVIEWS)
    )


def skeleton(e: Entry, login: str) -> dict:
    """A review with every answer still to give."""
    return {
        "entry_version": e.version,
        "servers_version": e.servers_version,
        "region": e.region,
        "reviewer": login,
        "reviewed": datetime.now(UTC).date().isoformat(),
        "tool": None,
        "confirmed_by_person": False,
        "not_author": False,
        "answers": {s["id"]: {"verdict": None} for s in e.statements},
        "servers": {"verdict": None},
    }


def show(e: Entry) -> str:
    """Everything a reviewer is asked about."""
    asked = {
        q["field"]: q["question"]
        for q in yaml.safe_load((KB / "_questions.yaml").read_text())
    }
    lines = [
        f"{e.name}, {e.label} (folder: {e.region})",
        "",
        "[policies] What we read:",
    ]
    for p in e.policies:
        lines += [f"  {p['title']}. {p['version']}", f"    {p['url']}"]
    lines += [
        "  One address can show a different policy in each country. If the title or the date",
        "  you see isn't the one above, stop: see step 3 of reviews/PROMPT.md.",
        "",
    ]
    for s in e.statements:
        question = asked.get(s["id"]) or asked.get(s["id"].split(".")[0]) or s["label"]
        lines += [f"[{s['id']}] {question}", f"  We say: {s['text']}"]
        if s.get("silent"):
            lines.append("  It matches if the policy doesn't say.")
        lines += [f"  Source: {s['source']}", ""]
    lines.append("[servers] Do the servers in the code fit what the policy says?")
    for h in e.servers:
        where = f", {h['region']}" if h.get("region") else ""
        lines.append(f"  {h['host']} ({h['kind']}, {h['match']}{where})")
        lines += [f"    {source}" for source in h.get("sources") or []]
    if not e.servers:
        lines.append("  None are listed, so the answer is cant_tell.")
    return "\n".join(lines)


def _pick(args: argparse.Namespace) -> Entry:
    region = find_region(args.domain, args.region)
    if region is None:
        there = [r for r in REGIONS if entry(args.domain, r)]
        raise SystemExit(
            f"No policy for that. This entry has: {', '.join(there)}"
            if there
            else "There is no entry for that integration in kb/."
        )
    return entry(args.domain, region)


def _code(args: argparse.Namespace) -> int:
    if entry(args.domain) is None:
        raise SystemExit("There is no entry for that integration in kb/.")
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        # Only this command needs it. Everything else here runs with PyYAML and jsonschema.
        review_code = importlib.import_module("review_code")
    except ModuleNotFoundError as err:
        raise SystemExit(
            f"This needs one more package: pip install {err.name}"
        ) from err
    print(review_code.main(args.domain))
    return 0


def _new(args: argparse.Namespace) -> int:
    if not LOGIN.fullmatch(args.login):
        raise SystemExit("That isn't a GitHub login.")
    e = _pick(args)
    text = yaml.safe_dump(skeleton(e, args.login), sort_keys=False, allow_unicode=True)
    if not args.write:
        print(text, end="")
        return 0
    path = args.into / "reviews" / args.domain / e.region / f"{args.login.lower()}.yaml"
    if path.exists():
        old = check_file(path)
        if old.review is None or not old.stale:
            raise SystemExit(f"{path} is already there. Change that one.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    print(path)
    return 0


def _check(args: argparse.Namespace) -> int:
    paths = args.files or all_files()
    bad = old = 0
    for path in paths:
        result = check_file(path)
        problems = result.problems + ([STALE] if result.stale and args.files else [])
        old += result.stale
        bad += bool(problems)
        for problem in problems:
            print(f"{path}: {problem}")
    if not bad:
        print(
            f"Review files in order: {len(paths)}"
            + (f", {old} of an older version" if old else "")
        )
    return 1 if bad else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("show", "new"):
        sub = commands.add_parser(name)
        sub.add_argument("domain", metavar="integration")
        sub.add_argument("region", nargs="?", default="main")
        if name == "new":
            sub.add_argument("--login", required=True)
            sub.add_argument("--write", action="store_true")
            sub.add_argument("--into", type=Path, default=ROOT)
    commands.add_parser("code").add_argument("domain", metavar="integration")
    commands.add_parser("check").add_argument("files", nargs="*", type=Path)
    args = parser.parse_args()
    if args.command == "show":
        print(show(_pick(args)))
        return 0
    if args.command == "code":
        return _code(args)
    return _new(args) if args.command == "new" else _check(args)


if __name__ == "__main__":
    sys.exit(main())
