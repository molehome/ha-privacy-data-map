"""Scan integration code and libraries for the hosts they contact (DNS endpoints).

Data collection for DNS lookups; see docs/DNS-ENDPOINTS.md. Writes
endpoints/raw/<domain>.json for every knowledge-base entry. Nothing here is shipped.

    python scripts/scan_endpoints.py [--core-version 2026.12.3] [--only spotify,hive] [--changed-only]

Built-in integrations are read from the Home Assistant release, custom integrations
from their GitHub repositories (endpoints/repos.yaml), and each library pinned in the
manifest is downloaded from PyPI and unpacked, never installed.

Fixed links to files are then requested, to see where they redirect: that address is in
nobody's code. Only headers are asked for, and nothing is downloaded.
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import io
import ipaddress
import json
from pathlib import Path
import re
import subprocess
import tarfile
import urllib.error
from urllib.parse import urljoin, urlsplit
import urllib.request
import zipfile

import tldextract
import yaml

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "kb"
OUT = ROOT / "endpoints" / "raw"
REPOS = ROOT / "endpoints" / "repos.yaml"
CACHE = Path.home() / ".cache" / "pdm-endpoints"
EXTRACT = tldextract.TLDExtract(suffix_list_urls=())

SKIP_DIRS = {
    "tests",
    "test",
    "docs",
    "doc",
    "examples",
    "example",
    "translations",
    "__pycache__",
    ".github",
    "_vendor",
    "vendor",
    "vendored",
    "benchmarks",
    "samples",
}
EXTS = {".py", ".json", ".yaml", ".yml"}
MAX_FILE = 2_000_000
# Bare strings (not in a URL) count only under common real top-level domains, so Python
# attribute names such as "self.date" are not mistaken for hosts.
BARE_TLDS = set(
    [
        "com",
        "net",
        "org",
        "io",
        "co",
        "cloud",
        "app",
        "dev",
        "ai",
        "eu",
        "uk",
        "de",
        "fr",
        "nl",
        "be",
        "lu",
        "at",
        "ch",
        "it",
        "es",
        "pt",
        "se",
        "no",
        "dk",
        "fi",
        "pl",
        "cz",
        "sk",
        "hu",
        "ie",
        "us",
        "ca",
        "au",
        "nz",
        "jp",
        "kr",
        "cn",
        "tw",
        "hk",
        "sg",
        "in",
        "br",
        "mx",
        "ru",
        "tr",
        "il",
        "za",
        "is",
        "ee",
        "lv",
        "lt",
        "si",
        "hr",
        "gr",
        "ro",
        "bg",
        "tech",
        "online",
        "services",
        "info",
        "biz",
        "me",
        "tv",
        "cc",
        "ly",
        "gl",
        "to",
        "xyz",
        "energy",
        "solar",
    ]
)
CODE_SUFFIXES = {"py", "md", "sh", "txt", "cfg", "ini", "toml", "lock"}
NOISE_DOMAINS = set(
    [
        "github.io",
        "gitlab.com",
        "python.org",
        "pypi.org",
        "readthedocs.io",
        "readthedocs.org",
        "readthedocs.com",
        "w3.org",
        "schema.org",
        "json-schema.org",
        "opensource.org",
        "apache.org",
        "gnu.org",
        "mozilla.org",
        "creativecommons.org",
        "stackoverflow.com",
        "wikipedia.org",
        "example.com",
        "example.org",
        "example.net",
        "sentry.io",
        "codecov.io",
        "shields.io",
        "badge.fury.io",
        "buymeacoffee.com",
        "paypal.me",
        "ko-fi.com",
        "patreon.com",
        "semver.org",
        "yaml.org",
        "ietf.org",
        "rfc-editor.org",
        "iana.org",
        "pydantic.dev",
        "docs.python.org",
        "peps.python.org",
        "hacs.xyz",
        "mypy-lang.org",
        "pre-commit.com",
        "astral.sh",
        "pytest.org",
        "sphinx-doc.org",
    ]
)
# Documentation and community hosts of services that are also real endpoints for some integrations.
NOISE_HOSTS = set(
    [
        "github.com",
        "www.github.com",
        "gist.github.com",
        "raw.githubusercontent.com",
        "www.home-assistant.io",
        "home-assistant.io",
        "developers.home-assistant.io",
        "community.home-assistant.io",
        "design.home-assistant.io",
        "brands.home-assistant.io",
        "my.home-assistant.io",
        "companion.home-assistant.io",
        "alerts.home-assistant.io",
    ]
)
# Integrations whose vendor *is* one of the hosts above: keep them.
NOISE_EXEMPT = {
    "github": {"github.com", "api.github.com", "raw.githubusercontent.com"},
    "hacs": {"github.com", "api.github.com", "raw.githubusercontent.com"},
    "marketplace": {"github.com", "api.github.com", "raw.githubusercontent.com"},
}
URL_RE = re.compile(
    r"""(?:https?|wss?|mqtts?)://([A-Za-z0-9.\-_{}%$]+)(?::\d+)?([^\s'"<>)\]]*)"""
)
QUOTED_RE = re.compile(r"""['"]([A-Za-z0-9{}_\-]+(?:\.[A-Za-z0-9{}_\-]+)+)['"]""")
PLACEHOLDER_RE = re.compile(r"\{[^}]*\}|%s|\$\{[^}]*\}")
# A link to a file, rather than an API call: safe to ask about, and the kind that is
# often handed on to storage somewhere else.
FILE_RE = re.compile(
    r"/download(/|$)|\.(csv|json|xml|zip|gz|txt|ics|geojson|xlsx?|bin|ota|pdf|png|jpe?g)$",
    re.IGNORECASE,
)
MAX_REDIRECTS = 5
# Our own bundled data names every other integration's hosts.
OWN_DATA = {"privacy_data_map": {"kb.json", "endpoints.json"}}


def fetch(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(
        url, headers={"user-agent": "privacydatamap-endpoints"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read()


def kb_domains() -> list[str]:
    """Every entry, and the few integrations we only keep addresses for."""
    entries = {p.stem for p in KB.glob("*.yaml") if not p.name.startswith("_")}
    no_entry = ROOT / "endpoints" / "no-entry.yaml"
    return sorted(entries | set(yaml.safe_load(no_entry.read_text())))


def core_tree(version: str, only: str = "") -> Path:
    """Home Assistant's integrations at one release, or a single one of them."""
    path = CACHE / f"core-{version}"
    if not (path / "homeassistant" / "components").exists():
        subprocess.run(
            [
                "git",
                "-c",
                "advice.detachedHead=false",
                "clone",
                "-q",
                "--depth",
                "1",
                "--branch",
                version,
                "--filter=blob:none",
                "--sparse",
                "https://github.com/home-assistant/core.git",
                str(path),
            ],
            check=True,
        )
        subprocess.run(
            [
                "git",
                "-C",
                str(path),
                "sparse-checkout",
                "set",
                f"homeassistant/components/{only}"
                if only
                else "homeassistant/components",
            ],
            check=True,
        )
    return path / "homeassistant" / "components"


def repo_tree(full_name: str) -> tuple[Path, str]:
    path = CACHE / "repos" / full_name.replace("/", "__")
    if not path.exists():
        subprocess.run(
            [
                "git",
                "clone",
                "-q",
                "--depth",
                "1",
                f"https://github.com/{full_name}.git",
                str(path),
            ],
            check=True,
        )
    commit = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return path, commit


def parse_requirement(req: str) -> tuple[str, str | None] | None:
    req = req.strip()
    if not req or "://" in req or req.startswith("git+"):
        return None
    m = re.match(r"^([A-Za-z0-9_.\-]+)(?:\[[^\]]*\])?\s*(?:==\s*([^\s;,]+))?", req)
    return (m.group(1), m.group(2)) if m else None


def library_tree(name: str, version: str | None) -> tuple[Path, str] | None:
    """Download a library from PyPI (wheel preferred, else sdist) and unpack it; never installed."""
    try:
        meta = json.loads(
            fetch(
                f"https://pypi.org/pypi/{name}/{version}/json"
                if version
                else f"https://pypi.org/pypi/{name}/json"
            )
        )
    except Exception:
        return None
    version = meta["info"]["version"]
    path = CACHE / "libs" / f"{name.lower()}-{version}"
    if path.exists():
        return path, version
    files = meta.get("urls") or []
    pick = next(
        (
            f
            for f in files
            if f["packagetype"] == "bdist_wheel"
            and f["filename"].endswith("none-any.whl")
        ),
        None,
    )
    pick = pick or next((f for f in files if f["packagetype"] == "bdist_wheel"), None)
    pick = pick or next((f for f in files if f["packagetype"] == "sdist"), None)
    if not pick:
        return None
    data = fetch(pick["url"], timeout=180)
    path.mkdir(parents=True, exist_ok=True)
    if pick["filename"].endswith((".whl", ".zip")):
        zipfile.ZipFile(io.BytesIO(data)).extractall(path)
    else:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(path, filter="data")
    return path, version


GIT_RE = re.compile(
    r"git\+https://github\.com/([\w.\-]+/[\w.\-]+?)(?:\.git)?(?:@([\w.\-/]+))?(?:#.*)?$"
)


def git_library(req: str) -> tuple[str, Path, str] | None:
    """A library a manifest takes straight from GitHub: name, code and version."""
    m = GIT_RE.search(req.strip())
    if not m:
        return None
    full_name, ref = m.groups()
    path = CACHE / "git" / f"{full_name}@{ref or 'HEAD'}".replace("/", "__")
    if not path.exists():
        branch = ["--branch", ref] if ref else []
        url = f"https://github.com/{full_name}.git"
        command = ["git", "clone", "-q", "--depth", "1", *branch, "--", url, str(path)]
        if subprocess.run(command, check=False, capture_output=True).returncode:
            return None
    return full_name.split("/")[1], path, ref or "HEAD"


def is_noise(host: str, domain: str = "") -> bool:
    h = host.lower().strip(".")
    if h in NOISE_EXEMPT.get(domain, set()):
        return False
    if h in NOISE_HOSTS:
        return True
    if (
        not h
        or h in ("localhost",)
        or h.endswith((".local", ".lan", ".internal", ".invalid", ".test", ".example"))
    ):
        return True
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        pass
    ext = EXTRACT(PLACEHOLDER_RE.sub("x", h))
    reg = ext.top_domain_under_public_suffix
    if not ext.suffix or not reg:
        return True
    return reg in NOISE_DOMAINS or ext.domain in ("example", "localhost")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def ask(url: str) -> str | None:
    """Where a link redirects to, or None if it doesn't. Asks for headers only."""
    req = urllib.request.Request(
        url, method="HEAD", headers={"user-agent": "privacydatamap-endpoints"}
    )
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=20):
            return None
    except urllib.error.HTTPError as err:
        if err.code in (301, 302, 303, 307, 308):
            return err.headers.get("Location")
        if err.code in (404, 405, 410, 501):
            return None
        raise


def is_file_link(url: str) -> bool:
    """A fixed https link to a file, with nothing left for code to fill in."""
    parts = urlsplit(url)
    return (
        parts.scheme == "https"
        and not PLACEHOLDER_RE.search(url)
        and not set("{}%$\\") & set(parts.netloc + parts.path)
        and bool(FILE_RE.search(parts.path))
    )


def redirect_hosts(url: str, domain: str = "") -> list[str]:
    """Every other host a link passes through."""
    hosts: list[str] = []
    seen = {(urlsplit(url).hostname or "").lower()}
    for _ in range(MAX_REDIRECTS):
        try:
            target = ask(url)
        except OSError:
            # Storage often refuses a request for headers only. It has been found by then.
            if not hosts:
                raise
            break
        if not target:
            break
        url = urljoin(url, target)
        host = (urlsplit(url).hostname or "").lower()
        # Never follow a redirect to a private address, or off https.
        if urlsplit(url).scheme != "https" or is_noise(host, domain):
            break
        if host not in seen:
            seen.add(host)
            hosts.append(host)
    return hosts


def follow_links(hits: list[dict], old: list[dict], domain: str) -> list[dict]:
    """Hits for the hosts that file links redirect to.

    The redirect's own address is never kept: it can hold a signature. When a link can't
    be asked, what it gave last time stands.
    """
    out = []
    links: dict[str, dict] = {}
    for hit in hits:
        if hit["url"] and not hit["comment"] and is_file_link(hit["url"]):
            links.setdefault(hit["url"], hit)
    for url, hit in sorted(links.items()):
        try:
            hosts = redirect_hosts(url, domain)
        except (OSError, ValueError):
            hosts = [h["host"] for h in old if h.get("redirected_from") == url]
        out += [
            {**hit, "host": host, "url": None, "redirected_from": url} for host in hosts
        ]
    return out


def scan_tree(base: Path, rel_root: Path, source: dict, domain: str = "") -> list[dict]:  # noqa: PLR0912
    hits = []
    for f in sorted(base.rglob("*")):
        # A link could lead out of the download, to this computer's own files.
        if f.is_symlink() or not f.resolve().is_relative_to(base.resolve()):
            continue
        if not f.is_file() or f.suffix not in EXTS or f.stat().st_size > MAX_FILE:
            continue
        if f.name in OWN_DATA.get(domain, ()):
            continue
        if SKIP_DIRS & {p.lower() for p in f.relative_to(base).parts[:-1]}:
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        in_doc = False
        is_py = f.suffix == ".py"
        for n, line in enumerate(text.splitlines(), 1):
            # Comments and docstrings hold documentation links, not endpoints; record which is which.
            stripped = line.strip()
            triple = line.count('"' * 3) + line.count("'" * 3)
            starts_doc = (
                is_py
                and not in_doc
                and stripped.lstrip("rbuRBU").startswith(('"' * 3, "'" * 3))
            )
            comment = is_py and (in_doc or starts_doc or stripped.startswith("#"))
            if is_py and triple % 2 == 1:
                in_doc = not in_doc
            if len(line) > 2000:
                continue
            found = []
            for m in URL_RE.finditer(line):
                found.append((m.group(1), m.group(0)))
            for m in QUOTED_RE.finditer(line):
                host = m.group(1)
                if any(u and host in u for _, u in found):
                    continue
                ext = EXTRACT(PLACEHOLDER_RE.sub("x", host.lower()))
                if (
                    ext.suffix in CODE_SUFFIXES
                    or ext.suffix.split(".")[-1] not in BARE_TLDS
                ):
                    continue
                if len(host.split(".")) < 2 or "_" in ext.domain:
                    continue
                found.append((host, None))
            for raw_host, url in found:
                host = raw_host.lower().strip(".")
                if is_noise(host, domain):
                    continue
                templated = bool(PLACEHOLDER_RE.search(host))
                hits.append(
                    {
                        "host": PLACEHOLDER_RE.sub("*", host) if templated else host,
                        "template": templated,
                        "url": url[:200] if url else None,
                        **source,
                        "file": str(f.relative_to(rel_root)),
                        "line": n,
                        "comment": comment
                        or (
                            is_py
                            and "#" in line.split(url or host)[0]
                            and line.split(url or host)[0].count('"') % 2 == 0
                            and line.split(url or host)[0].count("'") % 2 == 0
                        ),
                    }
                )
    return hits


def manifest_requirements(integration_dir: Path) -> list[str]:
    try:
        return json.loads((integration_dir / "manifest.json").read_text()).get(
            "requirements", []
        )
    except (OSError, ValueError):
        return []


def scan_domain(  # noqa: PLR0912
    domain: str,
    components: Path,
    core_version: str,
    repos: dict,
    old: list[dict] | None = None,
    *,
    follow: bool = True,
) -> dict:
    """Every host in an integration's code. Without ``follow``, no address found is contacted."""
    result = {
        "domain": domain,
        "scanned": datetime.now(UTC).date().isoformat(),
        "stamps": {"core": None, "repos": {}, "libraries": {}},
        "hits": [],
        "errors": [],
    }
    dirs = []
    if (components / domain).is_dir():
        result["stamps"]["core"] = core_version
        dirs.append(
            (
                components / domain,
                components,
                {"source": "core", "package": "homeassistant", "version": core_version},
            )
        )
    for full_name in repos.get(domain, []):
        try:
            tree, commit = repo_tree(full_name)
        except subprocess.CalledProcessError as err:
            result["errors"].append(f"clone {full_name}: {err}")
            continue
        result["stamps"]["repos"][full_name] = commit
        cdir = next(
            iter(sorted(tree.glob(f"custom_components/{domain}"))), None
        ) or next(iter(sorted(tree.rglob(f"custom_components/{domain}"))), None)
        if cdir is None:
            result["errors"].append(
                f"{full_name}: custom_components/{domain} not found"
            )
            continue
        dirs.append(
            (
                cdir,
                tree,
                {"source": "custom", "package": full_name, "version": commit[:12]},
            )
        )
    seen_libs = set()
    for integration_dir, rel_root, source in list(dirs):
        result["hits"] += scan_tree(integration_dir, rel_root, source, domain)
        for req in manifest_requirements(integration_dir):
            if "git+" in req:
                if not (git := git_library(req)):
                    result["errors"].append(f"library {req}: not downloadable")
                    continue
                name, lib_path, lib_version = git
                if name.lower() in seen_libs:
                    continue
                seen_libs.add(name.lower())
                result["stamps"]["libraries"][name] = lib_version
                lib_source = {"source": "library", "package": name}
                result["hits"] += scan_tree(
                    lib_path, lib_path, lib_source | {"version": lib_version}, domain
                )
                continue
            parsed = parse_requirement(req)
            if not parsed or parsed[0].lower() in seen_libs:
                continue
            seen_libs.add(parsed[0].lower())
            got = library_tree(*parsed)
            if not got:
                result["errors"].append(f"library {req}: not downloadable")
                continue
            lib_path, lib_version = got
            result["stamps"]["libraries"][parsed[0]] = lib_version
            result["hits"] += scan_tree(
                lib_path,
                lib_path,
                {"source": "library", "package": parsed[0], "version": lib_version},
                domain,
            )
    if follow:
        result["hits"] += follow_links(result["hits"], old or [], domain)
    # One hit per host and file, to keep files readable. A use in code beats a mention
    # in a comment or docstring, then the first line wins.
    best: dict[tuple, dict] = {}
    for h in result["hits"]:
        key = (h["host"], h["package"], h["file"])
        kept = best.get(key)
        if kept is None or (kept.get("comment") and not h.get("comment")):
            best[key] = h
    result["hits"] = sorted(
        best.values(), key=lambda h: (h["host"], h["package"], h["file"], h["line"])
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--core-version", default="2026.12.3")
    parser.add_argument("--only", default="")
    parser.add_argument(
        "--changed-only",
        action="store_true",
        help="skip domains whose stamps are unchanged",
    )
    args = parser.parse_args()
    repos = yaml.safe_load(REPOS.read_text()) or {}
    components = core_tree(args.core_version)
    domains = [d for d in args.only.split(",") if d] or kb_domains()
    OUT.mkdir(parents=True, exist_ok=True)
    for i, domain in enumerate(domains, 1):
        out = OUT / f"{domain}.json"
        if args.changed_only and out.exists():
            old = json.loads(out.read_text())["stamps"]
            core_same = (
                old.get("core") in (None, args.core_version)
                or not (components / domain).is_dir()
            )
            if (
                core_same
                and not repos.get(domain)
                and old.get("core") == args.core_version
            ):
                continue
        before = json.loads(out.read_text())["hits"] if out.exists() else []
        result = scan_domain(domain, components, args.core_version, repos, before)
        if before and not result["hits"] and result["errors"]:
            # A repository that moved or didn't answer says nothing about its hosts.
            print(f"[{i}/{len(domains)}] {domain}: kept as it was, {result['errors']}")
            continue
        out.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
        hosts = {h["host"] for h in result["hits"]}
        print(
            f"[{i}/{len(domains)}] {domain}: {len(hosts)} hosts, {len(result['stamps']['libraries'])} libraries"
            + (f", {len(result['errors'])} errors" if result["errors"] else ""),
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
