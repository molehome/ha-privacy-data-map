"""Open, update or close one issue listing reviews held for a person to look at.

Runs from held-reviews.yml. Proves itself to privacydatamap.org with the
workflow's OIDC token, so no secret is stored anywhere.
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
import os
import subprocess
import sys
import urllib.request

SITE = "https://privacydatamap.org"
LABEL = "held-reviews"
TITLE = "Reviews waiting for you"
REASONS = {
    "network": "a second review from the same network",
    "burst": "several reviews from one connection in a short time",
    "quick": "sent within a minute of opening the form",
    "no_sources": "sent without opening any source",
    "disputes": "more disputes in a day than one reviewer or network can count",
    "servers": "a person has to look at it first",
}


def http(method: str, url: str, token: str) -> dict:
    req = urllib.request.Request(
        url, method=method, data=b"{}" if method == "POST" else None
    )
    req.add_header("authorization", f"Bearer {token}")
    req.add_header("content-type", "application/json")
    req.add_header("user-agent", "privacydatamap-held-reviews")
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read())


def gh(*args: str) -> str:
    return subprocess.run(
        ["gh", *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def main() -> None:
    req = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=" + SITE
    oidc = http("GET", req, os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"])["value"]
    held = http("POST", f"{SITE}/api/held", oidc)["held"]
    repo = os.environ["GITHUB_REPOSITORY"]
    existing = gh(
        "issue",
        "list",
        "-R",
        repo,
        "--label",
        LABEL,
        "--state",
        "open",
        "--json",
        "number",
        "-q",
        ".[0].number",
    )

    if not held:
        if existing:
            gh(
                "issue",
                "close",
                existing,
                "-R",
                repo,
                "-c",
                "No reviews are waiting any more.",
            )
        print("No held reviews.")
        return

    rows = []
    for h in held:
        when = (
            datetime.fromtimestamp(h["oldest"] / 1000, tz=UTC).strftime("%d %b %Y")
            if h.get("oldest")
            else "unknown"
        )
        rows.append(
            f"| `{h['domain']}` | {h['n']} | {REASONS.get(h['reason'], h['reason'])} | {when} |"
        )
    body = "\n".join(
        [
            "These reviews were confirmed but held, so they don't count towards medals yet.",
            "",
            "| Entry | Held | Why | Oldest |",
            "| --- | --- | --- | --- |",
            *rows,
            "",
            "Maintainer: release or reject them on the PDM Management page. "
            "This issue closes by itself at the next check after the last one is dealt with.",
        ]
    )
    if existing:
        gh("issue", "edit", existing, "-R", repo, "--body", body)
    else:
        gh(
            "issue",
            "create",
            "-R",
            repo,
            "--title",
            TITLE,
            "--label",
            LABEL,
            "--body",
            body,
        )
    print(f"{sum(h['n'] for h in held)} held review(s).")


if __name__ == "__main__":
    try:
        main()
    except Exception as err:
        sys.exit(f"held-reviews failed: {err}")
