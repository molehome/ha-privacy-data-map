"""How the scan labels each integration's connection."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    mock_integration,
)

from custom_components.privacy_data_map.scanner import HARDWARE_NOTE, async_scan


async def test_builtin_hardware_is_local(hass: HomeAssistant, home) -> None:
    """Board and adapter integrations declare no iot_class but stay local."""
    MockConfigEntry(domain="homeassistant_green").add_to_hass(hass)
    MockConfigEntry(domain="homeassistant_connect_zbt2").add_to_hass(hass)
    report = await async_scan(hass)
    for domain in ("homeassistant_green", "homeassistant_connect_zbt2"):
        record = next(i for i in report.integrations if i.domain == domain)
        assert record.iot_class is None
        assert record.connection == "local"
        assert record.leaves_home is False
        assert record.note == HARDWARE_NOTE
    assert "homeassistant_green" not in {i.domain for i in report.unknown_integrations}


async def test_custom_hardware_stays_unknown(hass: HomeAssistant, home) -> None:
    """A custom integration calling itself hardware gets no benefit of the doubt."""
    mock_integration(
        hass,
        MockModule("custom_board", partial_manifest={"integration_type": "hardware"}),
        built_in=False,
    )
    MockConfigEntry(domain="custom_board").add_to_hass(hass)
    report = await async_scan(hass)
    record = next(i for i in report.integrations if i.domain == "custom_board")
    assert record.connection == "unknown"
    assert record.note is None
