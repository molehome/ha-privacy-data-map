"""Reading TelltaleDNS, learning a baseline, and the promises made about it."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
import json
from typing import Any
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import TestServer
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components import persistent_notification
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntryChange,
    ConfigEntryState,
    ConfigSubentryData,
)
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    MockModule,
    mock_integration,
)

from custom_components.privacy_data_map import adapters
from custom_components.privacy_data_map.const import (
    CONF_DNS,
    DATA_DNS_TOKEN,
    DOMAIN,
)
from custom_components.privacy_data_map.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.privacy_data_map.dns_source import (
    AuthError,
    DnsSourceError,
    HiddenNamesError,
    InvalidUrlError,
    LocalResolver,
    NoLookupsError,
    NotLocalError,
    PermissionMissingError,
    TelltaleSource,
    async_check,
    clean_url,
    is_local,
)
from custom_components.privacy_data_map.endpoints import Matcher
from custom_components.privacy_data_map.repairs import async_create_fix_flow

pytestmark = pytest.mark.usefixtures("socket_enabled")

HA = "192.168.1.5"
TV = "192.168.1.77"
TOKEN = "tt_id_secret"
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


class FakeTelltale:
    """Answers GET /api/v1/queries the way TelltaleDNS does, newest first."""

    def __init__(self) -> None:
        """Start empty."""
        self.rows: list[dict[str, Any]] = []
        self.calls: list[dict[str, str]] = []
        self.status = 200
        self.headers: dict[str, str] = {}
        self.missing: list[str] = []
        self.page = 1000
        self.ignore_client = False
        self.url = ""
        self.token = TOKEN

    def look_up(
        self, name: str, when: datetime, client: str = HA, status: str = "cached"
    ) -> None:
        """Log one lookup."""
        self.rows.append(
            {
                "name": name,
                "client": client,
                "status": status,
                "tsUnixMicros": int(when.timestamp() * 1_000_000),
            }
        )

    async def handle(self, request: web.Request) -> web.Response:
        """Filter and page like the real endpoint."""
        assert request.headers["Authorization"] == f"Bearer {self.token}"
        query = dict(request.query)
        self.calls.append(query)
        if self.status != 200:
            return web.json_response({}, status=self.status, headers=self.headers)
        start, end = (
            datetime.fromisoformat(query[key]).timestamp() * 1_000_000
            for key in ("from", "to")
        )
        rows = [
            r
            for r in sorted(self.rows, key=lambda r: -r["tsUnixMicros"])
            if start <= r["tsUnixMicros"] < end
            and (self.ignore_client or r["client"] == query["client"])
        ]
        offset = int(query.get("cursor", 0))
        more = offset + self.page < len(rows)
        return web.json_response(
            {
                "items": rows[offset : offset + self.page],
                "nextCursor": str(offset + self.page) if more else None,
                "missingNodes": self.missing,
                "scanned": {},
            }
        )


@pytest.fixture(name="telltale")
async def telltale_fixture() -> AsyncIterator[FakeTelltale]:
    """A TelltaleDNS stand-in on this machine."""
    fake = FakeTelltale()
    app = web.Application()
    app.router.add_get("/api/v1/queries", fake.handle)
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    fake.url = str(server.make_url("")).rstrip("/")
    yield fake
    await server.close()


@pytest.fixture(name="detected", autouse=True)
def detected_fixture():
    """Home Assistant's address on the network."""
    found = [HA]

    async def _detect(_hass: HomeAssistant) -> list[str]:
        return list(found)

    base = "custom_components.privacy_data_map"
    with (
        patch(f"{base}.observation.async_detect_addresses", _detect),
        patch(f"{base}.config_flow.async_detect_addresses", _detect),
    ):
        yield found


# The reader


@pytest.mark.parametrize(
    ("address", "local"),
    [
        ("10.1.2.3", True),
        ("192.168.1.1", True),
        ("172.31.0.1", True),
        ("fd00::1", True),
        ("::ffff:10.0.0.1", True),
        ("::ffff:8.8.8.8", False),
        ("8.8.8.8", False),
        ("172.32.0.1", False),
        ("100.64.0.1", False),
        ("0.0.0.0", False),
        ("2606:4700::1111", False),
        ("nonsense", False),
    ],
)
def test_is_local(address: str, local: bool) -> None:
    """Only home network ranges count as local."""
    assert is_local(address) is local


def test_clean_url() -> None:
    """Scheme, host and port; nothing hidden in the rest."""
    assert clean_url(" http://10.1.2.3:8053/ ") == "http://10.1.2.3:8053"
    for bad in (
        "10.0.0.1:8053",
        "ftp://10.0.0.1",
        "http://user:pw@10.0.0.1",
        "http://10.0.0.1/api",
        "http://10.0.0.1/?x=1",
        "http://10.0.0.1:99999",
        "",
    ):
        with pytest.raises(InvalidUrlError):
            clean_url(bad)
    with pytest.raises(NotLocalError):
        clean_url("http://1.1.1.1")


async def read(fake: FakeTelltale, **kwargs):
    async with TelltaleSource(fake.url, TOKEN, [HA]) as source:
        return await source.async_read(NOW - timedelta(hours=1), NOW, **kwargs)


async def test_read_pages_and_drops_other_devices(telltale: FakeTelltale) -> None:
    """Every page is read, and another device's row is dropped even if sent."""
    telltale.page = 2
    telltale.ignore_client = True
    for minute in range(5):
        telltale.look_up("API.Hive.example.", NOW - timedelta(minutes=minute + 1))
    telltale.look_up("private.tv.example", NOW - timedelta(minutes=3), client=TV)
    result = await read(telltale)
    assert list(result.hosts) == ["api.hive.example"]
    seen = result.hosts["api.hive.example"]
    assert seen.first == NOW - timedelta(minutes=5)
    assert seen.last == NOW - timedelta(minutes=1)
    assert len(telltale.calls) == 3
    assert all(call["client"] == HA for call in telltale.calls)
    assert not result.truncated
    assert (await read(telltale, max_pages=1)).truncated


@pytest.mark.parametrize(
    ("status", "error"),
    [(401, AuthError), (403, PermissionMissingError), (500, DnsSourceError)],
)
async def test_read_errors(telltale: FakeTelltale, status: int, error: type) -> None:
    """Each refusal has its own message."""
    telltale.status = status
    with pytest.raises(error):
        await read(telltale)


async def test_redirect_is_refused(telltale: FakeTelltale) -> None:
    """The token never follows a redirect."""
    telltale.status, telltale.headers = 302, {"Location": "http://127.0.0.1:1/"}
    with pytest.raises(DnsSourceError):
        await read(telltale)
    assert len(telltale.calls) == 1


async def test_name_that_leaves_the_network_is_refused() -> None:
    """A name is checked after it resolves, on every connection."""

    async def _public(_self, host: str, port: int = 0, family: int = 0):
        return [
            {
                "hostname": host,
                "host": "93.184.216.34",
                "port": port,
                "family": 2,
                "proto": 0,
                "flags": 0,
            }
        ]

    with patch(
        "custom_components.privacy_data_map.dns_source.ThreadedResolver.resolve",
        _public,
    ):
        with pytest.raises(NotLocalError):
            await LocalResolver().resolve("dns.example.com", 80)
        async with TelltaleSource("http://dns.example.com", TOKEN, [HA]) as source:
            with pytest.raises(NotLocalError):
                await source.async_read(NOW - timedelta(hours=1), NOW)


async def test_check(telltale: FakeTelltale) -> None:
    """The test read explains hidden names and wrong addresses."""
    with pytest.raises(NoLookupsError):
        await async_check(TelltaleSource(telltale.url, TOKEN, [HA]), NOW)
    telltale.look_up("h0123456789abcdef", NOW - timedelta(minutes=5))
    with pytest.raises(HiddenNamesError):
        await async_check(TelltaleSource(telltale.url, TOKEN, [HA]), NOW)


# Learning


@pytest.fixture(name="setup_dns")
async def setup_dns_fixture(
    hass: HomeAssistant,
    home,
    telltale: FakeTelltale,
    freezer: FrozenDateTimeFactory,
) -> Callable:
    """Set up Privacy Data Map with a DNS server."""
    freezer.move_to(NOW)
    await hass.config.async_set_time_zone("UTC")
    assert await async_setup_component(hass, "http", {})

    async def _setup(**options: Any) -> MockConfigEntry:
        entry = MockConfigEntry(
            domain=DOMAIN,
            title="Privacy Data Map",
            data={DATA_DNS_TOKEN: TOKEN},
            options={
                CONF_DNS: {
                    "url": telltale.url,
                    "addresses": [HA],
                    "detected": [HA],
                    "verify_ssl": True,
                    "learn_from_history": False,
                    **options,
                }
            },
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry

    return _setup


def rows(entry: MockConfigEntry) -> dict[str, dict[str, Any]]:
    return {r["domain"]: r for r in entry.runtime_data.dns.view()["rows"]}


async def step(
    entry: MockConfigEntry, freezer: FrozenDateTimeFactory, **delta: int
) -> None:
    """Let time pass, then read."""
    freezer.tick(timedelta(**delta))
    await entry.runtime_data.dns.async_read()
    assert entry.runtime_data.dns.status.error is None


async def test_attributes_and_stores_little(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale, freezer, hass_storage
) -> None:
    """Rows get an owner and a reason; the file holds days, not times."""
    entry = await setup_dns()
    soon = NOW + timedelta(minutes=2)
    telltale.look_up("beekeeper.hivehome.com", soon)
    telltale.look_up("beekeeper.hivehome.com", soon + timedelta(minutes=1))
    telltale.look_up("version.home-assistant.io", soon)
    telltale.look_up("odd.unexplained-example.com", soon, status="blocked_list")
    telltale.look_up("nas.lan", soon)
    telltale.look_up("bank.example.com", soon, client=TV)
    await step(entry, freezer, minutes=15)

    found = rows(entry)
    assert set(found) == {
        "hivehome.com",
        "home-assistant.io",
        "unexplained-example.com",
    }
    assert found["hivehome.com"]["confidence"] == "matched"
    assert found["hivehome.com"]["reason"]
    assert found["home-assistant.io"]["owners"] == ["Home Assistant itself"]
    odd = found["unexplained-example.com"]
    assert odd["confidence"] == "not_identified"
    assert odd["blocked"] is True
    assert not any(r["new"] for r in found.values())

    stored = hass_storage["privacy_data_map.dns"]["data"]
    assert set(stored) == {
        "started",
        "learning",
        "learned_on",
        "read_day",
        "hosts",
        "choices",
        "alerted",
        "unknown_day",
        "summary",
        "clues",
        "judged",
        "scoring",
    }
    assert stored["hosts"]["beekeeper.hivehome.com"] == {
        "host": "beekeeper.hivehome.com",
        "first": "2026-12-21",
        "last": "2026-12-21",
        "step": "matched",
        "owners": ["hive"],
        "optional": False,
        "blocked": False,
        "new": False,
    }
    text = json.dumps(stored)
    assert "T12" not in text  # no times of day
    assert TV not in text
    assert "bank.example.com" not in text
    assert TOKEN not in text


async def test_learns_then_marks_new(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """Fourteen watched days, then only a new domain or owner is new."""
    entry = await setup_dns()
    observer = entry.runtime_data.dns
    # Noon to midnight counts as half a day, so it just qualifies.
    for day in range(14):
        assert observer.view()["learning"]["done_on"] is None, day
        telltale.look_up("beekeeper.hivehome.com", dt_util.utcnow())
        await step(entry, freezer, days=1)
    assert observer.view()["learning"]["done_on"] is not None

    now = dt_util.utcnow()
    telltale.look_up("sso.hivehome.com", now)
    telltale.look_up("brand-new-example.com", now)
    await step(entry, freezer, minutes=15)
    found = rows(entry)
    assert found["brand-new-example.com"]["new"] is True
    assert found["hivehome.com"]["new"] is False
    # Still marked after later reads.
    telltale.look_up("brand-new-example.com", dt_util.utcnow())
    await step(entry, freezer, minutes=15)
    assert rows(entry)["brand-new-example.com"]["new"] is True


async def test_time_without_the_server_does_not_count(
    setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """Failed reads are caught up later; time before a restart isn't."""
    entry = await setup_dns()
    observer = entry.runtime_data.dns
    telltale.status = 500
    freezer.tick(timedelta(hours=3))
    await observer.async_read()
    assert observer.view()["status"]["error"]
    telltale.status = 200
    telltale.look_up("beekeeper.hivehome.com", NOW + timedelta(hours=1))
    await step(entry, freezer, hours=1)
    assert "hivehome.com" in rows(entry)
    assert observer._data["learning"] == {"2026-12-21": 240}


async def test_missing_node_is_read_again(
    setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """A cluster node that was away isn't treated as quiet."""
    entry = await setup_dns()
    telltale.missing = ["node-2"]
    await step(entry, freezer, minutes=30)
    assert entry.runtime_data.dns.view()["status"]["missing_nodes"] is True
    telltale.missing = []
    telltale.look_up("beekeeper.hivehome.com", NOW + timedelta(minutes=10))
    await step(entry, freezer, minutes=30)
    assert "hivehome.com" in rows(entry)
    # Don't wait for ever.
    telltale.missing = ["node-2"]
    await step(entry, freezer, days=3)
    assert entry.runtime_data.dns._from > NOW + timedelta(days=1)


async def test_learns_from_history(setup_dns, telltale: FakeTelltale, freezer) -> None:
    """Past lookups finish learning at once, if the user chose that."""
    for day in range(1, 15):
        for hour in (1, 20):
            when = NOW.replace(hour=hour) - timedelta(days=day)
            telltale.look_up("beekeeper.hivehome.com", when)
    entry = await setup_dns(learn_from_history=True)
    await step(entry, freezer, minutes=1)
    view = entry.runtime_data.dns.view()
    assert view["learning"]["done_on"] is not None
    assert view["rows"][0]["first"] == "2026-12-07"
    assert view["rows"][0]["new"] is False


async def test_restart_keeps_what_was_learned(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """A reload carries on from the same day without counting time twice."""
    entry = await setup_dns()
    telltale.look_up("beekeeper.hivehome.com", NOW + timedelta(minutes=5))
    await step(entry, freezer, hours=2)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await step(entry, freezer, hours=1)
    assert "hivehome.com" in rows(entry)
    assert entry.runtime_data.dns._data["learning"] == {"2026-12-21": 180}


async def test_integration_that_says_it_is_local(
    setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """zha is local; a lookup of a host in its code is flagged."""
    entry = await setup_dns()
    telltale.look_up("cloud.zigbee-vendor.com", NOW + timedelta(minutes=5))
    with patch(
        "custom_components.privacy_data_map.observation.search",
        return_value={"cloud.zigbee-vendor.com": {"zha"}},
    ):
        await step(entry, freezer, minutes=15)
    row = rows(entry)["zigbee-vendor.com"]
    assert row["confidence"] == "likely"
    assert row["says_local"] is True
    assert "its code" in row["reason"]


async def test_timing_clue(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """First seen just after one integration loaded: possibly that one."""
    entry = await setup_dns()
    freezer.tick(timedelta(minutes=5))
    added = MockConfigEntry(domain="hue", title="Hue")
    added.add_to_hass(hass)
    added.mock_state(hass, ConfigEntryState.LOADED)
    async_dispatcher_send(
        hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange.UPDATED, added
    )
    telltale.look_up("just-after-example.com", dt_util.utcnow())
    telltale.look_up("much-later-example.com", dt_util.utcnow() + timedelta(minutes=30))
    # A renewed sign-in also reports an update; it must not count.
    freezer.tick(timedelta(minutes=29))
    async_dispatcher_send(
        hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange.UPDATED, added
    )
    await step(entry, freezer, minutes=15)
    found = rows(entry)
    assert found["just-after-example.com"]["confidence"] == "possibly"
    assert found["much-later-example.com"]["confidence"] == "not_identified"
    added.mock_state(hass, ConfigEntryState.NOT_LOADED)


def report(hass: HomeAssistant, entry: MockConfigEntry, change: str) -> None:
    """Say that an entry changed, as Home Assistant does."""
    async_dispatcher_send(
        hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange(change), entry
    )


async def test_reloads_identify_an_integration(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale, freezer, hass_storage
) -> None:
    """A host nothing else explains becomes Likely after repeated reloads."""
    entry = await setup_dns()
    hue = MockConfigEntry(domain="hue", title="Hue")
    hue.add_to_hass(hass)
    hue.mock_state(hass, ConfigEntryState.LOADED)
    host = "odd.unexplained-example.com"
    telltale.look_up(host, NOW + timedelta(minutes=30))
    # A known host is the check on the method, and keeps its better reason.
    known = "beekeeper.hivehome.com"
    telltale.look_up(known, NOW + timedelta(minutes=30))
    await step(entry, freezer, hours=5)
    assert rows(entry)["unexplained-example.com"]["confidence"] == "not_identified"

    for _reload in range(3):
        for integration, name in ((hue, host), (hass_entry(hass, "hive"), known)):
            integration.mock_state(hass, ConfigEntryState.SETUP_IN_PROGRESS)
            report(hass, integration, "updated")
            freezer.tick(timedelta(seconds=2))
            telltale.look_up(name, dt_util.utcnow())
            freezer.tick(timedelta(seconds=2))
            integration.mock_state(hass, ConfigEntryState.LOADED)
            report(hass, integration, "updated")
            await step(entry, freezer, hours=1)

    row = rows(entry)["unexplained-example.com"]
    assert (row["confidence"], row["owner_ids"]) == ("likely", ["hue"])
    assert "when it reloads" in row["reason"]
    assert rows(entry)["hivehome.com"]["confidence"] == "matched"
    counts = entry.runtime_data.dns.counts()
    assert counts["timing_check"] == {
        "judged": 6,
        "right": 1,
        "wrong": 0,
        "answered": 1,
    }
    assert counts["reloads_often"] == []
    assert "example" not in json.dumps(counts)

    # It is still known after a restart.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await step(entry, freezer, minutes=15)
    assert rows(entry)["unexplained-example.com"]["owner_ids"] == ["hue"]

    # Clues stored by a version that scored them differently are dropped.
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass_storage["privacy_data_map.dns"]["data"].pop("scoring")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await step(entry, freezer, minutes=15)
    row = rows(entry)["unexplained-example.com"]
    assert row["confidence"] == "not_identified"
    assert entry.runtime_data.dns.counts()["timing_check"]["judged"] == 0
    hue.mock_state(hass, ConfigEntryState.NOT_LOADED)
    hass_entry(hass, "hive").mock_state(hass, ConfigEntryState.NOT_LOADED)


async def test_what_other_homes_worked_out(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """Shown as Likely for an integration set up here, and never as "says it's local"."""
    real = Matcher.load

    def _load() -> Matcher:
        matcher = real()
        matcher.observed = {
            "seen-elsewhere.com": "hue",
            "not-here.com": "roomba",
            "amazonaws.com": "hue",
        }
        return matcher

    with patch.object(Matcher, "load", _load):
        entry = await setup_dns()
        # Hue says it is local, so its vendor's own host would raise a repair.
        MockConfigEntry(domain="hue", title="Hue").add_to_hass(hass)
        for host in ("a.b.seen-elsewhere.com", "x.not-here.com", "y.amazonaws.com"):
            telltale.look_up(host, NOW + timedelta(minutes=30))
        await step(entry, freezer, hours=5)
    row = rows(entry)["seen-elsewhere.com"]
    assert (row["confidence"], row["owner_ids"]) == ("likely", ["hue"])
    assert "ten other homes" in row["reason"]
    assert not row["says_local"]
    assert rows(entry)["not-here.com"]["confidence"] == "not_identified"
    assert "hue" not in rows(entry)["y.amazonaws.com"]["owner_ids"]
    # It didn't work this out itself, so it has nothing to share.
    assert entry.runtime_data.dns.shareable == set()


def hass_entry(hass: HomeAssistant, domain: str) -> MockConfigEntry:
    return hass.config_entries.async_entries(domain)[0]


async def test_turning_an_integration_off_identifies_it(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """Lookups that stop when its last entry is removed were probably its own."""
    entry = await setup_dns()
    mock_integration(hass, MockModule("gadget"))
    gadget = MockConfigEntry(domain="gadget", title="Gadget")
    gadget.add_to_hass(hass)
    for minutes in range(30, 300, 20):
        telltale.look_up(
            "odd.unexplained-example.com", NOW + timedelta(minutes=minutes)
        )
    for minutes in range(10, 900, 20):
        telltale.look_up("beekeeper.hivehome.com", NOW + timedelta(minutes=minutes))
    await step(entry, freezer, hours=5)
    await hass.config_entries.async_remove(gadget.entry_id)
    await step(entry, freezer, hours=1)
    await step(entry, freezer, hours=1)
    row = rows(entry)["unexplained-example.com"]
    assert row["owner_ids"] == ["gadget"]
    assert row["confidence"] == "not_set_up"


async def test_lookups_from_a_removed_integration_are_explained(
    hass: HomeAssistant,
    setup_dns,
    telltale: FakeTelltale,
    freezer,
    entity_registry: er.EntityRegistry,
) -> None:
    """Learning from the past can find an integration that was gone before we came."""
    start = dt_util.utcnow()
    freezer.move_to(NOW - timedelta(days=5))
    mock_integration(hass, MockModule("smartthings"))
    old = MockConfigEntry(domain="smartthings", title="SmartThings")
    old.add_to_hass(hass)
    entity_registry.async_get_or_create(
        "switch", "smartthings", "washer", config_entry=old
    )
    await hass.config_entries.async_remove(old.entry_id)
    freezer.move_to(start)
    telltale.look_up("api.smartthings.com", NOW - timedelta(days=5, hours=1))
    entry = await setup_dns(learn_from_history=True)
    await step(entry, freezer, minutes=15)
    row = rows(entry)["smartthings.com"]
    assert row["confidence"] == "not_set_up"
    # Others use this address too, but only this one was ever here.
    assert row["owners"] == ["Smartthings"]
    assert row["removed_on"] == row["last"]
    assert row["quiet"]
    # The public form doesn't say what was removed, or when.
    assert row["removed_on"] not in row["report_url"]


async def test_no_claim_of_a_removal_without_a_record(
    setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """A device that was only removed from an integration, or nothing at all."""
    entry = await setup_dns()
    telltale.look_up("api.smartthings.com", NOW + timedelta(minutes=1))
    await step(entry, freezer, minutes=15)
    row = rows(entry)["smartthings.com"]
    assert row["removed_on"] is None
    assert not row["quiet"]
    assert len(row["owners"]) > 1


async def test_left_over_addresses_leave_the_list(
    setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """An integration that isn't set up here is dropped after 30 quiet days."""
    entry = await setup_dns()
    telltale.look_up("api.smartthings.com", NOW + timedelta(minutes=1))
    telltale.look_up("odd.unexplained-example.com", NOW + timedelta(minutes=1))
    await step(entry, freezer, minutes=15)
    assert rows(entry)["smartthings.com"]["confidence"] == "not_set_up"

    await step(entry, freezer, days=29)
    assert "smartthings.com" in rows(entry)
    await step(entry, freezer, days=3)
    assert "smartthings.com" not in rows(entry)
    # One we can't explain stays, and the totals still count both.
    assert "unexplained-example.com" in rows(entry)
    counts = entry.runtime_data.dns.counts()["confidence"]
    assert counts == {"not_identified": 1, "not_set_up": 1}

    # It comes back if it is looked up again.
    telltale.look_up("api.smartthings.com", dt_util.utcnow())
    await step(entry, freezer, minutes=15)
    assert "smartthings.com" in rows(entry)


async def test_many_names_under_one_domain_are_folded(
    setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """Endless generated names become one line, and are searched for once."""
    entry = await setup_dns()
    for n in range(60):
        telltale.look_up(f"n{n}.generated-example.com", NOW + timedelta(minutes=1))
    await step(entry, freezer, minutes=15)
    hosts = rows(entry)["generated-example.com"]["hosts"]
    assert len(hosts) == 26
    assert "*.generated-example.com" in hosts
    with patch(
        "custom_components.privacy_data_map.observation.search", return_value={}
    ) as search:
        telltale.look_up("n99.generated-example.com", dt_util.utcnow())
        await step(entry, freezer, minutes=15)
    search.assert_not_called()


async def test_hidden_names_stop_the_read(
    setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """A privacy level set later is reported, not stored as nonsense."""
    entry = await setup_dns()
    telltale.look_up("h0123456789abcdef", NOW + timedelta(minutes=1))
    freezer.tick(timedelta(minutes=15))
    await entry.runtime_data.dns.async_read()
    assert "privacy level" in entry.runtime_data.dns.status.error
    assert rows(entry) == {}


async def test_reading_carries_on_once_names_are_back(
    setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """Rows stored with hidden names stay hidden, but must not block the rest."""
    entry = await setup_dns()
    observer = entry.runtime_data.dns
    telltale.look_up("beekeeper.hivehome.com", NOW + timedelta(minutes=10))
    telltale.look_up("h0123456789abcdef", NOW + timedelta(minutes=60))
    freezer.tick(timedelta(hours=2))
    await observer.async_read()
    assert "privacy level" in observer.status.error
    assert observer._data["learning"] == {}

    telltale.look_up("version.home-assistant.io", NOW + timedelta(minutes=150))
    await step(entry, freezer, hours=1)
    # What was readable before is kept, and the hidden hour isn't learned from.
    assert set(rows(entry)) == {"hivehome.com", "home-assistant.io"}
    assert observer._data["learning"] == {"2026-12-21": 120}
    await step(entry, freezer, minutes=15)
    assert observer._data["learning"] == {"2026-12-21": 135}


async def test_whole_days_of_hidden_names_are_passed_by(
    setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """Days with only hidden names are skipped if they are readable now."""
    entry = await setup_dns()
    observer = entry.runtime_data.dns
    for hours in (6, 20, 40):
        telltale.look_up("h0123456789abcdef", NOW + timedelta(hours=hours))
    freezer.tick(timedelta(hours=48))
    await observer.async_read()
    assert "privacy level" in observer.status.error
    # Even after midnight, before Home Assistant has looked anything up.
    freezer.tick(timedelta(hours=13))
    await observer.async_read()
    assert "privacy level" in observer.status.error
    assert observer._data["learning"] == {}

    telltale.look_up("beekeeper.hivehome.com", dt_util.utcnow())
    await step(entry, freezer, minutes=15)
    assert set(rows(entry)) == {"hivehome.com"}
    # The two days of hidden names don't count as days learned.
    assert observer.view()["learning"]["days"] == 0


async def test_check_accepts_names_that_are_back(telltale: FakeTelltale) -> None:
    """Setup doesn't have to wait a day after the privacy level is put back."""
    telltale.look_up("h0123456789abcdef", NOW - timedelta(minutes=9))
    telltale.look_up("beekeeper.hivehome.com", NOW - timedelta(minutes=5))
    await async_check(TelltaleSource(telltale.url, TOKEN, [HA]), NOW)


async def test_address_change_raises_a_repair(
    hass: HomeAssistant, setup_dns, detected, freezer, issue_registry: ir.IssueRegistry
) -> None:
    """The user is asked to confirm a new address, and it clears itself."""
    entry = await setup_dns()
    detected[:] = ["192.168.1.9"]
    await step(entry, freezer, minutes=15)
    assert issue_registry.async_get_issue(DOMAIN, "dns_address_changed")
    # The options screen says which.
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    for choice in ("dns", "dns_telltale"):
        flow = await hass.config_entries.options.async_configure(
            flow["flow_id"], {"next_step_id": choice}
        )
    assert flow["description_placeholders"]["detected"] == "192.168.1.9"
    detected[:] = [HA]
    await step(entry, freezer, minutes=15)
    assert issue_registry.async_get_issue(DOMAIN, "dns_address_changed") is None


@pytest.mark.usefixtures("home")
async def test_address_repair_names_no_address(
    hass: HomeAssistant, setup_dns, detected, hass_ws_client, hass_admin_user
) -> None:
    """Anyone with an account can read a repair, administrator or not."""
    assert await async_setup_component(hass, "repairs", {})
    entry = await setup_dns()
    detected[:] = ["192.168.1.9"]
    await entry.runtime_data.dns._async_check_addresses()
    hass_admin_user.groups = []
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "repairs/list_issues"})
    answer = json.dumps((await client.receive_json())["result"])
    assert "dns_address_changed" in answer
    assert "192.168.1." not in answer


async def test_every_setting_counts_as_personal(hass: HomeAssistant, setup_dns) -> None:
    """Sharing leaves out what is anywhere in the user's settings, not only in the entry."""
    entry = await setup_dns()
    MockConfigEntry(
        domain="hue",
        title="Hue at title-home.org",
        unique_id="jane@unique-home.org",
        data={"url": "https://data-home.org"},
        options={"more": ["options-home.org"]},
        subentries_data=[
            ConfigSubentryData(
                data={"base_url": "https://ai.sub-home.org/v1"},
                subentry_type="conversation",
                title="At sub-title-home.org",
                unique_id="sub@sub-unique-home.org",
            )
        ],
    ).add_to_hass(hass)
    adapters.forget_yaml(hass)
    yaml = {
        "rest_command": {"tell": {"url": "https://hook.yaml-home.org/{{ x }}"}},
        # Not running, and in a list: still the user's own.
        "other": [{"note": "mail to jane@yaml-list-home.org"}],
    }
    with patch(
        "homeassistant.config.async_hass_config_yaml", AsyncMock(return_value=yaml)
    ):
        installed = await entry.runtime_data.dns._async_installed()
    assert installed.all_read
    suffixes = entry.runtime_data.dns._matcher.suffixes
    assert {
        "title-home.org",
        "unique-home.org",
        "data-home.org",
        "options-home.org",
        "sub-home.org",
        "sub-title-home.org",
        "sub-unique-home.org",
        "yaml-home.org",
        "yaml-list-home.org",
    } <= {suffixes.registrable(host) for host in installed.personal}


async def test_unread_settings_are_noticed(hass: HomeAssistant, setup_dns) -> None:
    """A broken configuration.yaml may hold anything, so nothing is shared until it is read."""
    entry = await setup_dns()
    adapters.forget_yaml(hass)
    with patch(
        "homeassistant.config.async_hass_config_yaml",
        AsyncMock(side_effect=HomeAssistantError("broken")),
    ):
        installed = await entry.runtime_data.dns._async_installed()
    assert not installed.all_read


async def test_listed_in_its_own_map_and_diagnostics(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """The DNS source shows as a local connection; diagnostics hold no names."""
    entry = await setup_dns()
    telltale.look_up("odd.unexplained-example.com", NOW + timedelta(minutes=1))
    await step(entry, freezer, minutes=15)
    report = entry.runtime_data.data
    own = [i for i in report.integrations if i.domain == DOMAIN]
    assert [(i.connection, i.leaves_home) for i in own] == [("local", False)]
    assert report.dns is True
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["dns"]["confidence"] == {"not_identified": 1}
    text = json.dumps(diagnostics)
    assert "unexplained" not in text
    assert TOKEN not in text
    # No entity carries a hostname either.
    states = json.dumps([s.as_dict() for s in hass.states.async_all()], default=str)
    assert "unexplained" not in states


async def test_unload_during_a_read(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """Unloading doesn't wait for a long read."""
    entry = await setup_dns()
    freezer.tick(timedelta(minutes=15))
    task = hass.async_create_task(entry.runtime_data.dns.async_read())
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert task.done()


# What the user is told


def issue_text(registry: ir.IssueRegistry, issue: str) -> str | None:
    found = registry.async_get_issue(DOMAIN, issue)
    return found.translation_placeholders["lookups"] if found else None


@pytest.fixture(name="learned")
async def learned_fixture(setup_dns, telltale: FakeTelltale, freezer):
    """Learning has just finished, on one Hive host."""
    for day in range(1, 15):
        for hour in (1, 20):
            when = NOW.replace(hour=hour) - timedelta(days=day)
            telltale.look_up("beekeeper.hivehome.com", when)
    entry = await setup_dns(learn_from_history=True)
    await step(entry, freezer, minutes=1)
    assert entry.runtime_data.dns.view()["learning"]["done_on"]
    return entry


async def test_summary_when_learning_ends(
    hass: HomeAssistant, learned, hass_ws_client
) -> None:
    """Totals are shown until closed; the notification names no hosts."""
    view = learned.runtime_data.dns.view()
    assert view["summary"] == {
        "domains": 1,
        "counts": {"matched": 1},
        "says_local": 0,
    }
    notes = persistent_notification._async_get_or_create_notifications(hass)
    note = notes["privacy_data_map_dns_learned"]
    assert "1 domains" in note["message"]
    assert "hivehome" not in str(note)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "privacy_data_map/dns_close_summary"})
    result = (await client.receive_json())["result"]
    assert result["dns"]["summary"] is None


async def test_new_domains_alert_once(
    hass: HomeAssistant,
    learned,
    telltale: FakeTelltale,
    freezer,
    issue_registry: ir.IssueRegistry,
) -> None:
    """Unidentified ones at most once a day; matched and shared ones never."""
    assert issue_text(issue_registry, "dns_new_lookups") is None
    now = dt_util.utcnow()
    telltale.look_up("first-unknown-example.com", now)
    telltale.look_up("sso.hivehome.com", now)
    telltale.look_up("abc.s3.amazonaws.com", now)
    await step(learned, freezer, minutes=15)
    assert issue_text(issue_registry, "dns_new_lookups") == ("- Not identified")
    # A second unknown the same day waits until tomorrow...
    telltale.look_up("second-unknown-example.com", dt_util.utcnow())
    await step(learned, freezer, minutes=15)
    assert issue_text(issue_registry, "dns_new_lookups") == "- Not identified"
    # ...and a restart brings back what is still open, no more.
    assert await hass.config_entries.async_reload(learned.entry_id)
    await hass.async_block_till_done()
    assert issue_text(issue_registry, "dns_new_lookups") == "- Not identified"
    await step(learned, freezer, days=1)
    assert issue_text(issue_registry, "dns_new_lookups") == (
        "- Not identified (2 addresses)"
    )

    # Confirming the repair marks both as expected, for good.
    flow = await async_create_fix_flow(hass, "dns_new_lookups", None)
    flow.hass, flow.handler = hass, DOMAIN
    await flow.async_step_confirm({})
    assert issue_text(issue_registry, "dns_new_lookups") is None
    telltale.look_up("first-unknown-example.com", dt_util.utcnow())
    await step(learned, freezer, days=2)
    assert issue_text(issue_registry, "dns_new_lookups") is None
    assert rows(learned)["first-unknown-example.com"]["choice"] == "expected"


async def test_somewhere_new_alerts_straight_away(
    learned, telltale: FakeTelltale, freezer, issue_registry: ir.IssueRegistry
) -> None:
    """An integration found using a host we don't know for it."""
    telltale.look_up("elsewhere-example.com", dt_util.utcnow())
    with patch(
        "custom_components.privacy_data_map.observation.search",
        return_value={"elsewhere-example.com": {"hive"}},
    ):
        await step(learned, freezer, minutes=15)
    assert issue_text(issue_registry, "dns_new_lookups") == ("- Hive")


async def test_unexpected_answer_is_shown(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """Whatever a server sends, the panel says that reading failed."""
    entry = await setup_dns()
    with patch.object(TelltaleSource, "_add_row", side_effect=OverflowError):
        telltale.look_up("example.com", dt_util.utcnow())
        freezer.tick(timedelta(minutes=1))
        await entry.runtime_data.dns.async_read()
    status = entry.runtime_data.dns.view()["status"]
    assert status["error"] == "the answer held something unexpected"
    assert status["reading"] is False
    await entry.runtime_data.dns.async_read()
    assert entry.runtime_data.dns.view()["status"]["error"] is None


async def test_activity_names_integrations_never_addresses(
    hass: HomeAssistant, learned, telltale: FakeTelltale, freezer
) -> None:
    """Each kind is told once, and history gets no hostname."""
    seen = []

    @callback
    def _changed(event: Event) -> None:
        if event.data["entity_id"] == "event.privacy_data_map_activity":
            seen.append(event.data["new_state"].as_dict())

    hass.bus.async_listen("state_changed", _changed)
    now = dt_util.utcnow()
    for host in ("elsewhere-example.com", "mystery-example.com", "ota.zig-vendor.com"):
        telltale.look_up(host, now)
    with patch(
        "custom_components.privacy_data_map.observation.search",
        return_value={
            "elsewhere-example.com": {"hive"},
            "ota.zig-vendor.com": {"zha"},
        },
    ):
        await step(learned, freezer, minutes=15)
        await hass.async_block_till_done()
        await step(learned, freezer, minutes=15)
        await hass.async_block_till_done()
    told = {
        s["attributes"]["event_type"]: (
            s["attributes"]["count"],
            s["attributes"]["description"],
        )
        for s in seen
    }
    assert len(seen) == 2
    assert told == {
        "new_lookup": (2, "Hive, Not identified"),
        "local_looked_up_vendor": (1, "Zigbee Home Automation"),
    }
    assert "example.com" not in str(seen)
    assert "zig-vendor" not in str(seen)

    review = hass.states.get("sensor.privacy_data_map_items_to_review")
    assert review.state == "3"
    assert review.attributes["dns_lookups"] == 3
    assert "example.com" not in str(review.as_dict())

    # A reload keeps the count and tells nobody again.
    assert await hass.config_entries.async_reload(learned.entry_id)
    await hass.async_block_till_done()
    review = hass.states.get("sensor.privacy_data_map_items_to_review")
    assert review.state == "3"
    assert not [
        s for s in seen[2:] if s["state"] not in {"unavailable", seen[1]["state"]}
    ]


async def test_says_local_alerts_while_learning(  # noqa: PLR0917 - fixtures
    hass: HomeAssistant,
    setup_dns,
    telltale: FakeTelltale,
    freezer,
    issue_registry: ir.IssueRegistry,
    hass_ws_client,
) -> None:
    """The one alert that doesn't wait, and the three choices about it."""
    entry = await setup_dns()
    telltale.look_up("ota.zigbee-vendor.com", NOW + timedelta(minutes=5))
    with patch(
        "custom_components.privacy_data_map.observation.search",
        return_value={"ota.zigbee-vendor.com": {"zha"}},
    ):
        await step(entry, freezer, minutes=15)
    assert issue_text(issue_registry, "dns_says_local") == "- Zigbee Home Automation"
    client = await hass_ws_client(hass)

    async def choose(choice: str, key: str = "zigbee-vendor.com|zha") -> dict:
        await client.send_json_auto_id(
            {"type": "privacy_data_map/dns_choice", "key": key, "choice": choice}
        )
        return await client.receive_json()

    def zha(result: dict) -> dict:
        integrations = result["result"]["report"]["integrations"]
        return next(i for i in integrations if i["domain"] == "zha")

    result = await choose("later")
    assert issue_text(issue_registry, "dns_says_local") is None
    assert zha(result)["dns_doubt"] == ["zigbee-vendor.com"]
    assert zha(result)["evidence"] == "declared"
    result = await choose("expected")
    assert "dns_doubt" not in zha(result)
    result = await choose("clear")
    assert issue_text(issue_registry, "dns_says_local")
    assert (await choose("expected", key="nobody|x"))["error"]["code"] == "not_found"
    assert not (await choose("nonsense"))["success"]


async def test_observed_label(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale, freezer, hass_ws_client
) -> None:
    """A cloud integration is Observed once a host it is known to use is seen."""
    entry = await setup_dns()
    client = await hass_ws_client(hass)

    async def hive() -> dict:
        await client.send_json_auto_id({"type": "privacy_data_map/report"})
        report = (await client.receive_json())["result"]["report"]
        return next(i for i in report["integrations"] if i["domain"] == "hive")

    assert (await hive())["evidence"] == "declared"
    telltale.look_up("beekeeper.hivehome.com", NOW + timedelta(minutes=5))
    await step(entry, freezer, minutes=15)
    record = await hive()
    assert record["evidence"] == "observed"
    assert record["observed_last"] == "2026-12-21"


async def test_own_live_medal_lookups(
    setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """It names itself, and never says it claims to be local."""
    entry = await setup_dns()
    telltale.look_up("privacydatamap.org", NOW + timedelta(minutes=5))
    await step(entry, freezer, minutes=15)
    row = rows(entry)["privacydatamap.org"]
    assert row["owners"] == ["Privacy Data Map"]
    assert row["confidence"] == "matched"
    assert row["says_local"] is False


async def test_old_unknowns_are_looked_at_again(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """A host no longer looked up still benefits from better data."""
    entry = await setup_dns()
    telltale.look_up("api.later-known-example.com", NOW + timedelta(minutes=5))
    await step(entry, freezer, minutes=15)
    assert rows(entry)["later-known-example.com"]["confidence"] == "not_identified"
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    telltale.rows.clear()
    with patch(
        "custom_components.privacy_data_map.observation.search",
        return_value={"api.later-known-example.com": {"hive"}},
    ):
        await step(entry, freezer, minutes=15)
    assert rows(entry)["later-known-example.com"]["owners"] == ["Hive"]


async def test_report_link_leaves_out_hostnames(
    setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """Hostnames can hold an account number, so only the domain is filled in."""
    entry = await setup_dns()
    telltale.look_up("account-12345.odd-example.com", NOW + timedelta(minutes=5))
    await step(entry, freezer, minutes=15)
    url = rows(entry)["odd-example.com"]["report_url"]
    assert "odd-example.com" in url
    assert "12345" not in url


async def test_upgrade_from_earlier_beta(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale, freezer, hass_storage
) -> None:
    """0.2.0b2 stored fewer fields."""
    hass_storage["privacy_data_map.dns"] = {
        "version": 1,
        "minor_version": 1,
        "key": "privacy_data_map.dns",
        "data": {
            "started": "2026-12-15",
            "learning": {"2026-12-20": 1440},
            "learned_on": None,
            "read_day": "2026-12-21",
            "hosts": {},
        },
    }
    entry = await setup_dns()
    await step(entry, freezer, minutes=15)
    assert entry.runtime_data.dns.view()["learning"]["days"] == 1


# The options screen


async def open_dns(
    hass: HomeAssistant, entry: MockConfigEntry, step_id: str = "dns_telltale"
):
    configure = hass.config_entries.options.async_configure
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    if step_id.startswith("dns_") and step_id != "dns_off":
        result = await configure(result["flow_id"], {"next_step_id": "dns"})
        assert result["menu_options"] == ["dns_telltale", "dns_adguard", "dns_pihole"]
    return await configure(result["flow_id"], {"next_step_id": step_id})


async def test_off_by_default(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    """Nothing is read, shown or stored unless a server is added."""
    assert loaded.runtime_data.dns is None
    assert loaded.runtime_data.data.dns is False
    result = await hass.config_entries.options.async_init(loaded.entry_id)
    assert result["menu_options"] == ["medals", "dns"]


async def test_options_add_change_and_turn_off(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    telltale: FakeTelltale,
    hass_storage,
) -> None:
    """Add a server, keep the token on a change, then delete everything."""
    configure = hass.config_entries.options.async_configure
    result = await open_dns(hass, loaded)
    form = {"url": telltale.url, "token": TOKEN, "addresses": HA}

    for change, error in (
        ({"url": "http://8.8.8.8"}, "not_local"),
        ({"url": "nonsense"}, "invalid_url"),
        ({"addresses": "192.168.1.5, x"}, "invalid_addresses"),
        ({"token": ""}, "token_needed"),
        ({}, "no_lookups"),
    ):
        result = await configure(result["flow_id"], {**form, **change})
        assert result["errors"] == {"base": error}

    telltale.look_up("beekeeper.hivehome.com", dt_util.utcnow() - timedelta(minutes=5))
    result = await configure(result["flow_id"], form)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    saved = loaded.options[CONF_DNS]
    assert loaded.data == {DATA_DNS_TOKEN: TOKEN}
    assert TOKEN not in str(dict(loaded.options))
    assert saved["detected"] == [HA]
    assert loaded.runtime_data.dns is not None

    # The saved token is kept for the same server, but never shown again...
    result = await open_dns(hass, loaded)
    assert TOKEN not in str(result["data_schema"].schema)
    result = await configure(
        result["flow_id"], {"url": telltale.url, "addresses": f"{HA}, fd00::5"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert loaded.data == {DATA_DNS_TOKEN: TOKEN}
    assert loaded.options[CONF_DNS]["addresses"] == [HA, "fd00::5"]
    # ...and never sent to a different one.
    result = await open_dns(hass, loaded)
    calls = len(telltale.calls)
    result = await configure(
        result["flow_id"], {"url": "http://127.0.0.1:1", "addresses": HA}
    )
    assert result["errors"] == {"base": "token_needed"}
    assert len(telltale.calls) == calls

    await loaded.runtime_data.dns.async_read()
    assert "privacy_data_map.dns" in hass_storage
    result = await open_dns(hass, loaded, "dns_off")
    await configure(result["flow_id"], {})
    await hass.async_block_till_done()
    assert CONF_DNS not in loaded.options
    assert loaded.data == {}
    assert loaded.runtime_data.dns is None
    assert "privacy_data_map.dns" not in hass_storage


async def test_options_do_not_overwrite_each_other(
    hass: HomeAssistant, setup_dns
) -> None:
    """Changing live medals keeps the DNS server."""
    entry = await setup_dns()
    result = await open_dns(hass, entry, "medals")
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"live_medals": False}
    )
    await hass.async_block_till_done()
    assert entry.data == {DATA_DNS_TOKEN: TOKEN}
    assert entry.options[CONF_DNS]["url"]
    assert entry.options["live_medals"] is False


async def test_token_leaves_the_options(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale, freezer
) -> None:
    """0.2.0b1 kept the token in the options, which connected tools can read."""
    entry = await setup_dns(token=TOKEN)
    assert entry.data == {DATA_DNS_TOKEN: TOKEN}
    assert "token" not in entry.options[CONF_DNS]
    await step(entry, freezer, minutes=15)  # and it still works


async def test_new_token_alone_takes_effect(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale
) -> None:
    """Replacing only the token reloads, so the old one stops being used."""
    entry = await setup_dns(verify_ssl=True)
    telltale.look_up("beekeeper.hivehome.com", dt_util.utcnow() - timedelta(minutes=5))
    # Entries from before 0.2.0b4 don't say which server; saving adds it.
    before = {
        **entry.options,
        CONF_DNS: {**entry.options[CONF_DNS], "server": "telltale"},
    }
    observer = entry.runtime_data.dns
    telltale.token = "tt_new_secret"
    result = await open_dns(hass, entry)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"url": telltale.url, "token": "tt_new_secret", "addresses": HA},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert dict(entry.options) == before
    assert entry.data == {DATA_DNS_TOKEN: "tt_new_secret"}
    assert entry.runtime_data.dns is not observer
    await entry.runtime_data.dns.async_read()
    assert entry.runtime_data.dns.status.error is None


async def test_long_first_read_survives_a_restart(
    hass: HomeAssistant, setup_dns, telltale: FakeTelltale, freezer, hass_storage
) -> None:
    """Each day read from history is saved before the next is asked for."""
    for day in range(1, 15):
        telltale.look_up("beekeeper.hivehome.com", NOW - timedelta(days=day))
    entry = await setup_dns(learn_from_history=True)
    source = entry.runtime_data.dns._source
    real, count = source.async_read, 0

    async def _fails_on_the_fifth(start: datetime, end: datetime):
        nonlocal count
        count += 1
        if count == 5:
            raise DnsSourceError("gone")
        return await real(start, end)

    with patch.object(source, "async_read", _fails_on_the_fifth):
        await entry.runtime_data.dns.async_read()
    stored = hass_storage["privacy_data_map.dns"]["data"]
    assert stored["read_day"] == "2026-12-10"
    assert stored["hosts"]
