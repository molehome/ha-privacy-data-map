"""Bundled knowledge base: what each vendor says happens to the data.

The file is built from kb/*.yaml by scripts/build_kb.py and shipped with the
integration. It is read from disk once. Medal levels can be overlaid by the
opt-in live medal updates (live_medals.py); entries themselves never are.
"""

from __future__ import annotations

from collections.abc import Mapping
import contextlib
from datetime import date
import json
import logging
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

KB_FILE = Path(__file__).parent / "kb.json"
DATA_KB = "privacy_data_map_kb"
OVERDUE_DAYS = 365
# Links the panel shows. The integration contacts this site only if the user
# turns on live medal updates (off by default; see live_medals.py).
SITE = "https://privacydatamap.org"
PEOPLE_MEDALS = ("gold", "silver", "disputed")
# Regions an entry can carry its own policy for. EU covers the EU and EEA.
REGIONS = ("EU", "GB", "US", "CA", "AU")
EEA = frozenset(
    [
        "AT",
        "BE",
        "BG",
        "HR",
        "CY",
        "CZ",
        "DK",
        "EE",
        "FI",
        "FR",
        "DE",
        "GR",
        "HU",
        "IE",
        "IT",
        "LV",
        "LT",
        "LU",
        "MT",
        "NL",
        "PL",
        "PT",
        "RO",
        "SK",
        "SI",
        "ES",
        "SE",
        "IS",
        "LI",
        "NO",
    ]
)
REGION_NAMES = {
    "EU": "the EU/EEA",
    "GB": "the UK",
    "US": "the US",
    "CA": "Canada",
    "AU": "Australia",
    "global": "worldwide",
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


def region_for_country(country: str | None) -> str | None:
    """Map Home Assistant's configured country (ISO 3166 alpha-2) to a KB region.

    Read from the local configuration only; nothing is looked up online.
    """
    code = (country or "").upper()
    if code in EEA:
        return "EU"
    if code in ("GB", "US", "CA", "AU"):
        return code
    return None


def merge_region(entry: dict[str, Any], block: dict[str, Any]) -> dict[str, Any]:
    """A regional block over the main block.

    It inherits fields it doesn't set only when the main block is a worldwide
    policy; otherwise another region's statements would be shown as this one's.
    """
    base = dict(entry)
    # Each region's policy is read by itself.
    base.pop("settled", None)
    if "settled" in block:
        base["settled"] = block["settled"]
    if "global" not in (entry.get("scope") or []):
        for key in REGIONAL_FIELDS:
            base.pop(key, None)
    return {**base, **{k: block[k] for k in REGIONAL_FIELDS if k in block}}


def resolve(
    entry: dict[str, Any], region: str | None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The entry as it applies in ``region``, and what was shown and why."""
    scope = [s for s in entry.get("scope") or ["global"] if isinstance(s, str)]
    blocks = entry.get("by_region") if isinstance(entry.get("by_region"), dict) else {}
    available = sorted(set(scope) | set(blocks))
    if region and isinstance(blocks.get(region), dict):
        merged = merge_region(entry, blocks[region])
        return merged, {
            "user_region": region,
            "shown": [region],
            "covered": True,
            "available": available,
        }
    covered = "global" in scope or (region is not None and region in scope)
    return entry, {
        "user_region": region,
        "shown": scope,
        "covered": covered,
        "available": available,
    }


def _read() -> dict[str, dict[str, Any]]:
    try:
        raw = json.loads(KB_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        _LOGGER.warning("Knowledge base could not be read: %s", err)
        return {}
    entries = raw.get("entries")
    if not isinstance(entries, dict):
        return {}
    medals = raw.get("medals") if isinstance(raw.get("medals"), dict) else {}
    as_of = medals.get("as_of")
    for key, medal in (medals.get("entries") or {}).items():
        if not isinstance(medal, dict):
            continue
        # "domain" is the main block's medal; "domain@us" is the US block's own medal.
        domain, _, region = str(key).partition("@")
        if domain not in entries:
            continue
        if region:
            regional = dict(entries[domain].get("_medal_regions") or {})
            regional[region.upper()] = {**medal, "as_of": as_of}
            entries[domain] = {**entries[domain], "_medal_regions": regional}
        else:
            entries[domain] = {**entries[domain], "_medal": {**medal, "as_of": as_of}}
    return entries


def medal_key(entry: dict[str, Any], region: str | None) -> str:
    """Key of the medal that applies: the region's own block if it has one."""
    domain = str(entry.get("domain") or "")
    blocks = entry.get("by_region") if isinstance(entry.get("by_region"), dict) else {}
    return f"{domain}@{region.lower()}" if region and region in blocks else domain


async def async_get_kb(hass: HomeAssistant) -> dict[str, dict[str, Any]]:
    """Return the knowledge base, reading it once per run."""
    if (cached := hass.data.get(DATA_KB)) is not None:
        return cached
    entries = await hass.async_add_executor_job(_read)
    hass.data[DATA_KB] = entries
    return entries


def _safe_url(value: Any) -> str | None:
    return value if isinstance(value, str) and value.startswith("https://") else None


def _statement(entry: dict[str, Any], key: str) -> dict[str, Any] | None:
    item = entry.get(key)
    if not isinstance(item, dict) or not item.get("statement"):
        return None
    return {
        "statement": str(item["statement"]),
        "source": _safe_url(item.get("source")),
    }


def _answers(entry: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """What the policy says to the fixed questions. One that is missing wasn't asked yet.

    What the data is for is left out: the panel links to the whole entry.
    """
    answers = entry.get("answers")
    if not isinstance(answers, dict):
        # The older field asked one of them.
        training = _statement(entry, "training")
        return {"ai_training": {"answer": None, **training}} if training else {}
    return {
        key: {"answer": answers[key].get("answer"), **said}
        for key in answers
        if key != "purposes" and (said := _statement(answers, key))
    }


def effective_medal(
    entry: dict[str, Any],
    live: dict[str, Any] | None = None,
    region: str | None = None,
) -> tuple[str, str | None, str]:
    """Medal level, its date and where it came from (release or live).

    Silver, Gold and Disputed come from people's reviews. Without one, an entry whose
    two AI readings were settled is Bronze: that is in the entry, never in a download.

    Live medals (only when the user turned them on) win when they are at least
    as new as the snapshot bundled with the release.
    """
    key = medal_key(entry, region)
    if "@" in key:
        bundled = (entry.get("_medal_regions") or {}).get(str(region)) or {}
    else:
        bundled = entry.get("_medal") or {}
    medal, as_of, source = bundled.get("medal"), bundled.get("as_of"), "release"
    if live and str(live.get("as_of") or "")[:10] >= str(as_of or ""):
        medal = (live.get("entries", {}).get(key) or {}).get("medal")
        if medal == "bronze":
            # A file from before 30 December 2026, when one person's review was Bronze. That is Silver now.
            # Newer files never say Bronze: it isn't given by people.
            medal = "silver"
        as_of, source = str(live["as_of"])[:10], "live"
    if medal in PEOPLE_MEDALS:
        return medal, as_of, source
    return ("bronze" if entry.get("settled") else "none"), as_of, source


def summarise(
    entry: dict[str, Any],
    today: date | None = None,
    live: dict[str, Any] | None = None,
    region: str | None = None,
    country_set: bool = False,
) -> dict[str, Any]:
    """The subset of an entry the panel shows, for the user's region.

    ``country_set`` says whether Home Assistant has a country at all, so the panel
    can tell "set your country" apart from "your country isn't covered".
    """
    today = today or date.today()
    entry, region_info = resolve(entry, region)
    checked = entry.get("last_checked")
    overdue = True
    with contextlib.suppress(TypeError, ValueError):
        overdue = (today - date.fromisoformat(checked)).days > OVERDUE_DAYS
    medal, medal_as_of, medal_source = effective_medal(entry, live, region)
    domain = entry.get("domain")
    policies = entry.get("policies") or []
    first_policy = policies[0] if policies else {}
    return {
        "vendor": entry.get("vendor"),
        # This project's own entry: the panel says who wrote the policy.
        "own": domain == DOMAIN,
        "status": entry.get("status"),
        "medal": medal,
        "medal_as_of": medal_as_of,
        "medal_source": medal_source,
        "entry_url": f"{SITE}/kb/{domain}/" if domain else None,
        "review_url": (
            f"{SITE}/review/{domain}/"
            + (
                f"{region.lower()}/"
                if "@" in medal_key(entry, region) and region
                else ""
            )
            if domain
            else None
        ),
        "reviewed_by": entry.get("reviewed_by"),
        "last_checked": checked,
        "overdue": overdue,
        "policy": {
            "title": first_policy.get("title"),
            "url": _safe_url(first_policy.get("url")),
            "version": first_policy.get("version"),
        },
        "controllers": [
            {"name": c.get("name"), "country": c.get("country"), "role": c.get("role")}
            for c in entry.get("controllers") or []
        ],
        "regions": _statement(entry, "regions"),
        "transfers": _statement(entry, "transfers"),
        "recipients": _statement(entry, "recipients"),
        "training": _statement(entry, "training")
        or _statement(entry.get("answers") or {}, "ai_training"),
        "answers": _answers(entry),
        "retention": [
            {"data": r.get("data"), "period": r.get("period")}
            for r in entry.get("retention") or []
        ],
        "gaps": list(entry.get("gaps") or []),
        "region": {
            **region_info,
            "country_set": country_set,
            "shown_label": ", ".join(
                REGION_NAMES.get(r, r) for r in region_info["shown"]
            ),
        },
    }


# Where the data goes is up to the user, or there is no policy to read, so these get no entry. The panel says so,
# and still shows what the setup gives away. The same list as docs/kb-no-vendor.yaml: a test checks.
YOUR_SETUP = frozenset(
    {
        "afvalbeheer",
        "afvalwijzer",
        "ai_automation_suggester",
        "caldav",
        "cert_expiry",
        "epex_spot",
        "extended_openai_conversation",
        "f1_sensor",
        "feedreader",
        "html5",
        "imap",
        "ios",
        "llmvision",
        "mobile_app",
        "nextcloud",
        "opower",
        "radio_browser",
        "remote_calendar",
        "scrape",
        "uptime_kuma",
        "webdav",
    }
)

# The same kind of rule as an entry's `connection_override`, for integrations that have no entry.
SETUP_RULES: dict[str, dict[str, Any]] = {
    "mobile_app": {
        "connection_override": {
            "cloud_when_entry_has": "app_data.push_url",
            "entities_stay": True,
            "note": "Notifications to at least one phone can go through Google's push service, and on "
            "to Apple's for an iPhone. Location and sensor readings come straight to your Home "
            "Assistant, or through Home Assistant Cloud if you use it.",
        }
    }
}


def connection_override(
    entry: dict[str, Any], config_entries: list[ConfigEntry]
) -> str | None:
    """Return a note if a config entry is set up to use the vendor's cloud."""
    override = entry.get("connection_override")
    if not isinstance(override, dict):
        return None
    match = override.get("cloud_when_entry_data") or {}
    has = override.get("cloud_when_entry_has")
    if not match and not has:
        return None
    for config_entry in config_entries:
        if config_entry.disabled_by is not None:
            continue
        data = {**config_entry.data, **config_entry.options}
        if all(data.get(key) == value for key, value in match.items()) and (
            not has or _holds(data, str(has))
        ):
            return str(override.get("note") or "Set up to use the vendor's cloud")
    return None


def _holds(data: Any, path: str) -> bool:
    """Whether a dotted path leads to a value that isn't empty."""
    for key in path.split("."):
        if not isinstance(data, Mapping):
            return False
        data = data.get(key)
    return bool(data)


def entities_stay(entry: dict[str, Any]) -> bool:
    """Whether the vendor's cloud never gets what the integration's entities hold."""
    override = entry.get("connection_override")
    return isinstance(override, dict) and override.get("entities_stay") is True
