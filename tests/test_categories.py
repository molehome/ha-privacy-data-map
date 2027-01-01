"""Tests for the data-category rules."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.privacy_data_map.automation_scan import Scan
from custom_components.privacy_data_map.categories import (
    AUDIO,
    ENERGY,
    HEALTH,
    IMAGES,
    LOCATION,
    MEDIA,
    OCCUPANCY,
    SECURITY,
    EntityFacts,
    categorise,
    sort_categories,
)
from custom_components.privacy_data_map.scanner import async_scan


@pytest.mark.parametrize(
    ("entity_id", "device_class", "expected"),
    [
        ("person.oliver", None, LOCATION),
        ("device_tracker.phone", None, LOCATION),
        ("camera.garden", None, IMAGES),
        ("assist_satellite.kitchen", None, AUDIO),
        ("media_player.lounge", None, MEDIA),
        ("climate.main_house", None, OCCUPANCY),
        ("binary_sensor.hall", "motion", OCCUPANCY),
        ("binary_sensor.front_door", "door", OCCUPANCY),
        ("binary_sensor.smoke", "smoke", None),
        ("lock.front", None, SECURITY),
        ("alarm_control_panel.home", None, SECURITY),
        ("sensor.grid_import", "energy", ENERGY),
        ("sensor.house_power", "power", ENERGY),
        ("sensor.body_weight", "weight", HEALTH),
        ("sensor.phone_health_connect_weight", "weight", HEALTH),
        ("sensor.printer_print_weight", "weight", None),
        ("sensor.kitchen_scale", "weight", None),
        ("sensor.gas_bottle", "weight", None),
        ("sensor.parcel_antibody_weight", "weight", None),
        ("sensor.oliver_sleep_score", None, HEALTH),
        ("sensor.watch_heart_rate", None, HEALTH),
        ("sensor.blood_pressure_systolic", None, HEALTH),
        ("sensor.lightweight_thing", None, None),
        ("sensor.outdoor_temperature", "temperature", None),
        ("light.kitchen", None, None),
    ],
)
def test_categorise(
    entity_id: str, device_class: str | None, expected: str | None
) -> None:
    """Each rule maps to the documented category."""
    assert categorise(EntityFacts(entity_id, device_class)) == expected


def test_sort_categories() -> None:
    """Categories come back in display order."""
    assert sort_categories({HEALTH, LOCATION, ENERGY}) == [LOCATION, ENERGY, HEALTH]


def _add_sensors(
    hass: HomeAssistant, platform: str, sensors: dict[str, str | None]
) -> None:
    """Add one device with these sensors: unique id and device class."""
    entry = MockConfigEntry(domain=platform)
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(platform, "one")}
    )
    for number, (unique_id, device_class) in enumerate(sensors.items()):
        er.async_get(hass).async_get_or_create(
            "sensor",
            platform,
            unique_id,
            # A name in another language says nothing to the rules.
            suggested_object_id=f"{platform}_messwert_{number}",
            config_entry=entry,
            device_id=device.id,
            original_device_class=device_class,
            # The one that tells may well be switched off.
            disabled_by=None if device_class else er.RegistryEntryDisabler.INTEGRATION,
        )


@pytest.mark.parametrize(
    ("sensors", "expected"),
    [
        # A printer, a pet feeder and a litter box that has a sleep mode.
        ({"serial_print_weight": "weight", "serial_nozzle": "temperature"}, []),
        ({"food_left": "weight", "battery": "battery"}, []),
        ({"pet_weight": "weight", "sleep_mode_start": "timestamp"}, []),
        # Scales for people: by another sensor, or by the sensor's own key.
        ({"aa:bb-mass": "weight", "aa:bb-impedance": None}, [HEALTH]),
        ({"user_weight": "weight", "user_fat_ratio": None}, [HEALTH]),
        ({"user_body/weight": "weight"}, [HEALTH]),
    ],
)
async def test_whose_weight(
    hass: HomeAssistant, sensors: dict[str, str | None], expected: list[str]
) -> None:
    """A weight is health data only when something points to a body."""
    _add_sensors(hass, "weigher", sensors)
    report = await async_scan(hass)
    record = next(i for i in report.integrations if i.domain == "weigher")
    assert record.categories == expected

    # What automations send is judged by the same rule.
    assert sorted(Scan(hass).categories_in("sensor.weigher_messwert_0")) == expected


async def test_a_body_scale_says_nothing_about_other_devices(
    hass: HomeAssistant,
) -> None:
    """Evidence stays with its device, even within one integration."""
    _add_sensors(hass, "weigher", {"a_bmi": None})
    entry = hass.config_entries.async_entries("weigher")[0]
    other = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("weigher", "two")}
    )
    er.async_get(hass).async_get_or_create(
        "sensor",
        "weigher",
        "b_mass",
        config_entry=entry,
        device_id=other.id,
        original_device_class="weight",
    )
    report = await async_scan(hass)
    record = next(i for i in report.integrations if i.domain == "weigher")
    assert record.categories == []
