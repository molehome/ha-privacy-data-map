"""The servers in an integration's newest code, beside our list. Used by scripts/review_file.py code.

Our list comes from a scan every two weeks, so a review can be looking at an older version. This downloads
the newest Home Assistant release, custom repository and libraries into a temporary folder, reads them and
deletes them. Nothing downloaded is run, installed or imported, and no server found in it is contacted.

What it prints comes from other people's code, so names are cut down to plain characters.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import tempfile

import curate_endpoints as curated
import scan_endpoints as scan
import yaml

# What a reviewer is shown, as in scripts/review_file.py. Others are websites, or used only with a feature on.
SHOWN = ("vendor", "auth", "shared", "review")
SECTION = "[code] The servers in the newest code, beside our list"


def plain(text: object) -> str:
    """Only what a path, a version or a host needs."""
    return re.sub(r"[^A-Za-z0-9._/:@*+, -]", "", str(text))[:160]


def newest_release() -> str:
    """Home Assistant's newest stable release."""
    version = json.loads(scan.fetch("https://pypi.org/pypi/homeassistant/json"))[
        "info"
    ]["version"]
    if not re.fullmatch(r"\d{4}\.\d{1,2}\.\d{1,3}", version):
        raise ValueError("odd version")
    return version


def read_newest(domain: str, folder: Path) -> dict:
    """Scan the newest code, downloaded to ``folder``: never from an earlier download."""
    kept, scan.CACHE = scan.CACHE, folder
    try:
        repos = yaml.safe_load(scan.REPOS.read_text()) or {}
        version = newest_release()
        components = scan.core_tree(version, only=domain)
        return scan.scan_domain(domain, components, version, repos, follow=False)
    finally:
        scan.CACHE = kept


def covered(host: dict, others: list[dict]) -> bool:
    """Whether another list has this host, itself or through a whole domain."""
    name = host["host"]
    return any(
        name == o["host"]
        or (o["match"] == "suffix" and name.endswith("." + o["host"].lstrip(".")))
        for o in others
    )


def compare(listed: list[dict], found: list[dict]) -> tuple[list[dict], list[dict]]:
    """Servers in the code that we don't list, and servers we list that the code no longer has."""
    new = [h for h in found if h["kind"] in SHOWN and not covered(h, listed)]
    gone = [
        h
        for h in listed
        if h["kind"] in SHOWN
        and h.get("reason") != "added by hand"
        and not any("redirected from" in s for s in h.get("sources") or [])
        and not covered(h, found)
    ]
    return new, gone


def stamps(raw: dict) -> str:
    """Which versions were read."""
    s = raw["stamps"]
    parts = [f"Home Assistant {s['core']}"] if s.get("core") else []
    parts += [f"{k} at {v[:12]}" for k, v in (s.get("repos") or {}).items()]
    parts += [f"{k} {v}" for k, v in (s.get("libraries") or {}).items()]
    return plain(", ".join(parts)) or "nothing"


def lines(hosts: list[dict]) -> list[str]:
    out = []
    for h in hosts:
        kind = "not sorted yet" if h["kind"] == "review" else h["kind"]
        out.append(f"  {plain(h['host'])} ({kind}, {h['match']})")
        out += [f"    {plain(s)}" for s in h.get("sources") or []]
    return out


def report(domain: str, raw: dict, listed: list[dict], decisions: dict) -> str:
    """What to show the reviewer."""
    out = [SECTION, f"  Read just now: {stamps(raw)}."]
    saved = scan.OUT / f"{domain}.json"
    if saved.exists():
        before = json.loads(saved.read_text())
        out.append(f"  Our list is from: {stamps(before)}, {before['scanned']}.")
    if raw["errors"]:
        out.append("  Couldn't be read, so servers in it may be missing below:")
        out += [f"    {plain(e)}" for e in raw["errors"]]
    if not any(raw["stamps"].values()):
        return "\n".join([*out, "  No code could be read. Say so, and use our list."])
    found = (curated.curate(domain, decisions, raw) or {}).get("hosts") or []
    new, gone = compare(listed, found)
    out.append(
        "  In the code, but not in our list:"
        if new
        else "  In the code, but not in our list: none found."
    )
    out += lines(new)
    if gone:
        out.append("  In our list, but not found in this code:")
        out += lines(gone)
    out.append(
        "  Only addresses written in the code are found, not those it puts together."
    )
    return "\n".join(out)


def main(domain: str) -> str:
    """Download, read, compare, and delete the download."""
    path = scan.KB / "endpoints" / f"{domain}.yaml"
    listed = (
        (yaml.safe_load(path.read_text()) or {}).get("hosts") or []
        if path.exists()
        else []
    )
    decisions = yaml.safe_load(curated.DECISIONS.read_text()) or {}
    with tempfile.TemporaryDirectory(prefix="pdm-code-") as folder:
        try:
            raw = read_newest(domain, Path(folder))
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as err:
            return f"{SECTION}\n  The newest code couldn't be downloaded ({type(err).__name__}). Say so, and use our list."
        return report(domain, raw, listed, decisions)
