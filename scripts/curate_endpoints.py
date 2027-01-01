"""Sort raw endpoint scans into curated lists (kb/endpoints/<domain>.yaml).

See docs/DNS-ENDPOINTS.md. Automatic rules classify most hosts; the rest are written with
`kind: review` for a person to decide. Decisions made by hand live in
endpoints/decisions.yaml and always win over the rules, so reruns never undo them.

    python scripts/curate_endpoints.py [--only spotify,hive]
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json
from pathlib import Path
import re

import tldextract
import yaml

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "kb"
RAW = ROOT / "endpoints" / "raw"
OUT = KB / "endpoints"
DECISIONS = ROOT / "endpoints" / "decisions.yaml"
NO_ENTRY = ROOT / "endpoints" / "no-entry.yaml"
EXTRACT = tldextract.TLDExtract(suffix_list_urls=())

# Shared clouds and CDNs: never identify an integration on their own.
SHARED_SUFFIXES = (
    "amazonaws.com",
    "cloudfront.net",
    "awsapps.com",
    "amazoncognito.com",
    "elasticbeanstalk.com",
    "azurewebsites.net",
    "azure-api.net",
    "azureedge.net",
    "azurefd.net",
    "cloudapp.azure.com",
    "cloudapp.net",
    "core.windows.net",
    "trafficmanager.net",
    "azure-devices.net",
    "servicebus.windows.net",
    "appspot.com",
    "firebaseio.com",
    "firebaseapp.com",
    "web.app",
    "cloudfunctions.net",
    "run.app",
    "herokuapp.com",
    "akamaihd.net",
    "akamaized.net",
    "akamai.net",
    "edgekey.net",
    "edgesuite.net",
    "fastly.net",
    "fastlylb.net",
    "workers.dev",
    "pages.dev",
    "vercel.app",
    "netlify.app",
    "digitaloceanspaces.com",
    "ondigitalocean.app",
    "aliyuncs.com",
    "myqcloud.com",
    "volces.com",
    "cloudflarestorage.com",
)
# Sign-in hosts shared across a provider's products.
AUTH_HOSTS = {
    "accounts.google.com",
    "oauth2.googleapis.com",
    "www.googleapis.com",
    "login.microsoftonline.com",
    "login.live.com",
    "login.windows.net",
    "appleid.apple.com",
    "www.amazon.com",
    "api.amazon.com",
    "www.facebook.com",
    "graph.facebook.com",
}
TELEMETRY = (
    "sentry.io",
    "ingest.sentry.io",
    "google-analytics.com",
    "googletagmanager.com",
    "crashlytics.com",
    "app-measurement.com",
    "mixpanel.com",
    "amplitude.com",
    "segment.io",
    "segment.com",
    "bugsnag.com",
    "datadoghq.com",
    "newrelic.com",
    "branch.io",
    "appsflyer.com",
    "adjust.com",
)
# Hosts that are almost always documentation or web links rather than API endpoints.
WEB_PREFIXES = (
    "developer.",
    "developers.",
    "docs.",
    "doc.",
    "support.",
    "help.",
    "community.",
    "forum.",
    "blog.",
    "status.",
    "shop.",
    "store.",
    "careers.",
    "investor.",
    "press.",
    "news.",
)
REGION_TOKENS = {
    "eu": "EU",
    "euw": "EU",
    "euc": "EU",
    "eu1": "EU",
    "eu2": "EU",
    "europe": "EU",
    "de": "EU",
    "fr": "EU",
    "uk": "GB",
    "gb": "GB",
    "us": "US",
    "us1": "US",
    "us2": "US",
    "na": "US",
    "usa": "US",
    "ca": "CA",
    "au": "AU",
    "aus": "AU",
}
# Large providers whose own domains appear as dependencies of other vendors.
PROVIDER_DOMAINS = {
    "google.com",
    "googleapis.com",
    "microsoft.com",
    "apple.com",
    "amazon.com",
    "facebook.com",
}


def reg(host: str) -> str:
    return EXTRACT(host.replace("*", "x")).top_domain_under_public_suffix or host


def vendor_domains(entry: dict) -> set[str]:
    """The vendor's own registered domains, from the entry's policy and source links."""
    urls = [p.get("url", "") for p in entry.get("policies") or []]

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in ("source", "url") and isinstance(v, str):
                    urls.append(v)
                else:
                    walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(entry)
    out = set()
    for u in urls:
        m = re.match(r"https?://([^/]+)", u or "")
        if m:
            d = reg(m.group(1).lower())
            if d not in (
                "github.com",
                "home-assistant.io",
                "githubusercontent.com",
                "readthedocs.io",
            ):
                out.add(d)
    return out


def vendor_words(entry: dict) -> set[str]:
    words = set(
        re.findall(
            r"[a-z0-9]{4,}",
            (entry.get("vendor", "") + " " + entry.get("name", "")).lower(),
        )
    )
    return words - {
        "home",
        "cloud",
        "smart",
        "connect",
        "group",
        "energy",
        "electric",
        "systems",
        "data",
        "solar",
        "weather",
        "assistant",
        "integration",
        "service",
        "services",
        "company",
        "limited",
        "technology",
    }


def region_of(host: str) -> str | None:
    for label in host.split(".")[:-1]:
        for token in re.split(r"[-_]", label):
            if token in REGION_TOKENS:
                return REGION_TOKENS[token]
    return None


def classify(host: str, vdoms: set[str], vwords: set[str]) -> tuple[str, str]:  # noqa: PLR0911 - one rule per return
    """Return (kind, reason)."""
    h = host.lower()
    r = reg(h)
    if any(h == s or h.endswith("." + s) for s in TELEMETRY):
        return "telemetry", "known analytics or crash-reporting service"
    if h in AUTH_HOSTS:
        return "auth", "shared sign-in host"
    if any(h == s or h.endswith("." + s) for s in SHARED_SUFFIXES):
        return "shared", "shared cloud or CDN"
    if r in vdoms or any(w in r.split(".")[0] for w in vwords):
        if h.startswith(WEB_PREFIXES):
            return "web", "vendor documentation or website"
        return "vendor", "under the vendor's own domain"
    if r in PROVIDER_DOMAINS:
        return "shared", "large provider used by many services"
    return "review", "not matched by a rule"


KIND_ORDER = [
    "vendor",
    "auth",
    "shared",
    "telemetry",
    "optional",
    "web",
    "selectable",
    "review",
]


def merge_same_host(hosts: list[dict]) -> list[dict]:
    """A template ("*.ecouser.net") and an exact host can land on the same name: keep one.

    Suffix matching wins (it covers the exact host too), the strongest kind wins and
    the sources are combined.
    """
    merged: dict[str, dict] = {}
    for h in hosts:
        kept = merged.get(h["host"])
        if kept is None:
            merged[h["host"]] = dict(h)
            continue
        if h["match"] == "suffix":
            kept["match"] = "suffix"
        if KIND_ORDER.index(h["kind"]) < KIND_ORDER.index(kept["kind"]):
            kept["kind"], kept["reason"] = h["kind"], h["reason"]
        kept["sources"] = sorted(set(kept["sources"]) | set(h["sources"]))[:3]
    return list(merged.values())


def lookup(rules: dict, host: str) -> str | None:
    """A rule keyed by a host, or by ".domain" for the domain and everything under it."""
    if host in rules:
        return rules[host]
    for key, kind in rules.items():
        if key.startswith(".") and (host == key[1:] or host.endswith(key)):
            return kind
    return None


def summarise_sources(hits: list[dict]) -> list[str]:
    out = []
    for h in hits[:3]:
        where = {
            "core": "Home Assistant",
            "custom": "integration",
            "library": "library",
        }[h["source"]]
        seen = f"{where} {h['package']} {h['version']}, {h['file']}:{h['line']}"
        if link := h.get("redirected_from"):
            seen += f" (redirected from {link.split('/')[2]})"
        out.append(seen)
    return out


def curate(domain: str, decisions: dict, raw: dict | None = None) -> dict | None:  # noqa: PLR0912
    """The sorted list for one integration, from its saved scan or from ``raw``."""
    raw_path = RAW / f"{domain}.json"
    entry_path = KB / f"{domain}.yaml"
    known = entry_path.exists()
    if not (raw or raw_path.exists()) or not (
        known or domain in yaml.safe_load(NO_ENTRY.read_text())
    ):
        return None
    raw = raw or json.loads(raw_path.read_text())
    entry = (
        yaml.safe_load(entry_path.read_text())
        if known
        else {"domain": domain, "name": "", "vendor": "", "policies": []}
    )
    vdoms, vwords = vendor_domains(entry), vendor_words(entry)
    by_host: dict[str, list] = {}
    for h in raw["hits"]:
        by_host.setdefault(h["host"], []).append(h)
    hosts = []
    own = decisions.get(domain, {})
    if "_vendor_domains" in own:
        vdoms = set(own["_vendor_domains"])
    default = own.get("*")  # a per-integration default kind, e.g. "selectable"
    for host, all_hits in sorted(by_host.items()):
        decided = lookup(own, host) or lookup(decisions.get("*", {}), host)
        hits = [h for h in all_hits if not h.get("comment")]
        if not hits and not decided:
            continue  # only ever mentioned in comments or docstrings: a documentation link
        hits = hits or all_hits
        if not decided and default:
            auto, _ = classify(host, vdoms, vwords)
            # "_strict": the default covers every host not listed by hand, not just unsorted ones.
            decided = default if (auto == "review" or own.get("_strict")) else None
        kind, reason = (
            (decided, "decided by hand") if decided else classify(host, vdoms, vwords)
        )
        if kind == "drop":
            continue
        templated = any(h["template"] for h in hits)
        fixed = host.split("*")[-1].lstrip(".-") if templated else host
        hosts.append(
            {
                "host": fixed,
                "match": "suffix" if templated else "exact",
                "kind": kind,
                "region": region_of(host),
                "reason": reason,
                "sources": summarise_sources(hits),
            }
        )
    # Hosts the code scan can't find, added by hand with where each was seen.
    for add in own.get("_add", []):
        hosts.append(
            {
                "host": add["host"],
                "match": add.get("match", "exact"),
                "kind": add["kind"],
                "region": region_of(add["host"]),
                "reason": "added by hand",
                "sources": [add["why"]],
            }
        )
    hosts = merge_same_host(hosts)
    real = [h for h in hosts if h["kind"] in ("vendor", "auth")]
    coverage = "code" if real else ("partial" if hosts else "none")
    if any(h["match"] == "suffix" for h in real):
        coverage = "partial"
    if default == "selectable":
        coverage = "depends"  # the hosts come from what the user picks
    out = {
        "domain": domain,
        "checked": datetime.now(UTC).date().isoformat(),
        "coverage": coverage,
    }
    if own.get("_note"):
        out["note"] = own["_note"]
    out["vendor_domains"] = sorted(vdoms)
    out["hosts"] = hosts
    # Keep the old date when nothing changed, so a rerun doesn't touch every file.
    path = OUT / f"{domain}.yaml"
    if path.exists():
        old = yaml.safe_load(path.read_text()) or {}
        if {k: v for k, v in old.items() if k != "checked"} == {
            k: v for k, v in out.items() if k != "checked"
        }:
            out["checked"] = old.get("checked", out["checked"])
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    decisions = (
        yaml.safe_load(DECISIONS.read_text()) if DECISIONS.exists() else None
    ) or {}
    OUT.mkdir(parents=True, exist_ok=True)
    domains = [d for d in args.only.split(",") if d] or sorted(
        p.stem for p in RAW.glob("*.json")
    )
    counts: dict[str, int] = {}
    for domain in domains:
        cur = curate(domain, decisions)
        if cur is None:
            continue
        for h in cur["hosts"]:
            counts[h["kind"]] = counts.get(h["kind"], 0) + 1
        (OUT / f"{domain}.yaml").write_text(
            "# DNS endpoints. Generated by scripts/curate_endpoints.py;\n"
            "# change a host's kind in endpoints/decisions.yaml, not here.\n"
            + yaml.safe_dump(cur, sort_keys=False, allow_unicode=True, width=120)
        )
    print(json.dumps(counts, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
