"""Scan integration code and libraries for the hosts they contact (DNS endpoints).

Data collection for the future DNS feature; see docs/DNS-ENDPOINTS.md. Writes
endpoints/raw/<domain>.json for every knowledge-base entry. Nothing here is shipped.

    python scripts/scan_endpoints.py [--core-version 2026.12.3] [--only spotify,hive] [--changed-only]

Built-in integrations are read from the Home Assistant release, custom integrations
from their GitHub repositories (endpoints/repos.yaml), and each library pinned in the
manifest is downloaded from PyPI and unpacked, never installed.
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


def fetch(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(
        url, headers={"user-agent": "privacydatamap-endpoints"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read()


def kb_domains() -> list[str]:
    return sorted(p.stem for p in KB.glob("*.yaml") if not p.name.startswith("_"))


def core_tree(version: str) -> Path:
    path = CACHE / f"core-{version}"
    if not (path / "homeassistant" / "components").exists():
        subprocess.run(
            [
                "git",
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
                "homeassistant/components",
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


def scan_tree(base: Path, rel_root: Path, source: dict, domain: str = "") -> list[dict]:  # noqa: PLR0912
    hits = []
    for f in sorted(base.rglob("*")):
        if not f.is_file() or f.suffix not in EXTS or f.stat().st_size > MAX_FILE:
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


def scan_domain(domain: str, components: Path, core_version: str, repos: dict) -> dict:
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
        result = scan_domain(domain, components, args.core_version, repos)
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
