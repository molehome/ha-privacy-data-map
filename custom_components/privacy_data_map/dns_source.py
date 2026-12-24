"""Read Home Assistant's own DNS lookups from the user's DNS server.

TelltaleDNS, AdGuard Home and Pi-hole, on the local network only. Off unless the
user adds a server in the integration's options. When on:

- it connects only to the address the user entered, and only if that address is
  on the local network. This is checked on every connection, after the name is
  resolved, and redirects are refused;
- it asks only for lookups made by Home Assistant's own addresses, and drops any
  other row unread;
- it only reads. Each reader lists the only requests it can make in `calls`, and
  anything else is refused before it is sent. The one POST and one DELETE are
  Pi-hole's sign-in and sign-out.

Besides this, only live_medals.py and sharing.py open a connection; a test checks.
"""

from __future__ import annotations

from base64 import b64encode
from collections.abc import Mapping
import contextlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
import re
import socket as socket_module
from types import TracebackType
from typing import Any, ClassVar, Self

import aiohttp
from aiohttp.abc import AbstractResolver, ResolveResult
from aiohttp.resolver import ThreadedResolver
from homeassistant.util.ssl import get_default_context, get_default_no_verify_context
from yarl import URL

TIMEOUT = aiohttp.ClientTimeout(total=30, connect=10)
SIGN_OUT_TIMEOUT = aiohttp.ClientTimeout(total=5)
USER_AGENT = "HomeAssistant-PrivacyDataMap"
PAGE_SIZE = 1000
# One read covers at most a day of one machine's lookups.
# Times kept for each name in one read.
MAX_TIMES = 2000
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
# Every part a number, in decimal or hexadecimal.
_ODD_ADDRESS = re.compile(
    r"(?:0x[0-9a-f]*|\d+)(?:\.(?:0x[0-9a-f]*|\d+))*\.?", re.IGNORECASE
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


class CertificateError(DnsSourceError):
    """The server's certificate isn't trusted, as with one it made itself."""

    key = "bad_certificate"


class RedirectedError(DnsSourceError):
    """The server sent us elsewhere, which is never followed."""

    key = "redirected"


class PermissionMissingError(DnsSourceError):
    """The token can't read the query log."""

    key = "missing_permission"


class HiddenNamesError(DnsSourceError):
    """TelltaleDNS hides the names of Home Assistant's lookups."""

    key = "names_hidden"


class LogOffError(DnsSourceError):
    """AdGuard Home isn't keeping a query log."""

    key = "log_off"


class HiddenClientsError(DnsSourceError):
    """AdGuard Home hides which device made a lookup."""

    key = "clients_hidden"


class PiholeHiddenError(DnsSourceError):
    """Pi-hole's privacy level hides names or devices."""

    key = "pihole_hidden"


class AppPasswordNeededError(DnsSourceError):
    """Pi-hole wants a two-factor code, which only an app password avoids."""

    key = "app_password_needed"


class TooManySessionsError(DnsSourceError):
    """Pi-hole takes no more sign-ins for now."""

    key = "too_many_sessions"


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
        # Pi-hole's own address is usually copied with /admin on the end.
        or url.path.rstrip("/") not in ("", "/admin")
    ):
        raise InvalidUrlError
    if parse_ip(url.host) is None:
        # Another way to write an IPv4 address, such as 134744072 for 8.8.8.8. The
        # connection wouldn't ask LocalResolver about it.
        if _ODD_ADDRESS.fullmatch(url.host):
            raise InvalidUrlError
    elif not is_local(url.host):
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
    # When, for the most recent ones.
    times: list[float] = field(default_factory=list)


@dataclass(slots=True)
class ReadResult:
    """What one read found."""

    hosts: dict[str, HostSeen] = field(default_factory=dict)
    # Some cluster nodes didn't answer, so lookups may be missing.
    missing_nodes: bool = False
    # There were more lookups than one read takes.
    truncated: bool = False
    # The latest lookup whose name TelltaleDNS had hidden.
    hidden_last: datetime | None = None

    @property
    def hidden(self) -> bool:
        """Whether names were still hidden at the end of the period.

        TelltaleDNS hides them as it stores them, so those rows stay hidden for
        good. A later readable name shows that hiding was turned off since.
        """
        return self.hidden_last is not None and not any(
            seen.last > self.hidden_last for seen in self.hosts.values()
        )

    def add(self, name: str, when: datetime, blocked: bool) -> None:
        """Fold one lookup in."""
        if seen := self.hosts.get(name):
            seen.first = min(seen.first, when)
            seen.last = max(seen.last, when)
            seen.blocked = seen.blocked and blocked
        else:
            seen = self.hosts[name] = HostSeen(when, when, blocked)
        # Servers answer newest first.
        if len(seen.times) < MAX_TIMES:
            seen.times.append(when.timestamp())


class DnsSource:
    """A read-only client for one DNS server. Each server has a subclass."""

    # As shown to the user.
    name: ClassVar[str]
    # Every request this reader can make: method and path.
    calls: ClassVar[frozenset[tuple[str, str]]]

    def __init__(
        self,
        url: str,
        secret: str,
        addresses: list[str],
        verify_ssl: bool = True,
        username: str = "",
    ) -> None:
        """Check the address again; nothing is sent until a read."""
        self._base = URL(clean_url(url))
        self._secret = secret
        self._username = username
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
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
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
        """Sign out if needed and close the connection."""
        try:
            await self.async_finish()
        finally:
            await self._session.close()

    async def async_finish(self) -> None:
        """Called after a run of reads, to leave nothing open on the server."""

    async def async_read(
        self, start: datetime, end: datetime, max_pages: int = MAX_PAGES
    ) -> ReadResult:
        """Read Home Assistant's lookups between two times."""
        raise NotImplementedError

    async def _call(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        body: dict[str, str] | None = None,
        timeout: aiohttp.ClientTimeout = TIMEOUT,
    ) -> tuple[int, Any]:
        """Make one listed request. Returns the status, and the answer if it is 200."""
        if (method, path) not in self.calls:
            raise ValueError(f"{method} {path} is not a request this reader makes")
        try:
            async with self._session.request(
                method,
                self._base / path,
                params=params,
                headers=headers,
                json=body,
                timeout=timeout,
                allow_redirects=False,
            ) as res:
                if 300 <= res.status < 400:
                    raise RedirectedError("the server redirects to another address")
                if res.status != 200:
                    return res.status, None
                data = bytearray()
                async for chunk in res.content.iter_chunked(65536):
                    data += chunk
                    if len(data) > MAX_BYTES:
                        raise DnsSourceError("the answer was too large")
        except aiohttp.ClientConnectorCertificateError as err:
            raise CertificateError("the certificate isn't trusted") from err
        except aiohttp.ClientConnectorError as err:
            if isinstance(err.os_error, NotLocalError):
                raise NotLocalError("the server is not on the local network") from err
            raise DnsSourceError("could not connect") from err
        except aiohttp.ClientError as err:
            raise DnsSourceError("could not connect") from err
        except TimeoutError as err:
            raise DnsSourceError("the server took too long to answer") from err
        return 200, self._decode(data)

    def _decode(self, data: bytearray) -> dict[str, Any]:
        from homeassistant.util.json import json_loads

        try:
            page = json_loads(bytes(data))
        except ValueError as err:
            raise self._wrong_answer() from err
        if not isinstance(page, dict):
            raise self._wrong_answer()
        return page

    def _wrong_answer(self) -> DnsSourceError:
        return DnsSourceError(f"this is not a {self.name} answer")

    def _rows(self, page: dict[str, Any], key: str) -> list[dict[str, Any]]:
        rows = page.get(key)
        if not isinstance(rows, list):
            raise self._wrong_answer()
        return [row for row in rows if isinstance(row, dict)]


class TelltaleSource(DnsSource):
    """One TelltaleDNS server or cluster. The token needs only querylog:read."""

    name = "TelltaleDNS"
    calls = frozenset({("GET", "api/v1/queries")})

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
                for row in self._rows(page, "items"):
                    self._add_row(result, row, address)
                cursor = page.get("nextCursor")
                if not cursor:
                    break
            else:
                result.truncated = True
        return result

    def _add_row(
        self,
        result: ReadResult,
        row: dict[str, Any],
        address: IPv4Address | IPv6Address,
    ) -> None:
        """Keep a row only if Home Assistant made the lookup."""
        if parse_ip(str(row.get("client"))) != address:
            return
        name, micros = row.get("name"), row.get("tsUnixMicros")
        when = _from_timestamp(micros, 1_000_000)
        if not isinstance(name, str) or when is None:
            return
        if _HIDDEN_NAME.match(name):
            result.hidden_last = max(when, result.hidden_last or when)
            return
        result.add(
            _clean_name(name),
            when,
            str(row.get("status")).startswith("blocked"),
        )

    async def _get_page(self, query: dict[str, str]) -> dict[str, Any]:
        status, page = await self._call(
            "GET",
            "api/v1/queries",
            params=query,
            headers={"Authorization": f"Bearer {self._secret}"},
        )
        if status == 401:
            raise AuthError("the token was refused")
        if status == 403:
            raise PermissionMissingError("the token can't read the query log")
        if status != 200:
            raise DnsSourceError(f"HTTP {status}")
        return page


class AdGuardSource(DnsSource):
    """One AdGuard Home. It has no read-only accounts, so the sign-in could do more.

    Its log is read from the newest lookup back: it has no start time, and going
    back from a time that isn't exactly a logged lookup's silently skips the log
    file. So the only times sent are ones it returned.
    """

    name = "AdGuard Home"
    calls = frozenset({("GET", "control/querylog"), ("GET", "control/querylog/config")})

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Start with nothing read."""
        super().__init__(*args, **kwargs)
        self._log_checked = False
        # Places in the log passed on the way back, per address. Days are read
        # oldest first, so without these each would start again from now.
        self._marks: dict[str, list[tuple[datetime, str]]] = {}

    async def async_finish(self) -> None:
        """Forget places in the log: files are rotated between runs."""
        self._marks.clear()
        self._log_checked = False

    async def async_read(
        self, start: datetime, end: datetime, max_pages: int = MAX_PAGES
    ) -> ReadResult:
        """Read Home Assistant's lookups between two times."""
        await self._async_check_log()
        result = ReadResult()
        for address in self._addresses:
            if not await self._async_read_address(
                result, address, start, end, max_pages
            ):
                result.truncated = True
        return result

    async def _async_read_address(
        self,
        result: ReadResult,
        address: IPv4Address | IPv6Address,
        start: datetime,
        end: datetime,
        max_pages: int,
    ) -> bool:
        """Read back from end to start. False if there was more than fits."""
        later = [m for m in self._marks.get(str(address), []) if m[0] >= end]
        self._marks[str(address)] = later
        older_than = min(later)[1] if later else ""
        resumed = bool(older_than)
        for _page in range(max_pages):
            # Quotes ask for the whole address, not part of one. No limit is
            # sent: with one, it searches its entire log however long that takes.
            query = {"search": f'"{address}"'}
            if older_than:
                query["older_than"] = older_than
            page = await self._async_get("control/querylog", query)
            rows = self._rows(page, "data")
            for row in rows:
                self._add_row(result, row, address, start, end)
            oldest = str(page.get("oldest") or "")
            if resumed and not rows and not oldest:
                # The place we kept is gone: start again from the newest.
                resumed, older_than = False, ""
                continue
            resumed = False
            reached = _parse_time(oldest)
            if reached is None or reached < start:
                return True
            if oldest == older_than:
                break  # It isn't getting anywhere.
            later.append((reached, oldest))
            older_than = oldest
        return False

    @staticmethod
    def _add_row(
        result: ReadResult,
        row: dict[str, Any],
        address: IPv4Address | IPv6Address,
        start: datetime,
        end: datetime,
    ) -> None:
        """Keep a row only if Home Assistant made the lookup, in this period."""
        if parse_ip(str(row.get("client"))) != address:
            return
        question, when = row.get("question"), _parse_time(row.get("time"))
        name = question.get("name") if isinstance(question, dict) else None
        if not isinstance(name, str) or when is None or not start <= when < end:
            return
        reason = str(row.get("reason"))
        # Safe search sends the lookup elsewhere; it doesn't block it.
        blocked = reason.startswith("Filtered") and reason != "FilteredSafeSearch"
        result.add(_clean_name(name), when, blocked)

    async def _async_check_log(self) -> None:
        """An empty answer must mean no lookups, not that the log is off."""
        if self._log_checked:
            return
        # Versions from before this existed answer 404; read their log as it is.
        config = await self._async_get("control/querylog/config", optional=True)
        if config.get("enabled") is False:
            raise LogOffError("AdGuard Home's query log is turned off")
        if config.get("anonymize_client_ip") is True:
            raise HiddenClientsError("AdGuard Home is hiding devices' addresses")
        self._log_checked = True

    async def _async_get(
        self, path: str, query: dict[str, str] | None = None, *, optional: bool = False
    ) -> dict[str, Any]:
        headers = {}
        if self._username or self._secret:
            login = b64encode(f"{self._username}:{self._secret}".encode()).decode()
            headers["Authorization"] = f"Basic {login}"
        status, page = await self._call("GET", path, params=query, headers=headers)
        # Earlier versions answer 403 to a wrong password.
        if status in (401, 403):
            raise AuthError("AdGuard Home refused the user name or password")
        if status == 404 and optional:
            return {}
        if status != 200:
            raise DnsSourceError(f"HTTP {status}")
        return page


class PiholeSource(DnsSource):
    """One Pi-hole, version 6 or later.

    An app password can read but not change settings. Pi-hole allows only a few
    sessions at once, so every run of reads ends by signing out.
    """

    name = "Pi-hole"
    calls = frozenset(
        {
            ("POST", "api/auth"),
            ("DELETE", "api/auth"),
            ("GET", "api/info/ftl"),
            ("GET", "api/queries"),
        }
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Start signed out."""
        super().__init__(*args, **kwargs)
        self._sid: str | None = None
        self._signed_in = False
        self._level_checked = False

    async def async_finish(self) -> None:
        """Sign out, so the session doesn't keep someone else from signing in."""
        sid, self._sid = self._sid, None
        self._signed_in = self._level_checked = False
        if sid is not None:
            with contextlib.suppress(DnsSourceError):
                await self._call(
                    "DELETE",
                    "api/auth",
                    headers={"X-FTL-SID": sid},
                    timeout=SIGN_OUT_TIMEOUT,
                )

    async def async_read(
        self, start: datetime, end: datetime, max_pages: int = MAX_PAGES
    ) -> ReadResult:
        """Read Home Assistant's lookups between two times."""
        await self._async_check_level()
        result = ReadResult()
        for address in self._addresses:
            # The last day or so is in memory, and only reaches the disk later.
            in_memory_from = await self._async_read_pages(
                result, address, start, end, max_pages, disk=False
            )
            if start.timestamp() < in_memory_from:
                await self._async_read_pages(
                    result, address, start, end, max_pages, disk=True
                )
        return result

    async def _async_read_pages(
        self,
        result: ReadResult,
        address: IPv4Address | IPv6Address,
        start: datetime,
        end: datetime,
        max_pages: int,
        *,
        disk: bool,
    ) -> float:
        """Read from memory or disk. Returns the time memory goes back to."""
        in_memory_from = float("inf")
        query = {
            "client_ip": str(address),
            "from": f"{start.timestamp():.6f}",
            "until": f"{end.timestamp():.6f}",
            "length": str(PAGE_SIZE),
        }
        if disk:
            query["disk"] = "true"
        for _page in range(max_pages):
            page = await self._async_get("api/queries", query)
            # 0 when it holds nothing.
            earliest = page.get("earliest_timestamp") or float("inf")
            if not isinstance(earliest, int | float):
                raise self._wrong_answer()
            in_memory_from = float(earliest)
            rows = self._rows(page, "queries")
            for row in rows:
                self._add_row(result, row, address)
            ids = [row["id"] for row in rows if isinstance(row.get("id"), int)]
            if len(rows) < PAGE_SIZE or not ids or min(ids) < 1:
                break
            # Newest first, so carry on below the oldest one.
            query["cursor"] = str(min(ids) - 1)
        else:
            result.truncated = True
        return in_memory_from

    @staticmethod
    def _add_row(
        result: ReadResult, row: dict[str, Any], address: IPv4Address | IPv6Address
    ) -> None:
        """Keep a row only if Home Assistant made the lookup."""
        client = row.get("client")
        ip = client.get("ip") if isinstance(client, dict) else None
        if parse_ip(str(ip)) != address:
            return
        name, when = row.get("domain"), _from_timestamp(row.get("time"))
        if not isinstance(name, str) or when is None:
            return
        result.add(
            _clean_name(name),
            when,
            str(row.get("status")).startswith(_PIHOLE_BLOCKED),
        )

    async def _async_check_level(self) -> None:
        """An empty answer must mean no lookups, not that they are hidden."""
        if self._level_checked:
            return
        info = (await self._async_get("api/info/ftl")).get("ftl")
        if not isinstance(info, dict):
            raise self._wrong_answer()
        if info.get("privacy_level"):
            raise PiholeHiddenError("Pi-hole's privacy level hides lookups")
        self._level_checked = True

    async def _async_get(
        self, path: str, query: dict[str, str] | None = None
    ) -> dict[str, Any]:
        for _attempt in range(2):
            fresh = not self._signed_in
            await self._async_sign_in()
            headers = {"X-FTL-SID": self._sid} if self._sid else {}
            status, page = await self._call("GET", path, params=query, headers=headers)
            if status != 401:
                break
            # The session may have ended early. Sign in again, once.
            self._sid, self._signed_in = None, False
            if fresh:
                break
        if status == 401:
            raise AuthError("Pi-hole refused the password")
        if status != 200:
            raise DnsSourceError(f"HTTP {status}")
        return page

    async def _async_sign_in(self) -> None:
        """Get a session, unless this Pi-hole has no password."""
        if self._signed_in:
            return
        if self._secret:
            status, page = await self._call(
                "POST", "api/auth", body={"password": self._secret}
            )
            if status == 400:
                raise AppPasswordNeededError("Pi-hole asks for a two-factor code")
            if status == 401:
                raise AuthError("Pi-hole refused the password")
            if status == 429:
                raise TooManySessionsError("Pi-hole has too many sessions open")
            if status != 200:
                raise DnsSourceError(f"HTTP {status}")
            session = page.get("session")
            if not isinstance(session, dict) or not session.get("valid"):
                raise self._wrong_answer()
            # None when no password is set on the Pi-hole.
            self._sid = session.get("sid")
        self._signed_in = True


# Query statuses that mean the lookup was stopped.
_PIHOLE_BLOCKED = (
    "GRAVITY",
    "REGEX",
    "DENYLIST",
    "EXTERNAL_BLOCKED",
    "SPECIAL_DOMAIN",
    "DBBUSY",
)

SERVER_TELLTALE = "telltale"
SERVER_ADGUARD = "adguard"
SERVER_PIHOLE = "pihole"
SOURCES: dict[str, type[DnsSource]] = {
    SERVER_TELLTALE: TelltaleSource,
    SERVER_ADGUARD: AdGuardSource,
    SERVER_PIHOLE: PiholeSource,
}


def _clean_name(name: str) -> str:
    return name.strip().rstrip(".").lower()


def _parse_time(value: Any) -> datetime | None:
    """An RFC 3339 time, or None. Digits beyond microseconds are dropped."""
    try:
        when = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return when if when.tzinfo else None


def _from_timestamp(value: Any, per_second: int = 1) -> datetime | None:
    """A Unix time, or None if it isn't one."""
    if not isinstance(value, int | float):
        return None
    try:
        return datetime.fromtimestamp(value / per_second, UTC)
    except (OSError, OverflowError, ValueError):
        return None


def _rfc3339(when: datetime) -> str:
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


async def async_check(source: DnsSource, now: datetime) -> None:
    """One test read of the last day, raising the reason if it isn't usable."""
    async with source:
        result = await source.async_read(now - timedelta(days=1), now, max_pages=1)
    if result.hidden:
        raise HiddenNamesError("names are hidden by the privacy level")
    if not result.hosts:
        raise NoLookupsError("no lookups from these addresses in the last day")
