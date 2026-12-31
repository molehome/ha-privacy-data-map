"""Build privacydatamap.org from the knowledge base.

Run from the repository root:  python site/build.py
Writes site/dist/, which the Worker in site/worker/ serves.
"""

from __future__ import annotations

from datetime import date
import hashlib
from html import escape
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil

import yaml

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
SRC = SITE / "src"
DIST = SITE / "dist"
KB = ROOT / "kb"
REPO = "https://github.com/molehome/ha-privacy-data-map"
SITE_URL = "https://privacydatamap.org"
# Public Turnstile site key for privacydatamap.org (not a secret). Override for local testing.
TURNSTILE_SITEKEY = os.environ.get("TURNSTILE_SITEKEY", "0x4AAAAAAG5cTpVDQUUmz3c9")


def _script(name: str):
    """A module from scripts/, by path: Cloudflare builds this from inside site/."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


evidence = _script("evidence")

# The fixed questions. An entry with a block "answers" has been asked all of them.
QUESTIONS = yaml.safe_load((KB / "_questions.yaml").read_text())
SETTINGS = "Product settings"
# Yes and no are never good or bad here: we don't rate what a policy says.
ANSWER_LABELS = {
    "yes": "Yes",
    "no": "No",
    "some": "Only in some cases",
    "not_stated": "Not stated",
    "not_checked": "Couldn't check",
    "not_applicable": "Doesn't apply",
}
NOT_ASKED = "Not yet asked"

# Labels for entries that haven't been asked the fixed questions yet.
FIELD_LABELS = {
    "stated_data": "What is collected",
    "recipients": "Who else receives it",
    "regions": "Where it is kept",
    "transfers": "Transfers abroad",
    "training": "Use for AI training",
}
# The parts of an entry that hold a list, by the start of a statement's id.
LIST_LABELS = {
    "controllers": "Company responsible",
    "retention": "How long it is kept",
    "user_controls": "Your controls",
}
CATEGORY_LABELS = {
    "location": "Location",
    "images": "Images of people",
    "audio": "Audio and voice",
    "media": "Media and listening habits",
    "occupancy": "Occupancy patterns",
    "energy": "Energy and utility use",
    "security": "Home security state",
    "health": "Health",
}


def e(value: object) -> str:
    return escape(str(value if value is not None else ""), quote=True)


# Our own notes about an entry, not something a reviewer checks. A recheck that finds
# nothing new changes only these, and must not cost an entry its medal.
BOOKKEEPING = frozenset(
    {"last_checked", "checked_by", "reviewed_by", "status", "settled"}
)


def entry_hash(entry: dict) -> str:
    """Identity of the entry's content. Reviews count only for the content they checked."""
    canonical = json.dumps(entry, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


SILENT = re.compile(r"(?:not|none) stated(?: in the policy)?\.?", re.I)


def is_silent(text: str) -> bool:
    """Whether a statement's whole finding is that the source says nothing.

    Such a statement is right when the reviewer finds nothing, so the review form has to
    ask about it the other way round. One that says something as well ("Not stated;
    processors may be anywhere") is an ordinary statement.
    """
    return SILENT.fullmatch(text.strip()) is not None


def field_statements(entry: dict, field: str, label: str) -> list[dict]:
    """What an entry says in one field, as statements with stable ids."""
    if field == "controllers":
        return [
            {
                "id": f"controllers.{i}",
                "label": label,
                "text": f"{c['name']} ({c['country']}): {c['role']}",
                "source": c["source"],
            }
            for i, c in enumerate(entry.get("controllers") or [])
        ]
    if field == "retention":
        return [
            {
                "id": f"retention.{i}",
                "label": label,
                "text": f"{r['data']}: {r['period']}",
                "source": r["source"],
                "silent": is_silent(r["period"]),
            }
            for i, r in enumerate(entry.get("retention") or [])
        ]
    if field == "user_controls":
        return [
            {
                "id": f"user_controls.{i}",
                "label": label,
                "text": u["statement"],
                "source": u["source"],
            }
            for i, u in enumerate(entry.get("user_controls") or [])
        ]
    block, _, key = field.rpartition(".")
    item = (entry.get(block) or {}).get(key) if block else entry.get(key)
    if not item:
        return []
    answer = item.get("answer")
    text = item["statement"]
    if answer and answer != "not_stated":
        text = f"{ANSWER_LABELS[answer]}. {text}"
    return [
        {
            "id": field,
            "label": label,
            "text": text,
            "source": item["source"],
            "silent": answer == "not_stated" or is_silent(item["statement"]),
            **({"answer": answer, "statement": item["statement"]} if answer else {}),
        }
    ]


def every_statement(entry: dict) -> list[dict]:
    """Everything an entry says, in order, including what couldn't be checked."""
    if entry.get("answers"):
        fields = {q["field"]: q["question"] for q in QUESTIONS}
        fields["user_controls"] = SETTINGS
    else:
        # As before the fixed questions, so that nobody's review is lost.
        fields = {
            "controllers": LIST_LABELS["controllers"],
            **FIELD_LABELS,
            "retention": LIST_LABELS["retention"],
            "user_controls": LIST_LABELS["user_controls"],
        }
    return [
        s
        for field, label in fields.items()
        for s in field_statements(entry, field, label)
    ]


def statements(entry: dict) -> list[dict]:
    """Every statement a reviewer can check. "Couldn't check" isn't one of them."""
    return [
        s
        for s in every_statement(entry)
        if s.get("answer") != "not_checked" and "Not known. " not in s["text"]
    ]


def sections(entry: dict) -> list[dict]:
    """The fixed questions by group, each with what the entry says.

    A question without statements hasn't been asked of this entry yet.
    """
    said: dict[str, list[dict]] = {}
    for s in every_statement(entry):
        field = s["id"] if s["id"].startswith("answers.") else s["id"].split(".")[0]
        said.setdefault(field, []).append(s)
    # The older field for the same question.
    said.setdefault("answers.ai_training", said.pop("training", []))
    out: dict[str, list[dict]] = {}
    for q in QUESTIONS:
        out.setdefault(q["group"], []).append(
            {"question": q["question"], "statements": said.get(q["field"], [])}
        )
    if controls := said.get("user_controls"):
        label = controls[0]["label"]
        out[label] = [{"question": label, "statements": controls}]
    return [{"group": g, "questions": qs} for g, qs in out.items()]


REGION_NAMES = {
    "global": "Worldwide",
    "EU": "EU/EEA",
    "GB": "UK",
    "US": "US",
    "CA": "Canada",
    "AU": "Australia",
}
REGIONAL_FIELDS = (
    "policies",
    "controllers",
    "stated_data",
    "recipients",
    "regions",
    "transfers",
    "training",
    "retention",
    "user_controls",
    "answers",
    "notes",
    "gaps",
)


def views(entry: dict) -> list[dict]:
    """The entry as it applies in each region it covers.

    The main block covers ``scope``; each ``by_region`` block is merged over it.
    Each view is reviewed and earns a medal on its own: its key is the domain for
    the main block and ``domain@<region>`` (lower case) for a regional block.
    """
    domain = entry["domain"]
    scope = entry.get("scope") or ["global"]
    out = [
        {
            "key": domain,
            "regions": scope,
            "data": entry,
            "settled": entry.get("settled"),
        }
    ]
    for region, block in (entry.get("by_region") or {}).items():
        # Inherit from the main block only when it is a worldwide policy: never show one
        # region's statements as another's.
        base = (
            dict(entry)
            if "global" in scope
            else {k: v for k, v in entry.items() if k not in REGIONAL_FIELDS}
        )
        merged = {**base, **{k: block[k] for k in REGIONAL_FIELDS if k in block}}
        out.append(
            {
                "key": f"{domain}@{region.lower()}",
                "regions": [region],
                "data": merged,
                "settled": block.get("settled"),
            }
        )
    for i, v in enumerate(out):
        v["label"] = ", ".join(REGION_NAMES.get(r, r) for r in v["regions"])
        if i == 0:
            # What a reviewer checks: not our bookkeeping, nor other regions' policies.
            # Any change to the rest makes it a new version, without the old reviews.
            v["hash"] = entry_hash(
                {
                    k: val
                    for k, val in entry.items()
                    if k not in {"scope", "by_region", *BOOKKEEPING}
                    and not k.startswith("_")
                }
            )
        else:
            content = {
                k: v["data"].get(k)
                for k in ("policies", *REGIONAL_FIELDS, "categories")
                # Naming a block that isn't there would make it a new version.
                if k != "answers" or k in v["data"]
            }
            v["hash"] = entry_hash(
                {"domain": domain, "regions": v["regions"], **content}
            )
        v["statements"] = statements(v["data"])
        v["evidence"] = {}
        v["review_path"] = f"/review/{domain}/" + (
            "" if v["key"] == domain else f"{v['regions'][0].lower()}/"
        )
    return out


def add_evidence(entry: dict) -> None:
    """Give each view the places in its policy that its statements come from."""
    path = KB / "evidence" / f"{entry['domain']}.yaml"
    if not path.exists():
        return
    policies = yaml.safe_load(path.read_text())["policies"]
    main = policies.get("main") or {}
    for i, v in enumerate(entry["_views"]):
        if i == 0:
            v["evidence"] = main
            continue
        region = v["regions"][0]
        block = entry["by_region"][region]
        # What it takes from the worldwide policy is found in the worldwide policy.
        taken = {k: item for k, item in main.items() if k.split(".")[0] not in block}
        v["evidence"] = {**taken, **(policies.get(region) or {})}


def place(v: dict, s: dict) -> tuple[str, str]:
    """Where a statement's source link goes, and what to say about it."""
    item = v["evidence"].get(s["id"])
    if not item or s.get("silent") or s.get("answer") in evidence.NOTHING_TO_POINT_AT:
        return s["source"], ""
    url = evidence.link(s["source"], item)
    if not item.get("section"):
        return url, ""
    # A PDF opens at its first page.
    says = "Opens at" if "#" in url else "Look under"
    return url, f"{says}: {item['section']}"


def load() -> list[dict]:
    entries = []
    for path in sorted(KB.glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        entry = yaml.safe_load(path.read_text())
        entry["_views"] = views(entry)
        add_evidence(entry)
        entry["_hash"] = entry["_views"][0]["hash"]
        entry["_statements"] = entry["_views"][0]["statements"]
        entries.append(entry)
    entries.sort(key=lambda x: x["name"].lower())
    return entries


def short(text: str, limit: int = 110) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip(" ,;:") + "…"


def host(url: str) -> str:
    m = re.match(r"https?://([^/]+)", url)
    return m.group(1).removeprefix("www.") if m else url


# --------------------------------------------------------------------------- layout
NAV = [
    ("/kb/", "Knowledge base"),
    ("/request/", "Request an addition"),
    ("/reviews/", "How reviews work"),
    ("/#install", "Install"),
]


# Cloudflare Web Analytics: cookieless, aggregate page-load counts only (see the privacy notice).
CF_BEACON = (
    '<script defer src="https://static.cloudflareinsights.com/beacon.min.js" '
    'data-cf-beacon=\'{"token": "a6dbf45ac015495f91179e8026daeef4"}\'></script>'
)


def page(
    title: str, body: str, *, path: str, description: str, scripts: tuple[str, ...] = ()
) -> str:
    nav = "".join(
        f'<a href="{href}"{' aria-current="page"' if path.startswith(href) and href != "/#install" else ""}>{label}</a>'
        for href, label in NAV
    )
    script_tags = "".join(f'<script src="{s}" defer></script>' for s in scripts)
    full_title = (
        "Privacy Data Map"
        if title == "Privacy Data Map"
        else f"{title} | Privacy Data Map"
    )
    return f"""<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(full_title)}</title>
<meta name="description" content="{e(description)}">
<link rel="canonical" href="{SITE_URL}{e(path)}">
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="preload" href="/fonts/schibsted-grotesk-latin-800-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/styles.css">
<meta name="theme-color" content="#172033">
<meta property="og:title" content="{e(full_title)}">
<meta property="og:description" content="{e(description)}">
<meta property="og:type" content="website">
<meta property="og:url" content="{SITE_URL}{e(path)}">
{script_tags}
{CF_BEACON}
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="site-head">
  <div class="wrap head-row">
    <a class="wordmark" href="/" aria-label="Privacy Data Map home">{MARK}<span>Privacy Data Map</span></a>
    <nav aria-label="Main">{nav}<a href="{REPO}">Source code</a></nav>
  </div>
</header>
<main id="main">
{body}
</main>
<footer class="site-foot">
  <div class="wrap foot-grid">
    <div class="foot-thanks">
      <h2>Built on Home Assistant</h2>
      <p>Privacy Data Map exists because Home Assistant made it possible to run a smart home you can actually see inside.
      Thank you to the Home Assistant community, the Open Home Foundation that looks after it, and Nabu Casa,
      whose work keeps it independent and local-first.</p>
      <p class="fine">Privacy Data Map is an independent community project. It is not affiliated with or endorsed by
      Home Assistant, the Open Home Foundation or Nabu Casa. Home Assistant is a trademark of the Open Home Foundation.</p>
    </div>
    <ul class="foot-links">
      <li><a href="/privacy/">Privacy notice</a></li>
      <li><a href="/no-policy/">No privacy policy found</a></li>
      <li><a href="/policy-guide/">Writing a privacy policy</a></li>
      <li><a href="/.well-known/security.txt">Security contact</a></li>
      <li><a href="{REPO}">Source code (MIT)</a></li>
      <li><a href="{REPO}/tree/main/kb">Knowledge base data (CC BY 4.0)</a></li>
      <li><a href="/credits/">Credits</a></li>
    </ul>
  </div>
</footer>
</body>
</html>
"""


# The brand icon (scripts/draw_icon.py): house, dotted route, map pin. Same shapes as FAVICON.
MARK = """<svg class="mark" viewBox="0 0 256 256" aria-hidden="true" focusable="false">
<path fill="var(--sky)" fill-rule="evenodd" d="M73 72 140 145.9V240A8 8 0 0 1 132 248H14A8 8 0 0 1 6 240V145.9ZM53 248V186A20 20 0 0 1 93 186V248Z"/>
<g fill="var(--amber)"><circle cx="150" cy="214" r="13"/><circle cx="200.5" cy="187.8" r="13"/><circle cx="212.9" cy="144.3" r="13"/>
<path fill-rule="evenodd" d="M212 129.5 178 60.9A38 38 0 1 1 246 60.9ZM212 29A15 15 0 1 0 212 59 15 15 0 1 0 212 29Z"/></g>
</svg>"""


def medal_html(*keys: str) -> str:
    """Placeholder the page script fills from /api/medals.

    With several keys, one for each region's policy, it shows the best of them.
    """
    return (
        f'<span class="medal medal-none" data-medal="{e(" ".join(keys))}" '
        f'title="Medals couldn\'t be loaded.">Medal</span>'
    )


def long_date(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.day} {d:%B %Y}"


# How the two AI readings behind a Bronze medal compared: docs/AI-REVIEW.md.
_RECORDS = KB / "readings.json"
READINGS = json.loads(_RECORDS.read_text()) if _RECORDS.exists() else {}


def checked_html(x: dict, v: dict) -> str:
    """Who checked a policy. The page script changes it once a person has."""
    who, _, credit = str(x["checked_by"]).partition(", ")
    day = long_date(x["last_checked"])
    by_ai = "(ai" in who.lower()
    if v["settled"]:
        says = f"Read twice by AI, {long_date(v['settled'])}"
        if record := READINGS.get(v["key"]):
            all_same = record["agreed"] == record["of"]
            says += (
                f". The readings agreed on {record['agreed']} of {record['of']} yes-or-no answers"
                + ("" if all_same else ", and we settled the rest from the policy")
            )
    else:
        says = f"AI checked {day}" if by_ai else f"Checked {day} by {who}"
    return (
        f'<p class="checked"><span data-checked="{e(v["key"])}" data-says="{e(says)}" data-day="{e(day)}">'
        f"{e(says)}. No person has reviewed it yet.</span>"
        f"{f' {e(credit[:1].upper() + credit[1:])}.' if credit else ''}"
        ' <a href="/reviews/#medals">A medal isn\'t a guarantee</a>.</p>'
    )


# --------------------------------------------------------------------------- hero art
def hero_svg(entries: dict[str, dict]) -> str:
    """A floor plan with data leaving through the walls, labelled from the knowledge base."""

    def where(domain: str, fallback: str) -> str:
        entry = entries.get(domain)
        if not entry:
            return fallback
        return entry["vendor"]

    flows = [
        # (device x, y, exit x, y, label x, y, anchor, title, subtitle)
        (
            150,
            130,
            60,
            130,
            50,
            116,
            "end",
            where("withings", "Withings"),
            "Health, kept in France",
        ),
        (
            300,
            120,
            300,
            40,
            300,
            14,
            "middle",
            where("hive", "Hive"),
            "Heating, region not stated",
        ),
        (
            400,
            230,
            490,
            230,
            482,
            206,
            "start",
            where("myenergi", "myenergi"),
            "EV charging, UK and EU",
        ),
        (
            150,
            300,
            150,
            350,
            150,
            376,
            "middle",
            where("met", "MET Norway"),
            "Your coordinates, logs in Oslo",
        ),
    ]
    locals_ = [(110, 250), (250, 200), (400, 130), (280, 300)]
    paths = []
    for i, (dx, dy, ex, ey, lx, ly, anchor, title, sub) in enumerate(flows):
        paths.append(
            f'<path class="flow d{i}" d="M{dx} {dy} L{ex} {ey}"/>'
            f'<circle class="dev out" cx="{dx}" cy="{dy}" r="7"/>'
            f'<text class="lbl" x="{lx}" y="{ly}" text-anchor="{anchor}">{e(title)}</text>'
            f'<text class="sub" x="{lx}" y="{ly + 19}" text-anchor="{anchor}">{e(sub)}</text>'
        )
    stays = "".join(
        f'<circle class="dev in" cx="{x}" cy="{y}" r="6"/>' for x, y in locals_
    )
    return f"""<svg class="plan" viewBox="-130 -15 740 420" role="img" aria-labelledby="plan-t plan-d">
<title id="plan-t">A home floor plan</title>
<desc id="plan-d">Devices in green stay inside the walls. Four in amber send data out through the walls to named companies.</desc>
<g class="walls">
  <rect x="60" y="80" width="410" height="270" rx="3"/>
  <path d="M60 200 H200 M200 80 V160 M200 200 V350 M330 80 V190 M330 240 V350 M200 260 H330 M330 190 H470"/>
</g>
<g class="doors"><path d="M200 160 a40 40 0 0 1 40 40 M330 190 a50 50 0 0 0 -50 50"/></g>
{stays}
{"".join(paths)}
</svg>"""


# --------------------------------------------------------------------------- screenshots
SHOTS = {
    "record": (
        "The Record of processing in the Privacy panel of a demo home. A banner says new data is leaving the "
        "home through BavarianData, with a Mark as reviewed button. Summary tiles: 20 integrations, "
        "10 sending data to a cloud, 6 categories of personal data leaving, 3 active exposures. Below, one row "
        "per integration, such as BavarianData: cloud, location and home security state, BMW (UK) Limited, "
        "with its medal and a link to its policy."
    ),
    "automations": (
        "The What you send tab lists 11 things set up in the demo home. An automation called Who is at the door "
        "sends message text and images to Anthropic, then AI-written text to a phone through Google's and Apple's "
        "push services. Each row says what it sends, who receives it and since when."
    ),
    "exposures": (
        "The Exposures tab lists three active ones: an AI agent that sees what you send it, outside AI tools that "
        "can see 47 entities, and one long-lived access token. Each says how to change it and has an "
        "I'm fine with this button."
    ),
    "categories": (
        "What leaves, by category: location, images of people, occupancy, energy, home security and media "
        "each leave through one or two cloud integrations. No audio or health data was found leaving."
    ),
}


def shot(name: str, width: int, height: int, *, eager: bool = False) -> str:
    loading = "eager" if eager else "lazy"
    return (
        f'<picture><source srcset="/img/panel-{name}-dark.webp" media="(prefers-color-scheme: dark)">'
        f'<img src="/img/panel-{name}-light.webp" width="{width}" height="{height}" alt="{e(SHOTS[name])}" '
        f'loading="{loading}" decoding="async"></picture>'
    )


def screenshots_section() -> str:
    return f"""
<section class="wrap shots" aria-labelledby="shots-h">
  <h2 id="shots-h">See it in Home Assistant</h2>
  <p class="lede">A Privacy page in the sidebar, for administrators. These are from a demo home, not a real one, and show
  the next version, 0.2.0.</p>
  <figure class="shot shot-main">{shot("record", 1240, 1010)}
    <figcaption><strong>Record of processing.</strong> Every integration, whether it reaches a cloud, the personal
    data it handles, and who receives it, with the medal that shows whether people have checked the entry.</figcaption>
  </figure>
  <figure class="shot shot-main">{shot("automations", 1208, 1059)}
    <figcaption><strong>What you send.</strong> What your own automations, scripts, dashboards and AI instructions send,
    and which company receives it. Coming in version 0.2.0.</figcaption>
  </figure>
  <div class="shot-pair">
    <figure class="shot">{shot("exposures", 1208, 532)}
      <figcaption><strong>Exposures.</strong> Voice assistants, AI agents and tools, remote access and backups, and how to
      change each one.</figcaption>
    </figure>
    <figure class="shot">{shot("categories", 1208, 413)}
      <figcaption><strong>By category.</strong> Which kinds of personal data leave, and through how many clouds.</figcaption>
    </figure>
  </div>
</section>
"""


# --------------------------------------------------------------------------- pages
def home(entries: list[dict]) -> str:
    by_domain = {x["domain"]: x for x in entries}
    total = len(entries)
    body = f"""
<section class="hero">
  <div class="wrap hero-grid">
    <div class="hero-copy">
      <h1>See what your smart home tells the outside world.</h1>
      <p class="lede">Privacy Data Map is a Home Assistant integration that lists every integration sending data out of
      your house, the kind of personal data involved, and what each company says it does with it.</p>
      <p class="actions">
        <a class="btn primary" href="#install">Install the integration</a>
        <a class="btn" href="/kb/">Browse the knowledge base</a>
      </p>
    </div>
    <figure class="hero-art">{hero_svg(by_domain)}</figure>
  </div>
</section>
{screenshots_section()}
<section class="band">
  <div class="wrap two-col">
    <div>
      <h2>A record of processing for your home</h2>
      <p>Businesses keep a record of what personal data they handle and where it goes. Your home deserves the same.
      Privacy Data Map builds one from your own Home Assistant setup.</p>
    </div>
    <dl class="checks">
      <div><dt>Which integrations reach the internet</dt><dd>Cloud, local or internal, from each integration's own declaration and your settings.</dd></div>
      <div><dt>What personal data is involved</dt><dd>Location, cameras and voice, occupancy, energy use, health and more, read from your entities.</dd></div>
      <div><dt>Who receives it, and where</dt><dd>The company responsible, where it says data is kept and for how long, linked to its own policy.</dd></div>
      <div><dt>What you send yourself</dt><dd>What your automations, scripts, dashboards and AI instructions send, and which company receives it. Coming in version 0.2.0.</dd></div>
      <div><dt>What you have exposed</dt><dd>Voice assistants, AI agents, remote access, off-site backups and companion apps.</dd></div>
      <div><dt>When something new appears</dt><dd>A repair notice and an event the first time a new integration starts sending data out.</dd></div>
    </dl>
  </div>
</section>

<section class="wrap promises">
  <h2>What it will never do</h2>
  <ul>
    <li><strong>Change your setup.</strong> It only reads.</li>
    <li><strong>Make network calls you didn't ask for.</strong> The knowledge base ships inside the integration.
    The exceptions are optional and off by default: <a href="/reviews/#live-medals">live medal updates</a> and, from
    version 0.2.0, reading your own DNS server and <a href="/privacy/#sharing">DNS community sharing</a>.</li>
    <li><strong>Store your data.</strong> It keeps labels, counts and the names of automations and
    the like that send data out, on your own Home Assistant. Never values, messages or locations.</li>
  </ul>
</section>

<section class="wrap kb-status">
  <div class="two-col">
    <div>
      <h2>The knowledge base</h2>
      <p>For each integration, the knowledge base records what the company says happens to the data, with a link to
      the exact policy each statement comes from. When a policy says nothing, the entry says so.</p>
      <p>AI reads each policy twice, separately, and we settle the differences. That is Bronze. People like you then check
      it, for Silver and Gold. A medal shows how much checking there was. It isn't a guarantee.</p>
      <p><a class="btn" href="/reviews/">How reviews work</a></p>
    </div>
    <div class="tally" data-tally>
      <p class="tally-total"><span class="num">{total}</span> integrations covered</p>
      <ul class="tally-list">
        <li><span class="medal medal-gold">Gold</span><span class="n" data-count="gold">0</span></li>
        <li><span class="medal medal-silver">Silver</span><span class="n" data-count="silver">0</span></li>
        <li><span class="medal medal-bronze">Bronze</span><span class="n" data-count="bronze">0</span></li>
        <li><span class="medal medal-none">No medal yet</span><span class="n" data-count="none">0</span></li>
      </ul>
    </div>
  </div>
</section>

<section class="band" id="install">
  <div class="wrap">
    <h2>Install</h2>
    <ol class="steps">
      <li><h3>Find it in the Marketplace</h3><p>In Home Assistant, open Marketplace (or HACS) and search for Privacy Data Map.</p></li>
      <li><h3>Download and restart</h3><p>Download it, then restart Home Assistant.</p></li>
      <li><h3>Add the integration</h3><p>Settings, Devices &amp; services, Add integration, Privacy Data Map.
      A Privacy page appears in the sidebar for administrators.</p></li>
    </ol>
    <p class="fine">Needs Home Assistant 2026.10 or later.</p>
  </div>
</section>
"""
    return page(
        "Privacy Data Map",
        body,
        path="/",
        description="See which Home Assistant integrations send personal data out of your home, and what each company says it does with it.",
        scripts=("/app.js",),
    )


# The house of the logo (MARK), by itself.
HOUSE = (
    '<svg class="house" viewBox="0 64 146 190" aria-hidden="true" focusable="false">'
    '<path d="M73 72 140 145.9V240A8 8 0 0 1 132 248H14A8 8 0 0 1 6 240V145.9Z"/>'
    '<path class="door" d="M53 248V186A20 20 0 0 1 93 186V248Z"/></svg>'
)
TOP = 20
NEXT_UP = 6


def by_use(entries: list[dict], installs: dict[str, list]) -> list[tuple[dict, int]]:
    """Entries with their installs, most used first. Those with no figure (0) come last."""
    used = [(x, (installs.get(x["domain"]) or ["", 0])[1] or 0) for x in entries]
    return sorted(used, key=lambda pair: (-pair[1], pair[0]["name"].lower()))


def installs_html(count: int) -> str:
    return f"{count:,}" if count else "no figure"


def house_name(name: str) -> str:
    """A name under its house. A long word may break between its parts, never inside one."""
    name = re.sub(r" \(.*\)$", "", name)
    return re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=\w)(?=\.\w)", "<wbr>", e(name))


def top_html(ranked: list[tuple[dict, int]]) -> str:
    """The most used integrations as a street of houses, and what to review next.

    app.js colours a house in, and works out the list, from /api/medals. Without it, the
    list is the most used integrations.
    """
    houses = "".join(
        f"""<li><a href="/kb/{e(x["domain"])}/" data-house="{e(" ".join(v["key"] for v in x["_views"]))}">
{HOUSE}<span class="house-name">{house_name(x["name"])}</span><span class="sr" data-house-state></span></a></li>"""
        for x, _ in ranked[:TOP]
    )
    todo = "".join(
        f"""<li><a href="/kb/{e(x["domain"])}/">{e(x["name"])}</a> <span class="fine">{installs_html(n)}</span></li>"""
        for x, n in ranked[:NEXT_UP]
    )
    return f"""
<section class="wrap top" aria-labelledby="top-h">
  <div class="top-head">
    <h2 id="top-h">The top {TOP}</h2>
    <p class="top-says" data-top-says role="status">The most used integrations in the knowledge base.</p>
  </div>
  <ol class="street" data-street>{houses}</ol>
  <p class="fine top-key" data-top-key hidden>{HOUSE} Reviewed by a person, for at least one region.</p>
  <div class="next-up">
    <h3>Most used, not yet checked by a person</h3>
    <ol data-next-up data-count="{NEXT_UP}">{todo}</ol>
  </div>
  <p class="fine">Most used means installs counted by <a href="https://analytics.home-assistant.io/">Home Assistant
  analytics</a>. Homes choose whether to be counted, and most aren't, so read the figures as a ranking, not a total.</p>
</section>"""


def kb_index(
    entries: list[dict],
    no_policy: dict[str, dict] | None = None,
    installs: dict[str, list] | None = None,
) -> str:
    ranked = by_use(entries, installs or {})
    rows = []
    for x, count in ranked:
        regions = (x.get("regions") or {}).get("statement", "Not stated in the policy.")
        cats = (
            ", ".join(CATEGORY_LABELS.get(c, c) for c in x.get("categories") or [])
            or "Depends on your setup"
        )
        keys = [v["key"] for v in x["_views"]]
        rows.append(f"""<tr role="row" data-search="{e((x["name"] + " " + x["vendor"] + " " + x["domain"]).lower())}" data-name="{e(x["name"])}" data-domain="{e(x["domain"])}">
  <th scope="row" role="rowheader"><a href="/kb/{e(x["domain"])}/">{e(x["name"])}</a><span class="dom">{e(x["domain"])}</span></th>
  <td role="cell" class="used">{installs_html(count)}</td>
  <td role="cell">{e(x["vendor"])}</td>
  <td role="cell" class="kept">{e(short(regions))}</td>
  <td role="cell" class="cats">{e(cats)}</td>
  <td role="cell" class="state">{medal_html(*keys)}</td>
</tr>""")
    body = f"""
<section class="wrap page-head">
  <h1>Knowledge base</h1>
  <p class="lede">What {len(entries)} companies say happens to data from their Home Assistant integrations.
  Every statement links to its source.</p>
  {no_policy_banner(no_policy or {})}
</section>
{top_html(ranked)}
<section class="wrap all" aria-labelledby="all-h">
  <h2 id="all-h">All integrations</h2>
  <div class="find">
    <label class="search"><span>Find an integration</span>
      <input type="search" data-filter placeholder="Hive, Ring, Tesla…" autocomplete="off"></label>
    <fieldset class="sort" data-sort hidden>
      <legend>Order</legend>
      <label><input type="radio" name="order" value="used" checked> <span>Most used</span></label>
      <label><input type="radio" name="order" value="name"> <span>A to Z</span></label>
    </fieldset>
  </div>
  <div class="table-scroll">
  <table class="register kb-register" role="table">
    <thead><tr><th scope="col">Integration</th><th scope="col" class="used">Installs</th><th scope="col">Company</th><th scope="col">Where it says data is kept</th><th scope="col" class="cats">Personal data</th><th scope="col">Status</th></tr></thead>
    <tbody>{"".join(rows)}</tbody>
  </table>
  </div>
  <p class="empty" data-empty hidden>No integration matches that. <a href="/request/">Ask for it to be added</a>.</p>
  <p class="fine">Missing an integration you use? <a href="/request/">Request it</a>. The most requested are written first.
  Some services publish no privacy policy at all: <a href="/no-policy/">see the list</a>.</p>
</section>"""
    return page(
        "Knowledge base",
        body,
        path="/kb/",
        description="Vendor privacy statements for Home Assistant integrations, each linked to its source.",
        scripts=("/app.js",),
    )


NOT_STATED_NOTE = (
    "“Not stated” means the policy doesn't say. It doesn't mean you lack the right: "
    "the law where you live may give it to you anyway."
)


def said_html(s: dict) -> str:
    """A statement, with its plain answer first if it has one."""
    if s.get("answer") in {None, "not_stated"}:
        return e(s["text"])
    return f'<strong class="ans">{e(ANSWER_LABELS[s["answer"]])}</strong> {e(s["statement"])}'


def source_html(v: dict, s: dict, label: str, attrs: str = "") -> str:
    url, says = place(v, s)
    opens = f' <span class="opens">{e(says)}</span>' if says else ""
    return (
        f'<a class="src" href="{e(url)}"{attrs} rel="noopener noreferrer">'
        f"{label} {e(host(s['source']))}</a>{opens}"
    )


def group_html(v: dict, section: dict) -> str:
    """One group of questions with what the policy says to each."""
    rows = []
    for q in section["questions"]:
        if not q["statements"]:
            continue
        facts = "".join(
            f'<div class="fact"><p>{said_html(s)}</p>{source_html(v, s, "Source:")}</div>'
            for s in q["statements"]
        )
        rows.append(
            f'<div class="stmt"><dt>{e(q["question"])}</dt><dd>{facts}</dd></div>'
        )
    waiting = [q["question"] for q in section["questions"] if not q["statements"]]
    if waiting:
        items = "".join(f"<li>{e(q)}</li>" for q in waiting)
        rows.append(
            f'<div class="stmt unasked"><dt>{NOT_ASKED}</dt><dd><ul>{items}</ul></dd></div>'
        )
    note = (
        f'<p class="fine">{NOT_STATED_NOTE}</p>'
        if section["group"] == "Your rights" and v["data"].get("answers")
        else ""
    )
    return f"""<h3 class="group">{e(section["group"])}</h3>{note}
    <dl class="ledger">{"".join(rows)}</dl>"""


def view_panel(x: dict, v: dict) -> str:
    """One region's statements, policies, medal and review button."""
    d = v["data"]
    groups = "".join(group_html(v, g) for g in sections(d))
    policies = "".join(
        f'<li><a href="{e(p["url"])}" rel="noopener noreferrer">{e(p["title"])}</a><span>{e(p["version"])}</span></li>'
        for p in d.get("policies") or []
    )
    notes = "".join(f"<li>{e(n)}</li>" for n in d.get("notes") or [])
    gaps = "".join(f"<li>{e(g)}</li>" for g in d.get("gaps") or [])
    return f"""
  <section class="view" data-view="{e(v["key"])}" data-regions="{e(" ".join(v["regions"]))}"
    aria-label="Policy for {e(v["label"])}">
    <div class="view-head">
      <div><h2>Policy for {e(v["label"])}</h2>{checked_html(x, v)}</div>
      <div class="entry-medal">{medal_html(v["key"])}
        <a class="btn primary" href="{e(v["review_path"])}">Review this policy</a></div>
    </div>
    {groups}
    {f'<h3>Notes</h3><ul class="notes">{notes}</ul>' if notes else ""}
    {f'<h3>What could not be checked</h3><ul class="notes gaps">{gaps}</ul>' if gaps else ""}
    <h3>Policies used</h3><ul class="policies">{policies}</ul>
  </section>"""


def load_about() -> dict[str, dict]:
    """What each integration does, in a paragraph, with the page it was written from."""
    return yaml.safe_load((KB / "_about.yaml").read_text()) or {}


# The project's own entry. We wrote the policy as well as the summary, and say so.
OWN_DOMAIN = "privacy_data_map"


def own_notice(domain: str) -> str:
    """Says that an entry is about this project, on its page and its review form."""
    if domain != OWN_DOMAIN:
        return ""
    return (
        '<p class="notice"><strong>This is us.</strong> We wrote both this policy and the summary of it, so we '
        "can't vouch for it ourselves. Please check it as strictly as you would anyone else's. If you dispute something and we "
        f'don\'t agree, <a href="/kb/{OWN_DOMAIN}/#turned-down">we publish why</a>.</p>'
    )


def own_decisions(domain: str) -> str:
    """Where our own entry lists the disputes about it that were turned down (app.js fills it)."""
    if domain != OWN_DOMAIN:
        return ""
    labels = {
        **FIELD_LABELS,
        **LIST_LABELS,
        **{q["field"]: q["question"] for q in QUESTIONS if "." in q["field"]},
        "github": "the entry as a whole",
    }
    return f"""
  <section id="turned-down" data-own-decisions data-labels="{e(json.dumps(labels))}">
    <h2>Disputes we turned down</h2>
    <p>When someone disputes this entry, we are judging our own policy. So if we don't agree, we say why here. We don't say who
    disputed it or repeat their words.</p>
    <div data-list><p class="fine">The list hasn't loaded. It needs JavaScript.</p></div>
  </section>"""


def about_html(item: dict | None) -> str:
    """The paragraph under an entry's name. It isn't part of the entry, so it isn't reviewed."""
    if not item:
        return ""
    label = (
        "Home Assistant documentation"
        if host(item["source"]) == "home-assistant.io"
        else "Project page"
    )
    return (
        f'<p class="about">{e(item["text"])} '
        f'<a class="src" href="{e(item["source"])}" rel="noopener noreferrer">{label}</a></p>'
    )


def entry_page(
    x: dict,
    no_policy: dict[str, dict] | None = None,
    about: dict[str, dict] | None = None,
) -> str:
    vs = x["_views"]
    cats = "".join(
        f"<li>{e(CATEGORY_LABELS.get(c, c))}</li>" for c in x.get("categories") or []
    )
    status_note = (
        "Some of this entry could not be checked against a source. The gaps are listed below."
        if x.get("status") == "incomplete"
        else ""
    )
    regions = sorted({r for v in vs for r in v["regions"]})
    tabs = "".join(
        f'<button type="button" role="tab" data-tab="{e(v["key"])}">{e(v["label"])}</button>'
        for v in vs
    )
    picker = f"""
  <div class="region-bar" data-region-bar hidden>
    <label>Your region <select data-region-pick>
      <option value="EU">EU/EEA</option><option value="GB">UK</option><option value="US">US</option>
      <option value="CA">Canada</option><option value="AU">Australia</option><option value="other">Elsewhere</option>
    </select></label>
    {f'<div class="tabs" role="tablist" aria-label="Policies by region">{tabs}</div>' if len(vs) > 1 else ""}
    <p class="notice" data-region-missing hidden>We don't have {e(x["vendor"])}'s policy for your region yet,
    so this shows the policy for <span data-region-shown></span>. It may not apply to you.
    Know where it is? <a href="{REPO}/issues/new?title=Regional+policy:+{e(x["domain"])}">Tell us on GitHub</a>.</p>
  </div>"""
    body = f"""
<article class="wrap entry" data-entry data-covers="{e(" ".join(regions))}">
  <p class="crumbs"><a href="/kb/">Knowledge base</a></p>
  <header class="entry-head">
    <div>
      <h1>{e(x["name"])}</h1>
      <p class="lede">{e(x["vendor"])}</p>
      {about_html((about or {}).get(x["domain"]))}
      <p class="meta"><code>{e(x["domain"])}</code></p>
      <p class="meta">Policies in this entry: {e(", ".join(v["label"] for v in vs))}.
      Medals are earned separately for each region's policy. Home Assistant shows the one for the country set in
      its general settings.</p>
    </div>
  </header>
  {own_notice(x["domain"])}
  {picker}
  {f'<p class="notice">{e(status_note)}</p>' if status_note else ""}
  {no_policy_notice(x["domain"]) if x["domain"] in (no_policy or {}) else ""}
  {"".join(view_panel(x, v) for v in vs)}
  {f'<section><h2>Personal data involved</h2><ul class="tags">{cats}</ul></section>' if cats else ""}
  {own_decisions(x["domain"])}
  <p class="fine">Spotted something wrong? Review the policy for your region and mark the statement,
  or <a href="{REPO}/blob/main/kb/{e(x["domain"])}.yaml">edit it on GitHub</a>.</p>
</article>"""
    return page(
        x["name"],
        body,
        path=f"/kb/{x['domain']}/",
        description=f"What {x['vendor']} says happens to data from the {x['name']} Home Assistant integration.",
        scripts=("/app.js",),
    )


# The Worker holds the same limit (site/worker/index.js); a test compares them.
MAX_COMMENT = 5000
MAX_QUOTE = 2000


def quote_box(s: dict) -> str:
    """Asks for the policy's own words when an answer disputes the statement.

    Hidden until such an answer is picked (app.js). Optional: some disputes are about
    something that isn't there, so there is nothing to paste.
    """
    asks = {"no": "Paste the text that shows this"}
    if s.get("silent"):
        asks["no"] = "Paste the text where the page says so"
    elif s.get("answer") != "not_applicable":
        asks["missing"] = "Where did you look? (optional)"
    data = " ".join(f'data-ask-{k}="{e(v)}"' for k, v in asks.items())
    return f"""<label class="quote" {data} hidden><span></span>
    <textarea data-quote rows="4" maxlength="{MAX_QUOTE}"></textarea></label>"""


def review_options(s: dict) -> str:
    """The answers offered for one statement. Anything but "yes" disputes the entry."""
    if s.get("silent"):
        hint = '<p class="fine">We found nothing about this on the page. Is that right?</p>'
        options = (
            ("yes", "Yes, the page doesn't say"),
            ("no", "No, the page does say"),
        )
    elif s.get("answer") == "not_applicable":
        # Nothing on the page to find: it follows from the answers before it.
        hint = '<p class="fine">This follows from the answers about AI above. Is that right?</p>'
        options = (("yes", "Yes, that's right"), ("no", "No, it does apply"))
    else:
        hint = ""
        options = (
            ("yes", "This matches the source"),
            ("no", "The source says something different"),
            ("missing", "I can't find it on the page"),
        )
    sid = e(s["id"])
    labels = "\n    ".join(
        f'<label><input type="radio" name="s:{sid}" value="{value}" required> {e(text)}</label>'
        for value, text in options
    )
    return f"""{hint}
  <div class="opts">
    {labels}
  </div>"""


def review_group(v: dict, section: dict) -> str:
    """One group of questions on the review form: a fieldset for each statement."""
    items = []
    for q in section["questions"]:
        for s in q["statements"]:
            if s.get("answer") == "not_checked":
                items.append(
                    f'<p class="unchecked"><span class="what">{e(q["question"])}</span>{said_html(s)} '
                    '<span class="fine">Nothing to review here.</span></p>'
                )
                continue
            new_tab = ' target="_blank"'
            items.append(f"""<fieldset class="check" data-statement="{e(s["id"])}">
  <legend><span class="what">{e(q["question"])}</span>{said_html(s)}</legend>
  <div class="where">{source_html(v, s, "Open the source on", new_tab)}</div>
  {review_options(s)}
  {quote_box(s)}
</fieldset>""")
    if not items:
        return ""
    return f"""<h2 class="group">{e(section["group"])}</h2>
    {"".join(items)}"""


def review_page(x: dict, v: dict | None = None) -> str:
    v = v or x["_views"][0]
    others = [o for o in x["_views"] if o is not v]
    other_regions = (
        '<p class="fine">Other regions: '
        + ", ".join(
            f'<a href="{e(o["review_path"])}">{e(o["label"])}</a>' for o in others
        )
        + "</p>"
        if others
        else ""
    )
    items = "".join(review_group(v, g) for g in sections(v["data"]))
    count = len(v["statements"])
    minutes = "ten" if count > 15 else "five"
    body = f"""
<article class="wrap review">
  <p class="crumbs"><a href="/kb/{e(x["domain"])}/">{e(x["name"])}</a></p>
  <h1>Review {e(x["name"])}</h1>
  <p class="region-tag">Policy for {e(v["label"])}</p>
  {own_notice(x["domain"])}
  <p class="lede">Open each source and check that it says what we say it says. It takes about {minutes} minutes.
  You don't need to be a privacy expert. Review the policy for the region you live in: it's the one you can best
  judge, and each region's policy earns its own medal.</p>
  {other_regions}
  <form class="review-form" data-review data-domain="{e(v["key"])}" data-hash="{e(v["hash"])}" novalidate>
    {items or "<p>This entry has no statements to check yet.</p>"}
    <fieldset class="check">
      <legend><span class="what">Anything else</span>Optional: what's wrong or missing?</legend>
      <p class="fine" id="comment-help">Write as much as you need. Paste the source's own words where you can: it helps us check our reading against yours.</p>
      <textarea name="comment" rows="8" maxlength="{MAX_COMMENT}" aria-label="Comment" aria-describedby="comment-help comment-left"></textarea>
      <p class="fine" id="comment-left" aria-live="polite" data-left></p>
    </fieldset>
    <fieldset class="confirm">
      <legend>Confirm it's you</legend>
      <p>We'll email you a link. Your review counts once you click it.
      We use your address to send that one email, and never write it to our database. The email service's delivery log keeps it for 31 days. <a href="/privacy/">How we handle it</a>.</p>
      <label class="field"><span>Email address</span><input type="email" name="email" required autocomplete="email" maxlength="254"></label>
      <label class="tick"><input type="checkbox" name="not_author" required> <span>I didn't write this entry or the policy it describes.</span></label>
      <div class="cf-turnstile" data-sitekey="{e(TURNSTILE_SITEKEY)}" data-theme="light"></div>
    </fieldset>
    <p class="form-msg" role="status" aria-live="polite" data-msg></p>
    <button class="btn primary" type="submit">Send my review</button>
    <div class="progress" data-progress hidden>
      <span data-progress-text role="status"></span>
      <button class="btn small" type="button" data-next>Next unanswered</button>
    </div>
  </form>
  <p class="fine">Prefer GitHub? <a href="{REPO}/issues/new?template=kb_review.yml&amp;title=Review:+{e(v["key"])}">Review it on GitHub</a>
  (integration domain: <code>{e(v["key"])}</code>).
  A review from a GitHub account counts double.</p>
</article>"""
    return page(
        f"Review {x['name']}",
        body,
        path=v["review_path"],
        description=f"Check the {x['name']} entry against its sources.",
        scripts=("/app.js", "https://challenges.cloudflare.com/turnstile/v0/api.js"),
    )


def request_page() -> str:
    body = f"""
<article class="wrap prose request">
  <h1>Request an integration</h1>
  <p class="lede">Missing an integration you use? Ask for it. Requests add up, and the most requested are written first.</p>
  <form class="request-form" data-request novalidate>
    <label class="field"><span>Integration</span>
      <input type="text" name="integration" list="integration-list" required autocomplete="off" maxlength="80"
        placeholder="Start typing: LG ThinQ, Tibber, Miele…" aria-describedby="request-help">
      <datalist id="integration-list"></datalist>
    </label>
    <p class="fine" id="request-help">Pick it from the list. It includes Home Assistant's built-in integrations and
    custom integrations with at least a few dozen installs.</p>
    <div class="cf-turnstile" data-sitekey="{e(TURNSTILE_SITEKEY)}" data-theme="light"></div>
    <p class="form-msg" role="status" aria-live="polite" data-msg></p>
    <button class="btn primary" type="submit">Request it</button>
  </form>
  <p class="fine">No email, no account. We keep the integration's name and a count, and a one-way fingerprint of your
  network for 30 days so each household counts once. <a href="/privacy/#requests">Privacy notice</a>.
  Each requested integration gets a public issue on <a href="{REPO}/issues?q=label%3Akb-request">GitHub</a>, updated
  with its count.</p>

  <h2 id="most-requested">Most requested</h2>
  <div data-requests>
    <p class="fine">Loading the list…</p>
  </div>
  <p class="fine">Already on GitHub? You can also <a href="{REPO}/issues/new?template=kb_entry.yml">propose an entry</a>
  with the policy links filled in.</p>
</article>"""
    return page(
        "Request an integration",
        body,
        path="/request/",
        description="Ask for a Home Assistant integration to be added to the Privacy Data Map knowledge base.",
        scripts=("/app.js", "https://challenges.cloudflare.com/turnstile/v0/api.js"),
    )


def no_policy_banner(items: dict[str, dict]) -> str:
    if not items:
        return ""
    n = len(items)
    noun = "integration has" if n == 1 else "integrations have"
    return (
        f'<p class="banner"><strong>{n} {noun} no privacy policy we could find.</strong> '
        f'<a href="/no-policy/">See the list</a>. Run one of these services? '
        f'<a href="/no-policy/#submit">Send us the link</a>.</p>'
    )


def no_policy_notice(domain: str) -> str:
    return (
        '<div class="banner"><p><strong>No privacy policy found.</strong> We couldn\'t find a published privacy '
        "policy for this service, so we can't say what happens to your data. "
        '<a href="/no-policy/">Where we looked</a>.</p>'
        f'<p>Run this service? <a class="btn primary" href="/no-policy/?domain={e(domain)}#submit">'
        "Send us your privacy policy link</a></p></div>"
    )


def load_no_policy() -> dict[str, dict]:
    path = KB / "_no-policy.yaml"
    return yaml.safe_load(path.read_text()) or {} if path.exists() else {}


def no_policy_page(items: dict[str, dict]) -> str:
    rows = "".join(
        f"""<tr><th scope="row">{e(v["name"])}<span class="dom">{e(d)}</span></th><td>{e(v["vendor"])}{f'<p class="fine">{e(v["note"])}</p>' if v.get("note") else ""}</td>
<td>{e(v["checked"])}</td><td><ul class="looked">{"".join(f"<li>{e(host(u))}{e(u.split(host(u), 1)[-1])}</li>" for u in v.get("looked_at", []))}</ul></td></tr>"""
        for d, v in sorted(items.items(), key=lambda kv: kv[1]["name"].lower())
    )
    options = "".join(
        f'<option value="{e(d)}">{e(v["name"])}</option>'
        for d, v in sorted(items.items(), key=lambda kv: kv[1]["name"].lower())
    )
    body = f"""
<article class="wrap prose no-policy">
  <h1>No privacy policy found</h1>
  <p class="lede">These integrations send data to a service that, as far as we could find, publishes no privacy policy.
  Without one, we can't say what happens to your data.</p>
  <p>This isn't an accusation. Many are small community projects. It means only that we looked and couldn't find
  a policy, and the knowledge base shows these integrations as incomplete until we can.</p>
  <div class="table-scroll">
  <table class="register">
    <thead><tr><th scope="col">Integration</th><th scope="col">Service</th><th scope="col">Last checked</th><th scope="col">Where we looked</th></tr></thead>
    <tbody>{rows or '<tr><td colspan="4">None at the moment.</td></tr>'}</tbody>
  </table>
  </div>

  <h2 id="submit">Run one of these services? Send us the link</h2>
  <p>If your service has a privacy policy, or you've just published one, send us the link. We read it, write the
  knowledge-base entry from it and take the integration off this list. Anyone can send a link; we check the page
  ourselves before changing anything.</p>
  <p>Haven't written one yet? <a href="/policy-guide/">Our guide</a> covers what to say and has a template to copy.</p>
  <form class="request-form" data-policy novalidate>
    <label class="field"><span>Integration</span>
      <select name="domain" required><option value="">Choose…</option>{options}</select></label>
    <label class="field"><span>Link to the privacy policy</span>
      <input type="url" name="url" required maxlength="300" placeholder="https://…" autocomplete="off"></label>
    <div class="cf-turnstile" data-sitekey="{e(TURNSTILE_SITEKEY)}" data-theme="light"></div>
    <p class="form-msg" role="status" aria-live="polite" data-msg></p>
    <button class="btn primary" type="submit">Send the link</button>
  </form>
  <p class="fine">No email or account needed. We keep the link you send and, for 30 days, a one-way fingerprint of
  your network to stop floods of submissions. The link is posted in a public issue on
  <a href="{REPO}/issues?q=label%3Apolicy-submission">GitHub</a> so the change can be tracked.
  <a href="/privacy/#policy-links">Privacy notice</a>.</p>
</article>"""
    return page(
        "No privacy policy found",
        body,
        path="/no-policy/",
        description="Home Assistant integrations whose services publish no privacy policy we could find.",
        scripts=("/app.js", "https://challenges.cloudflare.com/turnstile/v0/api.js"),
    )


def simple(title: str, inner: str, path: str, description: str) -> str:
    return page(
        title,
        f'<article class="wrap prose">{inner}</article>',
        path=path,
        description=description,
        scripts=("/app.js",),
    )


def questions_html() -> str:
    """The fixed questions, by group."""
    groups: dict[str, list[str]] = {}
    for q in QUESTIONS:
        groups.setdefault(q["group"], []).append(q["question"])
    return "".join(
        f"<li><h3>{e(g)}</h3><ul>{''.join(f'<li>{e(q)}</li>' for q in qs)}</ul></li>"
        for g, qs in groups.items()
    )


REVIEWS = f"""
<h1>How reviews work</h1>
<p class="lede">Anyone can review an entry. Each review checks every statement against the page it came from.</p>
<h2>What a review is</h2>
<ol class="steps compact">
  <li><h3>Pick an entry</h3><p>Ideally one for an integration you use.</p></li>
  <li><h3>Open each source</h3><p>For every statement, say whether it matches the source, the source says something different, or you can't find it. Where we say "Not stated", say whether the page really is silent.</p></li>
  <li><h3>Confirm</h3><p>Click the link we email you, or review on GitHub instead.</p></li>
</ol>
<p>At home with GitHub? You can also <a href="https://github.com/molehome/ha-privacy-data-map/blob/main/reviews/README.md">send your review
as a pull request</a>, with the help of an AI tool. You still confirm every answer yourself.</p>
<h2 id="questions">The same {len(QUESTIONS)} questions for every policy</h2>
<p>We ask every privacy policy the same questions, so that you can compare companies and nothing is left out because a page
doesn't mention it.</p>
<ul class="questions">{questions_html()}</ul>
<p>AI reads the policy twice. The second reading doesn't see the first one's answers. Where the two differ, we go back to the policy and settle it.
Then people check the answers.</p>
<table class="medal-table">
  <thead><tr><th scope="col">Answer</th><th scope="col">What it means</th></tr></thead>
  <tbody>
    <tr><td>Yes, No, Only in some cases</td><td>The policy says so. The line after it says what, in our own words.</td></tr>
    <tr><td>Not stated</td><td>We read the whole policy and it doesn't say. It doesn't mean you lack a right: the law where you live may give it to you anyway.</td></tr>
    <tr><td>Couldn't check</td><td>The page couldn't be read. You aren't asked to review it.</td></tr>
    <tr><td>Doesn't apply</td><td>There is nothing to opt out of, because the policy rules out all use of AI.</td></tr>
    <tr><td>Not yet asked</td><td>We wrote the entry before these questions, and haven't gone back to it yet.</td></tr>
  </tbody>
</table>
<p>Where we can, a source link opens the policy at the right passage and says which section it is in. Some browsers open the top of the page
instead: look for the section by name.</p>
<h2 id="medals">Medals</h2>
<table class="medal-table">
  <thead><tr><th scope="col">Medal</th><th scope="col">Points from people</th><th scope="col">What it means</th></tr></thead>
  <tbody>
    <tr><td><span class="medal medal-bronze">Bronze</span></td><td>0</td><td>Checked by AI. Two separate readings of the company's own policy, with the differences settled. No person has reviewed it yet.</td></tr>
    <tr><td><span class="medal medal-silver">Silver</span></td><td>1 to 4</td><td>At least one person also confirmed every statement.</td></tr>
    <tr><td><span class="medal medal-gold">Gold</span></td><td>5 or more</td><td>Several people confirmed it. Needs reviews from at least three different networks, or one from GitHub.</td></tr>
    <tr><td><span class="medal medal-none">No medal yet</span></td><td>0</td><td>We couldn't read the policy, or haven't read it twice. Our own policy starts here too: we don't give ourselves a medal.</td></tr>
    <tr><td><span class="medal medal-disputed">Disputed</span></td><td>-</td><td>Someone found a statement the source doesn't support. The medal returns once it is fixed.</td></tr>
  </tbody>
</table>
<p><strong>A medal isn't a guarantee.</strong> It says how much checking there was, not that an entry is right, up to date or complete, or that a
company does what its policy says. AI and people both make mistakes. It isn't a rating of the company either, and it isn't legal advice.
If something matters to you, read the policy: every statement links to it.</p>
<h2 id="bronze">What Bronze takes</h2>
<ol>
  <li><strong>The company's own policy, all of it,</strong> for one region. Each region's policy is read by itself.</li>
  <li><strong>Two separate readings</strong> of the same {len(QUESTIONS)} questions. The second reader doesn't see the first one's answers. If it does, even by accident, we start again.</li>
  <li><strong>The place in the policy</strong> for every answer that says something.</li>
  <li><strong>Every difference settled from the policy itself.</strong> Neither reader is right by default.</li>
  <li><strong>At least 7 of the 13 yes-or-no questions answered.</strong> A page we couldn't read, or that isn't really a privacy policy, doesn't get there.</li>
  <li><strong>A public record</strong> of when it was done, and how often the two readings agreed. Each entry shows it. If the entry changes, it needs two new readings.</li>
</ol>
<p>We may use the same AI for both readings, in separate sessions. Two readings by one AI can share a mistake, which is why people's reviews come on top.
<a href="{REPO}/blob/main/docs/AI-REVIEW.md">The full standard</a> and <a href="{REPO}/blob/main/kb/readings.json">the record</a> are public.</p>
<h2>Points and people</h2>
<p>A review confirmed by email is worth 1 point. A review from a GitHub account is worth 2. AI never earns points, and neither do
reviews by an entry's own author.</p>
<h2 id="when-medals-change">When medals change</h2>
<p><strong>On this site</strong>, within about a minute of a review counting.</p>
<p><strong>In Home Assistant</strong>, the panel's medals are copied into the integration every two weeks, and only when
an entry's medal has changed. They appear after you update Privacy Data Map in Marketplace and restart. Out of the
box, the integration never contacts this site.</p>
<h2 id="live-medals">Live medal updates (optional, off by default)</h2>
<p>If you want medals sooner, you can turn on <strong>live medal updates</strong> in Privacy Data Map's options in
Home Assistant. <strong>It happens only if you choose it.</strong></p>
<ul>
  <li><strong>What it does:</strong> once a day, at a random time, it downloads one file of medal levels from this site. From
  version 0.2.0 you can choose how often, from daily to every 30 days.</li>
  <li><strong>What it sends:</strong> a plain request for that file. No identifier, no version, and nothing about your
  home or which integrations you use: everyone downloads the same file. Like any web request, it reaches our host,
  Cloudflare, from your IP address. We don't log these requests. See the <a href="/privacy/#live-medals">privacy notice</a>.</li>
  <li><strong>What it can change:</strong> medal levels only. The file is signed, and the integration ignores anything
  not signed by this project. What the map says about data flows still changes only with releases.</li>
  <li><strong>Where you'll see it:</strong> while it's on, Privacy Data Map lists itself in your record of processing as a
  cloud connection, and Home Assistant shows the usual "new data leaving your home" notice when you turn it on.</li>
  <li><strong>Turning it off:</strong> switch it off in the options. Downloads stop at once and the medals bundled with
  your release apply again.</li>
</ul>
<h2>Keeping it fair</h2>
<ul>
  <li>One review per person per entry.</li>
  <li>Nobody reviews their own work. You confirm that you didn't write the entry or the policy it describes, and on GitHub we refuse the author's account.</li>
  <li>That includes us. <a href="/review/{OWN_DOMAIN}/">Our own policy</a> is reviewed like any other, its maintainer's GitHub account is refused, and
  <a href="/kb/{OWN_DOMAIN}/#turned-down">if we turn down a dispute about it, we publish why</a>.</li>
  <li>A review only counts if every statement is answered.</li>
  <li>When an entry changes, for example because the company updated its policy, its reviews start again, and it needs two new readings for Bronze. Reviews of old wording don't vouch for new wording.
  There is one exception. When we added the fixed questions, we carried medals across once, so that nobody's work was lost. Those say
  "Reviewed before the new questions" until someone reviews the entry again. If you review it again yourself, your new review replaces your old one.</li>
  <li>Only one review of an entry counts from each household or office network. Others wait for a person to look at them.</li>
  <li>Reviews sent within a minute, or without opening any source, also wait for a person.</li>
  <li>Bursts of reviews from one connection are held too.</li>
  <li>If you say something is wrong, we compare it with the company's policy and a person decides. If you're right, the entry is corrected and your review counts for the new wording. It helps to paste the text you read.</li>
  <li>Up to five disputes a day count from one reviewer or network. Any more wait for a person.</li>
  <li>To stop the form being used to spam people, one address can have at most three unclicked confirmation links in a day,
  and one network can send at most 20 reviews by email in a day.</li>
</ul>
<h2>Review on GitHub</h2>
<p>If you have a GitHub account, <a href="{REPO}/issues/new?template=kb_review.yml">open a review there</a>. It counts double.
It's recorded automatically within a minute or two, and the result is posted on your issue.
Accounts need to be at least 30 days old. Closing your issue as "not planned" withdraws the review.
Editing a closed issue changes nothing: reopen it first.</p>
"""

CREDITS = f"""
<h1>Credits</h1>
<ul>
  <li>Typefaces: <a href="https://github.com/schibsted/schibsted-grotesk">Schibsted Grotesk</a> and
  <a href="https://www.brailleinstitute.org/freefont/">Atkinson Hyperlegible Next</a> by the Braille Institute,
  both under the SIL Open Font License, served from this site.</li>
  <li>Disposable email domain list: <a href="https://github.com/ivolo/disposable-email-domains">ivolo/disposable-email-domains</a> (MIT).</li>
  <li>Bot protection: Cloudflare Turnstile, on the review, request and policy link forms only.</li>
  <li>Integration list and install counts: <a href="https://analytics.home-assistant.io/">Home Assistant analytics</a>
  (opt-in installs) and Home Assistant's own integration manifests.</li>
  <li>Knowledge base: contributors to <a href="{REPO}">ha-privacy-data-map</a>, under CC BY 4.0.</li>
</ul>
"""


def policy_guide() -> str:
    return (SRC / "policy-guide.html").read_text().replace("REPO/", f"{REPO}/")


def privacy() -> str:
    return (SRC / "privacy.html").read_text()


SECURITY_TXT = f"""Contact: {REPO}/security/advisories/new
Expires: {date(date.today().year + 1, 12, 31).isoformat()}T00:00:00.000Z
Preferred-Languages: en
Canonical: {SITE_URL}/.well-known/security.txt
Policy: {REPO}/security/policy
"""

FAVICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">
<path fill="#1576B0" fill-rule="evenodd" d="M73 72 140 145.9V240A8 8 0 0 1 132 248H14A8 8 0 0 1 6 240V145.9ZM53 248V186A20 20 0 0 1 93 186V248Z"/>
<g fill="#E39A1C"><circle cx="150" cy="214" r="13"/><circle cx="200.5" cy="187.8" r="13"/><circle cx="212.9" cy="144.3" r="13"/>
<path fill-rule="evenodd" d="M212 129.5 178 60.9A38 38 0 1 1 246 60.9ZM212 29A15 15 0 1 0 212 59 15 15 0 1 0 212 29Z"/></g></svg>"""


def write(rel: str, content: str) -> None:
    path = DIST / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


def main() -> None:
    entries = load()
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)
    shutil.copytree(SRC / "fonts", DIST / "fonts")
    shutil.copytree(SRC / "img", DIST / "img")
    for name in (
        "styles.css",
        "app.js",
        "_headers",
        "_redirects",
        "favicon.ico",
        "apple-touch-icon.png",
    ):
        shutil.copy(SRC / name, DIST / name)
    write("favicon.svg", FAVICON)
    write(
        "robots.txt",
        f"User-agent: *\nAllow: /\nDisallow: /review/\nSitemap: {SITE_URL}/sitemap.xml\n",
    )
    write(".well-known/security.txt", SECURITY_TXT)
    no_policy = load_no_policy()
    about = load_about()
    installs = json.loads((SITE / "data" / "integrations.json").read_text())
    write("index.html", home(entries))
    write("kb/index.html", kb_index(entries, no_policy, installs))
    for x in entries:
        write(f"kb/{x['domain']}/index.html", entry_page(x, no_policy, about))
        for v in x["_views"]:
            write(v["review_path"].lstrip("/") + "index.html", review_page(x, v))
    write("request/index.html", request_page())
    write("no-policy/index.html", no_policy_page(no_policy))
    write(
        "reviews/index.html",
        simple(
            "How reviews work",
            REVIEWS,
            "/reviews/",
            "How anyone can review a knowledge-base entry, and how medals are earned.",
        ),
    )
    write(
        "credits/index.html",
        simple(
            "Credits",
            CREDITS,
            "/credits/",
            "Typefaces, data and services this site uses.",
        ),
    )
    write(
        "policy-guide/index.html",
        simple(
            "How to write a great privacy policy for an integration",
            policy_guide(),
            "/policy-guide/",
            "What to put in a privacy policy for a Home Assistant integration, with a template to copy. Advice, not legal advice.",
        ),
    )
    write(
        "privacy/index.html",
        simple(
            "Privacy notice",
            privacy(),
            "/privacy/",
            "What this site collects, why, and how long it keeps it.",
        ),
    )
    write(
        "review/sent/index.html",
        simple(
            "Check your email",
            '<h1>Check your email</h1><p class="lede">We\'ve sent you a link. Your review counts once you click it. The link works for 30 minutes.</p><p>Nothing arrived? Check spam, or <a href="/kb/">start again</a>.</p>',
            "/review/sent/",
            "Confirm your review from your email.",
        ),
    )
    write(
        "review/confirmed/index.html",
        simple(
            "Review confirmed",
            '<h1>Thank you. Your review counts.</h1><p class="lede">It now counts towards the entry\'s medal.</p><p>The medal on this site updates within a minute. Home Assistant picks up medal changes every two weeks, or within a day if you turned on live medal updates. <a href="/reviews/#when-medals-change">How updates work</a>.</p><p><a class="btn" href="/kb/">Review another entry</a></p>',
            "/review/confirmed/",
            "Your review has been confirmed.",
        ),
    )
    write(
        "review/expired/index.html",
        simple(
            "Link expired",
            '<h1>That link has expired or was already used.</h1><p class="lede">Links work once, for 30 minutes. Please send the review again.</p><p><a class="btn" href="/kb/">Back to the knowledge base</a></p>',
            "/review/expired/",
            "This confirmation link has expired.",
        ),
    )
    write(
        "404.html",
        simple(
            "Not found",
            '<h1>That page isn\'t here.</h1><p class="lede">It may have moved. The <a href="/kb/">knowledge base</a> lists every entry.</p>',
            "/404",
            "Page not found.",
        ),
    )
    urls = [
        "/",
        "/kb/",
        "/request/",
        "/no-policy/",
        "/policy-guide/",
        "/reviews/",
        "/privacy/",
        "/credits/",
    ] + [f"/kb/{x['domain']}/" for x in entries]
    write(
        "sitemap.xml",
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + "".join(f"<url><loc>{SITE_URL}{u}</loc></url>" for u in urls)
        + "</urlset>\n",
    )
    # Data the Worker needs to validate reviews and work out medals.
    write(
        "data/kb.json",
        json.dumps(
            {
                v["key"]: {
                    "name": x["name"]
                    + ("" if v["key"] == x["domain"] else f" ({v['label']})"),
                    "hash": v["hash"],
                    "statements": [st["id"] for st in v["statements"]],
                    "author": x.get("checked_by", ""),
                    "settled": bool(v["settled"]),
                }
                for x in entries
                for v in x["_views"]
            },
            separators=(",", ":"),
        ),
    )
    for name in ("disposable-domains.txt", "integrations.json"):
        shutil.copy(SITE / "data" / name, DIST / "data" / name)
    write("data/no-policy.json", json.dumps(sorted(no_policy)))
    print(f"Built {len(entries)} entries into {DIST.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
