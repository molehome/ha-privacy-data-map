"""Straight from v0.1.0 to this version, as most homes update.

The stored data below is what a real v0.1.0 wrote. Nothing changed in the home, so an
update may say nothing new, and must not go quiet about what comes later.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    async_capture_events,
    mock_integration,
)

from custom_components.privacy_data_map.adapters import backup_key
from custom_components.privacy_data_map.const import (
    DOMAIN,
    EVENT_NEW_FLOW,
    ISSUE_AUTOMATIONS,
    ISSUE_NEW_FLOWS,
)

from .test_automations import PORCH, ask, rooms  # noqa: F401
from .test_no_personal_data import ACCOUNT, backups_fixture  # noqa: F401

COMPONENT = Path(__file__).parents[1] / "custom_components" / "privacy_data_map"

BASELINE = {
    "version": 1,
    "minor_version": 1,
    "key": "privacy_data_map.baseline",
    "data": {
        "acknowledged": {
            "integration:anthropic": "Anthropic (cloud integration)",
            "integration:telegram_bot": "Telegram bot (cloud integration)",
            # As 0.1.0 stored it: Google Drive's holds the account's address.
            "backup:google_drive.jane_smith_gmail_com": "Off-site backups to "
            "google_drive.jane_smith_gmail_com",
            "integration:uptime_kuma": "Uptime Kuma (cloud integration)",
            "llm:anthropic": "Claude (LLM agent)",
            "llm:ollama": "Ollama (LLM agent)",
        },
        "pending": {"integration:hive": "Hive (cloud integration)"},
        "first_scan": "2026-12-21T09:00:00+00:00",
    },
}
# Its sensors: automations and dashboards use these names.
SENSORS = {
    "cloud_integrations": "cloud_integrations",
    "integrations_with_unknown_connection": "unknown_integrations",
    "entities_exposed_to_assistants": "exposed_entities",
}


@pytest.fixture(name="old_home")
async def old_home_fixture(
    hass: HomeAssistant,
    rooms,  # noqa: F811
    entity_registry: er.EntityRegistry,
    hass_storage,
) -> MockConfigEntry:
    """A home that ran v0.1.0, with everything we have since learned to read better."""
    hass_storage[BASELINE["key"]] = json.loads(json.dumps(BASELINE))
    for domain, data in (
        ("hive", {}),
        # Said to be a cloud, and now local.
        ("uptime_kuma", {"url": "http://192.168.1.5:3001"}),
        # Lets outside AI tools in. Not mentioned before.
        ("mcp_server", {"llm_hass_api": ["assist"]}),
        # Says it is local, and is set up with an address on the internet.
        ("says_local", {"host": "https://api.vendor.org"}),
        # Says nothing, likewise.
        ("says_nothing", {"host": "https://api.other.org"}),
    ):
        if domain.startswith("says_"):
            manifest = {"iot_class": "local_polling"} if domain == "says_local" else {}
            mock_integration(
                hass, MockModule(domain, partial_manifest=manifest), built_in=False
            )
        MockConfigEntry(domain=domain, data=data).add_to_hass(hass)
    # Sends a picture out, since long before the update.
    door = ask("ai_task.cloud_ai", attachments=[PORCH])
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {"id": "door", "alias": "Door", "triggers": [], "actions": [door]}
            ]
        },
    )
    hass.config.components.add("google_pubsub")

    entry = MockConfigEntry(
        domain=DOMAIN, title="Privacy Data Map", options={"live_medals": False}
    )
    entry.add_to_hass(hass)
    for name, unique in SENSORS.items():
        entity_registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{entry.entry_id}_{unique}",
            config_entry=entry,
            suggested_object_id=f"privacy_data_map_{name}",
        )
    assert await async_setup_component(hass, "http", {})
    return entry


async def _update(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    async def config(_hass):
        return {"google_pubsub": {"project_id": "x"}}

    with patch("homeassistant.config.async_hass_config_yaml", side_effect=config):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def test_update_says_nothing_new(
    hass: HomeAssistant, old_home: MockConfigEntry
) -> None:
    """Corrections of ours are no news. What was waiting still waits."""
    events = async_capture_events(hass, EVENT_NEW_FLOW)
    await _update(hass, old_home)
    coordinator = old_home.runtime_data
    rows = {i.domain: i for i in coordinator.data.integrations}
    # They really are shown differently now, or this would test nothing.
    for domain in ("mobile_app", "says_local", "says_nothing", "google_pubsub"):
        assert rows[domain].leaves_home, domain
    assert rows["uptime_kuma"].leaves_home is False
    assert "incoming:mcp_server" in coordinator.data.flows

    assert events == []
    assert list(coordinator.baseline["pending"]) == ["integration:hive"]
    issues = ir.async_get(hass)
    assert (
        issues.async_get_issue(DOMAIN, ISSUE_NEW_FLOWS).translation_placeholders[
            "count"
        ]
        == "1"
    )
    assert issues.async_get_issue(DOMAIN, ISSUE_AUTOMATIONS) is None
    assert coordinator.automations.open_alerts == 0
    assert [row["how"] for row in coordinator.automations.view()["rows"]] == [
        "baseline"
    ]
    assert hass.states.get("event.privacy_data_map_activity").state == "unknown"

    # And not later either.
    await coordinator.async_refresh()
    assert events == []


async def test_update_replaces_a_backup_account(
    hass: HomeAssistant,
    backups: list[str],
    old_home: MockConfigEntry,
    hass_storage,
) -> None:
    """The same backup under a name without its email address, so no alert."""
    backups.append(ACCOUNT)
    events = async_capture_events(hass, EVENT_NEW_FLOW)
    await _update(hass, old_home)
    assert events == []
    baseline = old_home.runtime_data.baseline
    assert any(
        key.startswith("backup:google_drive:") for key in baseline["acknowledged"]
    )
    assert "jane" not in json.dumps(hass_storage[BASELINE["key"]])


async def test_update_from_0_1_1(
    hass: HomeAssistant,
    backups: list[str],
    old_home: MockConfigEntry,
    hass_storage,
) -> None:
    """0.1.1 already stored backups under a fingerprint: they must be recognised."""
    backups.append(ACCOUNT)
    fingerprint = f"backup:{backup_key(ACCOUNT, old_home.entry_id)}"
    known = hass_storage[BASELINE["key"]]["data"]["acknowledged"]
    del known[f"backup:{ACCOUNT}"]
    known[fingerprint] = "Off-site backups to Google Drive"
    known["llm:anthropic"] = "Anthropic (LLM agent)"
    events = async_capture_events(hass, EVENT_NEW_FLOW)
    await _update(hass, old_home)
    assert events == []
    baseline = old_home.runtime_data.baseline
    assert fingerprint in baseline["acknowledged"]
    assert list(baseline["pending"]) == ["integration:hive"]


async def test_update_still_alerts_afterwards(
    hass: HomeAssistant, old_home: MockConfigEntry
) -> None:
    """Being quiet about our own corrections mustn't hide a change in the home."""
    await _update(hass, old_home)
    events = async_capture_events(hass, EVENT_NEW_FLOW)
    MockConfigEntry(domain="tibber").add_to_hass(hass)
    await old_home.runtime_data.async_refresh()
    assert [event.data["flow"] for event in events] == ["integration:tibber"]


async def test_added_while_updating_alerts(
    hass: HomeAssistant, old_home: MockConfigEntry
) -> None:
    """A cloud added just before the restart is news, not a correction."""
    events = async_capture_events(hass, EVENT_NEW_FLOW)
    MockConfigEntry(domain="tibber").add_to_hass(hass)
    await _update(hass, old_home)
    assert [event.data["flow"] for event in events] == ["integration:tibber"]


async def test_update_keeps_entities_and_turns_nothing_on(
    hass: HomeAssistant, old_home: MockConfigEntry, hass_storage
) -> None:
    """The same entity names, and everything optional still off."""
    await _update(hass, old_home)
    for name in SENSORS:
        state = hass.states.get(f"sensor.privacy_data_map_{name}")
        assert state is not None and state.state not in ("unavailable", "unknown")
        assert hass.states.get(f"sensor.privacy_data_map_{name}_2") is None
    assert old_home.options == {"live_medals": False}
    coordinator = old_home.runtime_data
    assert coordinator.live_medals is None
    assert coordinator.dns is None
    assert coordinator.sharing.on is False
    for name in ("dns", "sharing", "live_medals"):
        assert f"{DOMAIN}.{name}" not in hass_storage


async def test_everything_is_offered_in_any_version(
    hass: HomeAssistant, old_home: MockConfigEntry
) -> None:
    """No feature depends on what the version is called."""
    await _update(hass, old_home)
    result = await hass.config_entries.options.async_init(old_home.entry_id)
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["medals", "dns"]
    text = (COMPONENT / "translations" / "en.json").read_text()
    text += (COMPONENT / "www" / "privacy-data-map-panel.js").read_text()
    assert "beta" not in text.lower()
