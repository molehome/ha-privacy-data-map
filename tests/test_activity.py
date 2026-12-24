"""The activity event entity, the "Items to review" sensor and the blueprint."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA
from homeassistant.components.blueprint.models import Blueprint, BlueprintInputs
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import yaml as yaml_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

ACTIVITY = "event.privacy_data_map_activity"
TO_REVIEW = "sensor.privacy_data_map_items_to_review"
BLUEPRINT = (
    Path(__file__).parents[1]
    / "blueprints/automation/privacy_data_map/privacy_alert.yaml"
)


async def _add(hass: HomeAssistant, loaded: MockConfigEntry, *domains: str) -> None:
    for domain in domains:
        MockConfigEntry(domain=domain, title=domain).add_to_hass(hass)
    await loaded.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_quiet_at_first(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    """The baseline is no news, and DNS kinds aren't offered without DNS."""
    state = hass.states.get(ACTIVITY)
    assert state.state == "unknown"
    assert state.attributes["event_types"] == ["new_data_flow", "automation_sends"]
    assert hass.states.get(TO_REVIEW).state == "0"
    assert "dns_lookups" not in hass.states.get(TO_REVIEW).attributes


async def test_new_flows(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    """One event for a scan, however many it found; none for the next scan."""
    await _add(hass, loaded, "tado", "netatmo")
    state = hass.states.get(ACTIVITY)
    assert state.attributes["event_type"] == "new_data_flow"
    assert state.attributes["count"] == 2
    assert "Tado" in state.attributes["description"]
    assert "Netatmo" in state.attributes["description"]
    review = hass.states.get(TO_REVIEW)
    assert review.state == "2"
    assert review.attributes["new_data_flows"] == 2

    await loaded.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(ACTIVITY).state == state.state

    await loaded.runtime_data.async_acknowledge()
    assert hass.states.get(TO_REVIEW).state == "0"


async def test_found_while_reloading(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """What the first scan after a reload finds is heard."""
    MockConfigEntry(domain="tado", title="Tado").add_to_hass(hass)
    assert await hass.config_entries.async_reload(loaded.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(ACTIVITY).attributes["event_type"] == "new_data_flow"


@pytest.mark.parametrize("kinds", [["new_data_flow"], ["new_lookup"]])
async def test_blueprint(
    hass: HomeAssistant, loaded: MockConfigEntry, kinds: list[str]
) -> None:
    """The blueprint sends one notification, only for the kinds chosen."""
    sent = async_mock_service(hass, "notify", "send_message")
    blueprint = Blueprint(
        yaml_util.load_yaml_dict(str(BLUEPRINT)),
        path=BLUEPRINT.name,
        expected_domain="automation",
        schema=AUTOMATION_BLUEPRINT_SCHEMA,
    )
    assert not blueprint.validate()
    inputs = BlueprintInputs(
        blueprint,
        {
            "use_blueprint": {
                "path": BLUEPRINT.name,
                "input": {
                    "activity": ACTIVITY,
                    "kinds": kinds,
                    "notify": ["notify.phone"],
                },
            }
        },
    )
    inputs.validate()
    config = inputs.async_substitute()
    config.pop("use_blueprint", None)
    config.pop("blueprint", None)
    assert await async_setup_component(
        hass, "automation", {"automation": {"alias": "Alert", **config}}
    )
    await hass.async_block_till_done()
    assert hass.states.get("automation.alert").state == "on"

    await _add(hass, loaded, "tado")
    if kinds == ["new_lookup"]:
        assert not sent
        return
    assert len(sent) == 1
    assert sent[0].data["title"] == "New data leaving your home"
    assert "Tado" in sent[0].data["message"]
    assert sent[0].data["entity_id"] == ["notify.phone"]

    # Coming back from a reload is not news.
    assert await hass.config_entries.async_reload(loaded.entry_id)
    await hass.async_block_till_done()
    assert len(sent) == 1
