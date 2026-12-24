"""Opt-in sharing with the Privacy Data Map project: two kinds, each off by default.

**Health report.** Once a week, whether Privacy Data Map works here: versions, the
kind of DNS server, the kind of error if any, and results in bands. The fields are
fixed in HEALTH_FIELDS. The site adds one to a total for each and keeps no report.

**Shared answers.** When reloading an integration showed which one looks up an
address nothing else explains, the hash of that pair. Each is sent on its own, at
its own random time, so two can't be seen to come from one home. Once ten homes
have sent the same hash, the site may ask for the names behind it, and one home
sends that domain and integration.

Never sent: a list of integrations, full hostnames, addresses, entity names, the
country, any ID, or anything that ties one message to another. Left out before
hashing: any domain found in the user's own settings, names under a shared or
dynamic DNS service (myhouse.duckdns.org), and integrations that aren't public.

So that nobody has to take our word for it, each message is written to a log on this
Home Assistant before it leaves, as the exact text sent. Afterwards the log gains the
request's real headers and what the site said it kept. The Sharing tab shows it all.

Like any web request, each one reaches the site's host, Cloudflare, from the home's
IP address. This module, live_medals.py
and dns_source.py are the only ones that open a connection; a test checks.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import hashlib
import json
import logging
import random
import re
from typing import TYPE_CHECKING, Any, TypedDict

import aiohttp
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.system_info import async_get_system_info
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DNS_SERVER,
    DOMAIN,
    KB_LINK,
    LIVE_MEDALS_PRIVACY_LINK,
    SHARE_ANSWER_URL,
    SHARE_CODE_LINK,
    SHARE_HEALTH_URL,
    SHARE_NAME_URL,
    SHARE_PRIVACY_LINK,
    SHARE_SITE,
)
from .dns_source import SERVER_TELLTALE
from .live_medals import USER_AGENT, read_up_to

if TYPE_CHECKING:
    from .coordinator import PrivacyDataMapCoordinator

_LOGGER = logging.getLogger(__name__)

TIMEOUT = aiohttp.ClientTimeout(total=30)
MAX_REPLY = 4096
CHECK_EVERY = timedelta(minutes=10)
WEEK = timedelta(days=7)
RETRY = timedelta(days=1)
# The site forgets an answer after 100 days, so one that still holds is sent again.
REPEAT_ANSWER = timedelta(days=90)
MAX_LOG = 500
# What the site says it kept: a few short lines.
MAX_KEPT = 20
MAX_KEPT_LINE = 200

STORAGE_KEY = f"{DOMAIN}.sharing"
STORAGE_VERSION = 1

# Exactly what a health report holds. A test pins this, and the site refuses more.
HEALTH_FIELDS = (
    "v",
    "pdm",
    "ha",
    "install",
    "dns",
    "reading",
    "learning",
    "matched",
    "likely",
    "unidentified",
    "reload_right",
    "reload_wrong",
)
_INSTALLS = {
    "Home Assistant OS": "os",
    "Home Assistant Container": "container",
    "Home Assistant Core": "core",
}
_VERSION = re.compile(r"\d+\.\d+\.\d+((a|b|rc|\.dev)\d+)?")

# Slow on purpose: anyone holding a hash can test guesses, so each should cost them.
HASH_SALT = b"privacydatamap.org/share/v1"
HASH_ROUNDS = 100_000

_RANDOM = random.SystemRandom()


class SharedAnswer(TypedDict):
    """One address and integration, and when it was or will be sent."""

    how: str
    due: str
    sent: str | None
    # Set when the site asks for the names.
    name_due: str | None
    name_sent: str | None


class StoredSharing(TypedDict):
    """On this Home Assistant only."""

    health_due: str | None
    answers: dict[str, SharedAnswer]
    log: list[dict[str, Any]]


def band(count: int) -> str:
    """A range instead of a number, so a report describes many homes."""
    for top, label in ((0, "0"), (5, "1-5"), (20, "6-20"), (50, "21-50")):
        if count <= top:
            return label
    return "51+"


def pair_hash(domain: str, integration: str) -> str:
    """The same in every home, and slow to guess. Run it in the executor."""
    return hashlib.pbkdf2_hmac(
        "sha256", f"{domain}|{integration}".encode(), HASH_SALT, HASH_ROUNDS
    ).hex()


def _soon(low: timedelta, high: timedelta) -> str:
    seconds = _RANDOM.uniform(low.total_seconds(), high.total_seconds())
    return (dt_util.utcnow() + timedelta(seconds=seconds)).isoformat()


def _next_week() -> str:
    """A random moment in the next calendar week, so each week holds one report."""
    now = dt_util.utcnow()
    monday = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(
        days=now.weekday()
    )
    seconds = _RANDOM.uniform(0, (WEEK - timedelta(hours=1)).total_seconds())
    return (monday + WEEK + timedelta(seconds=seconds)).isoformat()


def _is_due(when: str | None) -> bool:
    moment = dt_util.parse_datetime(when or "")
    return moment is not None and moment <= dt_util.utcnow()


async def async_health_report(
    hass: HomeAssistant, coordinator: PrivacyDataMapCoordinator
) -> dict[str, Any]:
    """Build the report as it would be sent now."""
    version = str((await async_get_integration(hass, DOMAIN)).version or "")
    info = await async_get_system_info(hass)
    dns = coordinator.dns
    counts = dns.counts() if dns else {}
    confidence = counts.get("confidence", {})
    check = counts.get("timing_check", {})
    if dns is None:
        reading = learning = "off"
    else:
        reading = dns.status.error_key or ("ok" if dns.status.last_read else "waiting")
        learning = "done" if counts["learning"]["done_on"] else "running"
    return {
        "v": 1,
        "pdm": version if _VERSION.fullmatch(version) else "other",
        "ha": ".".join(str(info["version"]).split(".")[:2]),
        "install": _INSTALLS.get(str(info["installation_type"]), "other"),
        "dns": str(dns.config.get(CONF_DNS_SERVER, SERVER_TELLTALE)) if dns else "none",
        "reading": reading,
        "learning": learning,
        "matched": band(
            confidence.get("matched", 0) + confidence.get("home_assistant", 0)
        ),
        "likely": band(
            sum(confidence.get(k, 0) for k in ("likely", "possibly", "one_of"))
        ),
        "unidentified": band(
            sum(confidence.get(k, 0) for k in ("not_identified", "not_set_up"))
        ),
        "reload_right": band(check.get("right", 0)),
        "reload_wrong": band(check.get("wrong", 0)),
    }


def _store(hass: HomeAssistant) -> Store[StoredSharing]:
    return Store(hass, STORAGE_VERSION, STORAGE_KEY, private=True)


async def async_remove_sharing_store(hass: HomeAssistant) -> None:
    """Delete the log and what was waiting."""
    await _store(hass).async_remove()


class Sharing:
    """Sends what the user agreed to share, and keeps a log of it."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: PrivacyDataMapCoordinator,
        *,
        health: bool,
        answers: bool,
    ) -> None:
        """Initialise. Nothing is sent before async_start, or if both are off."""
        self.hass = hass
        self.coordinator = coordinator
        self.health = health
        self.answers = answers
        self._data: StoredSharing = {"health_due": None, "answers": {}, "log": []}
        self._preview: dict[str, Any] | None = None
        self._version = ""
        self._unsubs: list[CALLBACK_TYPE] = []
        self._lock = asyncio.Lock()
        self._stopped = False

    @property
    def on(self) -> list[str]:
        """What is being shared."""
        return [
            name
            for name, on in (("health", self.health), ("answers", self.answers))
            if on
        ]

    async def async_load(self) -> None:
        """Load the log and what is waiting."""
        if stored := await _store(self.hass).async_load():
            self._data = {**self._data, **stored}  # type: ignore[typeddict-item]
        integration = await async_get_integration(self.hass, DOMAIN)
        self._version = str(integration.version or "")
        self._drop_declined()

    async def async_agree(self, *, health: bool, answers: bool) -> None:
        """Apply the user's choice at once. Off stops everything not yet sent."""
        self.health = health
        self.answers = answers
        async with self._lock:
            self._drop_declined()
            self._plan()
            await _store(self.hass).async_save(self._data)

    def _drop_declined(self) -> None:
        """Forget what was waiting to be sent for a choice that is off."""
        if not self.health:
            self._data["health_due"] = None
        if not self.answers:
            # Agreeing again starts afresh. What was already sent is remembered, so
            # that a home isn't counted twice.
            self._data["answers"] = {
                k: v for k, v in self._data["answers"].items() if v["sent"]
            }

    @callback
    def async_start(self) -> None:
        """Look now and then for something that is due."""
        self._unsubs.append(
            async_call_later(self.hass, _RANDOM.randint(60, 300), self._scheduled)
        )
        self._unsubs.append(
            async_track_time_interval(self.hass, self._scheduled, CHECK_EVERY)
        )

    async def async_stop(self) -> None:
        """Stop. Nothing more is sent, even if a check is under way."""
        self._stopped = True
        while self._unsubs:
            self._unsubs.pop()()

    async def _scheduled(self, _now: datetime | None = None) -> None:
        if not self._lock.locked():
            await self.async_check()

    async def async_check(self) -> None:
        """Send at most one thing that is due."""
        async with self._lock:
            self._preview = await async_health_report(self.hass, self.coordinator)
            if self._stopped or not self.on:
                return
            before = json.dumps(self._data)
            self._plan()
            if self.health and _is_due(self._data["health_due"]):
                await self._send_health(self._preview)
            elif self.answers:
                await self._send_one_answer()
            if json.dumps(self._data) != before:
                await _store(self.hass).async_save(self._data)

    def _found(self) -> dict[str, str]:
        """What could be shared now: "domain|integration" to how it was found."""
        dns = self.coordinator.dns
        return dns.shareable if dns else {}

    def _plan(self) -> None:
        """Give everything new its own random time, an hour or more from now."""
        if self.health and self._data["health_due"] is None:
            self._data["health_due"] = _soon(timedelta(hours=1), timedelta(days=1))
        if not self.answers:
            return
        found = self._found()
        answers = self._data["answers"]
        for pair in [p for p, a in answers.items() if p not in found]:
            # No longer what this home thinks.
            if not answers[pair]["sent"]:
                del answers[pair]
        for pair, how in found.items():
            if pair in answers:
                answers[pair]["how"] = how
            else:
                answers[pair] = {
                    "how": how,
                    "due": _soon(timedelta(hours=1), WEEK),
                    "sent": None,
                    "name_due": None,
                    "name_sent": None,
                }

    async def _send_health(self, report: dict[str, Any]) -> None:
        result, _reply = await self._send("health", SHARE_HEALTH_URL, report)
        self._data["health_due"] = (
            _next_week()
            if result != "failed"
            else (dt_util.utcnow() + RETRY).isoformat()
        )

    async def _send_one_answer(self) -> None:
        found = self._found()
        for pair, answer in self._data["answers"].items():
            if pair not in found:
                continue
            domain, integration = pair.split("|")
            if _is_due(answer["due"]):
                digest = await self.hass.async_add_executor_job(
                    pair_hash, domain, integration
                )
                body: dict[str, Any] = {"v": 1, "hash": digest, "how": answer["how"]}
                result, reply = await self._send("answer", SHARE_ANSWER_URL, body, pair)
                if result == "failed":
                    answer["due"] = (dt_util.utcnow() + RETRY).isoformat()
                    return
                answer["due"] = (dt_util.utcnow() + REPEAT_ANSWER).isoformat()
                answer["sent"] = dt_util.utcnow().isoformat()
                if reply.get("ask") is True and not answer["name_sent"]:
                    answer["name_due"] = _soon(timedelta(hours=1), timedelta(days=3))
                return
            if _is_due(answer["name_due"]):
                body = {"v": 1, "domain": domain, "integration": integration}
                result, _reply = await self._send("name", SHARE_NAME_URL, body, pair)
                if result == "failed":
                    answer["name_due"] = (dt_util.utcnow() + RETRY).isoformat()
                else:
                    answer["name_due"] = None
                    answer["name_sent"] = dt_util.utcnow().isoformat()
                return

    def _may_send(self, kind: str) -> bool:
        """Asked again right before sending: the user may just have turned it off."""
        return not self._stopped and (self.health if kind == "health" else self.answers)

    async def _send(
        self, kind: str, url: str, body: dict[str, Any], about: str | None = None
    ) -> tuple[str, dict[str, Any]]:
        """Write one message to the log, then send exactly that text."""
        if not self._may_send(kind):
            return "failed", {}
        text = json.dumps(body, separators=(",", ":"))
        entry: dict[str, Any] = {
            "when": dt_util.utcnow().isoformat(),
            "kind": kind,
            # Shown to the user, so a hash can be understood. Not sent.
            "about": about,
            "url": url,
            "text": text,
            "headers": None,
            "result": "sending",
            "kept": None,
        }
        self._data["log"] = [entry, *self._data["log"]][:MAX_LOG]
        # On disk first: nothing leaves without a record of it.
        await _store(self.hass).async_save(self._data)
        entry["result"], reply = await self._post(url, text, entry)
        kept = reply.get("kept")
        if isinstance(kept, list):
            entry["kept"] = [str(k)[:MAX_KEPT_LINE] for k in kept[:MAX_KEPT]]
        return entry["result"], reply

    async def _post(
        self, url: str, text: str, entry: dict[str, Any]
    ) -> tuple[str, dict[str, Any]]:
        """Send some text. Returns sent, refused or failed, and the reply."""
        if not self._may_send(entry["kind"]):
            return "failed", {}
        session = async_get_clientsession(self.hass)
        try:
            async with session.post(
                url,
                data=text.encode(),
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "User-Agent": USER_AGENT,
                },
                timeout=TIMEOUT,
                allow_redirects=False,
            ) as res:
                # As they went out, with those the connection itself added.
                if (request := getattr(res, "request_info", None)) is not None:
                    entry["headers"] = {k: str(v) for k, v in request.headers.items()}
                answer = await read_up_to(res, MAX_REPLY)
                if res.status in (400, 403, 404, 409, 413, 415):
                    return "refused", {}
                if res.status != 200:
                    return "failed", {}
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug("Sharing: could not send: %s", err)
            return "failed", {}
        try:
            reply = json.loads(answer)
        except ValueError:
            reply = None
        return "sent", reply if isinstance(reply, dict) else {}

    async def async_preview(self) -> dict[str, Any]:
        """What would be sent now, to show before anything is turned on."""
        self._preview = await async_health_report(self.hass, self.coordinator)
        return {"health": self._preview, "answers": sorted(self._found())}

    def view(self) -> dict[str, Any]:
        """Everything the Sharing tab shows."""
        waiting = {
            pair: answer
            for pair, answer in self._data["answers"].items()
            if self.answers and not answer["sent"] and pair in self._found()
        }
        return {
            "health_on": self.health,
            "answers_on": self.answers,
            "health": self._preview,
            "health_due": self._data["health_due"],
            "found": sorted(self._found()),
            "waiting": [
                {"pair": pair, "due": answer["due"]}
                for pair, answer in sorted(waiting.items())
            ],
            "log": self._data["log"],
            "site": SHARE_SITE,
            "privacy_url": SHARE_PRIVACY_LINK,
            "medals_url": LIVE_MEDALS_PRIVACY_LINK,
            "kb_url": KB_LINK,
            "code_url": SHARE_CODE_LINK.format(version=self._version),
        }
