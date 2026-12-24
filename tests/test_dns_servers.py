"""Reading AdGuard Home and Pi-hole.

The stand-ins below copy how AdGuard Home 1.0.3 and Pi-hole FTL 6.9.1 answer,
including the parts that would lose lookups or lock the owner out. The same
readers are run against the real servers by test_dns_real_servers.py.
"""

from __future__ import annotations

from base64 import b64decode
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.privacy_data_map.const import (
    CONF_DNS,
    DATA_DNS_TOKEN,
    DATA_DNS_USERNAME,
    DOMAIN,
)
from custom_components.privacy_data_map.dns_source import (
    AdGuardSource,
    AppPasswordNeededError,
    AuthError,
    DnsSourceError,
    HiddenClientsError,
    InvalidUrlError,
    LogOffError,
    PiholeHiddenError,
    PiholeSource,
    ReadResult,
    RedirectedError,
    TooManySessionsError,
    clean_url,
    parse_ip,
)

pytestmark = pytest.mark.usefixtures("socket_enabled")

HA = "192.168.1.5"
TV = "192.168.1.77"
SECRET = "correct horse"
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)


class FakeAdGuard:
    """GET /control/querylog and its config, newest first."""

    def __init__(self) -> None:
        """Start with an empty log."""
        self.log: list[tuple[datetime, str, str, str]] = []
        self.config: dict[str, Any] | None = {
            "enabled": True,
            "anonymize_client_ip": False,
        }
        self.calls: list[dict[str, str]] = []
        self.page = 500
        # How many entries it looks through before answering with what it has.
        self.scan = 50_000
        self.redirect = False
        self.refused = 401
        self.login: str | None = f"admin:{SECRET}"
        self.url = ""

    def look_up(
        self,
        name: str,
        when: datetime,
        client: str = HA,
        reason: str = "NotFilteredNotFound",
    ) -> None:
        """Log one lookup."""
        self.log.append((when, name, client, reason))

    def _refuse(self, request: web.Request) -> web.Response | None:
        if self.redirect:
            return web.Response(status=302, headers={"Location": "https://x/"})
        sent = request.headers.get("Authorization", "").removeprefix("Basic ")
        if self.login is not None and b64decode(sent).decode() != self.login:
            return web.Response(status=self.refused)
        return None

    async def get_config(self, request: web.Request) -> web.Response:
        """Whether the log is on."""
        if refused := self._refuse(request):
            return refused
        if self.config is None:
            return web.Response(status=404)
        return web.json_response(self.config)

    async def get_log(self, request: web.Request) -> web.Response:
        """Search back from the newest, or from an exact entry."""
        if refused := self._refuse(request):
            return refused
        query = dict(request.query)
        self.calls.append(query)
        entries = sorted(self.log, reverse=True)
        if raw := query.get("older_than"):
            times = [_nano(e[0]) for e in entries]
            # The trap: a time that isn't an entry's finds nothing, silently.
            entries = [e for e in entries if _nano(e[0]) < raw] if raw in times else []
        looked_at = entries[: self.scan]
        found = [e for e in looked_at if f'"{e[2]}"' == query["search"]]
        oldest = looked_at[-1][0] if len(looked_at) < len(entries) else None
        found = found[: self.page]
        if found:
            oldest = found[-1][0]
        return web.json_response(
            {
                "data": [
                    {
                        "client": client,
                        "question": {"name": name, "type": "A", "class": "IN"},
                        "reason": reason,
                        "time": _nano(when),
                    }
                    for when, name, client, reason in found
                ],
                "oldest": _nano(oldest) if oldest else "",
            }
        )


def _nano(when: datetime) -> str:
    """Nanoseconds and a local offset, as Go writes them."""
    local = when + timedelta(hours=2)
    return local.strftime("%Y-%m-%dT%H:%M:%S.%f789+02:00")


class FakePihole:
    """Sessions, and queries held in memory and on disk."""

    def __init__(self) -> None:
        """Start with nothing logged."""
        self.log: list[dict[str, Any]] = []
        self.in_memory_from = NOW - timedelta(hours=24)
        self.sessions: set[str] = set()
        self.made = 0
        self.max_sessions = 16
        self.password: str | None = SECRET
        self.two_factor = False
        self.level = 0
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.url = ""

    def look_up(
        self, name: str, when: datetime, client: str = HA, status: str = "FORWARDED"
    ) -> None:
        """Log one lookup. Ids start at 0, as on a new Pi-hole."""
        self.log.append(
            {
                "id": len(self.log),
                "time": when.timestamp(),
                "domain": name,
                "client": {"ip": client, "name": None},
                "status": status,
            }
        )

    async def sign_in(self, request: web.Request) -> web.Response:
        """Take a seat."""
        body = await request.json()
        if self.password is None:
            return web.json_response({"session": {"valid": True, "sid": None}})
        if body["password"] != self.password:
            return web.json_response({"session": {"valid": False}}, status=401)
        if self.two_factor:
            return web.json_response({"error": {}}, status=400)
        if len(self.sessions) >= self.max_sessions:
            return web.json_response({"error": {}}, status=429)
        self.made += 1
        sid = f"sid-{self.made}"
        self.sessions.add(sid)
        return web.json_response({"session": {"valid": True, "sid": sid}})

    async def sign_out(self, request: web.Request) -> web.Response:
        """Give the seat back."""
        self.sessions.discard(request.headers["X-FTL-SID"])
        return web.Response(status=204)

    def _signed_in(self, request: web.Request) -> bool:
        return self.password is None or request.headers.get("X-FTL-SID") in (
            self.sessions
        )

    async def info(self, request: web.Request) -> web.Response:
        """The privacy level."""
        if not self._signed_in(request):
            return web.json_response({}, status=401)
        return web.json_response({"ftl": {"privacy_level": self.level}})

    async def queries(self, request: web.Request) -> web.Response:
        """Filter and page like the real endpoint."""
        if not self._signed_in(request):
            return web.json_response({}, status=401)
        query = dict(request.query)
        self.calls.append(("disk" if "disk" in query else "memory", query))
        start, end = float(query["from"]), float(query["until"])
        rows = [
            q
            for q in reversed(self.log)
            if start <= q["time"] < end
            and q["client"]["ip"] == query["client_ip"]
            and q["id"] <= int(query.get("cursor", len(self.log)))
            and ("disk" in query or q["time"] >= self.in_memory_from.timestamp())
        ]
        return web.json_response(
            {
                "queries": rows[: int(query["length"])],
                "cursor": len(self.log),
                "earliest_timestamp": self.in_memory_from.timestamp(),
            }
        )


async def _serve(fake: Any, routes: list[web.RouteDef]) -> TestServer:
    app = web.Application()
    app.router.add_routes(routes)
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    fake.url = str(server.make_url("")).rstrip("/")
    return server


@pytest.fixture(name="adguard")
async def adguard_fixture() -> AsyncIterator[FakeAdGuard]:
    """An AdGuard Home stand-in."""
    fake = FakeAdGuard()
    server = await _serve(
        fake,
        [
            web.get("/control/querylog", fake.get_log),
            web.get("/control/querylog/config", fake.get_config),
        ],
    )
    yield fake
    await server.close()


@pytest.fixture(name="pihole")
async def pihole_fixture() -> AsyncIterator[FakePihole]:
    """A Pi-hole stand-in."""
    fake = FakePihole()
    server = await _serve(
        fake,
        [
            web.post("/api/auth", fake.sign_in),
            web.delete("/api/auth", fake.sign_out),
            web.get("/api/info/ftl", fake.info),
            web.get("/api/queries", fake.queries),
        ],
    )
    yield fake
    await server.close()


def open_adguard(fake: FakeAdGuard, secret: str = SECRET, **kwargs) -> AdGuardSource:
    return AdGuardSource(fake.url, secret, [HA], username="admin", **kwargs)


def open_pihole(fake: FakePihole, secret: str = SECRET) -> PiholeSource:
    return PiholeSource(fake.url, secret, [HA])


# AdGuard Home


async def test_adguard_reads_only_home_assistant(adguard: FakeAdGuard) -> None:
    """Names, times and blocking; other devices and other times are left out."""
    adguard.look_up("API.Hive.example", NOW - timedelta(minutes=9))
    adguard.look_up("api.hive.example", NOW - timedelta(minutes=2))
    for reason, name in (
        ("FilteredBlackList", "ads.example"),
        ("FilteredBlockedService", "service.example"),
        ("FilteredSafeSearch", "search.example"),
        ("Rewrite", "rewritten.example"),
        ("NotFilteredWhiteList", "allowed.example"),
    ):
        adguard.look_up(name, NOW - timedelta(minutes=5), reason=reason)
    adguard.look_up("private.tv.example", NOW - timedelta(minutes=3), client=TV)
    adguard.look_up("too-old.example", NOW - 2 * HOUR)
    adguard.look_up("too-new.example", NOW + HOUR)
    async with open_adguard(adguard) as source:
        result = await source.async_read(NOW - HOUR, NOW)
    seen = result.hosts["api.hive.example"]
    assert (seen.first, seen.last) == (
        NOW - timedelta(minutes=9),
        NOW - timedelta(minutes=2),
    )
    assert {name: h.blocked for name, h in result.hosts.items()} == {
        "api.hive.example": False,
        "ads.example": True,
        "service.example": True,
        "search.example": False,
        "rewritten.example": False,
        "allowed.example": False,
    }
    assert all(call["search"] == f'"{HA}"' for call in adguard.calls)
    # A limit would make it search its whole log, however long that takes.
    assert not any("limit" in call for call in adguard.calls)


async def test_adguard_drops_another_devices_row(adguard: FakeAdGuard) -> None:
    """Even if the server sends one, for example for a device named after us."""
    result_rows = []
    async with open_adguard(adguard) as source:
        real = source._rows

        def _with_extra(page: dict[str, Any], key: str) -> list[dict[str, Any]]:
            rows = real(page, key)
            rows.append(
                {
                    "client": TV,
                    "question": {"name": "private.tv.example"},
                    "time": _nano(NOW - timedelta(minutes=1)),
                }
            )
            result_rows.extend(rows)
            return rows

        with patch.object(source, "_rows", _with_extra):
            result = await source.async_read(NOW - HOUR, NOW)
    assert result_rows
    assert result.hosts == {}


async def test_adguard_reads_every_page(adguard: FakeAdGuard) -> None:
    """Quiet stretches, where a page holds none of ours, don't end the read."""
    adguard.page, adguard.scan = 3, 10
    for minute in range(50):
        adguard.look_up(f"h{minute}.example", NOW - timedelta(minutes=minute + 1))
    for second in range(200):
        adguard.look_up(
            "tv.example", NOW - timedelta(minutes=20, seconds=second / 10), client=TV
        )
    async with open_adguard(adguard) as source:
        result = await source.async_read(NOW - HOUR, NOW)
        assert len(result.hosts) == 50
        assert not result.truncated
        assert (await source.async_read(NOW - HOUR, NOW, max_pages=2)).truncated


async def test_adguard_past_days_do_not_start_over(adguard: FakeAdGuard) -> None:
    """Two weeks, oldest day first: complete, and about two passes of the log."""
    adguard.page = 10
    for hour in range(14 * 24):
        adguard.look_up(f"h{hour}.example", NOW - hour * HOUR - timedelta(minutes=1))
    async with open_adguard(adguard) as source:
        names: set[str] = set()
        for day in range(14, 0, -1):
            start = NOW - timedelta(days=day)
            result = await source.async_read(start, start + timedelta(days=1))
            assert len(result.hosts) == 24, day
            names |= set(result.hosts)
        assert len(names) == 14 * 24
        assert len(adguard.calls) < 3 * (14 * 24 / 10)

        # A place in the log that has since been removed isn't "no lookups".
        gone = NOW - timedelta(days=3, hours=1)
        source._marks[HA] = [(gone, _nano(gone))]
        start = NOW - timedelta(days=5)
        result = await source.async_read(start, start + timedelta(days=1))
        assert len(result.hosts) == 24
        await source.async_finish()
        assert source._marks == {}


async def test_adguard_settings_that_hide_lookups(adguard: FakeAdGuard) -> None:
    """An empty answer is never mistaken for a quiet Home Assistant."""
    for config, error in (
        ({"enabled": False}, LogOffError),
        ({"enabled": True, "anonymize_client_ip": True}, HiddenClientsError),
    ):
        adguard.config = config
        async with open_adguard(adguard) as source:
            with pytest.raises(error):
                await source.async_read(NOW - HOUR, NOW)
    # Old versions don't have the settings page.
    adguard.config = None
    adguard.look_up("api.hive.example", NOW - timedelta(minutes=2))
    async with open_adguard(adguard) as source:
        assert (await source.async_read(NOW - HOUR, NOW)).hosts


async def test_adguard_refusals(adguard: FakeAdGuard) -> None:
    """A wrong password, with new and old versions' answers, and a redirect."""
    for status in (401, 403):
        adguard.refused = status
        async with open_adguard(adguard, "wrong") as source:
            with pytest.raises(AuthError):
                await source.async_read(NOW - HOUR, NOW)
    adguard.redirect = True
    async with open_adguard(adguard) as source:
        with pytest.raises(RedirectedError):
            await source.async_read(NOW - HOUR, NOW)
    assert adguard.calls == []


async def test_reader_makes_only_its_listed_requests(adguard: FakeAdGuard) -> None:
    """Even a mistake in our own code can't change a setting."""
    async with open_adguard(adguard) as source:
        for method, path in (
            ("POST", "control/querylog_clear"),
            ("PUT", "control/querylog/config/update"),
            ("GET", "control/status"),
        ):
            with pytest.raises(ValueError, match="not a request"):
                await source._call(method, path)


# Pi-hole


async def test_pihole_reads_only_home_assistant(pihole: FakePihole) -> None:
    """Names, times and blocking, then the session is given back."""
    pihole.look_up("API.Hive.example", NOW - timedelta(minutes=9))
    pihole.look_up("api.hive.example", NOW - timedelta(minutes=2))
    for status, name in (
        ("GRAVITY", "ads.example"),
        ("DENYLIST_CNAME", "alias.example"),
        ("EXTERNAL_BLOCKED_NULL", "upstream.example"),
        ("CACHE", "cached.example"),
        ("RETRIED", "retried.example"),
    ):
        pihole.look_up(name, NOW - timedelta(minutes=5), status=status)
    pihole.look_up("private.tv.example", NOW - timedelta(minutes=3), client=TV)
    async with open_pihole(pihole) as source:
        result = await source.async_read(NOW - HOUR, NOW)
        assert len(pihole.sessions) == 1
    assert pihole.sessions == set()
    assert result.hosts["api.hive.example"].first == NOW - timedelta(minutes=9)
    assert {name: h.blocked for name, h in result.hosts.items()} == {
        "api.hive.example": False,
        "ads.example": True,
        "alias.example": True,
        "upstream.example": True,
        "cached.example": False,
        "retried.example": False,
    }
    # Recent lookups are in memory; the disk is left alone.
    assert [where for where, _ in pihole.calls] == ["memory"]
    assert pihole.calls[0][1]["client_ip"] == HA


async def test_pihole_pages_and_past_days(pihole: FakePihole) -> None:
    """Every page, and the disk for what memory no longer holds."""
    for minute in range(2500):
        pihole.look_up(
            f"h{minute}.example", NOW - timedelta(minutes=2 * (2500 - minute))
        )
    async with open_pihole(pihole) as source:
        result = await source.async_read(NOW - timedelta(days=4), NOW)
        assert len(result.hosts) == 2500
        assert not result.truncated
        assert {where for where, _ in pihole.calls} == {"memory", "disk"}
        short = await source.async_read(NOW - timedelta(days=4), NOW, max_pages=1)
        assert short.truncated
    assert pihole.made == 1


async def test_pihole_session_that_ended_early(pihole: FakePihole) -> None:
    """It signs in again once, then gives up."""
    pihole.look_up("api.hive.example", NOW - timedelta(minutes=2))
    async with open_pihole(pihole) as source:
        await source.async_read(NOW - HOUR, NOW)
        pihole.sessions.clear()
        assert (await source.async_read(NOW - HOUR, NOW)).hosts
        assert pihole.made == 2
        pihole.sessions.clear()
        pihole.password = "changed"
        with pytest.raises(AuthError):
            await source.async_read(NOW - HOUR, NOW)


async def test_pihole_refusals(pihole: FakePihole) -> None:
    """Each has its own message, and none leaves a session open."""
    for change, error in (
        ({"password": "other"}, AuthError),
        ({"two_factor": True}, AppPasswordNeededError),
        ({"max_sessions": 0}, TooManySessionsError),
        ({"level": 1}, PiholeHiddenError),
        ({"level": 3}, PiholeHiddenError),
    ):
        before = {key: getattr(pihole, key) for key in change}
        vars(pihole).update(change)
        async with open_pihole(pihole) as source:
            with pytest.raises(error):
                await source.async_read(NOW - HOUR, NOW)
        vars(pihole).update(before)
        assert pihole.sessions == set()
    # No password given, but one is needed.
    async with open_pihole(pihole, "") as source:
        with pytest.raises(AuthError):
            await source.async_read(NOW - HOUR, NOW)


async def test_pihole_without_a_password(pihole: FakePihole) -> None:
    """Works whether or not the user typed one anyway."""
    pihole.password = None
    pihole.look_up("api.hive.example", NOW - timedelta(minutes=2))
    for secret in ("", "unneeded"):
        async with open_pihole(pihole, secret) as source:
            assert (await source.async_read(NOW - HOUR, NOW)).hosts


async def test_not_the_right_kind_of_server(
    adguard: FakeAdGuard, pihole: FakePihole
) -> None:
    """Choosing the wrong one says so rather than reading nothing."""
    async with AdGuardSource(pihole.url, SECRET, [HA], username="a") as source:
        with pytest.raises(DnsSourceError):
            await source.async_read(NOW - HOUR, NOW)
    async with PiholeSource(adguard.url, SECRET, [HA]) as source:
        with pytest.raises(DnsSourceError):
            await source.async_read(NOW - HOUR, NOW)


@pytest.mark.parametrize("when", [1e30, float("inf"), float("nan"), -1e30, "x", None])
async def test_impossible_times_are_left_out(when) -> None:
    """From a server that is broken, or not what it says it is."""
    result = ReadResult()
    PiholeSource._add_row(
        result,
        {"client": {"ip": HA}, "domain": "example.com", "time": when},
        parse_ip(HA),
    )
    assert result.hosts == {}


async def test_pihole_with_a_wrong_earliest_time(pihole: FakePihole) -> None:
    """Said as not a Pi-hole answer, rather than an error nobody sees."""
    async with open_pihole(pihole) as source:
        page = {"queries": [], "earliest_timestamp": "abc"}
        with (
            patch.object(source, "_async_get", return_value=page),
            patch.object(source, "_async_check_level"),
            pytest.raises(DnsSourceError),
        ):
            await source.async_read(NOW - HOUR, NOW)


@pytest.mark.parametrize(
    "host",
    ["134744072", "2130706433", "0x08080808", "010.8.8.8", "8.8.2056", "0x8.8.8.8"],
)
def test_addresses_written_oddly_are_refused(host: str) -> None:
    """They can mean a public address, and the connection doesn't check them."""
    with pytest.raises(InvalidUrlError):
        clean_url(f"http://{host}")


def test_names_that_only_look_odd_are_not() -> None:
    """A name may start with a number."""
    for host in ("0x.lan", "1host", "3.dns.lan", "pi-hole"):
        assert clean_url(f"http://{host}") == f"http://{host}"


def test_pihole_address_as_people_copy_it() -> None:
    """With /admin on the end, and nothing else."""
    assert clean_url("http://192.168.1.2/admin/") == "http://192.168.1.2"
    assert clean_url("https://192.168.1.2:8443/admin") == "https://192.168.1.2:8443"
    with pytest.raises(InvalidUrlError):
        clean_url("http://192.168.1.2/admin/login")


# Through the options screen, to the panel


@pytest.fixture(autouse=True)
def address_fixture():
    """Run on a known address, whatever this machine is."""
    base = "custom_components.privacy_data_map"

    async def _detect(_hass: HomeAssistant) -> list[str]:
        return [HA]

    with (
        patch(f"{base}.observation.async_detect_addresses", _detect),
        patch(f"{base}.config_flow.async_detect_addresses", _detect),
    ):
        yield


async def open_form(hass: HomeAssistant, entry: MockConfigEntry, server: str):
    configure = hass.config_entries.options.async_configure
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await configure(result["flow_id"], {"next_step_id": "dns"})
    assert result["type"] is FlowResultType.MENU
    result = await configure(result["flow_id"], {"next_step_id": f"dns_{server}"})
    assert result["step_id"] == f"dns_{server}"
    return result


async def submit(hass: HomeAssistant, result: Any, form: dict[str, Any]):
    result = await hass.config_entries.options.async_configure(result["flow_id"], form)
    await hass.async_block_till_done()
    return result


async def test_set_up_adguard(
    hass: HomeAssistant, loaded: MockConfigEntry, adguard: FakeAdGuard
) -> None:
    """Add it, read it, change it: the sign-in stays out of the options."""
    adguard.look_up("beekeeper.hivehome.com", dt_util.utcnow() - timedelta(minutes=5))
    form = {"url": adguard.url, "username": "admin", "addresses": HA}
    result = await open_form(hass, loaded, "adguard")
    result = await submit(hass, result, form)
    assert result["errors"] == {"base": "sign_in_needed"}
    result = await submit(hass, result, {**form, "password": "wrong"})
    assert result["errors"] == {"base": "invalid_auth"}
    result = await submit(hass, result, {**form, "password": SECRET})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded.data == {DATA_DNS_TOKEN: SECRET, DATA_DNS_USERNAME: "admin"}
    assert SECRET not in str(dict(loaded.options))
    assert "admin" not in str(dict(loaded.options))
    assert loaded.options[CONF_DNS]["server"] == "adguard"

    observer = loaded.runtime_data.dns
    await observer.async_read()
    assert observer.status.error is None
    assert observer.view()["status"]["server"] == "AdGuard Home"

    # The password is kept for the same user on the same server only.
    result = await open_form(hass, loaded, "adguard")
    assert SECRET not in str(result["data_schema"].schema)
    result = await submit(hass, result, {**form, "username": "someone-else"})
    assert result["errors"] == {"base": "sign_in_needed"}
    result = await submit(hass, result, {**form, "learn_from_history": True})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded.data == {DATA_DNS_TOKEN: SECRET, DATA_DNS_USERNAME: "admin"}


async def test_adguard_as_a_home_assistant_app(
    hass: HomeAssistant, loaded: MockConfigEntry, adguard: FakeAdGuard
) -> None:
    """No sign-in, and Home Assistant's own DNS service is already listed."""
    adguard.login = None
    adguard.look_up(
        "beekeeper.hivehome.com",
        dt_util.utcnow() - timedelta(minutes=5),
        client="172.30.32.3",
    )
    with patch(
        "custom_components.privacy_data_map.config_flow.is_hassio", return_value=True
    ):
        result = await open_form(hass, loaded, "adguard")
        addresses = result["data_schema"]({"url": adguard.url})["addresses"]
        assert addresses == f"{HA}, 172.30.32.3"
        # Only offered where it can apply.
        other = await open_form(hass, loaded, "pihole")
        assert other["data_schema"]({"url": adguard.url})["addresses"] == HA
    result = await submit(hass, result, {"url": adguard.url, "addresses": addresses})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded.data == {}
    await loaded.runtime_data.dns.async_read()
    assert loaded.runtime_data.dns.status.error is None


async def test_set_up_pihole_then_switch(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    pihole: FakePihole,
    adguard: FakeAdGuard,
) -> None:
    """Changing server never sends one server's password to another."""
    now = dt_util.utcnow()
    pihole.in_memory_from = now - timedelta(hours=24)
    pihole.look_up("beekeeper.hivehome.com", now - timedelta(minutes=5))
    adguard.look_up("beekeeper.hivehome.com", now - timedelta(minutes=5))
    result = await open_form(hass, loaded, "pihole")
    form = {"url": f"{pihole.url}/admin/", "password": SECRET, "addresses": HA}
    result = await submit(hass, result, form)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded.data == {DATA_DNS_TOKEN: SECRET}
    assert loaded.options[CONF_DNS]["url"] == pihole.url

    observer = loaded.runtime_data.dns
    pihole.look_up("odd.unexplained-example.com", dt_util.utcnow())
    await observer.async_read()
    assert observer.status.error is None
    assert [r["domain"] for r in observer.view()["rows"]] == ["unexplained-example.com"]
    # No session is held between reads.
    assert pihole.sessions == set()

    result = await open_form(hass, loaded, "adguard")
    result = await submit(hass, result, {"url": adguard.url, "addresses": HA})
    assert result["errors"] == {"base": "invalid_auth"}
    assert adguard.calls == []
    adguard.login = None
    result = await submit(hass, result, {"url": adguard.url, "addresses": HA})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded.data == {}
    # What was learned is about Home Assistant, not the server, so it stays.
    rows = loaded.runtime_data.dns.view()["rows"]
    assert [r["domain"] for r in rows] == ["unexplained-example.com"]


async def test_reading_error_is_shown_and_signs_out(
    hass: HomeAssistant, home, pihole: FakePihole
) -> None:
    """A setting changed later is reported, not learned as silence."""
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={DATA_DNS_TOKEN: SECRET},
        options={
            CONF_DNS: {
                "server": "pihole",
                "url": pihole.url,
                "addresses": [HA],
                "detected": [HA],
            }
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    pihole.level = 2
    observer = entry.runtime_data.dns
    await observer.async_read()
    assert "privacy level" in observer.status.error
    assert observer._data["learning"] == {}
    assert pihole.sessions == set()
