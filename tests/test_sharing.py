"""Opt-in sharing: what is sent, when, and above all what never is."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
import json
from pathlib import Path
import re
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestServer
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.storage import Store
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.privacy_data_map.const import (
    DOMAIN,
    SHARE_ANSWER_URL,
    SHARE_HEALTH_URL,
    SHARE_NAME_URL,
)
from custom_components.privacy_data_map.endpoints import (
    Matcher,
    personal_in,
    public_integrations,
)
from custom_components.privacy_data_map.observation import DnsObserver
from custom_components.privacy_data_map.sharing import (
    HEALTH_FIELDS,
    Sharing,
    band,
    pair_hash,
)

BASE = "custom_components.privacy_data_map"
ON = {"share_dns": True}
DNS = {"url": "http://192.0.2.1"}
PAIR = "example.com|hue"
# site/test/share.test.mjs has the same value.
PAIR_HASH = "d90682c35384f06c1cd242988540c5787992f12c6b47cd0c2271e11899d5daff"


class FakeDns:
    """DNS lookups that have worked something out, without a server."""

    def __init__(self, *_args: Any) -> None:
        self.shareable: set[str] = set()
        self.config = {"server": "adguard"}
        self.status = SimpleNamespace(error_key=None, last_read="x")
        self.done_on: str | None = None
        self.open_alerts = 0

    def counts(self) -> dict[str, Any]:
        """As the real one counts."""
        return {
            "confidence": {"matched": 30, "not_identified": 4},
            "timing_check": {"right": 4, "wrong": 0},
            "learning": {"done_on": self.done_on},
        }

    async def async_load(self) -> None:
        """Nothing to load."""

    async def async_stop(self) -> None:
        """Nothing to stop."""

    def async_start(self) -> None:
        """Nothing to start."""

    def probable_owners(self) -> tuple[str, ...]:
        """Not what is tested here."""
        return ()

    def view(self) -> dict[str, Any]:
        """Not what is tested here."""
        return {}

    def apply_to(self, report: dict[str, Any]) -> None:
        """Not what is tested here."""


@pytest.fixture(autouse=True)
def dns_fixture():
    """DNS lookups themselves aren't what is tested here."""
    with patch(f"{BASE}.DnsObserver", FakeDns):
        yield


@pytest.fixture(autouse=True)
def midweek_fixture(freezer: FrozenDateTimeFactory) -> None:
    """Start on a Wednesday. Each calendar week has its own report, so a test of two days
    that starts at a weekend may rightly see two."""
    freezer.move_to("2027-01-06 12:00:00+00:00")


@pytest.fixture(name="setup")
async def setup_fixture(hass: HomeAssistant, home) -> Callable:
    """Set up with some options."""
    assert await async_setup_component(hass, "http", {})
    entries = []

    async def _setup(**options: Any) -> tuple[MockConfigEntry, Sharing]:
        entry = MockConfigEntry(domain=DOMAIN, options={"dns": DNS, **options})
        entry.add_to_hass(hass)
        entries.append(entry)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry, entry.runtime_data.sharing

    yield _setup
    for entry in entries:
        if hass.config_entries.async_get_entry(entry.entry_id) is None:
            continue
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.fixture(name="site")
def site_fixture(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    """The site, accepting everything."""
    for url in (SHARE_HEALTH_URL, SHARE_ANSWER_URL, SHARE_NAME_URL):
        aioclient_mock.post(url, json={"ok": True, "ask": False})
    return aioclient_mock


def found(sharing: Sharing, *pairs: str) -> None:
    """Pretend that this home worked something out."""
    sharing.coordinator.dns.shareable = set(pairs)


async def run(sharing: Sharing, freezer: FrozenDateTimeFactory, days: float) -> None:
    """Let time pass, checking every hour."""
    for _ in range(int(days * 24)):
        freezer.tick(timedelta(hours=1))
        await sharing.async_check()


def sent(site: AiohttpClientMocker) -> list[tuple[str, Any]]:
    """What reached the site."""
    return [
        (str(url).rpartition("/")[2], json.loads(body))
        for _, url, body, _ in site.mock_calls
    ]


def answers(site: AiohttpClientMocker) -> int:
    """How many hashes reached the site."""
    return sum(kind == "answer" for kind, _ in sent(site))


async def test_off_by_default(setup, site, freezer) -> None:
    """Weeks pass and nothing is sent, though the preview works."""
    _entry, sharing = await setup()
    found(sharing, PAIR)
    await run(sharing, freezer, 20)
    assert sent(site) == []
    view = sharing.view()
    assert (view["available"], view["on"]) == (True, False)
    assert view["health"]["dns"] == "adguard"
    assert view["log"] == []


async def test_health_report_holds_only_the_agreed_fields(
    hass: HomeAssistant, setup, site, freezer
) -> None:
    """Exactly these, whatever is set up; once a calendar week; and logged."""
    _entry, sharing = await setup(**ON)
    await sharing.async_check()
    assert sent(site) == [], "never at once"
    await run(sharing, freezer, 28)
    reports = sent(site)
    assert {kind for kind, _ in reports} == {"health"}
    assert 4 <= len(reports) <= 6
    body = reports[0][1]
    assert tuple(body) == HEALTH_FIELDS
    assert body["reload_right"] == "1-5"
    # A number that means nothing yet isn't sent.
    assert body["unidentified"] == "learning"
    sharing.coordinator.dns.done_on = "2026-12-29"
    assert (await sharing.async_preview())["health"]["unidentified"] == "1-5"
    text = json.dumps(reports)
    for private in ("hive", "zha", "example", "climate", hass.config.time_zone):
        assert private not in text
    weeks = [
        dt_util.parse_datetime(e["when"]).isocalendar()[:2]
        for e in sharing.view()["log"]
    ]
    assert len(weeks) == len(set(weeks)), "one a week"
    headers = site.mock_calls[0][3]
    assert set(headers) == {"Accept", "Content-Type", "User-Agent"}
    assert headers["User-Agent"] == "privacy-data-map"


async def test_answers_go_one_at_a_time_as_a_hash(setup, site, freezer) -> None:
    """Without anything that ties one to another or to the health report."""
    _entry, sharing = await setup(**ON)
    found(sharing, PAIR, "other.org|tibber")
    await sharing.async_check()
    assert sent(site) == []
    await run(sharing, freezer, 8)
    bodies = [body for kind, body in sent(site) if kind == "answer"]
    assert len(bodies) == 2
    assert {"v": 2, "hash": PAIR_HASH} in bodies
    assert all(set(b) == {"v", "hash"} for b in bodies)
    log = sharing.view()["log"]
    assert len({e["when"] for e in log}) == len(log)
    # Not again for months, and then once.
    await run(sharing, freezer, 70)
    assert answers(site) == 2
    await run(sharing, freezer, 25)
    assert answers(site) == 4


async def test_the_name_goes_only_when_asked(
    setup, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    """Once, some time after the site says that enough homes agree."""
    aioclient_mock.post(SHARE_ANSWER_URL, json={"ok": True, "ask": True})
    aioclient_mock.post(SHARE_NAME_URL, json={"ok": True})
    aioclient_mock.post(SHARE_HEALTH_URL, json={"ok": True})
    _entry, sharing = await setup(**ON)
    found(sharing, PAIR)
    await run(sharing, freezer, 30)
    assert [m for m in sent(aioclient_mock) if m[0] != "health"] == [
        ("answer", {"v": 2, "hash": PAIR_HASH}),
        ("name", {"v": 2, "domain": "example.com", "integration": "hue"}),
    ]


async def test_turning_off_and_changing_its_mind(
    hass: HomeAssistant, setup, site, freezer
) -> None:
    """Off means nothing more; an answer that no longer holds is dropped."""
    entry, sharing = await setup(**ON)
    found(sharing, PAIR)
    await sharing.async_check()
    assert [w["pair"] for w in sharing.view()["waiting"]] == [PAIR]
    found(sharing)
    await run(sharing, freezer, 8)
    assert {kind for kind, _ in sent(site)} == {"health"}
    count = len(sent(site))
    assert await hass.config_entries.async_unload(entry.entry_id)
    await run(sharing, freezer, 20)
    assert len(sent(site)) == count


async def test_failures_are_tried_again_tomorrow(
    setup, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    """Not every ten minutes; and a refusal isn't repeated until next week."""
    aioclient_mock.post(SHARE_HEALTH_URL, status=503)
    _entry, sharing = await setup(**ON)
    await run(sharing, freezer, 4)
    assert 2 <= len(sent(aioclient_mock)) <= 4
    assert sharing.view()["log"][0]["result"] == "failed"
    aioclient_mock.clear_requests()
    aioclient_mock.post(SHARE_HEALTH_URL, status=400)
    await run(sharing, freezer, 2)
    assert sharing.view()["log"][0]["result"] == "refused"
    assert len(sent(aioclient_mock)) <= 2


async def test_log_survives_and_goes_with_the_integration(
    hass: HomeAssistant, setup, site, freezer, hass_storage
) -> None:
    """Kept here only, and deleted when the integration is removed."""
    entry, sharing = await setup(**ON)
    await run(sharing, freezer, 2)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.sharing.view()["log"][0]["kind"] == "health"
    assert f"{DOMAIN}.sharing" in hass_storage
    await hass.config_entries.async_remove(entry.entry_id)
    assert f"{DOMAIN}.sharing" not in hass_storage


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ({"dns": DNS, "share_health": True, "share_answers": True}, ON),
        ({"dns": DNS, "share_health": True, "share_answers": False}, {}),
        ({"dns": DNS, "share_answers": True}, {}),
        ({"share_health": True, "share_answers": True}, {}),
        ({"dns": None, **ON}, {}),
        ({"dns": DNS, "share_dns": False}, {"share_dns": False}),
    ],
)
async def test_a_yes_is_never_stretched(setup, site, freezer, before, after) -> None:
    """Two earlier choices become one only if both were yes; none without DNS."""
    entry, sharing = await setup(**{"dns": None, **before})
    options = {k: v for k, v in entry.options.items() if k != "dns"}
    assert options == after
    await run(sharing, freezer, 3)
    assert bool(sent(site)) == bool(after.get("share_dns"))


async def test_without_dns_lookups_it_is_not_offered(
    hass: HomeAssistant, setup, site, freezer, hass_ws_client
) -> None:
    """Turning them off turns it off, the log stays, and adding them asks again."""
    entry, sharing = await setup(**ON)
    client = await hass_ws_client(hass)
    await run(sharing, freezer, 2)
    count = len(sent(site))
    assert count == 1
    flow = hass.config_entries.options
    result = await flow.async_init(entry.entry_id)
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "dns_off"})
    await flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    assert entry.options == {}
    sharing = entry.runtime_data.sharing
    view = sharing.view()
    assert (view["available"], view["on"], len(view["log"])) == (False, False, 1)
    result = await flow.async_init(entry.entry_id)
    assert "sharing" not in result["menu_options"]
    for command in ({"type": "sharing_set", "on": True}, {"type": "sharing_preview"}):
        await client.send_json_auto_id(
            {**command, "type": f"{DOMAIN}/{command['type']}"}
        )
        assert (await client.receive_json())["error"]["code"] == "not_loaded"
    await run(sharing, freezer, 15)
    assert len(sent(site)) == count
    hass.config_entries.async_update_entry(entry, options={"dns": DNS})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert not entry.runtime_data.sharing.on


async def test_options_show_it_first(hass: HomeAssistant, setup) -> None:
    """Off, with the exact report on the same screen."""
    entry, sharing = await setup()
    found(sharing, PAIR)
    flow = hass.config_entries.options
    result = await flow.async_init(entry.entry_id)
    assert "sharing" in result["menu_options"]
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "sharing"})
    assert result["type"] is FlowResultType.FORM
    shown = result["description_placeholders"]
    assert tuple(json.loads(shown["health"])) == HEALTH_FIELDS
    assert shown["answers"] == "example.com → hue"
    assert [k.default() for k in result["data_schema"].schema] == [False]
    result = await flow.async_configure(result["flow_id"], ON)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options == {"dns": DNS, **ON}
    # It shows up in the user's own map, and says what for.
    own = next(i for i in entry.runtime_data.data.integrations if i.domain == DOMAIN)
    assert own.name == "Privacy Data Map (DNS community sharing)"
    assert own.connection == "cloud"
    assert "once a week" in own.note


async def test_switches_on_the_tab(  # noqa: PLR0917
    hass: HomeAssistant, setup, site, freezer, hass_ws_client, hass_admin_user
) -> None:
    """The same option as under Configure, applied at once and without a reload."""
    entry, sharing = await setup()
    client = await hass_ws_client(hass)

    async def send(command, **extra):
        await client.send_json_auto_id({"type": f"{DOMAIN}/{command}", **extra})
        return await client.receive_json()

    shown = (await send("sharing_preview"))["result"]["sharing"]
    assert tuple(shown["health"]) == HEALTH_FIELDS
    assert not shown["on"]
    assert entry.options == {"dns": DNS}

    result = (await send("sharing_set", on=True))["result"]
    assert result["sharing"]["on"]
    assert entry.options == {"dns": DNS, **ON}
    assert entry.runtime_data.sharing is sharing
    own = next(i for i in entry.runtime_data.data.integrations if i.domain == DOMAIN)
    assert own.connection == "cloud"
    # An hour's grace here too.
    await run(sharing, freezer, 1 / 24)
    assert sent(site) == []
    await run(sharing, freezer, 2)
    assert [kind for kind, _ in sent(site)] == ["health"]

    result = (await send("sharing_set", on=False))["result"]
    assert result["sharing"]["health_due"] is None
    # Only the reading of the DNS server is left, on the local network.
    own = [i for i in result["report"]["integrations"] if i["domain"] == DOMAIN]
    assert [i["connection"] for i in own] == ["local"]
    await run(sharing, freezer, 15)
    assert len(sent(site)) == 1

    msg = await send("sharing_set", key="live_medals", on=True)
    assert msg["error"]["code"] == "invalid_format"
    hass_admin_user.groups = []
    for command in (
        ("sharing_preview", {}),
        ("sharing_set", {"on": True}),
    ):
        assert (await send(command[0], **command[1]))["error"]["code"] == "unauthorized"
    assert entry.options["share_dns"] is False


async def test_turning_off_stops_one_about_to_go(setup, site, freezer) -> None:
    """Turned off between writing it to the log and sending it."""
    _entry, sharing = await setup(**ON)
    await sharing.async_check()
    freezer.tick(timedelta(days=2))
    save = Store.async_save

    async def _save(store, data):
        sharing.agreed = False
        await save(store, data)

    with patch.object(Store, "async_save", _save):
        await sharing.async_check()
    assert sent(site) == []
    assert sharing.view()["log"][0]["result"] == "failed"


def test_the_tab_asks_in_the_words_of_the_options_screen() -> None:
    """Read from the same translation, not copied, and nothing goes on without them."""
    part = Path(__file__).parents[1] / "custom_components" / "privacy_data_map"
    strings = json.loads((part / "translations" / "en.json").read_text())
    step = strings["options"]["step"]["sharing"]
    panel = (part / "www" / "privacy-data-map-panel.js").read_text()
    assert '"component.privacy_data_map.options.step.sharing"' in panel
    for path in ("`data.${key}`", "`data_description.${key}`", '"description"'):
        assert f"text({path}" in panel
    assert set(step["data"]) == set(step["data_description"]) == set(ON)
    for name in re.findall(r"{(\w+)}", step["description"]):
        assert re.search(rf"\b{name}: ", panel), name
    assert "asked.title && asked.use && asked.all" in panel


@pytest.mark.usefixtures("socket_enabled")
async def test_the_log_is_what_really_went_out(setup, freezer, hass_storage) -> None:
    """Against a real server: same bytes, same headers, and on disk beforehand."""
    got = []

    async def _receive(request: web.Request) -> web.Response:
        log = hass_storage[f"{DOMAIN}.sharing"]["data"]["log"]
        got.append((await request.read(), dict(request.headers), dict(log[0])))
        reply = web.StreamResponse(headers={"Content-Type": "application/json"})
        await reply.prepare(request)
        # In two pieces, as a network may deliver it.
        await reply.write(b'{"ok":true,"kept":["One ')
        for _ in range(100):  # the clock is frozen, so let other tasks run instead
            await asyncio.sleep(0)
        await reply.write(b'line","' + b"x" * 500 + b'"]}')
        return reply

    app = web.Application()
    app.router.add_post("/health", _receive)
    server = TestServer(app, host="127.0.0.1")
    await server.start_server(access_log=None)
    _entry, sharing = await setup(**ON)
    with patch(f"{BASE}.sharing.SHARE_HEALTH_URL", str(server.make_url("/health"))):
        await run(sharing, freezer, 2)
    await server.close()
    (body, headers, before), entry = got[0], sharing.view()["log"][-1]
    assert before["result"] == "sending"
    assert before["text"].encode() == entry["text"].encode() == body
    assert entry["headers"] == headers
    assert "Cookie" not in headers
    assert entry["result"] == "sent"
    assert entry["kept"] == ["One line", "x" * 200]


def test_uses_are_stated_everywhere_the_same() -> None:
    """Under the switch, in the panel and in the notice: a new use needs new consent."""
    root = Path(__file__).parents[1]
    part = root / "custom_components" / "privacy_data_map"
    strings = json.loads((part / "translations" / "en.json").read_text())
    under = strings["options"]["step"]["sharing"]["data_description"]
    places = [
        " ".join(text.split())
        for text in (
            json.dumps(under),
            (part / "www" / "privacy-data-map-panel.js").read_text(),
            (root / "site" / "src" / "privacy.html").read_text(),
        )
    ]
    for use in (
        "find and fix the DNS servers it can't read",
        "check that what homes learn is right",
        "see how many addresses homes still can't identify",
        "add addresses that ten homes agree on to the data every home gets",
    ):
        for place in places:
            assert use in place, use
    # Earlier uses that were dropped.
    for old in ("developer to document", "leave beta"):
        assert not any(old in place for place in places)


def test_bands() -> None:
    """Ranges, never the number."""
    assert [band(n) for n in (0, 1, 5, 6, 20, 21, 50, 51, 900)] == [
        "0", "1-5", "1-5", "6-20", "6-20", "21-50", "21-50", "51+", "51+",
    ]  # fmt: skip


def test_hash_matches_the_site() -> None:
    """Or homes and site would never agree."""
    assert pair_hash("example.com", "hue") == PAIR_HASH


def test_anything_personal_is_left_out() -> None:
    """Checked before hashing: a hash can be guessed."""
    matcher = Matcher.load()
    settings = {
        "url": "https://cloud.smith-family.net/dav",
        "login": "jane@janes-shop.com",
        "yaml": "resource: http://files.other-place.org:8080/x, key abc",
        "nested": [{"api.known-vendor.io": True}],
    }
    observer = DnsObserver.__new__(DnsObserver)
    observer._matcher = matcher
    observer._public = public_integrations()
    names = {
        "sync.smith-family.net": "hue",  # in a URL
        "mail.janes-shop.com": "hue",  # in an email address
        "a.other-place.org": "hue",  # inside longer text
        "x.known-vendor.io": "hue",  # used as a key
        "myhouse.duckdns.org": "hue",  # dynamic DNS
        "cam.myhouse.duckdns.org": "hue",
        "bucket-123.s3.amazonaws.com": "hue",  # a shared cloud host
        "api.fine-vendor.com": "my_private_thing",  # not a public integration
        "api.not-here.com": "tibber",  # not set up here
        "api.good-vendor.com": "hue",
        "b.good-vendor.co.uk": "hive",
    }
    data = {
        "hosts": {
            h: {"host": h, "step": "learned", "owners": [o]} for h, o in names.items()
        },
    }
    # Already identified, or not settled: nothing to share.
    data["hosts"]["api.hivehome.com"] = {"step": "matched", "owners": ["hive"]}
    data["hosts"]["api.two-vendors.com"] = {"step": "learned", "owners": ["hue", "x"]}
    installed = SimpleNamespace(
        personal=personal_in(settings, matcher.suffixes),
        domains={"hue", "hive", "my_private_thing"},
        all_read=True,
    )
    observer._find_shareable(installed, data)
    assert observer.shareable == {"good-vendor.com|hue", "good-vendor.co.uk|hive"}
    # Settings that couldn't be read may hold any of them.
    installed.all_read = False
    observer._find_shareable(installed, data)
    assert observer.shareable == set()
