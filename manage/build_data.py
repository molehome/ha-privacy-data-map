"""Build manage/dist: the entries as the dashboard shows them, and its styles, script, fonts and prompts.

    python3 manage/build_data.py

Everything in it is public already: it comes from kb/ and site/. The dashboard compares each entry's version with
the live site's before it lets anyone decide, so an old build can't publish against the wrong wording.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
import shutil

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DIST = HERE / "dist"
SITE = ROOT / "site"


def module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    out = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(out)
    return out


disputes = module("disputes", ROOT / "scripts" / "disputes.py")


def statements(view: dict) -> list[dict]:
    """Every statement, those the review form folds together included, once site/build.py tells them apart."""
    every = getattr(disputes.build, "every_statement", None)
    return every(view["data"]) if every else view["statements"]


def servers(domain: str) -> list[dict]:
    """The servers in the code, as kb/endpoints/ has them, for Claude's guidance."""
    path = ROOT / "kb" / "endpoints" / f"{domain}.yaml"
    if not path.exists():
        return []
    hosts = yaml.safe_load(path.read_text()).get("hosts") or []
    return [{k: h.get(k) for k in ("host", "kind", "region")} for h in hosts]


def view_data(entry: dict, view: dict, installs: dict) -> dict:
    data = view["data"]
    known = installs.get(entry["domain"])
    return {
        "domain": entry["domain"],
        "name": entry["name"],
        "region": view["label"],
        "hash": view["hash"],
        "installs": known[1] if known else None,
        "status": entry["status"],
        "asked": "answers" in data,
        "gaps": data.get("gaps") or [],
        "servers": servers(entry["domain"]),
        "companies": sorted(
            {entry["vendor"], *(c["name"] for c in data.get("controllers") or [])}
        ),
        "policies": [
            {"title": p["title"], "url": p["url"]} for p in data.get("policies") or []
        ],
        "statements": [
            {
                "id": s["id"],
                "label": s["label"],
                "source": s["source"],
                "current": disputes.current(view, s["id"]),
            }
            for s in statements(view)
        ],
    }


def main() -> None:
    shutil.rmtree(DIST, ignore_errors=True)
    (DIST / "fonts").mkdir(parents=True)
    (DIST / "prompts").mkdir()
    installs = json.loads((SITE / "data" / "integrations.json").read_text())
    out = {}
    for path in sorted((ROOT / "kb").glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        entry = yaml.safe_load(path.read_text())
        for view in disputes.build.views(entry):
            out[view["key"]] = view_data(entry, view, installs)
    pages = yaml.safe_load((ROOT / "kb" / "_pages.yaml").read_text())
    data = {
        "entries": out,
        "names": {k: v[:2] for k, v in installs.items()},
        # Pages on sites that don't allow automated readers. Claude never opens anything there.
        "person": sorted(u for u, p in pages.items() if p["way"] == "person"),
        "questions": yaml.safe_load((ROOT / "kb" / "_questions.yaml").read_text()),
    }
    (DIST / "data.json").write_text(
        json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    )
    for path in (SITE / "src" / "fonts").glob("*.woff2"):
        shutil.copy(path, DIST / "fonts" / path.name)
    faces = re.findall(
        r"^@font-face .*$", (SITE / "src" / "styles.css").read_text(), re.M
    )
    css = (HERE / "src" / "manage.css").read_text()
    (DIST / "manage.css").write_text("\n".join(faces) + "\n" + css)
    shutil.copy(HERE / "src" / "manage.js", DIST / "manage.js")
    shutil.copy(SITE / "src" / "favicon.ico", DIST / "favicon.ico")
    for path in (HERE / "prompts").glob("*.md"):
        shutil.copy(path, DIST / "prompts" / path.name)
    # The authority on how a policy is read, for a person and for Claude alike.
    shutil.copy(
        ROOT / "docs" / "READING-POLICIES.md", DIST / "prompts" / "reading-policies.md"
    )
    print(f"Built {len(out)} policies into {DIST.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
