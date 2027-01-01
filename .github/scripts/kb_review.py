"""Send a knowledge-base review issue to privacydatamap.org and report back on the issue.

Runs in .github/workflows/kb-review.yml. The issue body is untrusted: it is only
parsed here, never passed to a shell. The site verifies this workflow's GitHub
OIDC token, so no secret is stored anywhere.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request

SITE = "https://privacydatamap.org"
API = "https://api.github.com"


def sections(body: str) -> dict[str, str]:
    """Split an issue-form body into {heading: text}."""
    out: dict[str, str] = {}
    for block in re.split(r"^### ", body or "", flags=re.M)[1:]:
        title, _, text = block.partition("\n")
        out[title.strip()] = text.strip()
    return out


def parse(body: str) -> dict:
    s = sections(body)
    domain = (
        (s.get("Integration") or s.get("Integration domain", ""))
        .strip()
        .strip("`")
        .lower()
    )
    result = s.get("Result", "")
    details = s.get("Details", "")
    boxes = s.get("Confirmation", "")
    ticked = re.findall(r"^- \[[xX]\] (.+)$", boxes, flags=re.M)
    return {
        "domain": domain,
        "all_match": result.startswith("Every statement matches"),
        "details": "" if details == "_No response_" else details[:5000],
        "checked_all": any(t.startswith("I opened every source link") for t in ticked),
        "not_author": any(t.startswith("I didn't write this entry") for t in ticked),
    }


def http(
    method: str, url: str, token: str | None = None, data: dict | None = None
) -> tuple[int, dict]:
    req = urllib.request.Request(
        url, method=method, data=json.dumps(data).encode() if data is not None else None
    )
    req.add_header("accept", "application/json")
    req.add_header("user-agent", "privacydatamap-kb-review")
    if data is not None:
        req.add_header("content-type", "application/json")
    if token:
        req.add_header("authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return res.status, json.loads(res.read() or b"{}")
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"{}")


def oidc_token() -> str:
    url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=" + SITE
    status, body = http("GET", url, os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"])
    if status != 200:
        sys.exit(f"Could not get an OIDC token ({status})")
    return body["value"]


MEDALS = {
    "gold": "Gold",
    "silver": "Silver",
    "bronze": "Bronze",
    "none": "No medal yet",
    "disputed": "Disputed",
}


SAFE_DOMAIN = re.compile(r"^[a-z0-9_]{1,64}(@(eu|gb|us|ca|au))?$")


def payload_for(event: dict, account_created_at: str | None) -> dict | None:
    """What to tell the site about this issue event, or None for nothing."""
    action, issue = event["action"], event["issue"]
    author = issue["user"]
    if action == "closed":
        if issue.get("state_reason") != "not_planned":
            return None  # closed as completed: the review stands
        return {
            "action": "withdraw",
            "issue": issue["number"],
            "user_id": author["id"],
            "by_maintainer": event["sender"]["id"] != author["id"],
        }
    if issue.get("state") == "closed":
        return None  # an edit to a closed issue changes nothing
    return {
        "action": "upsert",
        "issue": issue["number"],
        "user_id": author["id"],
        "login": author["login"],
        "account_created_at": account_created_at,
        "reopened": action == "reopened",
        **parse(issue.get("body") or ""),
    }


def message(login: str, domain: str, result: dict) -> str:
    if result.get("status") == "withdrawn":
        return "This review no longer counts."
    # Only repeat the domain if it looks like a real one: no markup, no @mentions.
    if not SAFE_DOMAIN.match(domain or ""):
        return "Thanks. We couldn't record this review: that isn't an integration's short name. Edit the issue to fix it."
    status = result.get("status")
    page = f"{SITE}/kb/{domain}/"
    if status == "counted":
        return (
            f"Thanks, @{login}. Your review of [`{domain}`]({page}) counts for 2 points. "
            f"The entry is now **{MEDALS.get(result.get('medal'), result.get('medal'))}**."
        )
    if status == "held":
        return (
            f"Thanks, @{login}. Your review of [`{domain}`]({page}) is recorded, but it waits for a maintainer "
            "before it counts, because you have sent several disputes today."
        )
    if status == "disputed":
        return (
            f"Thanks, @{login}. Your review of [`{domain}`]({page}) is recorded as a dispute, "
            "so the entry shows **Disputed** until a maintainer corrects it. "
            "If you haven't already, say which statement is wrong and what the source says."
        )
    return f"@{login}, this review doesn't count yet: {result.get('reason', 'it could not be processed')} Edit the issue to fix it."


def main() -> None:
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as fh:
        event = json.load(fh)
    action = event["action"]
    issue = event["issue"]
    login = issue["user"]["login"]
    gh = os.environ["GITHUB_TOKEN"]
    repo = os.environ["GITHUB_REPOSITORY"]

    created_at = None
    if action != "closed":
        _, user = http("GET", f"{API}/users/{login}", gh)
        created_at = user.get("created_at")
    payload = payload_for(event, created_at)
    if payload is None:
        return

    status, result = http("POST", f"{SITE}/api/github-review", oidc_token(), payload)
    print(status, json.dumps(result))
    if status >= 500 or status == 401:
        sys.exit(f"privacydatamap.org refused the review ({status})")
    if action in ("opened", "edited", "reopened", "closed"):
        http(
            "POST",
            f"{API}/repos/{repo}/issues/{issue['number']}/comments",
            gh,
            {"body": message(login, payload.get("domain", ""), result)},
        )


if __name__ == "__main__":
    main()
