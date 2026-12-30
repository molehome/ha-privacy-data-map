"""Check a pull request that adds reviews, and say on it what we found.

Runs in .github/workflows/review-pr.yml, under pull_request_target: with this repository's rights, on
something a stranger sent. So nothing from the pull request is ever checked out, imported or run. Its files
are read through GitHub's API, as data, by the code on main.

    review_pr.py check     reads the pull request and the policy pages. Can't write anything.
    review_pr.py comment   posts the result. Reads nothing from the pull request but that result.

Nothing is merged here. Merging reviews by itself is planned for 0.3.0: see "Merging by itself" in
docs/DISPUTES.md for where it goes and what it has to check first.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime
import hashlib
from html.parser import HTMLParser
import http.client
import importlib.util
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import sys
import time
import urllib.error
from urllib.parse import quote, urljoin, urlsplit
import urllib.request
import urllib.robotparser

ROOT = Path(__file__).resolve().parents[2]
API = "https://api.github.com"
MARKER = "<!-- privacydatamap-review-check -->"
MAX_FILES = 10
MIN_ACCOUNT_AGE_DAYS = 30  # as in site/worker/index.js; a test compares them
OWN_DOMAIN = "privacy_data_map"  # as in site/worker/index.js
AGENT = "privacydatamap-review-check"
MAX_API = 5 * 1024 * 1024
MAX_PAGE = 3 * 1024 * 1024
MAX_PAGES = 10
MAX_REDIRECTS = 3
PAGE_SECONDS = 20
ALL_PAGES_SECONDS = 180
SHA = re.compile(r"[0-9a-f]{40}")


def load(path: str):
    """A module of this repository, from the checkout of main."""
    spec = importlib.util.spec_from_file_location(Path(path).stem, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- GitHub


class ApiError(Exception):
    """GitHub didn't answer as expected."""


def api(path: str, method: str = "GET", data: dict | None = None) -> object:
    """Call GitHub's API. path is only ever built from checked parts."""
    req = urllib.request.Request(
        API + path,
        method=method,
        data=json.dumps(data).encode() if data is not None else None,
    )
    req.add_header("accept", "application/vnd.github+json")
    req.add_header("authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
    req.add_header("user-agent", AGENT)
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            raw = res.read(MAX_API + 1)
    except (urllib.error.URLError, TimeoutError) as err:
        raise ApiError(f"{method} {path}: {err}") from err
    if len(raw) > MAX_API:
        raise ApiError(f"{method} {path}: too big")
    return json.loads(raw or b"null")


class Tree:
    """Files of one commit by what git says they are, so a link or a submodule can't pass as a file."""

    def __init__(self, repo: str, commit: str, get=api) -> None:
        self.repo, self.commit, self.get = repo, commit, get
        self.seen: dict[str, dict[str, dict]] = {}

    def _list(self, sha: str) -> dict[str, dict]:
        if sha not in self.seen:
            data = self.get(f"/repos/{self.repo}/git/trees/{sha}")
            if data.get("truncated"):
                raise ApiError("a folder is too big to read")
            self.seen[sha] = {item["path"]: item for item in data["tree"]}
        return self.seen[sha]

    def read(self, path: str, limit: int) -> tuple[bytes | None, str | None]:
        """The bytes of an ordinary file, or why not."""
        sha = self.commit
        *folders, name = path.split("/")
        for folder in folders:
            item = self._list(sha).get(folder)
            if not item or item["type"] != "tree" or item["mode"] != "040000":
                return None, "It isn't inside ordinary folders."
            sha = item["sha"]
        item = self._list(sha).get(name)
        if not item or item["type"] != "blob" or item["mode"] != "100644":
            return None, "It isn't an ordinary file (links and submodules aren't read)."
        if item.get("size", limit + 1) > limit:
            return None, f"The file is too big. The limit is {limit // 1024} KB."
        if not SHA.fullmatch(item["sha"]):
            raise ApiError("odd file id")
        blob = self.get(f"/repos/{self.repo}/git/blobs/{item['sha']}")
        raw = base64.b64decode(blob["content"])
        named = hashlib.sha1(b"blob %d\0" % len(raw) + raw, usedforsecurity=False)
        if named.hexdigest() != item["sha"]:
            raise ApiError("a file didn't arrive as it was sent")
        return raw, None


# ---------------------------------------------------------------- policy pages


class Unread(Exception):
    """A page couldn't be read. Never a mark against the reviewer."""


def public_address(host: str) -> str:
    """An address to connect to, only if every address of the host is a public one."""
    try:
        found = {
            r[4][0]
            for r in socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)
        }
    except (OSError, UnicodeError) as err:
        raise Unread("unknown host") from err
    addresses = [ipaddress.ip_address(a) for a in found]
    if not addresses or any(not a.is_global or a.is_multicast for a in addresses):
        raise Unread("not a public address")
    return str(addresses[0])


class _Pinned(http.client.HTTPSConnection):
    """Connects to the address that was checked, so a second lookup can't give another."""

    def __init__(self, host: str, address: str, timeout: float) -> None:
        super().__init__(
            host, 443, timeout=timeout, context=ssl.create_default_context()
        )
        self._address = address

    def connect(self) -> None:
        sock = socket.create_connection((self._address, 443), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def request(url: str, address: str, deadline: float) -> tuple[int, dict, bytes]:
    """One GET, no redirects, with limits on size and time."""
    parts = urlsplit(url)
    path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=~-._")
    if parts.query:
        path += "?" + quote(parts.query, safe="/%:@!$&'()*+,;=~-._?")
    conn = _Pinned(parts.hostname, address, max(1.0, deadline - time.monotonic()))
    try:
        conn.request(
            "GET",
            path,
            headers={
                "user-agent": AGENT,
                "accept": "text/html",
                "accept-encoding": "identity",
            },
        )
        res = conn.getresponse()
        body = b""
        while chunk := res.read1(65536):
            body += chunk
            if len(body) > MAX_PAGE or time.monotonic() > deadline:
                raise Unread("too big or too slow")
        return res.status, {k.lower(): v for k, v in res.getheaders()}, body
    except (OSError, http.client.HTTPException, ValueError) as err:
        raise Unread("no answer") from err
    finally:
        conn.close()


def checked_host(url: str) -> str:
    """The host of a plain https address, or Unread."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as err:
        raise Unread("odd address") from err
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or port not in (None, 443)
    ):
        raise Unread("not a plain https address")
    return parts.hostname


class Pages:
    """Policy pages as text. Only addresses that main's own entry gives are ever asked for."""

    def __init__(self, send=request, resolve=public_address) -> None:
        self.send, self.resolve = send, resolve
        self.texts: dict[str, str | None] = {}
        self.robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self.end = time.monotonic() + ALL_PAGES_SECONDS

    def text(self, url: str) -> str | None:
        """The page's words, or None if it couldn't be read."""
        url = url.partition("#")[0]
        if url not in self.texts:
            if len(self.texts) >= MAX_PAGES or time.monotonic() > self.end:
                return None
            try:
                self.texts[url] = self._page(url)
            except Unread as err:
                print(f"Not read: {url}: {err}")
                self.texts[url] = None
        return self.texts[url]

    def _get(self, url: str, deadline: float, allowed=None) -> tuple[int, dict, bytes]:
        for _ in range(MAX_REDIRECTS + 1):
            host = checked_host(url)
            if allowed:
                allowed(url, host)
            status, headers, body = self.send(url, self.resolve(host), deadline)
            if status not in (301, 302, 303, 307, 308):
                return status, headers, body
            try:
                url = urljoin(url, headers.get("location", ""))
            except ValueError as err:
                raise Unread("odd address") from err
        raise Unread("too many redirects")

    def _allowed(self, url: str, host: str) -> None:
        if host not in self.robots:
            deadline = time.monotonic() + PAGE_SECONDS
            status, _, body = self._get(f"https://{host}/robots.txt", deadline)
            rules = urllib.robotparser.RobotFileParser()
            if status == 200:
                rules.parse(body.decode("utf-8", "replace").splitlines())
            elif 400 <= status < 500:
                rules.allow_all = True
            else:
                raise Unread("robots.txt couldn't be read")
            rules.modified()
            self.robots[host] = rules
        if not self.robots[host].can_fetch(AGENT, url):
            raise Unread("robots.txt doesn't allow it")

    def _page(self, url: str) -> str:
        status, headers, body = self._get(
            url, time.monotonic() + PAGE_SECONDS, self._allowed
        )
        kind = headers.get("content-type", "").partition(";")[0].strip().lower()
        if status != 200 or kind not in (
            "text/html",
            "text/plain",
            "application/xhtml+xml",
        ):
            raise Unread(f"status {status}, or not a web page")
        if headers.get("content-encoding", "identity").lower() != "identity":
            raise Unread("compressed")
        text = body.decode("utf-8", "replace")
        return text if kind == "text/plain" else page_text(text)


class _Text(HTMLParser):
    SKIP = frozenset({"script", "style", "template"})
    INLINE = frozenset({"a", "b", "em", "i", "span", "strong", "u", "sup", "sub"})

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skipping: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skipping = self.skipping or tag
        elif tag not in self.INLINE:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag == self.skipping:
            self.skipping = None
        elif tag not in self.INLINE:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.skipping:
            self.parts.append(data)


def page_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    parser.close()
    return "".join(parser.parts)


# ---------------------------------------------------------------- the check


def account_problems(user: dict, account: dict, now: datetime) -> list[str]:
    """Whether this GitHub account can review at all."""
    if user.get("type") != "User" or account.get("type") != "User":
        return ["Reviews have to come from a person's own GitHub account."]
    if (
        account.get("id") != user["id"]
        or account["login"].lower() != user["login"].lower()
    ):
        return ["GitHub gave a different account for that name. Try again later."]
    created = datetime.fromisoformat(account["created_at"])
    if (now - created).total_seconds() < MIN_ACCOUNT_AGE_DAYS * 86400:
        return [
            f"GitHub accounts need to be at least {MIN_ACCOUNT_AGE_DAYS} days old to review."
        ]
    return []


def file_problems(files: list[dict], login: str, review_file) -> list[str]:
    """Whether the pull request changes only this person's own reviews."""
    out = []
    for f in files:
        m = review_file.PATH.fullmatch(f["filename"])
        if f["status"] not in ("added", "modified", "removed"):
            out.append("A file was renamed or copied. Add a new file instead.")
        elif not m:
            out.append(
                "It changes something that isn't a review file. Send reviews in a pull request of their own."
            )
        elif m[3] != login:
            out.append("It changes a review whose file name isn't your GitHub name.")
    return list(dict.fromkeys(out))


def location_results(review: dict, entry, pages: Pages, evidence) -> dict:
    """Whether the passages the reviewer points at are on the pages main's entry cites."""
    sources = {s["id"]: s["source"] for s in entry.statements}
    out: dict[str, list[str]] = {"found": [], "not_seen": [], "unread": []}
    for key, item in review["answers"].items():
        if "location" not in item or key not in sources:
            continue
        text = pages.text(sources[key])
        if text is None:
            out["unread"].append(key)
        else:
            seen = evidence.found(text, item["location"])
            out["found" if seen else "not_seen"].append(key)
    return out


def check(event: dict, get=api, pages: Pages | None = None) -> dict | None:
    """What there is to say about the pull request, or None if a newer push made this run pointless."""
    review_file, evidence = load("scripts/review_file.py"), load("scripts/evidence.py")
    pr, repo = event["pull_request"], event["repository"]["full_name"]
    number, user, head = int(pr["number"]), pr["user"], pr["head"]["sha"]
    if not SHA.fullmatch(head):
        raise ApiError("odd commit id")
    report = {"sha": head, "problems": [], "files": []}
    login = str(user["login"]).lower()
    if not review_file.LOGIN.fullmatch(login):
        report["problems"] = [
            "Reviews have to come from a person's own GitHub account."
        ]
        return report

    now = get(f"/repos/{repo}/pulls/{number}")
    if now["changed_files"] > MAX_FILES:
        report["problems"] = [
            f"It changes more than {MAX_FILES} files. Send fewer at a time."
        ]
        return report
    files = get(f"/repos/{repo}/pulls/{number}/files?per_page=100")
    # The list is always of the newest push, so make sure that is still the one we are reading.
    if get(f"/repos/{repo}/pulls/{number}")["head"]["sha"] != head:
        return None
    if len(files) != now["changed_files"] or not files:
        raise ApiError("the list of files isn't complete")
    report["problems"] = account_problems(
        user, get(f"/users/{login}"), datetime.now(UTC)
    ) + file_problems(files, login, review_file)
    if report["problems"]:
        return report

    owner = event["repository"]["owner"]
    tree, pages = Tree(repo, head, get), pages or Pages()
    for f in files:
        path = f["filename"]
        domain, region, _ = review_file.PATH.fullmatch(path).groups()
        item = {"path": path, "problems": [], "removed": f["status"] == "removed"}
        report["files"].append(item)
        if item["removed"]:
            continue
        raw, problem = tree.read(path, review_file.MAX_BYTES)
        if raw is None:
            item["problems"] = [problem]
            continue
        result = review_file.check(raw, path)
        entry = review_file.entry(domain, region)
        item["problems"] = result.problems + (
            [review_file.STALE] if result.stale else []
        )
        if entry and review_file.is_author(entry.author, login):
            item["problems"].append("Authors can't review their own entry.")
        if domain == OWN_DOMAIN and (
            owner["id"] == user["id"] or owner["login"].lower() == login
        ):
            item["problems"].append(
                "This entry is about this project's own policy, so its maintainer can't review it."
            )
        if item["problems"]:
            continue
        verdicts = [a["verdict"] for a in result.review["answers"].values()]
        item["counts"] = {v: verdicts.count(v) for v in review_file.VERDICTS}
        item["places"] = location_results(result.review, entry, pages, evidence)
    return report


# ---------------------------------------------------------------- the comment


def plain(text: object) -> str:
    """Text that can only ever be text: no markup, no links, no @mentions, one line."""
    return re.sub(r"[^A-Za-z0-9 .,;:'()/_%-]", "", str(text)).replace("://", " ")[:400]


def render(report: dict | None) -> str:
    """The comment. Everything that isn't written here goes through plain()."""
    lines = [MARKER]
    if report is None:
        return "\n\n".join(
            [
                *lines,
                "Thanks for your review. The automatic check didn't finish, which isn't your fault. "
                "A person will look, or push again to retry.",
            ]
        )
    ok = passed(report)
    lines.append(
        "**Thank you. Your review passed the automatic checks.** A person reads it next, and merges it if all is well."
        if ok
        else "**Thanks for your review. Something needs fixing before it can count.** "
        "Push the change to the same branch, and this comment updates itself."
    )
    lines += [f"- {plain(p)}" for p in report["problems"]]
    for f in report["files"]:
        block = [f"`{plain(f['path'])}`"]
        block += [f"- {plain(p)}" for p in f["problems"]]
        if f["removed"]:
            block.append("- Deleting this withdraws the review.")
        if counts := f.get("counts"):
            block.append(
                f"- {int(counts['matches'])} match, {int(counts['differs'])} differ, "
                f"{int(counts['not_found'])} not found."
            )
        places = f.get("places") or {}
        if found := places.get("found"):
            block.append(
                f"- Found on the policy page: {len(found)} of the passages you point to."
            )
        if not_seen := places.get("not_seen"):
            block.append(
                f"- Couldn't find the passage for: {plain(', '.join(not_seen))}. Please check the words. "
                "The page may also look different from where we read it, so this doesn't stop your review."
            )
        if unread := places.get("unread"):
            block.append(
                f"- Couldn't confirm the passage for: {plain(', '.join(unread))}. We couldn't read the page. "
                "That's fine."
            )
        lines.append("\n".join(block))
    lines.append(
        f"<sub>Checked at {plain(report['sha'][:12])}. Your GitHub name stays in this repository's public history for good. "
        "How reviewing works: reviews/README.md.</sub>"
    )
    return "\n\n".join(lines)


def passed(report: dict | None) -> bool:
    return bool(report) and not (
        report["problems"] or any(f["problems"] for f in report["files"])
    )


def upsert_comment(repo: str, number: int, marker: str, body: str, call=api) -> None:
    """Post a comment, or change the one we posted before. Only our own: anyone can type the marker."""
    base = f"/repos/{repo}/issues"
    for page in range(1, 11):
        comments = call(f"{base}/{number}/comments?per_page=100&page={page}")
        for c in comments:
            if c["user"]["login"] == "github-actions[bot]" and c["body"].startswith(
                marker
            ):
                call(f"{base}/comments/{int(c['id'])}", "PATCH", {"body": body})
                return
        if len(comments) < 100:
            break
    call(f"{base}/{number}/comments", "POST", {"body": body})


def main() -> int:
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as fh:
        event = json.load(fh)
    if sys.argv[1:] == ["check"]:
        report = check(event)
        # One line of JSON, so nothing in it can add another output.
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write(f"report={json.dumps(report)}\n")
            fh.write(f"superseded={'true' if report is None else 'false'}\n")
        return 0
    if sys.argv[1:] == ["comment"]:
        report = json.loads(os.environ.get("REPORT") or "null")
        upsert_comment(
            event["repository"]["full_name"],
            int(event["pull_request"]["number"]),
            MARKER,
            render(report),
        )
        return 0 if passed(report) else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
