"""Print the names that ten or more homes agree on, as one line of JSON.

Runs from share-leads.yml, with the workflow's OIDC token, so no secret is stored.
The site has already checked them. They end up in a public file, so check again.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request

SITE = "https://privacydatamap.org"
DOMAIN_RE = re.compile(r"(?=.{4,253}\Z)[a-z0-9-]{1,63}(\.[a-z0-9-]{1,63})+")
INTEGRATION_RE = re.compile(r"[a-z0-9_]{1,64}")
DAY_RE = re.compile(r"20\d\d-\d\d-\d\d")


def http(method: str, url: str, token: str) -> dict:
    req = urllib.request.Request(
        url, method=method, data=b"{}" if method == "POST" else None
    )
    req.add_header("authorization", f"Bearer {token}")
    req.add_header("content-type", "application/json")
    req.add_header("user-agent", "privacydatamap-share-leads")
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read())


def clean(leads: list[dict]) -> list[dict]:
    """Only well-formed leads, and only the fields that are used."""
    return [
        {
            "domain": lead["domain"],
            "integration": lead["integration"],
            "homes": int(lead["homes"]),
            "since": lead["since"],
        }
        for lead in leads
        if DOMAIN_RE.fullmatch(lead["domain"])
        and INTEGRATION_RE.fullmatch(lead["integration"])
        and DAY_RE.fullmatch(lead["since"])
    ]


def main() -> None:
    req = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=" + SITE
    oidc = http("GET", req, os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"])["value"]
    print(json.dumps(clean(http("POST", f"{SITE}/api/share/leads", oidc)["leads"])))


if __name__ == "__main__":
    try:
        main()
    except Exception as err:
        sys.exit(f"share-leads failed: {err}")
