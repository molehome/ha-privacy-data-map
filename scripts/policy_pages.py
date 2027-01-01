"""Every policy page we cite, how to open it, and whether it has changed since it was read.

    python scripts/policy_pages.py check [integration ...] [--from US]   open the pages and compare. Writes nothing
    python scripts/policy_pages.py save [integration ...] [--from US]    keep how the pages look now
    python scripts/policy_pages.py list                                  pages that are missing from the list, or left over

kb/_pages.yaml says how each page can be opened. kb/pages.json has what each one looked like when it was saved:
the number of words, the date on it, and a short hash of each sentence. Never the text, which is the company's.

"save" refuses a page that lost a passage we rely on. Read it again first: docs/COLLECTING-POLICIES.md.
A page that couldn't be opened is always named. It never counts as unchanged.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import UTC, datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import time
from typing import NamedTuple
import unicodedata
from urllib.parse import urlsplit
import urllib.request

import yaml

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "kb"
LIST = KB / "_pages.yaml"
SAVED = KB / "pages.json"
WAYS = {
    "download": "a program can download it",
    "browser": "its text only appears in a browser, or it refuses downloads",
    "person": "a person has to open it: the site doesn't allow automated readers",
    "pdf": "a PDF",
}
VARIES = {
    "no": "the same in the UK and the US",
    "address": "the country is in the address",
    "visitor": "the same address shows something else in another country",
    "unknown": "not compared",
}
WHERE = "https://www.cloudflare.com/cdn-cgi/trace"
MIN_WORDS = 8  # shorter pieces are menus and buttons
# So few words can't be a policy: a page that needs a script, or a bot check.
MIN_PAGE = 150
DATE = re.compile(
    r"(?:last\s+(?:updated|modified|revised|changed?)|updated(?:\s+on)?|effective(?:\s+(?:date|as\s+of|from))?|version(?:\s+of)?|as\s+of)"
    r"[\s:]*((?:\d{1,2}(?:st|nd|rd|th)?[\s./-]+)?(?:[A-Z][a-z]{2,8}\.?|\d{1,2})[\s./-]+(?:\d{1,2}(?:st|nd|rd|th)?,?[\s./-]+)?\d{4})",
    re.IGNORECASE,
)


def load(path: str):
    spec = importlib.util.spec_from_file_location(Path(path).stem, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


evidence = load("scripts/evidence.py")
# It already opens pages safely for pull requests: public addresses only, robots.txt first, limits on size and time.
review_pr = load(".github/scripts/review_pr.py")


class Use(NamedTuple):
    """Where we cite a page, and a passage of it that we rely on."""

    policy: str
    statement: str
    passage: dict


class Look(NamedTuple):
    """What a page looks like, without its text."""

    words: int
    date: str
    sentences: frozenset[str]


def cited() -> dict[str, list[Use]]:
    """Every page that an entry names as a policy, with the passages on it."""
    out: dict[str, list[Use]] = {}
    for path in sorted(KB.glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        entry = yaml.safe_load(path.read_text())
        places = KB / "evidence" / path.name
        places = (yaml.safe_load(places.read_text()) if places.exists() else {}) or {}
        for region, block in {
            "main": entry,
            **(entry.get("by_region") or {}),
        }.items():
            key = path.stem if region == "main" else f"{path.stem}@{region.lower()}"
            for policy in block.get("policies") or []:
                out.setdefault(policy["url"], []).append(Use(key, "", {}))
            found = (places.get("policies") or {}).get(region) or {}
            for statement, source in evidence.needed(block).items():
                if statement in found and source in out:
                    out[source].append(Use(key, statement, found[statement]))
    return out


def sentences(text: str) -> dict[str, str]:
    """A short hash of each sentence, and the sentence, which is only ever printed."""
    out = {}
    for piece in re.split(r"[.!?;:\n]+", unicodedata.normalize("NFKC", text)):
        # A long number is a page's own counter or an id, and new on every visit.
        plain = re.sub(r"\d{7,}", "0", evidence.squash(piece))
        if len(plain.split()) >= MIN_WORDS:
            out[hashlib.blake2b(plain.encode(), digest_size=3).hexdigest()] = " ".join(
                piece.split()
            )
    return out


def look(text: str) -> Look:
    found = DATE.search(" ".join(text.split()))
    return Look(
        len(evidence.squash(text).split()),
        " ".join(found[1].split()) if found else "",
        frozenset(sentences(text)),
    )


def there(text: str, passage: dict) -> bool:
    """Whether a passage is on the page. Chinese has no spaces, so tags there can add or remove some."""
    if evidence.found(text, passage):
        return True
    start = evidence.squash(passage["from"])
    if start.isascii():
        return False
    parts = [start, evidence.squash(passage.get("to") or "")]
    page = evidence.squash(text).replace(" ", "")
    return all(p.replace(" ", "") in page for p in parts)


def lost(text: str, uses: list[Use]) -> list[str]:
    """Statements whose passage isn't on the page any more."""
    return sorted(
        {
            f"{u.policy}: {u.statement}"
            for u in uses
            if u.statement and not there(text, u.passage)
        }
    )


class Reader:
    """Opens pages, one at a time for each site, and says why when it can't."""

    def __init__(self, pages=None) -> None:
        self.last: dict[str, float] = {}
        self.ended = ""
        self.pages = pages or review_pr.Pages(send=self._send)

    def _send(self, url: str, address: str, deadline: float):
        self.ended = url
        return review_pr.request(url, address, deadline)

    def text(self, url: str) -> tuple[str | None, str]:
        """The page's words and the address it ended at, or None and the reason."""
        host = urlsplit(url).hostname or ""
        time.sleep(max(0.0, self.last.get(host, 0.0) + 2 - time.monotonic()))
        try:
            text = self.pages._page(url.partition("#")[0])
        except review_pr.Unread as err:
            return None, str(err)
        finally:
            self.last[host] = time.monotonic()
        if len(evidence.squash(text).split()) < MIN_PAGE:
            return None, "almost no text: it needs a browser, or it is a bot check"
        return text, self.ended


def country() -> str:
    """Where this computer seems to be, from its internet address."""
    req = urllib.request.Request(WHERE, headers={"user-agent": "privacydatamap"})
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            found = re.search(rb"^loc=([A-Z]{2})$", res.read(4096), re.MULTILINE)
    except OSError:
        found = None
    if not found:
        raise SystemExit("Can't tell which country this is. Say it with --from.")
    return found[1].decode()


def hashes(saved: dict) -> set[str]:
    """The sentences of a saved page: six characters each."""
    text = saved["sentences"]
    return {text[i : i + 6] for i in range(0, len(text), 6)}


def compare(before: dict, now: Look) -> list[str]:
    """What is different, in words. Nothing if it is the same."""
    old = hashes(before)
    new, gone = now.sentences - old, old - now.sentences
    out = []
    if before["date"] != now.date:
        out.append(
            f"the date was {before['date'] or 'missing'}, now {now.date or 'missing'}"
        )
    if new or gone:
        out.append(f"{len(new)} sentences new or changed, {len(gone)} gone")
    return out


def saved_form(page: Look, where: str, ended: str, url: str) -> dict:
    out = {
        "checked": datetime.now(UTC).date().isoformat(),
        "date": page.date,
        "from": where,
        "sentences": "".join(sorted(page.sentences)),
        "words": page.words,
    }
    if ended.rstrip("/") != url.partition("#")[0].rstrip("/"):
        out["ends_at"] = ended
    return out


def list_problems(listed: dict[str, dict], uses: dict[str, list[Use]]) -> list[str]:
    """What is wrong with kb/_pages.yaml."""
    out = [f"not in kb/_pages.yaml: {u}" for u in sorted(uses.keys() - listed.keys())]
    out += [f"no entry uses it: {u}" for u in sorted(listed.keys() - uses.keys())]
    for url, page in sorted(listed.items()):
        if set(page) - {"way", "varies", "from", "policies", "why"}:
            out.append(f"{url}: unknown field")
        if page.get("way") not in WAYS or page.get("varies") not in VARIES:
            out.append(f"{url}: way or varies isn't one of the known ones")
        if page.get("varies") == "visitor" and not page.get("from"):
            out.append(f"{url}: say which country sees this one, in from")
        if page.get("way") != "download" and not page.get("why"):
            out.append(f"{url}: say why it can't be downloaded")
    return out


def listing() -> dict[str, dict]:
    return yaml.safe_load(LIST.read_text()) or {}


def before() -> dict[str, dict]:
    return json.loads(SAVED.read_text()) if SAVED.exists() else {}


def opened(url: str, page: dict, where: str, reader: Reader) -> tuple[str | None, str]:
    """The page's words and where it ended, or None and why it wasn't opened."""
    if page["way"] != "download":
        return None, WAYS[page["way"]]
    if page.get("from") and page["from"] != where:
        return None, f"it has to be opened from {page['from']}, and this is {where}"
    return reader.text(url)


def verdict(command: str, old: dict | None, missing: list[str], said: list[str]) -> str:
    """One word for what happened to a page that could be opened."""
    if command == "save":
        return "not saved" if missing else "saved"
    if old is None:
        return "never saved"
    return "changed" if said else "the same"


def run(command: str, only: list[str], where: str, reader: Reader | None = None) -> int:
    """Open the pages and compare them, or save how they look."""
    uses, listed, saved = cited(), listing(), before()
    reader, counts = reader or Reader(), Counter()
    for url, page in sorted(listed.items()):
        used = uses.get(url, [])
        if only and not {u.policy.partition("@")[0] for u in used} & set(only):
            continue
        # What another country sees at this address belongs to other policies.
        used = [u for u in used if u.policy in page.get("policies", [u.policy])]
        title = f"{url} ({', '.join(sorted({u.policy for u in used}))})"
        text, ended = opened(url, page, where, reader)
        if text is None:
            counts["not opened"] += 1
            print(f"NOT OPENED: {title}\n    {ended}")
            continue
        now, missing, old = look(text), lost(text, used), saved.get(url)
        said = [f"passage gone: {m}" for m in missing]
        said += compare(old, now) if old else []
        what = verdict(command, old, missing, said)
        counts[what] += 1
        if what == "saved":
            form = saved_form(now, where, ended, url)
            if not old or said or old.get("ends_at") != form.get("ends_at"):
                saved[url] = form
        elif what != "the same":
            print(f"{what.upper()}: {title}", *said, sep="\n    ")
        if what == "changed":
            known = hashes(old)
            for key, sentence in sentences(text).items():
                if key not in known:
                    print(f"      new: {sentence[:300]}")
    if command == "save":
        keep = {u: saved[u] for u in sorted(saved) if u in listed}
        SAVED.write_text(json.dumps(keep, indent=1, ensure_ascii=False) + "\n")
    print(", ".join(f"{n} {what}" for what, n in sorted(counts.items())) or "No pages")
    return 1 if counts["changed"] or counts["not saved"] else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check", "save", "list"))
    parser.add_argument("only", nargs="*", metavar="integration")
    parser.add_argument(
        "--from", dest="where", metavar="XX", help="the country this runs in"
    )
    args = parser.parse_args()
    if args.command == "list":
        out = list_problems(listing(), cited())
        print("\n".join(out) or f"{len(listing())} pages, all in order")
        return 1 if out else 0
    return run(args.command, args.only, args.where or country())


if __name__ == "__main__":
    sys.exit(main())
