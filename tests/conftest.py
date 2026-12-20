"""Fixtures for Privacy Data Map tests."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.privacy_data_map.const import DOMAIN


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable custom integrations in every test."""
    return


@pytest.fixture
async def home(hass: HomeAssistant, entity_registry: er.EntityRegistry):
    """A small home: one cloud, one local and one unknown integration."""
    assert await async_setup_component(hass, "homeassistant", {})

    hive = MockConfigEntry(domain="hive", title="Hive")
    hive.add_to_hass(hass)
    entity_registry.async_get_or_create(
        "climate", "hive", "hive-1", config_entry=hive, suggested_object_id="main_house"
    )
    entity_registry.async_get_or_create(
        "binary_sensor",
        "hive",
        "hive-2",
        config_entry=hive,
        original_device_class="motion",
        suggested_object_id="hall_motion",
    )

    zha = MockConfigEntry(domain="zha", title="Zigbee")
    zha.add_to_hass(hass)
    entity_registry.async_get_or_create(
        "camera", "zha", "zha-1", config_entry=zha, suggested_object_id="garden"
    )

    mystery = MockConfigEntry(domain="not_a_real_integration", title="Mystery")
    mystery.add_to_hass(hass)

    return {"hive": hive, "zha": zha, "mystery": mystery}


@pytest.fixture
async def loaded(hass: HomeAssistant, home) -> MockConfigEntry:
    """Set up Privacy Data Map and wait for the first scan."""
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, title="Privacy Data Map")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.data is not None
    return entry
