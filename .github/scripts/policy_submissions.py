"""Keep one GitHub issue per integration that has had a privacy-policy link sent for it.

Runs from policy-submissions.yml. Reads the links from privacydatamap.org with the
workflow's OIDC token (no stored secret). Links are shown as code, not as clickable
links, and only https URLs reach this script.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

import yaml

SITE = "https://privacydatamap.org"
LABEL = "policy-submission"
DOMAIN_RE = re.compile(r"^[a-z0-9_]{1,64}$")
URL_RE = re.compile(r"^https://[^\s`<>]{1,300}$")
TITLE = "Privacy policy link sent: {}"


def http(method: str, url: str, token: str) -> dict:
    req = urllib.request.Request(
        url, method=method, data=b"{}" if method == "POST" else None
    )
    req.add_header("authorization", f"Bearer {token}")
    req.add_header("content-type", "application/json")
    req.add_header("user-agent", "privacydatamap-policy-links")
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read())


def gh(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(
        ["gh", *args], check=True, capture_output=True, text=True, input=stdin
    ).stdout.strip()


def main() -> int:
    repo = os.environ["GITHUB_REPOSITORY"]
    req = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=" + SITE
    oidc = http("GET", req, os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"])["value"]
    subs = http("POST", f"{SITE}/api/policy-submissions/pending", oidc)["submissions"]
    listed = yaml.safe_load(Path("kb/_no-policy.yaml").read_text()) or {}

    by_domain: dict[str, list[dict]] = {}
    for s in subs:
        if DOMAIN_RE.match(str(s.get("domain"))) and URL_RE.match(str(s.get("url"))):
            by_domain.setdefault(s["domain"], []).append(s)

    issues = json.loads(
        gh(
            "issue",
            "list",
            "-R",
            repo,
            "--label",
            LABEL,
            "--state",
            "all",
            "--limit",
            "500",
            "--json",
            "number,title,state,body",
        )
    )
    existing = {}
    for i in issues:
        m = re.fullmatch(r"Privacy policy link sent: ([a-z0-9_]{1,64})", i["title"])
        if m:
            existing[m.group(1)] = i

    for domain, links in sorted(by_domain.items()):
        if domain not in listed:
            continue
        lines = [
            f"Someone sent a privacy policy link for **{listed[domain]['name']}** (`{domain}`), "
            f"listed on [No privacy policy found]({SITE}/no-policy/).",
            "",
            "Links sent (check each page before using it):",
            "",
        ]
        lines += [f"- `{s['url']}` (first sent {s['first']})" for s in links]
        lines += [
            "",
            "If a link is a real privacy policy for this service: write `kb/"
            + domain
            + ".yaml` from it, "
            "remove the integration from `kb/_no-policy.yaml`, and this issue closes itself.",
        ]
        body = "\n".join(lines)
        issue = existing.get(domain)
        if issue is None:
            gh(
                "issue",
                "create",
                "-R",
                repo,
                "--title",
                TITLE.format(domain),
                "--label",
                LABEL,
                "--body-file",
                "-",
                stdin=body,
            )
            print(f"Opened issue for {domain}")
        elif issue["state"] == "OPEN" and issue.get("body") != body:
            gh(
                "issue",
                "edit",
                str(issue["number"]),
                "-R",
                repo,
                "--body-file",
                "-",
                stdin=body,
            )
            print(f"Updated {domain}")

    for domain, issue in existing.items():
        if issue["state"] == "OPEN" and domain not in listed:
            gh(
                "issue",
                "close",
                str(issue["number"]),
                "-R",
                repo,
                "--reason",
                "completed",
                "--comment",
                f"{domain} is no longer on the no-policy list: {SITE}/kb/{domain}/",
            )
            print(f"Closed {domain}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
