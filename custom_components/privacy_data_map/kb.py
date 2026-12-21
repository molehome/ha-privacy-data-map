"""Bundled knowledge base: what each vendor says happens to the data.

The file is built from kb/*.yaml by scripts/build_kb.py and shipped with the
integration. It is read from disk once. Medal levels can be overlaid by the
opt-in live medal updates (live_medals.py); entries themselves never are.
"""

from __future__ import annotations

import contextlib
from datetime import date
import json
import logging
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

KB_FILE = Path(__file__).parent / "kb.json"
DATA_KB = "privacy_data_map_kb"
OVERDUE_DAYS = 365
# Links the panel shows. The integration contacts this site only if the user
# turns on live medal updates (off by default; see live_medals.py).
SITE = "https://privacydatamap.org"
MEDALS = ("gold", "silver", "bronze", "disputed")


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
    for domain, medal in (medals.get("entries") or {}).items():
        if domain in entries and isinstance(medal, dict):
            entries[domain] = {**entries[domain], "_medal": {**medal, "as_of": as_of}}
    return entries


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


def effective_medal(
    entry: dict[str, Any], live: dict[str, Any] | None = None
) -> tuple[str, str | None, str]:
    """Medal level, its date and where it came from (release or live).

    Live medals (only when the user turned them on) win when they are at least
    as new as the snapshot bundled with the release.
    """
    bundled = entry.get("_medal") or {}
    medal, as_of, source = bundled.get("medal"), bundled.get("as_of"), "release"
    if live and str(live.get("as_of") or "")[:10] >= str(as_of or ""):
        medal = (live.get("entries", {}).get(entry.get("domain")) or {}).get("medal")
        as_of, source = str(live["as_of"])[:10], "live"
    return (medal if medal in MEDALS else "none"), as_of, source


def summarise(
    entry: dict[str, Any],
    today: date | None = None,
    live: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The subset of an entry the panel shows."""
    today = today or date.today()
    checked = entry.get("last_checked")
    overdue = True
    with contextlib.suppress(TypeError, ValueError):
        overdue = (today - date.fromisoformat(checked)).days > OVERDUE_DAYS
    medal, medal_as_of, medal_source = effective_medal(entry, live)
    domain = entry.get("domain")
    policies = entry.get("policies") or []
    first_policy = policies[0] if policies else {}
    return {
        "vendor": entry.get("vendor"),
        "status": entry.get("status"),
        "medal": medal,
        "medal_as_of": medal_as_of,
        "medal_source": medal_source,
        "entry_url": f"{SITE}/kb/{domain}/" if domain else None,
        "review_url": f"{SITE}/review/{domain}/" if domain else None,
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
        "training": _statement(entry, "training"),
        "retention": [
            {"data": r.get("data"), "period": r.get("period")}
            for r in entry.get("retention") or []
        ],
        "gaps": list(entry.get("gaps") or []),
    }


def connection_override(
    entry: dict[str, Any], config_entries: list[ConfigEntry]
) -> str | None:
    """Return a note if a config entry is set up to use the vendor's cloud."""
    override = entry.get("connection_override")
    if not isinstance(override, dict):
        return None
    match = override.get("cloud_when_entry_data") or {}
    if not match:
        return None
    for config_entry in config_entries:
        data = {**config_entry.data, **config_entry.options}
        if all(data.get(key) == value for key, value in match.items()):
            return str(override.get("note") or "Set up to use the vendor's cloud")
    return None
