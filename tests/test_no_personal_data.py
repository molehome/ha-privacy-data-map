"""What people without administrator rights, history and a shared report can see."""

from __future__ import annotations

from collections.abc import Iterator
import json
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockUser,
    async_capture_events,
)

from custom_components.privacy_data_map import adapters
from custom_components.privacy_data_map.const import (
    DOMAIN,
    EVENT_NEW_FLOW,
    ISSUE_NEW_FLOWS,
)
from custom_components.privacy_data_map.live_medals import fresh_session

ACCOUNT = "google_drive.jane_smith_gmail_com"
OTHER = "google_drive.bob_gmail_com"
KEY = "privacy_data_map.baseline"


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


def _repair(hass: HomeAssistant) -> dict[str, str]:
    issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_NEW_FLOWS)
    return issue.translation_placeholders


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
    await client.send_json_auto_id({"type": f"{DOMAIN}/report"})
    seen = json.dumps(
        [
            events[0].data,
            _repair(hass),
            hass_storage[KEY]["data"],
            (await client.receive_json())["result"],
        ],
        default=str,
    )
    assert "Off-site backups to Google Drive" in seen
    assert "jane" not in seen


async def test_a_second_account_is_still_news(
    hass: HomeAssistant, backups, loaded: MockConfigEntry
) -> None:
    """Without the address, two accounts must still be told apart."""
    backups.append(ACCOUNT)
    await loaded.runtime_data.async_refresh()
    events = async_capture_events(hass, EVENT_NEW_FLOW)
    backups.append(OTHER)
    await loaded.runtime_data.async_refresh()
    assert len(events) == 1


async def test_agent_titles_are_not_in_alerts(
    hass: HomeAssistant, entity_registry: er.EntityRegistry, loaded: MockConfigEntry
) -> None:
    """People write their own titles. Anyone signed in can read a repair card."""
    agent = MockConfigEntry(domain="anthropic", title="Jane's therapist")
    agent.add_to_hass(hass)
    entity_registry.async_get_or_create(
        "conversation", "anthropic", "a", config_entry=agent
    )
    await loaded.runtime_data.async_refresh()
    assert "llm:anthropic" in loaded.runtime_data.baseline["pending"]
    assert "Jane" not in json.dumps([_repair(hass), loaded.runtime_data.baseline])


async def test_update_from_0_1_0(
    hass: HomeAssistant, home, backups, hass_storage, entity_registry
) -> None:
    """What 0.1.0 stored is cleaned up, and nothing already seen becomes news."""
    backups.extend([ACCOUNT, OTHER])
    agent = MockConfigEntry(domain="anthropic", title="Jane's therapist")
    agent.add_to_hass(hass)
    entity_registry.async_get_or_create(
        "conversation", "anthropic", "a", config_entry=agent
    )
    hass_storage[KEY] = {
        "version": 1,
        "minor_version": 1,
        "key": KEY,
        "data": {
            "acknowledged": {
                "integration:hive": "Hive (cloud integration)",
                "integration:anthropic": "Anthropic (cloud integration)",
                "llm:anthropic": "Jane's therapist (LLM agent)",
                f"backup:{ACCOUNT}": f"Off-site backups to {ACCOUNT}",
            },
            "pending": {f"backup:{OTHER}": f"Off-site backups to {OTHER}"},
            "first_scan": "2026-12-21T09:00:00+00:00",
        },
    }
    assert await async_setup_component(hass, "http", {})
    events = async_capture_events(hass, EVENT_NEW_FLOW)
    entry = MockConfigEntry(domain=DOMAIN, title="Privacy Data Map")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert events == []
    baseline = entry.runtime_data.baseline
    assert len(baseline["pending"]) == 1
    assert len(baseline["acknowledged"]) == 4
    seen = json.dumps([hass_storage[KEY]["data"], _repair(hass)]).lower()
    assert "jane" not in seen
    assert "bob" not in seen


async def test_stored_file_is_private(hass: HomeAssistant, loaded) -> None:
    """Other accounts on the machine can't read it."""
    assert loaded.runtime_data._store._private is True


async def test_only_administrators_can_rescan(
    hass: HomeAssistant, loaded, hass_read_only_user: MockUser
) -> None:
    """Automations can, too: they run without a user."""
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN,
            "rescan",
            blocking=True,
            context=Context(user_id=hass_read_only_user.id),
        )
    await hass.services.async_call(DOMAIN, "rescan", blocking=True)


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
