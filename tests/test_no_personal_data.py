"""What people without administrator rights, history and other phones can see."""

from __future__ import annotations

from collections.abc import Iterator
import json
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
)

from custom_components.privacy_data_map import adapters
from custom_components.privacy_data_map.const import EVENT_NEW_FLOW
from custom_components.privacy_data_map.live_medals import fresh_session

ACCOUNT = "google_drive.jane_smith_gmail_com"
OTHER = "google_drive.bob_gmail_com"
ACTIVITY = "event.privacy_data_map_activity"


@pytest.fixture(name="backups")
def backups_fixture(hass: HomeAssistant) -> Iterator[list[str]]:
    """Where backups go, by Home Assistant's own ids."""
    ids = ["backup.local"]
    real = adapters.backup_locations

    def fake(hass_, salt="", names=None):
        hass_.config.components.add("backup")
        manager = SimpleNamespace(
            local_backup_agents={"backup.local": None},
            config=SimpleNamespace(
                data=SimpleNamespace(
                    create_backup=SimpleNamespace(agent_ids=list(ids), password="x"),
                    agents={},
                )
            ),
        )
        with patch.dict(hass_.data, {"backup": manager}):
            return real(hass_, salt, names)

    with patch.object(adapters, "backup_locations", fake):
        yield ids


async def test_backup_account_goes_nowhere(
    hass: HomeAssistant, backups, loaded: MockConfigEntry, hass_storage, hass_ws_client
) -> None:
    """The id of a Google Drive backup is the account's email address."""
    events = async_capture_events(hass, EVENT_NEW_FLOW)
    backups.append(ACCOUNT)
    await loaded.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert len(events) == 1
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "privacy_data_map/report"})
    seen = json.dumps(
        [
            events[0].data,
            dict(hass.states.get(ACTIVITY).attributes),
            hass_storage["privacy_data_map.baseline"]["data"],
            (await client.receive_json())["result"],
        ],
        default=str,
    )
    assert "Off-site backups to Google Drive" in seen
    assert "jane" not in seen

    # A second account is still news, and one that stays isn't.
    backups.append(OTHER)
    await loaded.runtime_data.async_refresh()
    await loaded.runtime_data.async_refresh()
    assert len(events) == 2
    assert events[0].data["flow"] != events[1].data["flow"]


def test_backup_key_differs_between_homes() -> None:
    """Or an address could be guessed from it."""
    assert adapters.backup_key(ACCOUNT, "a") != adapters.backup_key(ACCOUNT, "b")
    assert adapters.is_raw_backup_id(ACCOUNT)
    assert adapters.is_raw_backup_id("dropbox.dbid:AAA")
    assert not adapters.is_raw_backup_id(adapters.backup_key(ACCOUNT, "a"))


async def test_ai_agent_title_is_not_passed_on(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """People write their own titles."""
    events = async_capture_events(hass, EVENT_NEW_FLOW)
    entry = MockConfigEntry(domain="anthropic", title="Jane's secret helper")
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "conversation", "anthropic", "x", config_entry=entry
    )
    await loaded.runtime_data.async_refresh()
    await hass.async_block_till_done()
    said = json.dumps([e.data for e in events])
    assert "Anthropic (LLM agent)" in said
    assert "Jane" not in said + str(hass.states.get(ACTIVITY).attributes)


@pytest.mark.usefixtures("socket_enabled")
async def test_no_cookies(hass: HomeAssistant) -> None:
    """Home Assistant's shared session would send this one back."""
    assert await async_setup_component(hass, "network", {})
    cookies: list[str | None] = []

    async def handle(request: web.Request) -> web.Response:
        cookies.append(request.headers.get("Cookie"))
        response = web.Response()
        response.set_cookie("id", "home-1")
        return response

    app = web.Application()
    app.router.add_get("/", handle)
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    for _ in range(2):
        with fresh_session(hass) as session:
            # By address, cookies are kept only by a jar told to: make this one.
            assert type(session.cookie_jar).__name__ == "DummyCookieJar"
            async with session.get(server.make_url("/")) as response:
                assert response.status == 200
        assert session.closed
    assert cookies == [None, None]
    await server.close()
