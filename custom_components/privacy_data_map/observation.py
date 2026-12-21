"""Learn what Home Assistant normally looks up, and which integration asked.

Runs only while the user has added a DNS server. Stored per hostname: the first
and last day seen, the probable integration and the evidence for it. No times of
day, counts or raw log are stored, no entity carries a hostname, and nothing is
sent anywhere. See docs/DNS-INTEGRATION.md.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
import re
from typing import Any, TypedDict
from urllib.parse import urlsplit

from homeassistant.components import network
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    SOURCE_IGNORE,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.loader import (
    Integration,
    async_get_integration,
    async_get_integrations,
)
from homeassistant.util import dt as dt_util

from .code_search import CodeLocation, search
from .const import (
    CONF_DNS_ADDRESSES,
    CONF_DNS_DETECTED,
    CONF_DNS_HISTORY,
    CONF_DNS_TOKEN,
    CONF_DNS_URL,
    CONF_DNS_VERIFY_SSL,
    CONNECTION_LOCAL,
    DNS_LEARNING_DAYS,
    DNS_READ_INTERVAL,
    DNS_STORAGE_KEY,
    DOMAIN,
    ISSUE_DNS_ADDRESS,
)
from .dns_source import DnsSourceError, HostSeen, ReadResult, TelltaleSource
from .endpoints import (
    HOME_ASSISTANT,
    STEP_CODE,
    STEP_DOMAIN,
    STEP_HOME_ASSISTANT,
    STEP_MATCHED,
    STEP_NONE,
    STEP_SETTINGS,
    STEP_TIMING,
    Attribution,
    Matcher,
    hosts_in,
)

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
SAVE_DELAY = 60
FIRST_READ_DELAY = 60
# Read a little of the previous window again, for lookups logged late.
OVERLAP = timedelta(minutes=5)
# TelltaleDNS keeps 30 days by default.
MAX_CATCH_UP = timedelta(days=30)
# Wait this long for a cluster node that doesn't answer before moving on.
NODE_PATIENCE = timedelta(days=1)
# A day counts towards learning once this many minutes of it were read.
MINUTES_FOR_A_DAY = 12 * 60
TIMING_WINDOW = timedelta(minutes=10)
TIMING_KEEP = timedelta(hours=26)
# Beyond this many names under one domain, keep one line for the rest.
MAX_HOSTS_PER_GROUP = 25
MAX_HOSTS = 3000

CONFIDENCE_OWN = "home_assistant"
CONFIDENCE_MATCHED = "matched"
CONFIDENCE_ONE_OF = "one_of"
CONFIDENCE_LIKELY = "likely"
CONFIDENCE_POSSIBLY = "possibly"
CONFIDENCE_NONE = "not_identified"

_REASONS = {
    STEP_MATCHED: "A host it is known to use",
    STEP_SETTINGS: "This address is in its settings",
    STEP_CODE: "This address appears in its code",
    STEP_DOMAIN: "Same domain as hosts it is known to use",
    STEP_TIMING: "First seen just after it was added or reloaded",
}
_OWN_ADDRESS = "Your Home Assistant's own address"
_SHARED_NOTE = "A shared cloud host: its name can't say who uses it"
_UNKNOWN_NOTE = (
    "Nothing installed explains it. It could be an add-on, "
    "whose code Privacy Data Map can't check"
)


class HostRecord(TypedDict):
    """What is stored about one hostname."""

    host: str
    first: str
    last: str
    step: str
    owners: list[str]
    optional: bool
    blocked: bool
    # First seen after learning ended.
    new: bool


class Stored(TypedDict):
    """The DNS baseline on disk."""

    started: str
    # Minutes of each day read so far; emptied when learning ends.
    learning: dict[str, int]
    learned_on: str | None
    # The day reading has reached. Lookups are read again from its start after a
    # restart, so no time of day needs storing.
    read_day: str | None
    hosts: dict[str, HostRecord]


@dataclass(slots=True)
class _Installed:
    """The integrations set up here, as far as attribution needs."""

    domains: set[str]
    names: dict[str, str]
    code: dict[str, CodeLocation]
    settings: dict[str, set[str]]
    own_hosts: set[str]


@dataclass(slots=True)
class _Status:
    last_read: str | None = None
    error: str | None = None
    missing_nodes: bool = False
    truncated: bool = False
    reading: bool = False


def confidence(step: str, owners: list[str] | tuple[str, ...]) -> str:
    """The label a finding is shown with."""
    if step == STEP_NONE or not owners:
        return CONFIDENCE_NONE
    if step == STEP_HOME_ASSISTANT:
        return CONFIDENCE_OWN
    if step == STEP_TIMING:
        return CONFIDENCE_POSSIBLY
    if len(owners) > 1:
        return CONFIDENCE_ONE_OF
    return CONFIDENCE_MATCHED if step == STEP_MATCHED else CONFIDENCE_LIKELY


_BETA = re.compile(r"\d(a|b|rc|\.?dev)\d")


def is_beta_version(version: str) -> bool:
    """0.2.0b1 is a beta; 0.2.0 isn't."""
    return bool(_BETA.search(version))


async def async_dns_available(hass: HomeAssistant) -> bool:
    """DNS lookups are on trial, so only beta versions offer them."""
    integration = await async_get_integration(hass, DOMAIN)
    return is_beta_version(str(integration.version or ""))


async def async_detect_addresses(hass: HomeAssistant) -> list[str]:
    """Home Assistant's own IPv4 addresses on the network."""
    found: list[str] = []
    for adapter in await network.async_get_adapters(hass):
        if not adapter["enabled"] or adapter["name"].startswith(
            ("docker", "hassio", "veth", "lo")
        ):
            continue
        found.extend(ip["address"] for ip in adapter["ipv4"])
    return sorted(set(found))


def _store(hass: HomeAssistant) -> Store[Stored]:
    return Store(hass, STORAGE_VERSION, DNS_STORAGE_KEY, private=True)


async def async_remove_store(hass: HomeAssistant) -> None:
    """Delete everything learned."""
    await _store(hass).async_remove()
    ir.async_delete_issue(hass, DOMAIN, ISSUE_DNS_ADDRESS)


def _day(when: datetime) -> str:
    return dt_util.as_local(when).date().isoformat()


def _windows(start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Split a period at local midnights, so each part falls in one day."""
    parts = []
    while start < end:
        midnight = dt_util.start_of_local_day(
            dt_util.as_local(start).date() + timedelta(days=1)
        )
        stop = min(end, dt_util.as_utc(midnight))
        parts.append((start, stop))
        start = stop
    return parts


@dataclass(slots=True)
class DnsObserver:
    """Reads lookups on a schedule and keeps the baseline."""

    hass: HomeAssistant
    config: dict[str, Any]
    on_update: Callable[[], None]
    # Integration domain -> connection label, from the latest scan.
    connections: Callable[[], dict[str, str]]
    status: _Status = field(default_factory=_Status)
    _data: Stored | None = None
    _source: TelltaleSource | None = None
    _matcher: Matcher | None = None
    _installed: _Installed | None = None
    _names: dict[str, str] = field(default_factory=dict)
    _from: datetime | None = None
    _started_at: datetime | None = None
    _history_until: datetime | None = None
    # Hosts attributed since the set of integrations last changed.
    _fresh: set[str] = field(default_factory=set)
    # When each integration was added or finished loading, for step 6.
    _loaded_at: dict[str, list[datetime]] = field(default_factory=dict)
    _states: dict[str, ConfigEntryState] = field(default_factory=dict)
    # Names folded into a "*.domain" line, and domains already searched for.
    _folded: dict[str, str] = field(default_factory=dict)
    _searched: dict[str, set[str]] = field(default_factory=dict)
    _task: asyncio.Task[Any] | None = None
    _unsubs: list[CALLBACK_TYPE] = field(default_factory=list)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def async_load(self) -> None:
        """Load what was learned before, and open the reader."""
        self._matcher = await self.hass.async_add_executor_job(Matcher.load)
        self._data = await _store(self.hass).async_load()
        self._source = TelltaleSource(
            self.config[CONF_DNS_URL],
            self.config[CONF_DNS_TOKEN],
            list(self.config[CONF_DNS_ADDRESSES]),
            bool(self.config.get(CONF_DNS_VERIFY_SSL, True)),
        )

    @callback
    def async_start(self) -> None:
        """Start reading, once Home Assistant is running."""
        now = dt_util.utcnow()
        self._started_at = now
        if self._data is None:
            start = now
            if self.config.get(CONF_DNS_HISTORY):
                today = dt_util.as_local(now).date()
                first_day = today - timedelta(days=DNS_LEARNING_DAYS)
                start = dt_util.as_utc(dt_util.start_of_local_day(first_day))
                self._history_until = now
            self._data = {
                "started": _day(now),
                "learning": {},
                "learned_on": None,
                "read_day": None,
                "hosts": {},
            }
        else:
            read_day = dt_util.parse_date(self._data["read_day"] or "")
            start = (
                dt_util.as_utc(dt_util.start_of_local_day(read_day))
                if read_day
                else now
            )
            # A first read of history that was cut short by a restart.
            if self.config.get(CONF_DNS_HISTORY) and not self._data["learned_on"]:
                self._history_until = now
        self._from = max(start, now - MAX_CATCH_UP)
        self._states = {
            entry.entry_id: entry.state
            for entry in self.hass.config_entries.async_entries()
        }
        self._unsubs.append(
            async_dispatcher_connect(
                self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._entry_changed
            )
        )
        self._unsubs.append(
            async_call_later(self.hass, FIRST_READ_DELAY, self._scheduled)
        )
        self._unsubs.append(
            async_track_time_interval(self.hass, self._scheduled, DNS_READ_INTERVAL)
        )

    async def async_stop(self) -> None:
        """Stop reading and save."""
        while self._unsubs:
            self._unsubs.pop()()
        if self._task is not None and self._task is not asyncio.current_task():
            self._task.cancel()
        async with self._lock:
            if self._source is not None:
                await self._source.async_close()
                self._source = None
            if self._data is not None and self._started_at is not None:
                await _store(self.hass).async_save(self._data)

    @callback
    def _entry_changed(self, change: ConfigEntryChange, entry: ConfigEntry) -> None:
        """Note when one integration was added or (re)loaded."""
        if entry.domain == DOMAIN or change is ConfigEntryChange.REMOVED:
            return
        # Entries also report an update when, say, a sign-in is renewed. Only a
        # change to "loaded" counts.
        before = self._states.get(entry.entry_id)
        self._states[entry.entry_id] = entry.state
        if change is ConfigEntryChange.ADDED or (
            entry.state is ConfigEntryState.LOADED and before is not entry.state
        ):
            now = dt_util.utcnow()
            times = self._loaded_at.setdefault(entry.domain, [])
            times[:] = [t for t in times if now - t < TIMING_KEEP]
            times.append(now)

    async def _scheduled(self, _now: datetime | None = None) -> None:
        if not self._lock.locked():
            await self.async_read()

    async def async_read(self) -> None:
        """Read everything since the last read, a day at a time."""
        async with self._lock:
            if self._source is None or self._data is None or self._from is None:
                return
            self.status.reading = True
            self._task = asyncio.current_task()
            try:
                await self._async_check_addresses()
                await self._async_read_new(self._source, self._data)
                self.status.error = None
                self.status.last_read = dt_util.utcnow().isoformat()
            except DnsSourceError as err:
                _LOGGER.debug("DNS lookups could not be read: %s", err)
                self.status.error = str(err) or err.key
            finally:
                self.status.reading = False
                self._task = None
                # Keep integrations' settings in memory only while reading.
                self._installed = None
        self.on_update()

    async def _async_read_new(self, source: TelltaleSource, data: Stored) -> None:
        now = dt_util.utcnow()
        assert self._from is not None
        self.status.missing_nodes = self.status.truncated = False
        for start, end in _windows(self._from, now):
            result = await source.async_read(start - OVERLAP, end)
            self.status.missing_nodes |= result.missing_nodes
            self.status.truncated |= result.truncated
            if result.hidden:
                raise DnsSourceError(
                    "TelltaleDNS is hiding names (privacy level 1 or above)"
                )
            await self._async_observe(result.hosts, data)
            if result.missing_nodes and now - start < NODE_PATIENCE:
                # Read this part again next time, when the node may be back.
                break
            self._credit(data, start, end, result)
            self._from = end
            data["read_day"] = _day(end - timedelta(microseconds=1))
            # So a restart during a long first read carries on from this day.
            await _store(self.hass).async_save(data)
        self._finish_learning(data, now)
        _LOGGER.debug("DNS baseline holds %s hosts", len(data["hosts"]))
        await _store(self.hass).async_save(data)

    def _credit(
        self, data: Stored, start: datetime, end: datetime, result: ReadResult
    ) -> None:
        """Count how much of a day has been learned from."""
        if data["learned_on"] or result.missing_nodes:
            return
        day = _day(start)
        minutes = data["learning"].get(day, 0)
        if self._history_until is not None and start < self._history_until:
            # Past days: from the first lookup to the last.
            if result.hosts:
                first = min(h.first for h in result.hosts.values())
                last = max(h.last for h in result.hosts.values())
                span = int((last - max(first, start)).total_seconds() // 60)
                minutes = max(minutes, span)
        else:
            # Only time this Home Assistant was running and watching.
            begin = max(start, self._started_at or start)
            minutes += max(0, round((end - begin).total_seconds() / 60))
        data["learning"][day] = min(minutes, 24 * 60)

    def _finish_learning(self, data: Stored, now: datetime) -> None:
        if data["learned_on"] is None and self._days_learned(data) >= (
            DNS_LEARNING_DAYS
        ):
            data["learned_on"] = _day(now)
            data["learning"] = {}
            _LOGGER.info("DNS learning finished: %s hosts", len(data["hosts"]))

    @staticmethod
    def _days_learned(data: Stored) -> int:
        """Days watched for most of their length, not counting today."""
        today = _day(dt_util.utcnow())
        return sum(
            minutes >= MINUTES_FOR_A_DAY
            for day, minutes in data["learning"].items()
            if day != today
        )

    async def _async_check_addresses(self) -> None:
        """Ask the user to confirm if Home Assistant's address has changed."""
        detected = await async_detect_addresses(self.hass)
        before = list(self.config.get(CONF_DNS_DETECTED) or [])
        if not detected or not before or detected == before:
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_DNS_ADDRESS)
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            ISSUE_DNS_ADDRESS,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_DNS_ADDRESS,
            translation_placeholders={
                "before": ", ".join(before),
                "now": ", ".join(detected),
            },
        )

    # Attribution

    async def _async_observe(self, hosts: dict[str, HostSeen], data: Stored) -> None:
        """Fold one read into the baseline."""
        if not hosts:
            return
        installed = await self._async_installed()
        assert self._matcher is not None
        groups = {
            host: group
            for host in hosts
            if (group := self._matcher.group(host)) is not None
        }
        found = await self._async_attribute(
            {
                h: hosts[h]
                for h in groups
                if h not in self._fresh and h not in self._folded
            },
            installed,
            data,
        )
        # Which domain-and-integration pairs were already known.
        known: Counter[tuple[str | None, tuple[str, ...]]] = Counter(
            (self._matcher.group(r["host"].removeprefix("*.")), tuple(r["owners"]))
            for r in data["hosts"].values()
        )
        for host, group in sorted(groups.items()):
            self._record(
                data,
                host,
                group,
                seen=hosts[host],
                result=found.get(host),
                known=known,
            )
        if len(data["hosts"]) > MAX_HOSTS:
            by_age = sorted(data["hosts"].items(), key=lambda i: i[1]["last"])
            for key, _record in by_age[: len(data["hosts"]) - MAX_HOSTS]:
                del data["hosts"][key]
                self._fresh.discard(key)

    def _record(
        self,
        data: Stored,
        host: str,
        group: str,
        *,
        seen: HostSeen,
        result: Attribution | None,
        known: Counter[tuple[str | None, tuple[str, ...]]],
    ) -> None:
        """Add or update one host."""
        key, shown = host, host
        if result is None and host in self._folded:
            key, shown = self._folded[host], f"*.{group}"
        old = data["hosts"].get(key)
        if result is None:
            # Attributed earlier in this run.
            if old is None:
                return
            result = Attribution(old["step"], tuple(old["owners"]), old["optional"])
        elif (
            old
            and old["step"] == STEP_TIMING
            and result.step == STEP_NONE
            and self._installed is not None
            and set(old["owners"]) <= self._installed.domains
        ):
            # The timing clue can't be seen again; keep it unless better turns up.
            result = Attribution(STEP_TIMING, tuple(old["owners"]))
        pair = (group, result.owners)
        if old is None and known[pair] >= MAX_HOSTS_PER_GROUP:
            shown = f"*.{group}"
            key = f"{shown}|{','.join(result.owners)}"
            old = data["hosts"].get(key)
            if len(self._folded) >= MAX_HOSTS:
                self._folded.clear()
            self._folded[host] = key
        elif key == host:
            self._fresh.add(host)
        first, last = _day(seen.first), _day(seen.last)
        # Per domain and integration, so a known domain that a different
        # integration starts using counts as new.
        is_new = data["learned_on"] is not None and known[pair] == 0
        data["hosts"][key] = {
            "host": shown,
            "first": min(first, old["first"]) if old else first,
            "last": max(last, old["last"]) if old else last,
            "step": result.step,
            "owners": list(result.owners),
            "optional": result.optional,
            "blocked": seen.blocked,
            # Better evidence for a known host isn't a new lookup.
            "new": old["new"] if old else is_new,
        }
        if old is None:
            known[pair] += 1

    async def _async_attribute(
        self, hosts: dict[str, HostSeen], installed: _Installed, data: Stored
    ) -> dict[str, Attribution]:
        """Check the evidence in order, stopping at the first that fits."""
        assert self._matcher is not None
        matcher = self._matcher
        found: dict[str, Attribution] = {}
        search_for: set[str] = set()
        crowded = Counter(matcher.group(h) for h in data["hosts"])
        for host in hosts:
            if result := matcher.known(
                host, installed.domains, installed.settings, installed.own_hosts
            ):
                found[host] = result
                continue
            group = matcher.group(host)
            # Domains with endless generated names aren't worth a search each.
            if crowded[group] < MAX_HOSTS_PER_GROUP:
                search_for.add(host)
            if group and not matcher.is_shared(host):
                search_for.add(group)
        # Each name is looked for once, until the set of integrations changes.
        if missing := search_for - self._searched.keys():
            results = await self.hass.async_add_executor_job(
                search, missing, installed.code
            )
            if len(self._searched) > MAX_HOSTS:
                self._searched.clear()
            self._searched.update({n: results.get(n, set()) for n in missing})
        in_code = {n: self._searched.get(n, set()) for n in search_for}
        for host, seen in hosts.items():
            if host in found:
                continue
            owners = in_code.get(host)
            if not owners and not matcher.is_shared(host):
                owners = in_code.get(matcher.group(host) or "")
            if owners:
                found[host] = Attribution(STEP_CODE, tuple(sorted(owners)))
            elif result := matcher.by_domain(host, installed.domains):
                found[host] = result
            else:
                found[host] = self._by_timing(seen, host in data["hosts"])
        return found

    def _by_timing(self, seen: HostSeen, seen_before: bool) -> Attribution:
        """The weakest clue: one integration had just been added or reloaded."""
        if not seen_before:
            near = {
                domain
                for domain, times in self._loaded_at.items()
                for when in times
                if timedelta(seconds=-60) <= seen.first - when <= TIMING_WINDOW
            }
            if len(near) == 1:
                return Attribution(STEP_TIMING, tuple(near))
        return Attribution()

    async def _async_installed(self) -> _Installed:
        """Describe what is set up here. Settings are read only for hostnames."""
        if self._installed is not None:
            return self._installed
        assert self._matcher is not None
        suffixes = self._matcher.suffixes
        settings: dict[str, set[str]] = {}
        domains = {c for c in self.hass.config.components if "." not in c}
        for entry in self.hass.config_entries.async_entries():
            if entry.disabled_by is not None or entry.source == SOURCE_IGNORE:
                continue
            domains.add(entry.domain)
            settings.setdefault(entry.domain, set()).update(
                hosts_in(entry.data, suffixes), hosts_in(entry.options, suffixes)
            )
        # Never itself (its data names every host), nor the shell around it.
        domains -= {DOMAIN, HOME_ASSISTANT, "frontend"}
        integrations = await async_get_integrations(self.hass, domains)
        names: dict[str, str] = {}
        code: dict[str, CodeLocation] = {}
        for domain, integration in integrations.items():
            if isinstance(integration, Integration):
                names[domain] = integration.name
                code[domain] = CodeLocation(
                    integration.file_path, tuple(integration.requirements)
                )
        own_hosts = {
            host
            for url in (
                self.hass.config.external_url,
                self.hass.config.internal_url,
                self.config[CONF_DNS_URL],
            )
            if url and (host := urlsplit(url).hostname)
        }
        if self._names.keys() != names.keys():
            # The setup changed (or this is the first read): look at hosts afresh.
            self._fresh.clear()
            self._folded.clear()
            self._searched.clear()
        self._names = names
        self._installed = _Installed(domains, names, code, settings, own_hosts)
        return self._installed

    # For the panel

    def _name(self, owner: str) -> str:
        if owner == HOME_ASSISTANT:
            return "Home Assistant itself"
        return self._names.get(owner, owner)

    def _reason(self, record: HostRecord) -> str:
        assert self._matcher is not None
        host = record["host"].removeprefix("*.")
        if record["step"] == STEP_HOME_ASSISTANT:
            return self._matcher.purpose(host) or _OWN_ADDRESS
        if record["step"] == STEP_NONE:
            return _SHARED_NOTE if self._matcher.is_shared(host) else _UNKNOWN_NOTE
        return _REASONS[record["step"]]

    def view(self) -> dict[str, Any]:
        """The results, one row per domain and integration."""
        data = self._data
        rows: dict[tuple[str, ...], dict[str, Any]] = {}
        connections = self.connections()
        if data is not None and self._matcher is not None:
            for record in data["hosts"].values():
                host = record["host"].removeprefix("*.")
                group = self._matcher.group(host) or host
                label = confidence(record["step"], record["owners"])
                key = (group, label, *record["owners"])
                row = rows.setdefault(
                    key,
                    {
                        "domain": group,
                        "hosts": [],
                        "confidence": label,
                        "owners": [self._name(o) for o in record["owners"]],
                        "reason": self._reason(record),
                        "first": record["first"],
                        "last": record["last"],
                        "blocked": True,
                        "new": False,
                        "says_local": False,
                    },
                )
                row["hosts"].append(record["host"])
                row["first"] = min(row["first"], record["first"])
                row["last"] = max(row["last"], record["last"])
                row["blocked"] = row["blocked"] and record["blocked"]
                row["new"] = row["new"] or record["new"]
                row["says_local"] = row["says_local"] or _says_local(
                    record, connections
                )
        for row in rows.values():
            row["hosts"].sort()
        return {
            "status": {
                "last_read": self.status.last_read,
                "error": self.status.error,
                "missing_nodes": self.status.missing_nodes,
                "truncated": self.status.truncated,
                "reading": self.status.reading,
            },
            "learning": {
                "done_on": data["learned_on"] if data else None,
                "days": self._days_learned(data) if data else 0,
                "days_needed": DNS_LEARNING_DAYS,
            },
            "rows": sorted(rows.values(), key=lambda r: (r["domain"], r["confidence"])),
        }

    def counts(self) -> dict[str, Any]:
        """Totals for diagnostics: no hostnames."""
        view = self.view()
        return {
            "confidence": dict(Counter(r["confidence"] for r in view["rows"])),
            "evidence": dict(
                Counter(
                    r["step"] for r in (self._data or {"hosts": {}})["hosts"].values()
                )
            ),
            "learning": view["learning"],
            "status": view["status"],
        }


def _says_local(record: HostRecord, connections: dict[str, str]) -> bool:
    """An integration that calls itself local, but uses a vendor's host."""
    return (
        len(record["owners"]) == 1
        and not record["optional"]
        and record["step"] in (STEP_MATCHED, STEP_CODE, STEP_DOMAIN)
        and connections.get(record["owners"][0]) == CONNECTION_LOCAL
    )
