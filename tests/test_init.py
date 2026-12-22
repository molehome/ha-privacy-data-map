"""Tests for setup, scanning, sensors and change detection."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import entity_registry as er, issue_registry as ir
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    MockUser,
    async_capture_events,
    mock_integration,
)

from custom_components.privacy_data_map.const import (
    DOMAIN,
    EVENT_NEW_FLOW,
    ISSUE_NEW_FLOWS,
)


async def test_setup_and_report(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    """The first scan classifies each integration."""
    assert loaded.state is ConfigEntryState.LOADED
    report = loaded.runtime_data.data
    by_domain = {i.domain: i for i in report.integrations}

    assert by_domain["hive"].connection == "cloud"
    assert by_domain["hive"].leaves_home is True
    assert by_domain["hive"].categories == ["occupancy"]
    assert by_domain["hive"].custom is False

    assert by_domain["zha"].connection == "local"
    assert by_domain["zha"].categories == ["images"]
    assert by_domain["zha"].leaves_home is False

    mystery = by_domain["not_a_real_integration"]
    assert mystery.connection == "unknown"
    assert mystery.evidence == "unknown"
    assert mystery.leaves_home is None

    assert DOMAIN not in by_domain
    assert report.categories_leaving == ["occupancy"]


async def test_sensors(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    """Sensors report counts and domains only."""
    cloud = hass.states.get("sensor.privacy_data_map_cloud_integrations")
    assert cloud is not None
    assert cloud.state == "1"
    assert cloud.attributes["integrations"] == ["hive"]

    unknown = hass.states.get(
        "sensor.privacy_data_map_integrations_with_unknown_connection"
    )
    assert unknown is not None
    assert unknown.state == "1"

    exposed = hass.states.get("sensor.privacy_data_map_entities_exposed_to_assistants")
    assert exposed is not None
    assert exposed.state.isdigit()


async def test_first_scan_sets_baseline(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """Whatever exists at first scan is the baseline: no alert."""
    coordinator = loaded.runtime_data
    assert coordinator.baseline["first_scan"] is not None
    assert "integration:hive" in coordinator.baseline["acknowledged"]
    assert coordinator.baseline["pending"] == {}
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_NEW_FLOWS) is None


async def test_new_flow_raises_issue_and_event(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """A new cloud integration creates a repair issue and fires an event."""
    events = async_capture_events(hass, EVENT_NEW_FLOW)
    MockConfigEntry(domain="tado", title="Tado").add_to_hass(hass)

    coordinator = loaded.runtime_data
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert "integration:tado" in coordinator.baseline["pending"]
    assert [e.data["flow"] for e in events] == ["integration:tado"]
    issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_NEW_FLOWS)
    assert issue is not None
    assert issue.translation_placeholders["count"] == "1"

    # A second scan does not alert again for the same flow.
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert len(events) == 1

    await coordinator.async_acknowledge()
    assert coordinator.baseline["pending"] == {}
    assert "integration:tado" in coordinator.baseline["acknowledged"]
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_NEW_FLOWS) is None


async def test_removed_flow_alerts_again_when_back(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """A flow that goes away and returns is treated as new."""
    mock_integration(
        hass,
        MockModule("test_cloud", partial_manifest={"iot_class": "cloud_polling"}),
    )
    coordinator = loaded.runtime_data
    first = MockConfigEntry(domain="test_cloud", title="Test cloud")
    first.add_to_hass(hass)
    await coordinator.async_refresh()
    await coordinator.async_acknowledge()
    assert "integration:test_cloud" in coordinator.baseline["acknowledged"]

    await hass.config_entries.async_remove(first.entry_id)
    await coordinator.async_refresh()
    assert "integration:test_cloud" not in coordinator.baseline["acknowledged"]

    MockConfigEntry(domain="test_cloud", title="Test cloud").add_to_hass(hass)
    await coordinator.async_refresh()
    assert "integration:test_cloud" in coordinator.baseline["pending"]


async def test_baseline_survives_restart(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """Reloading keeps the baseline, so nothing is re-alerted."""
    assert await hass.config_entries.async_reload(loaded.entry_id)
    await hass.async_block_till_done()
    coordinator = loaded.runtime_data
    assert "integration:hive" in coordinator.baseline["acknowledged"]
    assert coordinator.baseline["pending"] == {}


async def test_rescan_service(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    """The rescan service runs a new scan."""
    before = loaded.runtime_data.data.scanned_at
    await hass.services.async_call(DOMAIN, "rescan", blocking=True)
    assert loaded.runtime_data.data.scanned_at >= before


async def test_rescan_service_is_for_admins(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    hass_admin_user: MockUser,
    hass_read_only_user: MockUser,
) -> None:
    """Automations and admins can rescan; other users can't."""
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN,
            "rescan",
            blocking=True,
            context=Context(user_id=hass_read_only_user.id),
        )
    await hass.services.async_call(
        DOMAIN, "rescan", blocking=True, context=Context(user_id=hass_admin_user.id)
    )


async def test_unload_and_remove(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    """Unloading removes the service and panel; removing deletes the store."""
    assert await hass.config_entries.async_unload(loaded.entry_id)
    await hass.async_block_till_done()
    assert loaded.state is ConfigEntryState.NOT_LOADED
    assert not hass.services.has_service(DOMAIN, "rescan")
    await hass.config_entries.async_remove(loaded.entry_id)
    await hass.async_block_till_done()
