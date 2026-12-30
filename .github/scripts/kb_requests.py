"""Keep one GitHub issue per integration requested on privacydatamap.org.

Runs from kb-requests.yml. Reads the public list at /api/requests (no secret
needed) and, for each integration:
- opens an issue the first time it is requested (threshold: 1 request);
- updates the request count in the issue when it changes;
- closes the issue once the integration has a knowledge-base entry.

Only domains from Home Assistant's own lists reach this script (the site
refuses anything else), and every value is checked again here before use.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

SITE = "https://privacydatamap.org"
LABEL = "kb-request"
DOMAIN_RE = re.compile(r"^[a-z0-9_]{1,64}$")
UNSAFE = re.compile(r"[<>\[\]`@\\|*_~#\r\n]")
MAX_NEW_PER_RUN = 15
COUNT_RE = re.compile(r"<!-- requests:(\d+) -->")


def title(domain: str) -> str:
    return f"Add to the knowledge base: {domain}"


def body(r: dict) -> str:
    docs = (
        f"https://www.home-assistant.io/integrations/{r['domain']}/"
        if r["kind"] == "core"
        else None
    )
    lines = [
        f"<!-- requests:{r['count']} -->",
        f"**{r['name']}** (`{r['domain']}`, {'built-in' if r['kind'] == 'core' else 'custom'} integration)",
        "",
        f"Requested **{r['count']}** time{'s' if r['count'] != 1 else ''} on "
        f"[privacydatamap.org]({SITE}/request/), most recently {r['last']}.",
    ]
    if docs:
        lines.append(f"Home Assistant docs: {docs}")
    lines += [
        "",
        "To write the entry, follow [kb/README.md](../blob/main/kb/README.md): draft every statement from the "
        "vendor's own policy, link each one to its source, and set `settled` only after a second, separate reading.",
        "",
        "_This issue is kept up to date automatically. It closes when the entry is published._",
    ]
    return "\n".join(lines)


def gh(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(
        ["gh", *args], check=True, capture_output=True, text=True, input=stdin
    ).stdout.strip()


def main() -> int:
    repo = os.environ["GITHUB_REPOSITORY"]
    req = urllib.request.Request(
        f"{SITE}/api/requests",
        headers={"accept": "application/json", "user-agent": "privacydatamap-requests"},
    )
    with urllib.request.urlopen(req, timeout=30) as res:
        requests = json.loads(res.read())["requests"]
    for r in requests:
        # Names come from Home Assistant's manifests; strip Markdown and mentions anyway.
        r["name"] = UNSAFE.sub("", str(r.get("name", "")))[:80] or r.get("domain", "")
    wanted = {
        r["domain"]: r
        for r in requests
        if DOMAIN_RE.match(str(r.get("domain", "")))
        and isinstance(r.get("count"), int)
        and r.get("kind") in ("core", "custom")
    }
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
            "1000",
            "--json",
            "number,title,state,body",
        )
    )
    by_domain = {}
    for issue in issues:
        m = re.fullmatch(
            r"Add to the knowledge base: ([a-z0-9_]{1,64})", issue["title"]
        )
        if m:
            by_domain[m.group(1)] = issue
    in_kb = {p.stem for p in Path("kb").glob("*.yaml") if not p.name.startswith("_")}

    opened = 0
    for domain, r in wanted.items():
        issue = by_domain.get(domain)
        if issue is None:
            if opened >= MAX_NEW_PER_RUN:
                continue
            gh(
                "issue",
                "create",
                "-R",
                repo,
                "--title",
                title(domain),
                "--label",
                LABEL,
                "--body-file",
                "-",
                stdin=body(r),
            )
            opened += 1
            print(f"Opened issue for {domain}")
        elif issue["state"] == "OPEN":
            m = COUNT_RE.search(issue.get("body") or "")
            if not m or int(m.group(1)) != r["count"]:
                gh(
                    "issue",
                    "edit",
                    str(issue["number"]),
                    "-R",
                    repo,
                    "--body-file",
                    "-",
                    stdin=body(r),
                )
                print(f"Updated {domain}: {r['count']} requests")
        # A closed issue stays closed (for example, closed as not planned).

    for domain, issue in by_domain.items():
        if issue["state"] == "OPEN" and domain in in_kb:
            gh(
                "issue",
                "close",
                str(issue["number"]),
                "-R",
                repo,
                "--reason",
                "completed",
                "--comment",
                f"The entry is published: {SITE}/kb/{domain}/",
            )
            print(f"Closed {domain}: now in the knowledge base")
    return 0


if __name__ == "__main__":
    sys.exit(main())
