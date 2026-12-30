"""Send review files that were merged into main to privacydatamap.org, and say so on their pull request.

Runs in .github/workflows/review-merged.yml. A review file that was added or changed is sent; one that was
deleted is withdrawn. The site verifies this workflow's GitHub OIDC token, so no secret is stored anywhere.

Who sent a review is taken from the merged pull request, never from the file. A file that got onto main any
other way isn't sent. The files are untrusted text: they are parsed here, and never passed to a shell.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
MARKER = "<!-- privacydatamap-review-result -->"
STALE_WAIT = 30  # seconds between tries while the site catches up with main
STALE_TRIES = 20


def load(path: str):
    """A module of this repository."""
    spec = importlib.util.spec_from_file_location(Path(path).stem, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


review_pr = load(".github/scripts/review_pr.py")
kb_review = load(".github/scripts/kb_review.py")
review_file = load("scripts/review_file.py")


def git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(ROOT), *args], check=True, capture_output=True, text=True
    ).stdout


def changed(before: str, after: str) -> list[str]:
    """Review files that this push added, changed or deleted."""
    if not all(
        re.fullmatch(r"[0-9a-f]{40}", x) and int(x, 16) for x in (before, after)
    ):
        raise SystemExit("This push has no commit to compare with.")
    out = git(
        "diff", "--name-only", "--no-renames", "-z", before, after, "--", "reviews"
    )
    return [p for p in out.split("\0") if review_file.PATH.fullmatch(p)]


def pull_for(repo: str, path: str, head: str, get) -> dict | None:
    """The merged pull request that last touched a file, or None. path has passed PATH."""
    commits = get(f"/repos/{repo}/commits?sha={head}&path={path}&per_page=1")
    if not commits:
        return None
    pulls = get(f"/repos/{repo}/commits/{commits[0]['sha']}/pulls")
    merged = [
        p
        for p in pulls
        if p.get("merged_at")
        and p["base"]["ref"] == "main"
        and p["base"]["repo"]["full_name"] == repo
    ]
    return merged[0] if len(merged) == 1 else None


def upsert(path: str, review: dict, pull: dict, account: dict) -> dict:
    """What the site is told about a review."""
    servers = review["servers"]
    return {
        "action": "upsert",
        "path": path.removeprefix("reviews/"),
        "user_id": pull["user"]["id"],
        "login": pull["user"]["login"],
        "account_created_at": account["created_at"],
        "entry_version": review["entry_version"],
        "confirmed_by_person": review["confirmed_by_person"],
        "not_author": review["not_author"],
        "answers": {
            k: review_file.VERDICTS[a["verdict"]] for k, a in review["answers"].items()
        },
        "comment": review_file.comment_of(review),
        "servers": {
            "verdict": servers["verdict"],
            "version": review["servers_version"],
            "note": servers.get("note", ""),
        },
    }


def send(payload: dict, post, sleep=time.sleep) -> dict:
    """Send one review. Waits if the site doesn't have this version of the entry yet."""
    for attempt in range(STALE_TRIES):
        if attempt:
            sleep(STALE_WAIT)
        # A new token each time: they last only a few minutes.
        status, result = post(payload)
        if status != 200:
            raise RuntimeError(f"privacydatamap.org refused the review ({status})")
        if result.get("status") != "stale":
            return result
    raise RuntimeError("the site doesn't have this version of the entry")


def message(path: str, result: dict) -> str:
    """What happened to one review, in plain words."""
    name = f"`{review_pr.plain(path)}`"
    status = result.get("status")
    medal = kb_review.MEDALS.get(result.get("medal"), "unchanged")
    return {
        "counted": f"{name}: your review counts for 2 points. The entry is now **{medal}**.",
        "disputed": f"{name}: recorded. You found something that differs, so the entry shows **Disputed** until a "
        "person has compared it with the policy. If you're right, the entry is corrected and your review counts.",
        "held": f"{name}: recorded. A person looks at it before it counts.",
        "withdrawn": f"{name}: this review no longer counts.",
    }.get(
        status,
        f"{name}: this review couldn't be counted. {review_pr.plain(result.get('reason', ''))}",
    )


def handle(path: str, repo: str, head: str, get, post) -> tuple[int | None, str]:
    """Deal with one file as it is on main now. Gives the pull request and what to say there."""
    login = review_file.PATH.fullmatch(path)[3]
    pull = pull_for(repo, path, head, get)
    number = pull["number"] if pull else None
    own = bool(pull) and pull["user"]["login"].lower() == login
    file = ROOT / path
    if not file.is_symlink() and not file.exists():
        result = send(
            {
                "action": "withdraw",
                "path": path.removeprefix("reviews/"),
                "by_maintainer": not own,
            },
            post,
        )
        return number, message(path, result)
    if not own:
        return number, message(
            path, {"reason": "It has to come from the reviewer's own pull request."}
        )
    checked = review_file.check_file(file)
    if checked.problems or checked.stale:
        return number, message(
            path,
            {"reason": " ".join(checked.problems) or review_file.STALE},
        )
    account = get(f"/users/{login}")
    if account["id"] != pull["user"]["id"]:
        return number, message(path, {"reason": "That name is now another account's."})
    return number, message(
        path, send(upsert(path, checked.review, pull, account), post)
    )


def post(payload: dict) -> tuple[int, dict]:
    return kb_review.http(
        "POST", f"{kb_review.SITE}/api/github-review", kb_review.oidc_token(), payload
    )


def main() -> int:
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as fh:
        event = json.load(fh)
    repo = os.environ["GITHUB_REPOSITORY"]
    # Files are read as they are on main now, so a slow run can't put an older review back.
    head = git("rev-parse", "HEAD").strip()
    say: dict[int, list[str]] = {}
    failed = False
    for path in changed(event["before"], event["after"]):
        try:
            number, text = handle(path, repo, head, review_pr.api, post)
        except (
            review_pr.ApiError,
            RuntimeError,
            OSError,
            ValueError,
            KeyError,
            SystemExit,
        ) as err:
            print(f"{path}: {err}")
            failed = True
            continue
        print(text)
        if number:
            say.setdefault(number, []).append(text)
    for number, texts in say.items():
        body = "\n\n".join([MARKER, "Thank you for reviewing.", *texts])
        review_pr.upsert_comment(repo, number, MARKER, body)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
