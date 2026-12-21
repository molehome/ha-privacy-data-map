"""How the scan labels each integration's connection."""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_IGNORE, ConfigEntryDisabler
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


async def test_declared_connections_say_so(hass: HomeAssistant, home) -> None:
    """A manifest's own claim is labelled declared, never observed."""
    report = await async_scan(hass)
    hive = next(i for i in report.integrations if i.domain == "hive")
    assert hive.evidence == "declared"
    assert all(i.evidence != "observed" for i in report.integrations)


async def test_calculated_is_shown_as_internal(hass: HomeAssistant, home) -> None:
    """Manifest iot_class calculated is presented as internal and counted."""
    MockConfigEntry(domain="sun").add_to_hass(hass)
    report = await async_scan(hass)
    sun = next(i for i in report.integrations if i.domain == "sun")
    assert sun.iot_class == "calculated"
    assert sun.connection == "internal"
    assert sun.leaves_home is False
    assert report.as_dict()["summary"]["internal"] >= 1


async def test_ignored_and_disabled_integrations(hass: HomeAssistant, home) -> None:
    """An ignored discovery isn't set up; a disabled integration sends nothing."""
    MockConfigEntry(domain="smartthings", source=SOURCE_IGNORE).add_to_hass(hass)
    MockConfigEntry(domain="spotify", disabled_by=ConfigEntryDisabler.USER).add_to_hass(
        hass
    )
    report = await async_scan(hass)
    records = {i.domain: i for i in report.integrations}
    assert "smartthings" not in records
    assert records["spotify"].leaves_home is False
    assert "integration:spotify" not in report.flows
    assert "integration:hive" in report.flows
