"""Keep a baseline of what a home is set up to send, and tell of additions.

The baseline is taken on the first scan and shown on the What you send page. After that,
one alert when an automation, script or anything else we read is added or edited so that it sends something
new, or sends it somewhere new. An edit that changes neither says nothing.

Stored in this Home Assistant only: each one's id, name, recipients, kinds of data,
dates and a fingerprint of its configuration. Never a message, prompt or picture. It
goes into no download, diagnostics file, sensor or shared message; tests check.
"""

from __future__ import annotations

import logging
from typing import Any, NotRequired, TypedDict

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .automation_scan import (
    SENT_LABELS,
    UNKNOWN,
    Sender,
    async_scan_automations,
    sort_sent,
)
from .const import (
    ACTIVITY_AUTOMATION,
    AUTOMATIONS_STORAGE_KEY,
    DOMAIN,
    ISSUE_AUTOMATIONS,
    SIGNAL_ACTIVITY,
)
from .scanner import Report

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
MAX_LOG = 200

ADDED = "added"
CHANGED = "changed"
REMOVED = "removed"
# Nothing was edited: we got better at reading it, or its recipient was set up later.
RECOGNISED = "recognised"


# How each kind is named where the item's own name must not be.
_SOMETHING = {
    "automation": "An automation",
    "script": "A script",
    "helper": "A helper",
    "dashboard": "A dashboard button",
    "alert": "An alert",
    "intent": "A voice command",
    "agent": "An AI agent",
}
# Kinds covered by the first version. Others get their own silent baseline.
_FIRST_KINDS = ["automation", "script"]


class Change(TypedDict):
    """One recipient in a log entry."""

    to: str
    name: str
    before: list[str]
    after: list[str]


class LogEntry(TypedDict):
    """Something that happened to one automation or script."""

    when: str
    key: str
    kind: str
    name: str
    what: str
    changes: list[Change]
    open: bool


class Known(TypedDict):
    """What is remembered about one automation or script."""

    fingerprint: str
    # Recipient: kinds of data already in the baseline or told about.
    sent: dict[str, list[str]]
    # Empty for one that sends nothing.
    name: str
    kind: str
    since: str
    how: str
    # Added or changed while turned off: told about when it is turned on.
    waiting: str | None


class Stored(TypedDict):
    """The whole file."""

    first: str | None
    known: dict[str, Known]
    log: list[LogEntry]
    # Kinds that have had their baseline taken.
    kinds: list[str]
    # Keys of those that couldn't be read and aren't known. None: stored by 0.2.1 or
    # earlier, which didn't keep them.
    unread: NotRequired[list[str] | None]


def _joined(categories: list[str]) -> str:
    names = [SENT_LABELS.get(c, c).lower() for c in categories]
    return " and ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names)


class AutomationWatch:
    """The baseline, the log of changes and the latest scan."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialise. Nothing is read before async_load."""
        self.hass = hass
        self._store: Store[Stored] = Store(
            hass, STORAGE_VERSION, AUTOMATIONS_STORAGE_KEY, private=True
        )
        self._data: Stored = {
            "first": None,
            "known": {},
            "log": [],
            "kinds": [],
            "unread": [],
        }
        self._senders: list[Sender] | None = None

    async def async_load(self) -> None:
        """Load what was stored."""
        if stored := await self._store.async_load():
            self._data = {
                "first": stored.get("first"),
                "known": dict(stored.get("known", {})),
                "log": list(stored.get("log", [])),
                "kinds": list(stored.get("kinds", _FIRST_KINDS)),
                "unread": stored.get("unread"),
            }

    async def async_remove(self) -> None:
        """Delete everything stored."""
        await self._store.async_remove()

    @property
    def open_alerts(self) -> int:
        """How many alerts haven't been reviewed."""
        return sum(1 for entry in self._data["log"] if entry["open"])

    async def async_update(self, report: Report) -> None:
        """Scan, compare with what is known, and tell of anything new."""
        result = await async_scan_automations(self.hass, report)
        if result is None:
            return
        senders, read = result
        self._senders = senders
        had = set(self._data["kinds"])
        now = dt_util.utcnow().isoformat()
        if self._data["first"] is None:
            self._data["first"] = now
        self._carry_over_renamed(senders)

        told: list[LogEntry] = []
        before = self._data.get("unread")
        unread: list[str] = []
        for sender in senders:
            if sender.fingerprint is None:
                # Unreadable now; keep what is known.
                if sender.key not in self._data["known"]:
                    unread.append(sender.key)
                continue
            late = sender.new_to_us if before is None else sender.key in before
            if entry := self._compare(sender, now, sender.kind not in had, late):
                told.append(entry)
        self._data["unread"] = unread
        self._forget_removed(senders, now)

        self._data["kinds"] = sorted(had | read)
        self._data["log"] = self._data["log"][-MAX_LOG:]
        await self._store.async_save(self._data)
        self._update_issue()
        if alerts := [entry for entry in told if entry["open"]]:
            # Kept in Home Assistant's history and often sent to a phone, so no names.
            async_dispatcher_send(
                self.hass,
                SIGNAL_ACTIVITY,
                ACTIVITY_AUTOMATION,
                [text for entry in alerts for text in _without_name(entry)],
            )

    def _compare(
        self, sender: Sender, now: str, first: bool, late: bool
    ) -> LogEntry | None:
        """Update what is known about one, and return what to log.

        First: the baseline of its kind. Late: it was there, but we couldn't read it.
        """
        known = self._data["known"].get(sender.key)
        late = late and known is None
        now_sent = {to: sort_sent(send.certain) for to, send in sender.sends.items()}
        edited = known is None or known["fingerprint"] != sender.fingerprint
        before = known["sent"] if known else {}
        new = {
            to: kinds
            for to, kinds in now_sent.items()
            if to not in before or set(kinds) - set(before[to])
        }
        waiting = known["waiting"] if known else None
        if edited and not first and not late and new:
            waiting = ADDED if known is None else waiting or CHANGED
        if not new:
            waiting = None

        entry: LogEntry | None = None
        what = None
        if new and not first:
            if waiting and sender.is_on:
                what = waiting
            elif not waiting and set(new) != {UNKNOWN}:
                # An unknown recipient may only be an integration still starting.
                what = RECOGNISED
        if what:
            entry = {
                "when": now,
                "key": sender.key,
                "kind": sender.kind,
                "name": sender.name,
                "what": what,
                "changes": [
                    {
                        "to": to,
                        "name": sender.sends[to].name,
                        "before": before.get(to, []),
                        "after": kinds,
                    }
                    for to, kinds in new.items()
                ],
                "open": what != RECOGNISED,
            }
            self._data["log"].append(entry)

        if waiting and not what:
            sent = before  # Not told yet.
        elif edited:
            sent = now_sent  # So that something taken out and put back is told again.
        else:
            # Not edited: a recipient missing now may be an integration that is down.
            sent = {
                to: sort_sent(set(before.get(to, [])) | set(now_sent.get(to, [])))
                for to in {**before, **now_sent}
                if to in before or to != UNKNOWN
            }
        self._data["known"][sender.key] = {
            "fingerprint": sender.fingerprint or "",
            "sent": sent,
            "name": sender.name if sent or now_sent else "",
            "kind": sender.kind,
            "since": now if what or known is None else known["since"],
            "how": ("baseline" if first else what or (RECOGNISED if late else ADDED))
            if what or known is None
            else known["how"],
            "waiting": None if what else waiting,
        }
        return entry

    def _carry_over_renamed(self, senders: list[Sender]) -> None:
        """YAML without an id gets a new entity when renamed. That is no addition."""
        known = self._data["known"]
        present = {sender.key for sender in senders}
        gone = {
            (item["kind"], item["fingerprint"]): key
            for key, item in known.items()
            if key not in present
        }
        for sender in senders:
            if sender.key not in known and sender.fingerprint:
                old = gone.pop((sender.kind, sender.fingerprint), None)
                if old:
                    known[sender.key] = known.pop(old)

    def _forget_removed(self, senders: list[Sender], now: str) -> None:
        # Nothing loaded at all is more likely a broken file than an empty home.
        kinds = {sender.kind for sender in senders}
        present = {sender.key for sender in senders}
        for key, item in list(self._data["known"].items()):
            if key in present or item["kind"] not in kinds:
                continue
            del self._data["known"][key]
            if item["sent"]:
                for entry in self._data["log"]:
                    if entry["key"] == key:
                        entry["open"] = False
                self._data["log"].append(
                    {
                        "when": now,
                        "key": key,
                        "kind": item["kind"],
                        "name": item["name"],
                        "what": REMOVED,
                        "changes": [],
                        "open": False,
                    }
                )

    @callback
    def _update_issue(self) -> None:
        alerts = [entry for entry in self._data["log"] if entry["open"]]
        if not alerts:
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_AUTOMATIONS)
            return
        # Anyone with an account can read a repair, so it doesn't name what sends it.
        lines = [
            f"- {_plain(text)}" for entry in alerts for text in _without_name(entry)
        ]
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            ISSUE_AUTOMATIONS,
            is_fixable=True,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_AUTOMATIONS,
            translation_placeholders={
                "count": str(len(alerts)),
                "sends": "\n".join(lines),
            },
        )

    async def async_review(self) -> None:
        """Mark every alert as reviewed. They stay in the log."""
        for entry in self._data["log"]:
            entry["open"] = False
        await self._store.async_save(self._data)
        self._update_issue()

    async def async_clear(self) -> None:
        """Empty the log. The baseline stays, so nothing alerts twice."""
        self._data["log"] = []
        await self._store.async_save(self._data)
        self._update_issue()

    def view(self) -> dict[str, Any] | None:
        """For the panel, which only administrators can open."""
        if self._senders is None:
            return None
        rows = []
        for sender in self._senders:
            known = self._data["known"].get(sender.key)
            if not sender.sends or known is None:
                continue
            rows.append(
                {
                    "key": sender.key,
                    "kind": sender.kind,
                    "entity_id": sender.entity_id,
                    "name": sender.name,
                    "on": sender.is_on,
                    "since": known["since"],
                    "how": known["how"],
                    "sends": [
                        {
                            "to": send.to,
                            "name": send.name,
                            "certain": sort_sent(send.certain),
                            "likely": sort_sent(send.likely),
                            "sure": send.sure,
                            "actions": sorted(send.actions),
                            "helpers": sorted(send.helpers),
                        }
                        for send in sorted(
                            sender.sends.values(), key=lambda s: s.name.lower()
                        )
                    ],
                }
            )
        rows.sort(key=lambda row: row["name"].lower())
        return {
            "first": self._data["first"],
            "labels": SENT_LABELS,
            "rows": rows,
            "log": list(reversed(self._data["log"])),
            "total": len(self._senders),
            "stay": sum(1 for sender in self._senders if sender.stays),
            "unread": sorted(s.name for s in self._senders if s.fingerprint is None),
        }


def _plain(name: str) -> str:
    """A name can't add formatting to the repair card."""
    return "".join(c for c in name if c not in "[]()<>*_`#|\\\r\n")


def _describe(change: Change) -> str:
    what = _joined(change["after"]) if change["after"] else "something we can't see"
    if change["to"] == UNKNOWN:
        return f"{what}, but we can't tell where"
    return f"{what} to {change['name']}"


def _without_name(entry: LogEntry) -> list[str]:
    who = _SOMETHING.get(entry["kind"], "Something")
    return [f"{who} now sends {_describe(change)}" for change in entry["changes"]]
