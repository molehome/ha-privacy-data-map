"""Learn what Home Assistant normally looks up, and which integration asked.

Runs only while the user has added a DNS server. Stored per hostname: the first
and last day seen, the probable integration and the evidence for it. No times of
day, numbers of lookups or raw log are stored, no entity carries a hostname, and nothing is
sent anywhere. See docs/DNS-INTEGRATION.md.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
from typing import Any, TypedDict
from urllib.parse import urlencode, urlsplit

from homeassistant.components import network, persistent_notification
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    SOURCE_IGNORE,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.loader import (
    Integration,
)
from homeassistant.util import dt as dt_util

from . import adapters
from .code_search import CodeLocation, search
from .const import (
    ACTIVITY_LOCAL_LOOKUP,
    ACTIVITY_NEW_LOOKUP,
    CONF_DNS_ADDRESSES,
    CONF_DNS_DETECTED,
    CONF_DNS_HISTORY,
    CONF_DNS_SERVER,
    CONF_DNS_TOKEN,
    CONF_DNS_URL,
    CONF_DNS_USERNAME,
    CONF_DNS_VERIFY_SSL,
    CONNECTION_CLOUD,
    CONNECTION_LOCAL,
    DNS_LEARNING_DAYS,
    DNS_READ_INTERVAL,
    DNS_STORAGE_KEY,
    DOMAIN,
    EVIDENCE_OBSERVED,
    ISSUE_DNS_ADDRESS,
    ISSUE_DNS_LOCAL,
    ISSUE_DNS_NEW,
    LIVE_MEDALS_URL,
    NAME,
    SIGNAL_ACTIVITY,
)
from .dns_source import (
    SERVER_TELLTALE,
    SOURCES,
    DnsSource,
    DnsSourceError,
    HiddenNamesError,
    HostSeen,
    ReadResult,
)
from .endpoints import (
    HOME_ASSISTANT,
    STEP_CODE,
    STEP_DOMAIN,
    STEP_HOME_ASSISTANT,
    STEP_LEARNED,
    STEP_MATCHED,
    STEP_NONE,
    STEP_NOT_SET_UP,
    STEP_OBSERVED,
    STEP_SETTINGS,
    STEP_TIMING,
    Attribution,
    Matcher,
    hosts_in,
    personal_in,
    public_integrations,
)
from .timing import SCORING, Clues, TimingLearner

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
SAVE_DELAY = 60
FIRST_READ_DELAY = 60
# Read a little of the previous window again, for lookups logged late.
OVERLAP = timedelta(minutes=5)
# TelltaleDNS keeps 30 days by default; the others keep about 90.
MAX_CATCH_UP = timedelta(days=30)
# Wait this long for a cluster node that doesn't answer before moving on.
NODE_PATIENCE = timedelta(days=1)
# A day counts towards learning once this many minutes of it were read.
MINUTES_FOR_A_DAY = 12 * 60
TIMING_WINDOW = timedelta(minutes=10)
TIMING_KEEP = timedelta(hours=26)
# Ignore the rush when Home Assistant starts.
SETTLE = timedelta(minutes=5)
# Beyond this many names under one domain, keep one line for the rest.
MAX_HOSTS_PER_GROUP = 25
MAX_HOSTS = 3000
# An address of an integration that isn't set up here leaves the list once it has been
# quiet this long: it was left over from one that has been removed.
QUIET_DAYS = timedelta(days=30)
# Not looked up for this long: it has probably stopped.
STOPPED_AFTER = timedelta(days=2)

CONFIDENCE_OWN = "home_assistant"
CONFIDENCE_MATCHED = "matched"
CONFIDENCE_ONE_OF = "one_of"
CONFIDENCE_LIKELY = "likely"
CONFIDENCE_POSSIBLY = "possibly"
CONFIDENCE_NOT_SET_UP = "not_set_up"
CONFIDENCE_NONE = "not_identified"

# What the user can say about a row.
CHOICE_EXPECTED = "expected"
CHOICE_LATER = "later"
CHOICE_CLEAR = "clear"
CHOICES = (CHOICE_EXPECTED, CHOICE_LATER, CHOICE_CLEAR)

ALERT_LOCAL = "says_local"
ALERT_NEW_PLACE = "new_place"
ALERT_UNKNOWN = "unknown"

# Opened by the user's browser, never by Home Assistant.
REPORT_URL = "https://github.com/molehome/ha-privacy-data-map/issues/new"

_REASONS = {
    STEP_MATCHED: "A host it is known to use",
    STEP_SETTINGS: "This address is in its settings",
    STEP_CODE: "This address appears in its code",
    STEP_DOMAIN: "Same domain as hosts it is known to use",
    STEP_LEARNED: (
        "Looked up when it reloads, or no longer once it was turned off, "
        "too often to be chance"
    ),
    STEP_OBSERVED: "At least ten other homes worked this out and shared it",
    STEP_TIMING: "First seen just after it was added or reloaded",
    STEP_NOT_SET_UP: "Known to use this address, but not installed here",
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
    # The user's choices, and the rows already alerted, both by row key.
    choices: dict[str, str]
    alerted: list[str]
    # The day unidentified domains last alerted: at most once a day.
    unknown_day: str | None
    # Totals when learning ended, until the user closes them.
    summary: dict[str, Any] | None
    # What reloads have shown, per host and integration. No times.
    clues: Clues
    # Reloads and stops judged so far.
    judged: int
    # Which way of scoring those clues came from.
    scoring: int


@dataclass(slots=True)
class _Installed:
    """The integrations set up here, as far as attribution needs."""

    domains: set[str]
    names: dict[str, str]
    code: dict[str, CodeLocation]
    settings: dict[str, set[str]]
    own_hosts: dict[str, str]
    # Domains in the user's own settings, which may name them. Never shared.
    personal: set[str]
    # Whether configuration.yaml could be read too. If not, personal may lack some.
    all_read: bool


@dataclass(slots=True)
class _Status:
    last_read: str | None = None
    error: str | None = None
    # Which kind of error, for the health report.
    error_key: str | None = None
    missing_nodes: bool = False
    truncated: bool = False
    reading: bool = False


def confidence(step: str, owners: list[str] | tuple[str, ...]) -> str:
    """The label a finding is shown with."""
    if step == STEP_NONE or not owners:
        return CONFIDENCE_NONE
    if step == STEP_NOT_SET_UP:
        return CONFIDENCE_NOT_SET_UP
    if step == STEP_HOME_ASSISTANT:
        return CONFIDENCE_OWN
    if step == STEP_TIMING:
        return CONFIDENCE_POSSIBLY
    if len(owners) > 1:
        return CONFIDENCE_ONE_OF
    return CONFIDENCE_MATCHED if step == STEP_MATCHED else CONFIDENCE_LIKELY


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
    for issue in (ISSUE_DNS_ADDRESS, ISSUE_DNS_LOCAL, ISSUE_DNS_NEW):
        ir.async_delete_issue(hass, DOMAIN, issue)


def _empty(today: str) -> Stored:
    return {
        "started": today,
        "learning": {},
        "learned_on": None,
        "read_day": None,
        "hosts": {},
        "choices": {},
        "alerted": [],
        "unknown_day": None,
        "summary": None,
        "clues": {},
        "judged": 0,
        "scoring": SCORING,
    }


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
    # How many lookups are waiting for the user.
    open_alerts: int = 0
    # Pairs, as "domain|integration": what sharing.py may send, if on.
    shareable: set[str] = field(default_factory=set)
    _public: frozenset[str] = frozenset()
    _data: Stored | None = None
    _source: DnsSource | None = None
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
    _setup_at: dict[str, datetime] = field(default_factory=dict)
    _learner: TimingLearner | None = None
    # Names folded into a "*.domain" line, and domains already searched for.
    _folded: dict[str, str] = field(default_factory=dict)
    _searched: dict[str, set[str]] = field(default_factory=dict)
    _task: asyncio.Task[Any] | None = None
    _unsubs: list[CALLBACK_TYPE] = field(default_factory=list)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def async_load(self) -> None:
        """Load what was learned before, and open the reader."""
        self._matcher = await self.hass.async_add_executor_job(Matcher.load)
        self._public = await self.hass.async_add_executor_job(public_integrations)
        if stored := await _store(self.hass).async_load():
            # Earlier betas stored fewer fields.
            self._data = {**_empty(stored["started"]), **stored}  # type: ignore[typeddict-item]
            if stored.get("scoring") != SCORING:
                # 0.2.0b6 and b7 never counted a miss, so start again.
                self._data.update(clues={}, judged=0, scoring=SCORING)
        self._source = SOURCES[self.config.get(CONF_DNS_SERVER, SERVER_TELLTALE)](
            self.config[CONF_DNS_URL],
            self.config[CONF_DNS_TOKEN],
            list(self.config[CONF_DNS_ADDRESSES]),
            bool(self.config.get(CONF_DNS_VERIFY_SSL, True)),
            str(self.config.get(CONF_DNS_USERNAME) or ""),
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
            self._data = _empty(_day(now))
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
        self._learner = TimingLearner(
            self._data["clues"], (now + SETTLE).timestamp(), judged=self._data["judged"]
        )
        # Repairs aren't kept across a restart; put back any still open.
        self._update_alerts(self._data, raise_new=False)
        self.on_update()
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
        if entry.domain == DOMAIN:
            return
        now = dt_util.utcnow()
        if change is ConfigEntryChange.REMOVED:
            self._states.pop(entry.entry_id, None)
            self._setup_at.pop(entry.entry_id, None)
            self._note_stop(entry, now)
            return
        # Entries also report an update when, say, a sign-in is renewed. Only a
        # change to "loaded" counts.
        before = self._states.get(entry.entry_id)
        self._states[entry.entry_id] = entry.state
        if entry.state is before:
            pass
        elif entry.state is ConfigEntryState.SETUP_IN_PROGRESS:
            self._setup_at[entry.entry_id] = now
        elif entry.state is ConfigEntryState.LOADED:
            started = self._setup_at.pop(entry.entry_id, None)
            if self._learner is not None:
                self._learner.loaded(entry.domain, started, now)
        elif entry.state is ConfigEntryState.NOT_LOADED and entry.disabled_by:
            self._note_stop(entry, now)
        if change is ConfigEntryChange.ADDED or (
            entry.state is ConfigEntryState.LOADED and before is not entry.state
        ):
            times = self._loaded_at.setdefault(entry.domain, [])
            times[:] = [t for t in times if now - t < TIMING_KEEP]
            times.append(now)

    @callback
    def _note_stop(self, entry: ConfigEntry, now: datetime) -> None:
        """An entry was turned off or removed: did its integration go quiet?"""
        still_on = any(
            other.entry_id != entry.entry_id
            and other.disabled_by is None
            and other.source != SOURCE_IGNORE
            for other in self.hass.config_entries.async_entries(entry.domain)
        )
        if self._learner is not None and not still_on:
            self._learner.stopped(entry.domain, now)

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
                self.status.error = self.status.error_key = None
                self.status.last_read = dt_util.utcnow().isoformat()
            except DnsSourceError as err:
                _LOGGER.debug("DNS lookups could not be read: %s", err)
                self.status.error = str(err) or err.key
                self.status.error_key = err.key
            except (ArithmeticError, LookupError, TypeError, ValueError) as err:
                # A gap in the readers' own checks: say so, rather than look fine.
                _LOGGER.warning("DNS lookups held something unexpected: %r", err)
                self.status.error = "the answer held something unexpected"
                self.status.error_key = DnsSourceError.key
            finally:
                await self._source.async_finish()
                self.status.reading = False
                self._task = None
                # Keep integrations' settings in memory only while reading.
                self._installed = None
        self.on_update()

    async def _async_read_new(self, source: DnsSource, data: Stored) -> None:
        now = dt_util.utcnow()
        assert self._from is not None
        self.status.missing_nodes = self.status.truncated = False
        for start, end in _windows(self._from, now):
            result = await source.async_read(start - OVERLAP, end)
            self.status.missing_nodes |= result.missing_nodes
            self.status.truncated |= result.truncated
            if result.hidden and not await self._async_names_are_back(source, end, now):
                raise HiddenNamesError(
                    f"{source.name} is hiding names (privacy level 1 or above)"
                )
            await self._async_observe(result.hosts, data)
            if self._learner is not None and not result.truncated:
                self._learner.remember((h, s.times) for h, s in result.hosts.items())
            if result.missing_nodes and now - start < NODE_PATIENCE:
                # Read this part again next time, when the node may be back.
                break
            self._credit(data, start, end, result)
            self._from = end
            data["read_day"] = _day(end - timedelta(microseconds=1))
            # So a restart during a long first read carries on from this day.
            await _store(self.hass).async_save(data)
        if self._learner is not None:
            # Hosts with a new answer are looked at again just below.
            self._fresh -= self._learner.judge(self._from, data["hosts"].keys())
            data["judged"] = self._learner.judged
        await self._async_recheck(data)
        if any(r["step"] == STEP_LEARNED for r in data["hosts"].values()):
            self._find_shareable(await self._async_installed(), data)
        else:
            self.shareable = set()
        self._finish_learning(data, now)
        self._update_alerts(data)
        _LOGGER.debug("DNS baseline holds %s hosts", len(data["hosts"]))
        await _store(self.hass).async_save(data)

    @staticmethod
    async def _async_names_are_back(
        source: DnsSource, since: datetime, now: datetime
    ) -> bool:
        """Whether a period of hidden names is over, so it can be passed by.

        Lookups come newest first, so one page is enough to tell.
        """
        if since >= now:
            return False
        later = await source.async_read(since, now, max_pages=1)
        return bool(later.hosts) and not later.hidden

    def _credit(
        self, data: Stored, start: datetime, end: datetime, result: ReadResult
    ) -> None:
        """Count how much of a day has been learned from."""
        if data["learned_on"] or result.missing_nodes or result.hidden:
            return
        day = _day(start)
        minutes = data["learning"].get(day, 0)
        if result.hidden_last is not None:
            # Nothing was learned while names were hidden.
            start = min(max(start, result.hidden_last), end)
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
            rows = self._rows(data)
            data["summary"] = {
                "domains": len(rows),
                "counts": dict(Counter(r["confidence"] for r in rows)),
                "says_local": sum(r["says_local"] for r in rows),
            }
            unknown = data["summary"]["counts"].get(CONFIDENCE_NONE, 0)
            # Totals only: a notification is no place for hostnames.
            persistent_notification.async_create(
                self.hass,
                f"In {DNS_LEARNING_DAYS} days Home Assistant looked up {len(rows)} "
                f"domains, and {unknown} could not be identified. From now on you "
                "are told about new ones. See the DNS lookups tab in the Privacy "
                "panel.",
                title=f"{NAME} has finished learning",
                notification_id=f"{DOMAIN}_dns_learned",
            )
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
        # Anyone with an account can read a repair, so it doesn't say which address. The
        # options screen does.
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            ISSUE_DNS_ADDRESS,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_DNS_ADDRESS,
        )

    # Alerts and the user's choices

    def _update_alerts(self, data: Stored, raise_new: bool = True) -> None:
        """Keep the two repairs in step with what is still open."""
        rows = [r for r in self._rows(data) if r["alert"]]
        alerted = set(data["alerted"])
        before = set(alerted)
        if raise_new:
            today = _day(dt_util.utcnow())
            alerted |= {r["key"] for r in rows if r["alert"] != ALERT_UNKNOWN}
            unknown = {r["key"] for r in rows if r["alert"] == ALERT_UNKNOWN}
            if unknown - alerted and data["unknown_day"] != today:
                alerted |= unknown
                data["unknown_day"] = today
            data["alerted"] = sorted(alerted)
        shown = [r for r in rows if r["key"] in alerted]
        self.open_alerts = len(shown)
        self._announce([r for r in shown if r["key"] not in before])
        self._set_issue(
            ISSUE_DNS_LOCAL, [r for r in shown if r["alert"] == ALERT_LOCAL]
        )
        self._set_issue(ISSUE_DNS_NEW, [r for r in shown if r["alert"] != ALERT_LOCAL])

    def _announce(self, rows: list[dict[str, Any]]) -> None:
        """Tell the activity entity, naming integrations but never addresses.

        Home Assistant's history keeps what an entity says.
        """
        found: dict[str, list[str]] = {}
        for row in rows:
            kind = (
                ACTIVITY_LOCAL_LOOKUP
                if row["alert"] == ALERT_LOCAL
                else ACTIVITY_NEW_LOOKUP
            )
            if row["alert"] == ALERT_UNKNOWN or not row["owners"]:
                label = "Not identified"
            else:
                label = " or ".join(row["owners"])
            found.setdefault(kind, []).append(label)
        for kind, labels in found.items():
            async_dispatcher_send(self.hass, SIGNAL_ACTIVITY, kind, labels)

    def _set_issue(self, issue: str, rows: list[dict[str, Any]]) -> None:
        if not rows:
            ir.async_delete_issue(self.hass, DOMAIN, issue)
            return
        # Anyone with an account can read a repair, so it names integrations and never
        # the addresses.
        named = Counter(" or ".join(row["owners"]) or "Not identified" for row in rows)
        lines = [
            f"- {name}" + (f" ({n} addresses)" if n > 1 else "")
            for name, n in sorted(named.items())
        ]
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue,
            is_fixable=True,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=issue,
            translation_placeholders={
                "count": str(len(rows)),
                "lookups": "\n".join(lines),
            },
        )

    async def async_choose(self, keys: list[str], choice: str) -> bool:
        """Record what the user said about rows. False if none exists."""
        data = self._data
        if data is None:
            return False
        known = {row["key"] for row in self._rows(data)} & set(keys)
        for key in known:
            if choice == CHOICE_CLEAR:
                data["choices"].pop(key, None)
            else:
                data["choices"][key] = choice
        if known:
            self._update_alerts(data, raise_new=False)
            await _store(self.hass).async_save(data)
            self.on_update()
        return bool(known)

    async def async_accept_issue(self, issue: str) -> None:
        """The user confirmed a repair: everything it listed is expected."""
        if self._data is None:
            return
        await self.async_choose(
            [
                row["key"]
                for row in self._rows(self._data)
                if row["alert"]
                and row["key"] in self._data["alerted"]
                and (row["alert"] == ALERT_LOCAL) == (issue == ISSUE_DNS_LOCAL)
            ],
            CHOICE_EXPECTED,
        )

    async def async_close_summary(self) -> None:
        """The user has read the end-of-learning summary."""
        if self._data is not None:
            self._data["summary"] = None
            await _store(self.hass).async_save(self._data)

    # Attribution

    async def _async_recheck(self, data: Stored) -> None:
        """Look again at hosts nothing explained, after a restart or a change.

        A host that isn't looked up any more would otherwise never benefit from
        better data or a newly added integration.
        """
        weak = (STEP_NONE, STEP_NOT_SET_UP, STEP_TIMING, STEP_LEARNED, STEP_OBSERVED)
        now = dt_util.utcnow()
        hosts = {
            key: HostSeen(now, now, record["blocked"])
            for key, record in data["hosts"].items()
            if (record["step"] in weak or len(record["owners"]) > 1)
            and key not in self._fresh
            and "*" not in key
        }
        if not hosts:
            return
        installed = await self._async_installed()
        found = await self._async_attribute(hosts, installed, data)
        for host, result in found.items():
            record = data["hosts"][host]
            self._fresh.add(host)
            if result.step == STEP_NONE and record["step"] == STEP_TIMING:
                continue
            record["step"] = result.step
            record["owners"] = list(result.owners)
            record["optional"] = result.optional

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
            and result.step in (STEP_NONE, STEP_NOT_SET_UP)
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
            owners = in_code.get(host, set()) | matcher.listed_shared(
                host, installed.domains
            )
            group = None if matcher.is_shared(host) else matcher.group(host)
            owners = owners or in_code.get(group or "", set())
            if owners:
                found[host] = Attribution(STEP_CODE, tuple(sorted(owners)))
            elif result := matcher.by_domain(host, installed.domains):
                found[host] = result
            else:
                found[host] = (
                    # What this home saw for itself beats what others saw.
                    self._by_learning(host, installed)
                    or matcher.by_other_homes(host, installed.domains)
                    or self._by_timing(seen, host in data["hosts"])
                    or matcher.not_set_up(host, installed.domains)
                    or Attribution()
                )
        return {host: self._narrow(host, result) for host, result in found.items()}

    def _narrow(self, host: str, result: Attribution) -> Attribution:
        """Between several candidates, reloads can show which one it is."""
        if len(result.owners) > 1 and (owner := self._learned(host)) in result.owners:
            return Attribution(STEP_LEARNED, (owner,), result.optional)
        return result

    def _find_shareable(self, installed: _Installed, data: Stored) -> None:
        """Answers only this home could find, with anything personal left out."""
        assert self._matcher is not None
        if not installed.all_read:
            # Something of the user's own could be in what we couldn't read.
            self.shareable = set()
            return
        suffixes = self._matcher.suffixes
        personal = {suffixes.registrable(h) or h for h in installed.personal}
        found: set[str] = set()
        for host, record in data["hosts"].items():
            if record["step"] != STEP_LEARNED or len(record["owners"]) != 1:
                continue
            owner = record["owners"][0]
            domain = suffixes.registrable(host)
            if (
                domain is None
                or domain in personal
                # A name under a shared or dynamic DNS service can be a person's own.
                or self._matcher.is_shared(host)
                or suffixes.under_private(domain)
                or owner not in self._public
                or owner not in installed.domains
            ):
                continue
            found.add(f"{domain}|{owner}")
        self.shareable = found

    def _learned(self, host: str) -> str:
        return (self._learner.owner(host) if self._learner else None) or ""

    def _by_learning(self, host: str, installed: _Installed) -> Attribution | None:
        """What reloading, or turning off, one integration has shown."""
        if not (owner := self._learned(host)):
            return None
        step = STEP_LEARNED if owner in installed.domains else STEP_NOT_SET_UP
        return Attribution(step, (owner,))

    def _timing_check(self) -> dict[str, int]:
        """How the timing clue does on hosts whose integration is known.

        This is what the trial measures: whether to trust it on the others.
        """
        totals = Counter(judged=0, right=0, wrong=0, answered=0)
        if self._data is None or self._learner is None:
            return dict(totals)
        totals["judged"] = self._data["judged"]
        sure = (STEP_MATCHED, STEP_CODE, STEP_SETTINGS, STEP_HOME_ASSISTANT)
        for host, record in self._data["hosts"].items():
            if not (owner := self._learned(host)):
                continue
            if record["step"] in sure:
                totals["right" if owner in record["owners"] else "wrong"] += 1
            else:
                totals["answered"] += 1
        return dict(totals)

    def _by_timing(self, seen: HostSeen, seen_before: bool) -> Attribution | None:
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
        return None

    async def _async_installed(self) -> _Installed:
        """Describe what is set up here. Settings are read only for hostnames."""
        if self._installed is not None:
            return self._installed
        assert self._matcher is not None
        suffixes = self._matcher.suffixes
        settings: dict[str, set[str]] = {}
        personal: set[str] = set()
        domains = {c for c in self.hass.config.components if "." not in c}
        for entry in self.hass.config_entries.async_entries():
            # Even if turned off: it is still the user's own. Its parts too, such as
            # one AI agent of several.
            for part in (entry, *entry.subentries.values()):
                personal |= personal_in(
                    [
                        part.data,
                        getattr(part, "options", None),
                        part.title,
                        part.unique_id,
                    ],
                    suffixes,
                )
            if entry.disabled_by is not None or entry.source == SOURCE_IGNORE:
                continue
            domains.add(entry.domain)
            settings.setdefault(entry.domain, set()).update(
                hosts_in(entry.data, suffixes), hosts_in(entry.options, suffixes)
            )
        # Never itself (its data names every host), nor the shell around it.
        domains -= {DOMAIN, HOME_ASSISTANT, "frontend"}
        integrations = await adapters.integrations(self.hass, domains)
        names: dict[str, str] = {}
        code: dict[str, CodeLocation] = {}
        for domain, integration in integrations.items():
            if isinstance(integration, Integration):
                names[domain] = integration.name
                code[domain] = CodeLocation(
                    integration.file_path, tuple(integration.requirements)
                )
        own_hosts = {
            host: HOME_ASSISTANT
            for url in (
                self.hass.config.external_url,
                self.hass.config.internal_url,
                self.config[CONF_DNS_URL],
            )
            if url and (host := urlsplit(url).hostname)
        }
        personal |= own_hosts.keys()
        in_yaml = await adapters.yaml_setup(self.hass)
        if in_yaml is not None:
            personal |= in_yaml.names
        # Live medals and sharing: it must not leave its own lookups out.
        own_hosts[str(urlsplit(LIVE_MEDALS_URL).hostname)] = DOMAIN
        if self._names.keys() != names.keys():
            # The setup changed (or this is the first read): look at hosts afresh.
            self._fresh.clear()
            self._folded.clear()
            self._searched.clear()
        self._names = names
        self._installed = _Installed(
            domains,
            names,
            code,
            settings,
            own_hosts,
            personal,
            all_read=in_yaml is not None,
        )
        return self._installed

    # For the panel

    def _name(self, owner: str) -> str:
        if owner == HOME_ASSISTANT:
            return "Home Assistant itself"
        if owner == DOMAIN:
            return NAME
        # An integration that isn't set up has no name here.
        return self._names.get(owner) or owner.replace("_", " ").title()

    def _reason(self, record: HostRecord) -> str:
        assert self._matcher is not None
        host = record["host"].removeprefix("*.")
        if record["step"] == STEP_HOME_ASSISTANT:
            return self._matcher.purpose(host) or _OWN_ADDRESS
        if record["step"] == STEP_NONE:
            return _SHARED_NOTE if self._matcher.is_shared(host) else _UNKNOWN_NOTE
        return _REASONS[record["step"]]

    def _rows(self, data: Stored) -> list[dict[str, Any]]:
        """The results, one row per domain and integration."""
        assert self._matcher is not None
        rows: dict[str, dict[str, Any]] = {}
        connections = self.connections()
        for record in data["hosts"].values():
            host = record["host"].removeprefix("*.")
            group = self._matcher.group(host) or host
            label = confidence(record["step"], record["owners"])
            key = f"{group}|{','.join(record['owners'])}"
            row = rows.get(key)
            if row is None or _RANK.index(label) < _RANK.index(row["confidence"]):
                # Several hosts can point to one owner: show the best evidence.
                best = {
                    "confidence": label,
                    "reason": self._reason(record),
                    "optional": record["optional"],
                }
                row = rows.setdefault(
                    key,
                    {
                        "key": key,
                        "domain": group,
                        "hosts": [],
                        "owner_ids": record["owners"],
                        "owners": [self._name(o) for o in record["owners"]],
                        "shared": self._matcher.is_shared(host),
                        "first": record["first"],
                        "last": record["last"],
                        "blocked": True,
                        "new": False,
                        "says_local": False,
                    },
                )
                row.update(best)
            row["hosts"].append(record["host"])
            row["first"] = min(row["first"], record["first"])
            row["last"] = max(row["last"], record["last"])
            row["blocked"] = row["blocked"] and record["blocked"]
            row["new"] = row["new"] or record["new"]
            row["says_local"] = row["says_local"] or _says_local(record, connections)
        for row in rows.values():
            row["hosts"].sort()
            # A choice made while a domain was unidentified still stands once we
            # work out whose it is.
            unowned = f"{row['domain']}|"
            row["choice"] = data["choices"].get(row["key"]) or data["choices"].get(
                unowned
            )
            row["alert"] = None if row["choice"] else _alert(row)
            if row["alert"] == ALERT_NEW_PLACE and unowned in data["alerted"]:
                row["alert"] = None
        return sorted(rows.values(), key=lambda r: (r["domain"], r["confidence"]))

    def view(self) -> dict[str, Any]:
        """Everything the DNS lookups tab shows."""
        data = self._data
        rows = self._rows(data) if data and self._matcher else []
        quiet = _day(dt_util.utcnow() - QUIET_DAYS)
        rows = [r for r in rows if not _left_over(r, quiet)]
        removed = _removed_integrations(self.hass)
        for row in rows:
            row["report_url"] = _report_url(row)
            # After the form's link: when something was removed stays in the panel.
            if row["confidence"] == CONFIDENCE_NOT_SET_UP:
                self._explain_not_set_up(row, removed)
        return {
            "status": {
                "server": SOURCES[
                    self.config.get(CONF_DNS_SERVER, SERVER_TELLTALE)
                ].name,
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
            "summary": data["summary"] if data else None,
            "rows": rows,
        }

    def _explain_not_set_up(self, row: dict[str, Any], removed: dict[str, str]) -> None:
        """Say why an integration that isn't here was looked up, if we can tell.

        The usual reason is that it was here: learning can start from lookups older
        than Privacy Data Map itself. Home Assistant remembers what was removed.
        """
        was_here = [o for o in row["owner_ids"] if o in removed]
        if was_here:
            # The ones that were never here can't have asked.
            row["owners"] = [self._name(o) for o in was_here]
        row["removed_on"] = max((removed[o] for o in was_here), default=None)
        row["quiet"] = row["last"] < _day(dt_util.utcnow() - STOPPED_AFTER)

    def apply_to(self, report: dict[str, Any]) -> None:
        """Add what was observed to the record of processing."""
        if self._data is None or self._matcher is None:
            return
        seen: dict[str, str] = {}
        doubts: dict[str, list[str]] = {}
        for row in self._rows(self._data):
            if row["confidence"] == CONFIDENCE_MATCHED and not row["optional"]:
                owner = row["owner_ids"][0]
                seen[owner] = max(row["last"], seen.get(owner, ""))
            if row["says_local"] and row["choice"] != CHOICE_EXPECTED:
                doubts.setdefault(row["owner_ids"][0], []).append(row["domain"])
        for record in report["integrations"]:
            domain = record["domain"]
            if record["connection"] == CONNECTION_CLOUD and record["leaves_home"]:
                if domain in seen:
                    record["evidence"] = EVIDENCE_OBSERVED
                    record["observed_last"] = seen[domain]
            elif domain in doubts and domain != DOMAIN:
                record["dns_doubt"] = doubts[domain]

    def probable_owners(self) -> set[str]:
        """Integrations that a lookup of an internet address probably belongs to.

        Not on the strength of an address in their settings: that may lead home. Nor on
        what other homes said, or on timing alone.
        """
        return {
            record["owners"][0]
            for record in (self._data or {"hosts": {}})["hosts"].values()
            if len(record["owners"]) == 1
            and not record["optional"]
            and record["step"] in (STEP_MATCHED, STEP_CODE, STEP_DOMAIN, STEP_LEARNED)
        }

    def counts(self) -> dict[str, Any]:
        """Totals for diagnostics: no hostnames."""
        view = self.view()
        # Every row, those the panel no longer lists included.
        rows = self._rows(self._data) if self._data and self._matcher else []
        return {
            "confidence": dict(Counter(r["confidence"] for r in rows)),
            "evidence": dict(
                Counter(
                    r["step"] for r in (self._data or {"hosts": {}})["hosts"].values()
                )
            ),
            "timing_check": self._timing_check(),
            "reloads_often": self._learner.reloads_often() if self._learner else [],
            "learning": view["learning"],
            "status": view["status"],
        }


# Strongest first.
_RANK = (
    CONFIDENCE_OWN,
    CONFIDENCE_MATCHED,
    CONFIDENCE_LIKELY,
    CONFIDENCE_POSSIBLY,
    CONFIDENCE_ONE_OF,
    CONFIDENCE_NOT_SET_UP,
    CONFIDENCE_NONE,
)


def _alert(row: dict[str, Any]) -> str | None:
    """Why a row should be brought to the user's attention, if it should."""
    if row["says_local"]:
        return ALERT_LOCAL
    if not row["new"]:
        return None
    if row["confidence"] in (CONFIDENCE_LIKELY, CONFIDENCE_POSSIBLY):
        return ALERT_NEW_PLACE
    # Shared cloud names change often, and one says nothing a user can act on.
    if row["confidence"] in (CONFIDENCE_NONE, CONFIDENCE_NOT_SET_UP) and (
        not row["shared"]
    ):
        return ALERT_UNKNOWN
    return None


def _removed_integrations(hass: HomeAssistant) -> dict[str, str]:
    """Integrations removed lately, and the day each was.

    Home Assistant keeps their entities for 30 days in case they come back. One that
    had no entities leaves no trace, so "not here" doesn't mean "never removed".
    """
    removed: dict[str, str] = {}
    for entity in er.async_get(hass).deleted_entities.values():
        if entity.orphaned_timestamp is not None:
            day = _day(dt_util.utc_from_timestamp(entity.orphaned_timestamp))
            removed[entity.platform] = max(day, removed.get(entity.platform, day))
    return removed


def _left_over(row: dict[str, Any], quiet: str) -> bool:
    """Known, but not set up here, and not looked up since `quiet`."""
    return (
        row["confidence"] == CONFIDENCE_NOT_SET_UP
        and not row["alert"]
        and row["last"] < quiet
    )


def _report_url(row: dict[str, Any]) -> str:
    """A GitHub form filled in with the domain, for the user to check and send.

    Full hostnames are left out: they can hold an account or device number.
    """
    return f"{REPORT_URL}?" + urlencode(
        {
            "template": "dns_lookup.yml",
            "title": f"DNS lookup: {row['domain']}",
            "domain": row["domain"],
            "suggested": ", ".join(row["owners"]) or "Not identified",
            "reason": row["reason"],
        }
    )


def _says_local(record: HostRecord, connections: dict[str, str]) -> bool:
    """An integration that calls itself local, but uses a vendor's host."""
    return (
        len(record["owners"]) == 1
        and record["owners"][0] != DOMAIN
        and not record["optional"]
        and record["step"] in (STEP_MATCHED, STEP_CODE, STEP_DOMAIN)
        and connections.get(record["owners"][0]) == CONNECTION_LOCAL
    )
