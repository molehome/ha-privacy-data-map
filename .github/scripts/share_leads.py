"""Open or update one issue per address that ten or more homes agree on.

Runs from share-leads.yml, with the workflow's OIDC token, so no secret is stored.
Each issue is in this repository and holds a draft for the integration's own project.
Sending that draft is always left to a person: reports can be faked, and a wrong
complaint in public can't be taken back.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.request

SITE = "https://privacydatamap.org"
LABEL = "dns-lead"
STATUS = {
    "lead": "**Lead.** Check the integration's code before adding it to the data.",
    "confirmed": "**Confirmed** by 50 or more homes. It can be added to the data.",
    "disputed": "**Disputed.** Homes name more than one integration. A person should look.",
}
DRAFT = """Please document that this integration contacts `{domain}`

While {integration} is set up, Home Assistant looks up `{domain}`. {homes} homes that
use Privacy Data Map worked this out independently, by seeing the lookup when the
integration reloads or stop when it is turned off. That shows the address is looked up,
not what is sent.

Could the documentation say that it is contacted, and what for? If we have this wrong,
we'd like to correct it."""


def http(method: str, url: str, token: str) -> dict:
    req = urllib.request.Request(
        url, method=method, data=b"{}" if method == "POST" else None
    )
    req.add_header("authorization", f"Bearer {token}")
    req.add_header("content-type", "application/json")
    req.add_header("user-agent", "privacydatamap-share-leads")
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read())


def gh(*args: str) -> str:
    return subprocess.run(
        ["gh", *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def title(lead: dict) -> str:
    return f"DNS lead: {lead['domain']} used by {lead['integration']}"


def body(lead: dict) -> str:
    """The issue text. The draft is in a code block, so nothing in it links or pings."""
    lines = [
        STATUS[lead["status"]],
        "",
        "| | |",
        "| --- | --- |",
        f"| Address | `{lead['domain']}` |",
        f"| Integration | `{lead['integration']}` |",
        f"| Homes that agree, last 100 days | {lead['homes']} |",
        f"| Named since | {lead['since']} |",
        "",
        "These come from homes that turned on shared answers. See `docs/SHARING.md`.",
    ]
    if lead["status"] == "confirmed":
        lines += [
            "",
            "### Draft for the integration's project",
            "",
            "Not sent. First check that the project doesn't already document it and hasn't "
            "been asked. For a built-in integration, a pull request to Home Assistant's "
            "documentation fits better than an issue.",
            "",
            "```text",
            DRAFT.format(**lead),
            "```",
        ]
    return "\n".join(lines)


def main() -> None:
    req = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=" + SITE
    oidc = http("GET", req, os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"])["value"]
    leads = [
        lead
        for lead in http("POST", f"{SITE}/api/share/leads", oidc)["leads"]
        # The site checks these too. They end up in an issue, so check again.
        if re.fullmatch(r"[a-z0-9.-]{4,253}", lead["domain"])
        and re.fullmatch(r"[a-z0-9_]{1,64}", lead["integration"])
    ]
    if not leads:
        print("No leads.")
        return
    repo = os.environ["GITHUB_REPOSITORY"]
    gh(
        *("label", "create", LABEL, "-R", repo, "--force", "--color", "0e8a16"),
        *("--description", "An address several homes tie to one integration"),
    )
    known = {
        issue["title"]: issue
        for issue in json.loads(
            gh(
                *("issue", "list", "-R", repo, "--label", LABEL, "--state", "all"),
                *("--limit", "1000", "--json", "number,title,state,body"),
            )
        )
    }
    for lead in leads:
        name, text = title(lead), body(lead)
        issue = known.get(name)
        if issue is None:
            args = ("issue", "create", "-R", repo, "--title", name)
            gh(*args, "--label", LABEL, "--body", text)
        elif issue["state"] == "OPEN" and issue["body"].strip() != text.strip():
            gh("issue", "edit", str(issue["number"]), "-R", repo, "--body", text)
    print(f"{len(leads)} lead(s).")


if __name__ == "__main__":
    try:
        main()
    except Exception as err:
        sys.exit(f"share-leads failed: {err}")
