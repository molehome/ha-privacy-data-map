"""Diagnostics must be safe to paste publicly."""

from __future__ import annotations

import json

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.privacy_data_map.diagnostics import (
    async_get_config_entry_diagnostics,
)


async def test_diagnostics_hold_no_entity_ids(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """Diagnostics contain domains and counts, never entity ids."""
    data = await async_get_config_entry_diagnostics(hass, loaded)
    text = json.dumps(data)
    assert data["scanned"] is True
    assert "hive" in text
    assert "climate.main_house" not in text
    assert "camera.garden" not in text
