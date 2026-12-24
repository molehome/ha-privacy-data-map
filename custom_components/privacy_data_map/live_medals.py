"""Opt-in live medal updates: a download of review medals, nothing more.

Off by default. It runs only if you turn on "Live medal updates" in the
integration's options. When on, once a day at a random time, or as often as
you choose, it downloads one file of review medal levels from privacydatamap.org:

- a plain GET of one fixed address, with no identifier, version, query string
  or cookie, so the request says nothing about your home or which integrations
  you run (it always fetches the medals for every entry);
- the file is signed with Ed25519 and checked against the public key shipped
  in this integration; anything unsigned, tampered with or malformed is ignored;
- it can only change medal levels. What the map says about data flows still
  ships only in releases.

Nothing is sent but the request itself, which, like any web request, carries
your IP address to the site's host, Cloudflare. If a download fails, the
medals bundled with the release are used. Turning the option off stops it and
deletes the file.
Two other modules open a connection, also only if the user turns them on:
dns_source.py reads a DNS server on the local network, and sharing.py sends what
the Sharing tab shows. A test checks that no others do.
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
import json
import logging
import random
from typing import Any

import aiohttp
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    DATA_LIVE_MEDALS as DATA_LIVE,
    DOMAIN,
    LIVE_MEDALS_PUBLIC_KEY,
    LIVE_MEDALS_URL,
)

_LOGGER = logging.getLogger(__name__)

MAX_BYTES = 512 * 1024
TIMEOUT = aiohttp.ClientTimeout(total=30)
# Sent instead of Home Assistant's default, which names its version.
USER_AGENT = "privacy-data-map"
LEVELS = frozenset({"gold", "silver", "bronze", "disputed", "none"})
# A signed file older than this is not trusted to be current.
MAX_AGE_DAYS = 45
STORAGE_VERSION = 1
STORAGE_KEY = f"{DOMAIN}.live_medals"


class SignatureError(ValueError):
    """The file was not signed with the project's key."""


@contextmanager
def fresh_session(hass: HomeAssistant) -> Iterator[aiohttp.ClientSession]:
    """A session for one request, that takes and sends no cookies.

    Home Assistant's usual one is shared and keeps them, so a cookie could tie one
    message to the next. This one uses the same connections underneath.
    """
    own = async_create_clientsession(
        hass, auto_cleanup=False, cookie_jar=aiohttp.DummyCookieJar()
    )
    try:
        yield own
    finally:
        own.detach()


async def read_up_to(res: aiohttp.ClientResponse, limit: int) -> bytes:
    """Read a reply that may arrive in pieces, but no more than this of it."""
    body = b""
    async for piece in res.content.iter_chunked(limit):
        body += piece
        if len(body) >= limit:
            break
    return body[:limit]


def verify(body: bytes, public_key_b64: str | None = None) -> dict[str, Any]:
    """Check the signature and shape of a downloaded file; return its payload."""
    try:
        envelope = json.loads(body)
        payload = base64.b64decode(envelope["payload"], validate=True)
        signature = base64.b64decode(envelope["sig"], validate=True)
    except (ValueError, KeyError, TypeError, binascii.Error) as err:
        raise ValueError("not a signed medals file") from err
    key = Ed25519PublicKey.from_public_bytes(
        base64.b64decode(public_key_b64 or LIVE_MEDALS_PUBLIC_KEY)
    )
    try:
        key.verify(signature, payload)
    except InvalidSignature as err:
        raise SignatureError("signature does not match") from err
    data = json.loads(payload)
    as_of = dt_util.parse_datetime(str(data.get("as_of")))
    entries = data.get("entries")
    if as_of is None or not isinstance(entries, dict):
        raise ValueError("signed file has no date or entries")
    age = dt_util.utcnow() - as_of
    if age.days > MAX_AGE_DAYS or age.total_seconds() < -3600:
        raise ValueError("signed file is out of date")
    medals = {
        str(domain): {"medal": value["medal"]}
        for domain, value in entries.items()
        if isinstance(value, dict) and value.get("medal") in LEVELS
    }
    return {"as_of": as_of.isoformat(), "entries": medals}


def _store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    return Store(hass, STORAGE_VERSION, STORAGE_KEY, private=True)


async def async_remove_medals_store(hass: HomeAssistant) -> None:
    """Delete the downloaded file and when it was fetched."""
    await _store(hass).async_remove()


class LiveMedals:
    """Regular download of signed medal levels, only while the option is on.

    The file and the time of the next download are kept on this Home Assistant, so
    a restart never means an extra download: "weekly" is once a week.
    """

    def __init__(
        self, hass: HomeAssistant, on_update: Callable[[], None], days: int
    ) -> None:
        """Initialise; nothing is fetched until async_start."""
        self.hass = hass
        self.days = days
        self._on_update = on_update
        self._store = _store(hass)
        self._etag: str | None = None
        self._body: str | None = None
        # The day of the last download that worked.
        self._last_good: str | None = None
        self._unsub: CALLBACK_TYPE | None = None
        self._stopped = False
        self.status: dict[str, Any] = {
            "last_attempt": None,
            "last_result": None,
            "as_of": None,
            "next": None,
            "days": days,
        }

    async def async_load(self) -> None:
        """Pick up the last download, checking its signature again."""
        if not (saved := await self._store.async_load()):
            return
        for key in ("last_attempt", "last_result", "next"):
            self.status[key] = saved.get(key)
        self._last_good = saved.get("last_good")
        if saved.get("days") != self.days:
            self.status["next"] = self._plan()
        if body := saved.get("body"):
            try:
                data = verify(body.encode())
            except ValueError:
                # Too old by now, or changed on disk: fetch it whole, soon.
                self.status["next"] = None
                return
            self._body, self._etag = body, saved.get("etag")
            self.hass.data[DATA_LIVE] = data
            self.status["as_of"] = data["as_of"]

    @callback
    def async_start(self) -> None:
        """Wait for the next download; the first is a few minutes from now."""
        self._schedule()

    async def async_set_days(self, days: int) -> None:
        """Change how often, counted from the last download."""
        self.days = self.status["days"] = days
        self.status["next"] = self._plan()
        self._schedule()
        await self._save()

    @callback
    def async_stop(self) -> None:
        """Cancel downloads; the bundled medals apply again."""
        self._stopped = True
        self._cancel()
        self.hass.data.pop(DATA_LIVE, None)

    @callback
    def _cancel(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    def _plan(self) -> str | None:
        """A random time on the day the next one is due, or None for soon."""
        failed = self.status["last_result"] in {"failed", "rejected"}
        since = self.status["last_attempt"] if failed else self._last_good
        if (start := dt_util.parse_datetime(since or "")) is None:
            return None
        day = dt_util.start_of_local_day(dt_util.as_local(start)) + timedelta(
            days=1 if failed else self.days
        )
        when = day + timedelta(seconds=random.SystemRandom().randrange(86400))
        return dt_util.as_utc(when).isoformat()

    @callback
    def _schedule(self) -> None:
        self._cancel()
        if self._stopped:
            return
        now = dt_util.utcnow()
        due = dt_util.parse_datetime(self.status["next"] or "")
        if due is None or due <= now:
            due = now + timedelta(seconds=random.SystemRandom().randint(60, 600))
            self.status["next"] = due.isoformat()
        self._unsub = async_track_point_in_utc_time(self.hass, self._scheduled, due)

    async def _scheduled(self, _now: datetime | None = None) -> None:
        self._unsub = None
        await self.async_fetch()
        if self._stopped:
            return
        self.status["next"] = self._plan()
        self._schedule()
        await self._save()
        self._on_update()

    async def _save(self) -> None:
        if self._stopped:
            return
        await self._store.async_save(
            {
                **{k: self.status[k] for k in ("last_attempt", "last_result", "next")},
                "days": self.days,
                "last_good": self._last_good,
                "etag": self._etag,
                "body": self._body,
            }
        )

    async def async_fetch(self) -> str:
        """Download once. Returns updated, unchanged, failed or rejected."""
        self.status["last_attempt"] = dt_util.utcnow().isoformat()
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if self._etag:
            headers["If-None-Match"] = self._etag
        try:
            with fresh_session(self.hass) as session:
                async with session.get(
                    LIVE_MEDALS_URL,
                    headers=headers,
                    timeout=TIMEOUT,
                    allow_redirects=False,
                ) as res:
                    if res.status == 304:
                        return self._result("unchanged")
                    if res.status != 200:
                        _LOGGER.debug("Live medals: HTTP %s", res.status)
                        return self._result("failed")
                    body = await read_up_to(res, MAX_BYTES + 1)
                    etag = res.headers.get("ETag")
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug("Live medals: download failed: %s", err)
            return self._result("failed")
        if len(body) > MAX_BYTES:
            return self._result("rejected")
        try:
            data = verify(body)
        except ValueError as err:
            _LOGGER.warning("Live medals ignored: %s", err)
            return self._result("rejected")
        if not self._stopped:  # not turned off while the file was on its way
            self._etag, self._body = etag, body.decode()
            self.hass.data[DATA_LIVE] = data
            self.status["as_of"] = data["as_of"]
        return self._result("updated")

    def _result(self, result: str) -> str:
        self.status["last_result"] = result
        if result in {"updated", "unchanged"}:
            self._last_good = self.status["last_attempt"]
        return result
