"""Tests for the data-category rules."""

from __future__ import annotations

import pytest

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
        ("sensor.scale", "weight", HEALTH),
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
