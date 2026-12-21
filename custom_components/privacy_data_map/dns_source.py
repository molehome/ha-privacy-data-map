"""Read Home Assistant's own DNS lookups from TelltaleDNS, on the local network.

Off unless the user adds a DNS server in the integration's options. When on:

- it connects only to the address the user entered, and only if that address is
  on the local network. This is checked on every connection, after the name is
  resolved, and redirects are refused;
- it asks only for lookups made by Home Assistant's own addresses, and drops any
  other row unread;
- it only reads. The token needs one TelltaleDNS permission, querylog:read.

This and live_medals.py are the only modules that open a connection; a test checks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
import re
import socket as socket_module
from types import TracebackType
from typing import Any, Self

import aiohttp
from aiohttp.abc import AbstractResolver, ResolveResult
from aiohttp.resolver import ThreadedResolver
from homeassistant.util.ssl import get_default_context, get_default_no_verify_context
from yarl import URL

TIMEOUT = aiohttp.ClientTimeout(total=30, connect=10)
PAGE_SIZE = 1000
# One read covers at most a day of one machine's lookups.
MAX_PAGES = 300
MAX_BYTES = 4 * 1024 * 1024

# Not ip_address().is_private: that also covers ranges that aren't home networks.
_LOCAL_NETWORKS = tuple(
    ip_network(n)
    for n in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
    )
)
# TelltaleDNS privacy level 1 and above replaces a name with one hashed label.
_HIDDEN_NAME = re.compile(r"^h[0-9a-f]{16}\.?$")


class DnsSourceError(Exception):
    """Reading failed. key is the matching message in the options screen."""

    key = "cannot_connect"


class InvalidUrlError(DnsSourceError):
    """Not a usable http or https address."""

    key = "invalid_url"


class NotLocalError(DnsSourceError, OSError):
    """The server isn't on the local network."""

    key = "not_local"


class AuthError(DnsSourceError):
    """The token was refused."""

    key = "invalid_auth"


class PermissionMissingError(DnsSourceError):
    """The token can't read the query log."""

    key = "missing_permission"


class HiddenNamesError(DnsSourceError):
    """TelltaleDNS hides the names of Home Assistant's lookups."""

    key = "names_hidden"


class NoLookupsError(DnsSourceError):
    """No lookups from these addresses."""

    key = "no_lookups"


def parse_ip(value: str) -> IPv4Address | IPv6Address | None:
    """An address, with IPv4 written as IPv6 unwrapped and any scope removed."""
    try:
        address = ip_address(value.strip().strip("[]").partition("%")[0])
    except ValueError:
        return None
    if isinstance(address, IPv6Address) and address.ipv4_mapped:
        return address.ipv4_mapped
    return address


def is_local(value: str) -> bool:
    """Whether an address is on a home network or this machine."""
    address = parse_ip(value)
    return address is not None and any(address in net for net in _LOCAL_NETWORKS)


def clean_url(value: str) -> str:
    """Return scheme, host and port of the server, refusing anything else."""
    try:
        url = URL(value.strip())
        port = url.port
    except ValueError as err:
        raise InvalidUrlError from err
    if (
        url.scheme not in ("http", "https")
        or not url.host
        or url.user
        or url.password
        or url.query_string
        or url.fragment
        or url.path not in ("", "/")
    ):
        raise InvalidUrlError
    if parse_ip(url.host) is not None and not is_local(url.host):
        raise NotLocalError
    return str(URL.build(scheme=url.scheme, host=url.host, port=port))


class LocalResolver(AbstractResolver):
    """Resolve names, refusing any that point outside the local network."""

    def __init__(self) -> None:
        """Use the system resolver."""
        self._resolver = ThreadedResolver()

    async def resolve(
        self,
        host: str,
        port: int = 0,
        family: socket_module.AddressFamily = socket_module.AF_INET,
    ) -> list[ResolveResult]:
        """Resolve, then check every answer."""
        results = await self._resolver.resolve(host, port, family)
        if not results or not all(is_local(r["host"]) for r in results):
            raise NotLocalError(f"{host} is not on the local network")
        return results

    async def close(self) -> None:
        """Release the resolver."""
        await self._resolver.close()


@dataclass(slots=True)
class HostSeen:
    """One name's lookups in a read. Times stay in memory."""

    first: datetime
    last: datetime
    # Every lookup was blocked by the DNS server.
    blocked: bool


@dataclass(slots=True)
class ReadResult:
    """What one read found."""

    hosts: dict[str, HostSeen] = field(default_factory=dict)
    # Some cluster nodes didn't answer, so lookups may be missing.
    missing_nodes: bool = False
    # There were more lookups than one read takes.
    truncated: bool = False
    hidden: bool = False

    def add(self, name: str, when: datetime, blocked: bool) -> None:
        """Fold one lookup in."""
        if seen := self.hosts.get(name):
            seen.first = min(seen.first, when)
            seen.last = max(seen.last, when)
            seen.blocked = seen.blocked and blocked
        else:
            self.hosts[name] = HostSeen(when, when, blocked)


class TelltaleSource:
    """A read-only client for one TelltaleDNS server or cluster."""

    def __init__(
        self, url: str, token: str, addresses: list[str], verify_ssl: bool = True
    ) -> None:
        """Check the address again; nothing is sent until a read."""
        self._base = URL(clean_url(url))
        self._token = token
        self._addresses = [a for a in map(parse_ip, addresses) if a is not None]
        self._session = aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(
                resolver=LocalResolver(),
                ssl=get_default_context()
                if verify_ssl
                else get_default_no_verify_context(),
                limit=2,
            ),
            cookie_jar=aiohttp.DummyCookieJar(),
            timeout=TIMEOUT,
            trust_env=False,
        )

    async def __aenter__(self) -> Self:
        """Use as a context manager for a single check."""
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the connection."""
        await self.async_close()

    async def async_close(self) -> None:
        """Close the connection."""
        await self._session.close()

    async def async_read(
        self, start: datetime, end: datetime, max_pages: int = MAX_PAGES
    ) -> ReadResult:
        """Read Home Assistant's lookups between two times."""
        result = ReadResult()
        for address in self._addresses:
            cursor: str | None = None
            for _page in range(max_pages):
                query = {
                    "client": str(address),
                    "from": _rfc3339(start),
                    "to": _rfc3339(end),
                    "limit": str(PAGE_SIZE),
                }
                if cursor:
                    query["cursor"] = cursor
                page = await self._get_page(query)
                result.missing_nodes |= bool(page.get("missingNodes"))
                for row in page["items"]:
                    self._add_row(result, row, address)
                cursor = page.get("nextCursor")
                if not cursor:
                    break
            else:
                result.truncated = True
        return result

    def _add_row(
        self, result: ReadResult, row: Any, address: IPv4Address | IPv6Address
    ) -> None:
        """Keep a row only if Home Assistant made the lookup."""
        if not isinstance(row, dict) or parse_ip(str(row.get("client"))) != address:
            return
        name, micros = row.get("name"), row.get("tsUnixMicros")
        if not isinstance(name, str) or not isinstance(micros, int):
            return
        if _HIDDEN_NAME.match(name):
            result.hidden = True
            return
        result.add(
            name.strip().rstrip(".").lower(),
            datetime.fromtimestamp(micros / 1_000_000, UTC),
            str(row.get("status")).startswith("blocked"),
        )

    async def _get_page(self, query: dict[str, str]) -> dict[str, Any]:
        url = self._base / "api/v1/queries"
        try:
            async with self._session.get(
                url,
                params=query,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Accept": "application/json",
                },
                allow_redirects=False,
            ) as res:
                if res.status == 401:
                    raise AuthError("the token was refused")
                if res.status == 403:
                    raise PermissionMissingError("the token can't read the query log")
                if res.status != 200:
                    raise DnsSourceError(f"HTTP {res.status}")
                body = bytearray()
                async for chunk in res.content.iter_chunked(65536):
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise DnsSourceError("the answer was too large")
                page = _decode(body)
        except aiohttp.ClientConnectorError as err:
            if isinstance(err.os_error, NotLocalError):
                raise NotLocalError("the server is not on the local network") from err
            raise DnsSourceError("could not connect") from err
        except aiohttp.ClientError as err:
            raise DnsSourceError("could not connect") from err
        except TimeoutError as err:
            raise DnsSourceError("the server took too long to answer") from err
        if not isinstance(page, dict) or not isinstance(page.get("items"), list):
            raise DnsSourceError("this is not a TelltaleDNS answer")
        return page


def _decode(body: bytearray) -> Any:
    from homeassistant.util.json import json_loads

    try:
        return json_loads(bytes(body))
    except ValueError as err:
        raise DnsSourceError("this is not a TelltaleDNS answer") from err


def _rfc3339(when: datetime) -> str:
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


async def async_check(
    url: str, token: str, addresses: list[str], verify_ssl: bool, now: datetime
) -> None:
    """One test read of the last day, raising the reason if it isn't usable."""
    async with TelltaleSource(url, token, addresses, verify_ssl) as source:
        result = await source.async_read(now - timedelta(days=1), now, max_pages=1)
    if result.hidden:
        raise HiddenNamesError("names are hidden by the privacy level")
    if not result.hosts:
        raise NoLookupsError("no lookups from these addresses in the last day")
