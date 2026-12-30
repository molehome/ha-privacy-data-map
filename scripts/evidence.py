"""Where in a policy each answer comes from: kb/evidence/<domain>.yaml.

    python scripts/evidence.py check [--pages DIR] [domain ...]
    python scripts/evidence.py page-name <url>

Only a location is kept: the heading, and the first and last few words of the passage. That is enough to
open the policy there, highlighted, without copying companies' text into this repository. The files stay out
of kb.json and out of an entry's version, so adding one never costs a medal.

With --pages, every passage is looked for in the saved text of its page (DIR/<page-name>.txt).
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import quote

import yaml

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "kb"
MAX_WORDS = 8
MAX_PASSAGE = 3000
NOTHING_TO_POINT_AT = {"not_stated", "not_checked", "not_applicable"}
SILENT = re.compile(r"(?:not|none) stated(?: in the policy)?\.?", re.I)


def page_name(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:12]


def squash(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"[\W_]+", " ", text).strip()


def link(source: str, item: dict) -> str:
    """The source, opened at the passage. Browsers that can't do that open the page."""

    def part(text: str) -> str:
        return quote(text, safe="").replace("-", "%2D")

    base, _, fragment = source.partition("#")
    if fragment or base.lower().endswith(".pdf"):
        return source
    end = f",{part(item['to'])}" if item.get("to") else ""
    return f"{base}#:~:text={part(item['from'])}{end}"


def needed(block: dict) -> dict[str, str]:
    """Every statement that has a passage behind it, with its source."""
    out = {
        f"controllers.{i}": c["source"]
        for i, c in enumerate(block.get("controllers") or [])
    }
    for key in ("stated_data", "recipients", "regions", "transfers"):
        item = block.get(key)
        if item and not SILENT.fullmatch(item["statement"].strip()):
            out[key] = item["source"]
    for i, r in enumerate(block.get("retention") or []):
        if not SILENT.fullmatch(r["period"].strip()):
            out[f"retention.{i}"] = r["source"]
    for key, item in (block.get("answers") or {}).items():
        if item.get("answer") not in NOTHING_TO_POINT_AT and not SILENT.fullmatch(
            item["statement"].strip()
        ):
            out[f"answers.{key}"] = item["source"]
    return out


def unread(block: dict) -> bool:
    """Whether the policy couldn't be read, so older facts have no passage behind them yet."""
    answers = [
        a["answer"] for a in (block.get("answers") or {}).values() if "answer" in a
    ]
    return bool(answers) and set(answers) == {"not_checked"}


def found(page: str, item: dict) -> bool:
    """Whether the passage is on the page: its first words, then its last words soon after."""
    page = f" {squash(page)} "
    start, end = squash(item["from"]), squash(item.get("to") or "")
    at = page.find(f" {start} ")
    while at >= 0:
        if not end or f" {end} " in page[at : at + MAX_PASSAGE]:
            return True
        at = page.find(f" {start} ", at + 1)
    return False


def passage_problems(item: object, source: str, pages: Path | None) -> list[str]:
    allowed = {"section", "from", "to"}
    if not isinstance(item, dict) or not {"from"} <= set(item) <= allowed:
        return ["use section, from and to"]
    if not str(item["from"] or "").strip():
        return ["needs the first words of the passage"]
    out = []
    if any(len(str(item.get(p) or "").split()) > MAX_WORDS for p in ("from", "to")):
        out.append(f"at most {MAX_WORDS} words at each end")
    if pages:
        text = pages / f"{page_name(source)}.txt"
        if not text.exists():
            out.append(f"page not saved: {source}")
        elif not found(text.read_text(), item):
            out.append(f"passage not found on {source}")
    return out


def problems(domain: str, pages: Path | None = None) -> list[str]:
    entry = yaml.safe_load((KB / f"{domain}.yaml").read_text())
    blocks = {"main": entry, **(entry.get("by_region") or {})}
    path = KB / "evidence" / f"{domain}.yaml"
    if "answers" not in entry:
        return [f"{domain}: evidence without answers"] if path.exists() else []
    if not path.exists():
        return [f"{domain}: no evidence file"]
    data = yaml.safe_load(path.read_text())
    out = []
    if set(data) != {"domain", "policies"} or data["domain"] != domain:
        return [f"{domain}: needs exactly domain and policies"]
    if set(data["policies"]) != set(blocks):
        return [f"{domain}: policies must be {', '.join(blocks)}"]
    for name, block in blocks.items():
        want, have = needed(block), data["policies"][name] or {}
        out += [
            f"{domain}/{name}: {k}: no passage given"
            for k in want
            if k not in have and not unread(block)
        ]
        out += [
            f"{domain}/{name}: {k}: nothing to point at" for k in have if k not in want
        ]
        for key, item in have.items():
            if key in want:
                out += [
                    f"{domain}/{name}: {key}: {p}"
                    for p in passage_problems(item, want[key], pages)
                ]
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("check", "page-name"))
    parser.add_argument("names", nargs="*")
    parser.add_argument("--pages", type=Path)
    args = parser.parse_args()
    if args.command == "page-name":
        print("\n".join(page_name(u) for u in args.names))
        return 0
    names = args.names or sorted(
        p.stem for p in KB.glob("*.yaml") if not p.name.startswith("_")
    )
    out = [p for n in names for p in problems(n, args.pages)]
    print("\n".join(out) or f"Evidence is in order for {len(names)} entries")
    return 1 if out else 0


if __name__ == "__main__":
    sys.exit(main())
