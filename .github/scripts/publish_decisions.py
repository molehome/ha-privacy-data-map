"""Publish what the team decided on manage.privacydatamap.org (docs/MANAGE.md).

    publish_decisions.py claim                 fetch approved decisions, as one line of JSON
    publish_decisions.py apply <work> <out>    put them into kb/, one at a time; write what became of each
    publish_decisions.py github <work> <out>   reply on issues and close them, look at pull requests
    publish_decisions.py report <work> <out>   wait for the website, then tell the dashboard

Runs in publish-decisions.yml. It proves who it is with the workflow's OIDC token, so no secret is stored. Decisions are
data: they are never put into a shell command, and everything is checked again here by the same scripts as always.
"""

from __future__ import annotations

from datetime import UTC, datetime
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit
import urllib.request

import yaml

ROOT = Path(__file__).resolve().parents[2]
MANAGE = "https://manage.privacydatamap.org"
SITE = "https://privacydatamap.org"
KB = ROOT / "kb"
KEY_RE = re.compile(r"[a-z0-9_]{1,64}(@(eu|gb|us|ca|au))?")
ID_RE = re.compile(r"[0-9a-f-]{36}")
HASH_RE = re.compile(r"[0-9a-f]{16}")
NOT_STATED = "Not stated in the policy."
WAIT_SECONDS = 20 * 60
MAX_DECISIONS = 20
MAX_REPLY = 1000
# This job can write to every issue and pull request. So it checks for itself that one is about the knowledge
# base: if someone took over the dashboard, bugs and security reports would still be out of their reach.
ISSUE_LABELS = {"knowledge-base", "kb-review"}
NEVER = re.compile(r"bug|security|vulnerab", re.IGNORECASE)
# What a merged review file can be, and nothing else. Its author's own.
REVIEW_FILE = r"reviews/[a-z0-9_]+/(main|eu|gb|us|ca|au)/{}\.yaml"


class Problem(Exception):
    """This one goes back to a person, with these words."""


def module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    out = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(out)
    return out


# ---------------------------------------------------------------- the dashboard
def http(method: str, url: str, token: str | None = None, data: dict | None = None):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, method=method, data=body)
    if token:
        req.add_header("authorization", f"Bearer {token}")
    req.add_header("content-type", "application/json")
    req.add_header("user-agent", "privacydatamap-publish-decisions")
    with urllib.request.urlopen(req, timeout=60) as res:
        return json.loads(res.read())


def oidc() -> str:
    url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=" + MANAGE
    return http("GET", url, os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"])["value"]


def claim() -> dict:
    work = http("POST", f"{MANAGE}/api/publish/claim", oidc(), {})
    good = [
        d
        for d in work["decisions"]
        if ID_RE.fullmatch(d["id"]) and (not d["key"] or KEY_RE.fullmatch(d["key"]))
    ]
    return {"lease": work["lease"], "decisions": good[:MAX_DECISIONS]}


# ---------------------------------------------------------------- the knowledge base
def snapshot() -> dict[Path, bytes]:
    paths = [
        *KB.glob("*.yaml"),
        *(KB / "evidence").glob("*.yaml"),
        *(KB / "endpoints").glob("*.yaml"),
        KB / "readings.json",
    ]
    return {p: p.read_bytes() for p in paths if p.exists()}


def restore(before: dict[Path, bytes]) -> None:
    for path in snapshot():
        if path not in before:
            path.unlink()
    for path, content in before.items():
        if path.read_bytes() != content:
            path.write_bytes(content)


def correct(decision: dict, disputes) -> str:
    """Put accepted wording into an entry. Returns its new version."""
    key, wording = decision["key"], decision["wording"]
    if not isinstance(wording, dict) or not all(
        isinstance(fields, dict)
        and all(isinstance(text, str) for text in fields.values())
        for fields in wording.values()
    ):
        raise Problem("The wording couldn't be read.")
    try:
        view = disputes.load(key)[2]
        if view["hash"] != decision["entry_hash"]:
            # An earlier run may have got this far and then stopped. Additions can't be
            # recognised, so those go back to a person.
            if all(
                disputes.current(view, sid) == fields for sid, fields in wording.items()
            ):
                return view["hash"]
            raise Problem("The entry has changed since this was accepted.")
        item = {
            "review_id": decision["id"],
            "key": key,
            "entry_hash": decision["entry_hash"],
            "wording": wording,
        }
        return disputes.apply([item])[0]["new_hash"]
    except disputes.Refused as err:
        raise Problem(str(err)) from err


def list_page(url: str) -> None:
    """Put a policy page in kb/_pages.yaml, which has every one that an entry names. A test fails without it."""
    path = KB / "_pages.yaml"
    # The explanation at the top stays as it is.
    top, _, body = path.read_text().partition("\n\n")
    pages = yaml.safe_load(body) or {}
    if url in pages:
        return
    host = urlsplit(url).hostname
    closed = [
        p["why"]
        for u, p in pages.items()
        if p["way"] == "person" and urlsplit(u).hostname == host
    ]
    # Nobody has compared it in other countries yet. If it can't be downloaded after all, the next check says so.
    page = {"varies": "unknown", "way": "download"}
    if closed:
        page |= {"way": "person", "why": closed[0]}
    elif urlsplit(url).path.lower().endswith(".pdf"):
        page |= {"way": "pdf", "why": "A PDF"}
    text = yaml.safe_dump({**pages, url: page}, sort_keys=True, allow_unicode=True)
    path.write_text(f"{top}\n\n{text}")


def place(decision: dict, before: dict, block: dict) -> None:
    """Say where on the page each changed statement is, in kb/evidence/. `before`: what the entry said until now."""
    domain, _, region = decision["key"].partition("@")
    path = KB / "evidence" / f"{domain}.yaml"
    if not path.exists():
        return
    places = yaml.safe_load(path.read_text())
    name = region.upper() or "main"
    where = places["policies"][name] = places["policies"].get(name) or {}
    wanted = module("evidence", ROOT / "scripts" / "evidence.py").needed(block)
    given = decision.get("evidence") or {}
    added: dict[str, int] = {}
    for sid in decision["wording"]:
        field, _, position = sid.partition(".")
        key = sid
        if position.startswith("new"):  # it went to the end of its list
            key = f"{field}.{len(before.get(field) or []) + added.get(field, 0)}"
            added[field] = added.get(field, 0) + 1
        if key not in wanted:
            where.pop(key, None)
        elif sid in given:
            where[key] = given[sid]
    path.write_text(
        yaml.safe_dump(places, sort_keys=False, allow_unicode=True, width=110)
    )


def block_of(key: str) -> tuple[Path, dict, dict]:
    """An entry's file, the entry, and the part of it that is this policy."""
    domain, _, region = key.partition("@")
    path = KB / f"{domain}.yaml"
    entry = yaml.safe_load(path.read_text())
    return path, entry, entry["by_region"][region.upper()] if region else entry


def correct_and_place(decision: dict, disputes) -> str:
    """Accepted wording, and where on the page it is. Returns the entry's new version."""
    before = disputes.load(decision["key"])[2]["data"]
    version = correct(decision, disputes)
    place(decision, before, block_of(decision["key"])[2])
    return version


def correct_from_page(decision: dict, disputes) -> str:
    """Change single statements from a page that someone sent. Returns the entry's new version.

    The wording goes in as for a dispute. Then each changed statement gets its source and its passage.
    """
    key, page = decision["key"], decision["source"]
    before = disputes.load(key)[2]["data"]
    correct(decision, disputes)
    path, entry, block = block_of(key)
    new_page = page["url"] not in [p["url"] for p in block["policies"]]
    if new_page:
        block["policies"].append({k: page[k] for k in ("title", "url", "version")})
        list_page(page["url"])
        # Nobody has read this one twice, so the policy gives up its Bronze medal (docs/AI-REVIEW.md).
        block.pop("settled", None)
    for sid in decision["wording"]:
        field, _, position = sid.partition(".")
        item = block[field]
        if position:
            item = item[int(position) if position.isdecimal() else position]
        item["source"] = page["url"]
    disputes.write(path, entry)
    place(decision, before, block)
    readings = KB / "readings.json"
    if new_page and readings.exists():
        records = json.loads(readings.read_text())
        if records.pop(key, None):
            text = json.dumps(records, indent=1, sort_keys=True, ensure_ascii=False)
            readings.write_text(text + "\n")
    disputes.keep_records(entry["domain"], "A person corrected it from the policy")
    return disputes.load(key)[2]["hash"]


def sourced(item: dict, url: str, answer: bool = False) -> dict:
    out = {"answer": item["answer"]} if answer else {}
    return {**out, "statement": item["statement"], "source": url}


def add_entry(decision: dict, disputes) -> str:
    """Write a new entry from the dashboard's draft. Returns its version."""
    domain, draft = decision["key"], decision["draft"]
    if not domain or not draft or "@" in domain:
        raise Problem("It doesn't say which integration this is.")
    path = KB / f"{domain}.yaml"
    if path.exists():
        view = disputes.load(domain)[2]
        if (
            view["data"].get("vendor") == draft["vendor"]
            and view["data"]["policies"][0]["url"] == (draft["policy"]["url"])
        ):
            return view["hash"]  # an earlier run got this far
        raise Problem("There is an entry for this already.")
    known = json.loads((ROOT / "site" / "data" / "integrations.json").read_text())
    if domain not in known:
        raise Problem("Home Assistant's lists have no integration with that domain.")
    url = draft["policy"]["url"]
    questions = yaml.safe_load((KB / "_questions.yaml").read_text())
    kinds = {
        q["field"][8:]: q["kind"]
        for q in questions
        if q["field"].startswith("answers.")
    }
    entry = {
        "domain": domain,
        "name": known[domain][0],
        "vendor": draft["vendor"],
        "status": "draft",
        "last_checked": datetime.now(UTC).date().isoformat(),
        "checked_by": "Privacy Data Map team",
        "reviewed_by": None,
        "scope": [draft["scope"]],
        "policies": [draft["policy"]],
        "controllers": [{**c, "source": url} for c in draft["controllers"]],
        **{
            f: sourced(draft[f], url)
            for f in ("stated_data", "recipients", "regions", "transfers")
        },
        "retention": [{**r, "source": url} for r in draft["retention"]],
        "answers": {
            k: sourced(draft["answers"][k], url, kind == "standard")
            for k, kind in kinds.items()
        },
    }

    def dump(value: dict) -> str:
        return yaml.safe_dump(value, sort_keys=False, allow_unicode=True, width=110)

    path.write_text(dump(entry))
    list_page(url)
    evidence = KB / "evidence" / f"{domain}.yaml"
    evidence.parent.mkdir(exist_ok=True)
    evidence.write_text(
        dump({"domain": domain, "policies": {"main": draft["evidence"]}})
    )
    # Every entry has a list of servers. This one says that nobody has looked yet; the next scan fills it in.
    servers = {
        "domain": domain,
        "checked": entry["last_checked"],
        "coverage": "none",
        "note": "The code hasn't been scanned for servers yet.",
        "vendor_domains": [],
        "hosts": [],
    }
    (KB / "endpoints" / f"{domain}.yaml").write_text(dump(servers))
    about = KB / "_about.yaml"
    text = {domain: {"text": draft["about"], "source": draft["about_source"]}}
    about.write_text(about.read_text().rstrip("\n") + "\n\n" + dump(text))
    if found := module("evidence", ROOT / "scripts" / "evidence.py").problems(domain):
        raise Problem("; ".join(found[:3]))
    return disputes.load(domain)[2]["hash"]


def apply(work: dict) -> list[dict]:
    """Each decision by itself, so that one that can't be published doesn't hold up the rest."""
    disputes = module("disputes", ROOT / "scripts" / "disputes.py")
    build_kb = module("build_kb", ROOT / "scripts" / "build_kb.py")
    passages = module("evidence", ROOT / "scripts" / "evidence.py").problems
    out = []
    for d in work["decisions"]:
        before = snapshot()
        result = {"id": d["id"], "ok": True}
        domain = d["key"].partition("@")[0]
        try:
            if d["action"] == "accept" and d.get("wording") is not None:
                missing = set(passages(domain))
                change = correct_from_page if d.get("source") else correct_and_place
                result["new_hash"] = change(d, disputes)
                # Found here, so that it goes back to a person instead of failing the whole run's checks.
                if found := sorted(set(passages(domain)) - missing):
                    raise Problem(f"Where it is on the page: {'; '.join(found[:3])}")
            elif d["action"] == "accept" and d["kind"] == "new_entry":
                result["new_hash"] = add_entry(d, disputes)
            build_kb.load_entries()  # stops if an entry breaks a rule
        except Problem as err:
            restore(before)
            result = {"id": d["id"], "ok": False, "problem": str(err)[:300]}
        except (
            SystemExit,
            AttributeError,
            OSError,
            LookupError,
            TypeError,
            ValueError,
        ) as err:
            restore(before)
            result = {"id": d["id"], "ok": False, "problem": f"Checks: {err}"[:300]}
        out.append(result)
    # Two decisions about one entry: the version that ends up on the site is the last one.
    for d, r in zip(work["decisions"], out, strict=True):
        if r.get("new_hash"):
            r["new_hash"] = disputes.load(d["key"])[2]["hash"]
    if any(r.get("new_hash") for r in out):
        build_kb.OUT.write_text(
            build_kb.render(build_kb.load_entries(), build_kb.load_medals())
        )
        subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "build_endpoints.py")],
            check=True,
            stdout=sys.stderr,
        )
    return out


# ---------------------------------------------------------------- GitHub
def gh(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(
        ["gh", *args], check=True, capture_output=True, text=True, input=stdin
    ).stdout.strip()


STANDARD = {
    "accept": "Thank you for spotting this, and for taking the time to tell us. We checked it against the policy and corrected the entry. The website shows it within a few minutes.",
    "new_entry": "Thank you for suggesting this. The entry is now published, and the website shows it within a few minutes. It helps everyone who uses this integration.",
    "reject": "Thank you for checking this against the policy. We looked at it again with care, and we're leaving the entry as it is, so this review won't count.\n\nHere is why: {why}\n\nDo you still see it differently? Then please review it again with the form on privacydatamap.org, and paste the words of the policy that show it. A person will look again.",
    "reject_held": "Thank you for taking the time to review this. We can't count this review.\n\nHere is why: {why}\n\nYou're welcome to review it again with the form on privacydatamap.org.",
    "reject_link": "Thank you for sending this policy. We compared it with our entry, and we're leaving the entry as it is.\n\nHere is why: {why}\n\nIf we missed something, please review the entry with the form on privacydatamap.org, and paste the words of the policy that show it. A person will look again.",
    "reject_entry": "Thank you for suggesting this. We looked into it, and we're not adding an entry for now.\n\nHere is why: {why}\n\nIf that changes, please suggest it again. We'd be glad to have another look.",
    "reject_pull": "Thank you for the work you put into this pull request. We read it, and we can't merge it as it is.\n\nHere is why: {why}\n\nIf you can change that, you're welcome to open a new one.",
    "approve_pull": "Thank you for the care you put into this review. A person on our team has read it and approved it. The next step is to merge it, and you'll hear from us here once it counts.",
    "close": "Thank you for your review. It is recorded and counts, and it helps people see what this integration does with their data. This issue is closed only because there is nothing left to do here. To change your review, reopen the issue first and then edit it.",
}


def reply(d: dict, usual: str) -> str:
    """What to say. @ is broken up, so that it never sends anyone a notification by accident."""
    says = d.get("says")
    text = STANDARD[says if says in STANDARD else usual]
    message = str(d["reply"] or "").strip()[:MAX_REPLY]
    if "{why}" in text:
        # The dashboard asks for a reason. Without one, leave the sentence out instead of an empty one.
        parts = [p for p in text.split("\n\n") if message or "{why}" not in p]
        text = "\n\n".join(parts).replace("{why}", message)
    elif message:
        text = f"{text}\n\n{message}"
    return text.replace("@", "@\u200b")


def say_once(d: dict, repo: str, number: str, text: str) -> None:
    """A comment on an issue or pull request, which GitHub keeps together. Safe to run again."""
    marker = f"<!-- decision:{d['id']} -->"
    comments = gh(
        "api", "--paginate", f"repos/{repo}/issues/{number}/comments", "-q", ".[].body"
    )
    if marker not in comments:
        body = f"{text}\n\n{marker}"
        gh("issue", "comment", number, "-R", repo, "--body-file", "-", stdin=body)


def settle_issue(d: dict, repo: str) -> None:
    """Reply once, then close. Safe to run again."""
    number = str(int(d["issue"]))
    issue = json.loads(gh("api", f"repos/{repo}/issues/{number}"))
    if issue["state"] == "closed":
        return
    labels = {str(label["name"]) for label in issue["labels"]}
    if (
        "pull_request" in issue
        or not labels & ISSUE_LABELS
        or any(NEVER.search(label) for label in labels)
    ):
        raise Problem(
            "That issue isn't about the knowledge base, so it was left alone."
        )
    usual = (
        "new_entry"
        if d["kind"] == "new_entry" and d["action"] == "accept" and not d.get("wording")
        else d["action"]
    )
    say_once(d, repo, number, reply(d, usual))
    # "not planned" would withdraw a review that counts.
    reason = "completed" if d["action"] in {"accept", "close"} else "not planned"
    gh("issue", "close", number, "-R", repo, "--reason", reason)


REVIEW_CHECK = "Review check"  # the name of review-pr.yml


def why_not_merge(pr: dict, d: dict) -> str | None:
    """Why this pull request can't be merged as approved, or None."""
    login = str(d["login"])
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", login):
        return "We don't know who sent it."
    if (
        pr["state"] != "OPEN"
        or pr["isDraft"]
        or pr["baseRefName"] != "main"
        or pr["author"]["login"] != login
    ):
        return "It isn't open for merging into main any more."
    if pr["headRefOid"] != d["head"]:
        return "Something was pushed to it after it was approved. Look again."
    own = re.compile(REVIEW_FILE.format(re.escape(login.lower())))
    files = [f["path"] for f in pr["files"]]
    if (
        not files
        or len(files) >= 100
        or pr["changedFiles"] != len(files)
        or not all(own.fullmatch(f) for f in files)
    ):
        return "It changes more than the sender's own review files, so look at it on GitHub."
    checks = pr["statusCheckRollup"]
    results = {c.get("conclusion") or c.get("state") for c in checks}
    # GitHub leaves out a check that never started, and then the others look like all of them.
    reviewed = any(
        c.get("workflowName") == REVIEW_CHECK and c.get("conclusion") == "SUCCESS"
        for c in checks
    )
    if not reviewed or results - {"SUCCESS", "SKIPPED", "NEUTRAL"}:
        return "Its checks haven't all passed, or the review check didn't run."
    return None


PR_FIELDS = (
    "state,isDraft,baseRefName,author,headRefOid,files,changedFiles,statusCheckRollup"
)


def settle_pull(d: dict, repo: str) -> dict:
    number = str(int(d["pr"]))
    if d["action"] == "reject":
        fields = "state,files,changedFiles,labels"
        pr = json.loads(gh("pr", "view", number, "-R", repo, "--json", fields))
        if pr["state"] != "OPEN":
            return {"id": d["id"], "ok": True}
        files = [f["path"] for f in pr["files"]]
        if (
            not files
            or len(files) != pr["changedFiles"]
            or not all(f.startswith(("reviews/", "kb/")) for f in files)
            or any(NEVER.search(str(label["name"])) for label in pr["labels"])
        ):
            raise Problem("It changes more than reviews and entries: decide on GitHub.")
        gh(
            "pr",
            "close",
            number,
            "-R",
            repo,
            "--comment",
            reply(d, "reject_pull"),
        )
        return {"id": d["id"], "ok": True}
    pr = json.loads(gh("pr", "view", number, "-R", repo, "--json", PR_FIELDS))
    if pr["state"] == "MERGED":
        return {"id": d["id"], "ok": True}
    problem = why_not_merge(pr, d)
    # Only for a person's yes: what a trusted reviewer sends can be approved without one.
    if not problem and d.get("says") == "approve_pull":
        say_once(d, repo, number, reply(d, "approve_pull"))
    # A merge made here starts no other workflow, so the review wouldn't reach the website yet:
    # docs/MANAGE.md, "Not built".
    if not problem and os.environ.get("MERGE_REVIEWS") != "true":
        problem = "Everything checks out, but merging by itself is off. Merge it on GitHub and this goes away."
    if problem:
        return {"id": d["id"], "ok": False, "problem": problem}
    gh(
        "pr",
        "merge",
        number,
        "-R",
        repo,
        "--squash",
        "--match-head-commit",
        str(d["head"]),
    )
    return {"id": d["id"], "ok": True}


def github(work: dict, results: list[dict]) -> list[dict]:
    repo = os.environ["GITHUB_REPOSITORY"]
    done = {r["id"]: r for r in results}
    for d in work["decisions"]:
        if not done[d["id"]]["ok"]:
            continue
        try:
            if d.get("pr"):
                done[d["id"]] = settle_pull(d, repo)
            elif d.get("issue"):
                settle_issue(d, repo)
        except Problem as err:
            # What was published stays published: only the reply is left out.
            if done[d["id"]].get("new_hash"):
                print(f"{d['id']}: {err}", file=sys.stderr)
            else:
                done[d["id"]] = {"id": d["id"], "ok": False, "problem": str(err)}
        except (
            subprocess.CalledProcessError,
            KeyError,
            TypeError,
            ValueError,
        ) as err:
            print(f"{d['id']}: GitHub: {type(err).__name__}", file=sys.stderr)
            done[d["id"]] = {
                "id": d["id"],
                "ok": False,
                "retry": True,
                "problem": "GitHub didn't do what we asked.",
            }
    return list(done.values())


# ---------------------------------------------------------------- reporting
def wait_for_site(work: dict, results: list[dict]) -> None:
    keys = {d["id"]: d["key"] for d in work["decisions"]}
    want = {keys[r["id"]]: r["new_hash"] for r in results if r.get("new_hash")}
    end = time.monotonic() + WAIT_SECONDS
    while want and time.monotonic() < end:
        live = http("GET", f"{SITE}/data/kb.json")
        want = {k: h for k, h in want.items() if live.get(k, {}).get("hash") != h}
        if want:
            time.sleep(20)


def report(work: dict, results: list[dict] | None) -> None:
    if not results:  # a job before this one failed
        text = "The checks failed, or main changed meanwhile."
        results = [
            {"id": d["id"], "ok": False, "retry": True, "problem": text}
            for d in work["decisions"]
        ]
    else:
        wait_for_site(work, results)
    answer = http(
        "POST",
        f"{MANAGE}/api/publish/report",
        oidc(),
        {"lease": work["lease"], "results": results},
    )
    print(json.dumps(answer))


def load(text: str):
    return json.loads(text) if text.strip() else None


def main(args: list[str]) -> int:
    if args == ["claim"]:
        print(json.dumps(claim()))
        return 0
    if len(args) != 3 or args[0] not in {"apply", "github", "report"}:
        print(__doc__)
        return 2
    work = json.loads(Path(args[1]).read_text())
    out = Path(args[2])
    if args[0] == "apply":
        out.write_text(json.dumps(apply(work)))
    elif args[0] == "github":
        out.write_text(json.dumps(github(work, json.loads(out.read_text()))))
    else:
        report(work, load(out.read_text()) if out.exists() else None)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
