"""Opt-in live medal updates: the only network call in this version.

Off by default. It runs only if you turn on "Live medal updates" in the
integration's options. When on, once a day at a random
minute and a few minutes after each start, it downloads one
file of review medal levels from privacydatamap.org:

- a plain GET of one fixed address, with no identifier, version, query string
  or cookie, so the request says nothing about your home or which integrations
  you run (it always fetches the medals for every entry);
- the file is signed with Ed25519 and checked against the public key shipped
  in this integration; anything unsigned, tampered with or malformed is ignored;
- it can only change medal levels. What the map says about data flows still
  ships only in releases.

Nothing is sent but the request itself, which, like any web request, carries
your IP address to the site's host, Cloudflare. If a download fails, the
medals bundled with the release are used. Turning the option off stops it.
No other module in this integration opens a network connection; a test checks.
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
import json
import logging
import random
from typing import Any

import aiohttp
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.util import dt as dt_util

from .const import (
    DATA_LIVE_MEDALS as DATA_LIVE,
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


class LiveMedals:
    """Daily download of signed medal levels, only while the option is on."""

    def __init__(self, hass: HomeAssistant, on_update: Callable[[], None]) -> None:
        """Initialise; nothing is fetched until async_start."""
        self.hass = hass
        self._on_update = on_update
        self._etag: str | None = None
        self._unsubs: list[CALLBACK_TYPE] = []
        self.status: dict[str, Any] = {
            "last_attempt": None,
            "last_result": None,
            "as_of": None,
        }

    @callback
    def async_start(self) -> None:
        """Schedule the first download a few minutes from now, then daily."""
        rng = random.SystemRandom()
        hour, minute, second = rng.randrange(24), rng.randrange(60), rng.randrange(60)
        self._unsubs.append(
            async_call_later(self.hass, rng.randint(60, 600), self._scheduled)
        )
        self._unsubs.append(
            async_track_time_change(
                self.hass, self._scheduled, hour=hour, minute=minute, second=second
            )
        )

    @callback
    def async_stop(self) -> None:
        """Cancel downloads and forget live medals; bundled ones apply again."""
        while self._unsubs:
            self._unsubs.pop()()
        self.hass.data.pop(DATA_LIVE, None)

    async def _scheduled(self, _now: datetime | None = None) -> None:
        await self.async_fetch()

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
        self._etag = etag
        self.hass.data[DATA_LIVE] = data
        self.status["as_of"] = data["as_of"]
        self._on_update()
        return self._result("updated")

    def _result(self, result: str) -> str:
        self.status["last_result"] = result
        return result
