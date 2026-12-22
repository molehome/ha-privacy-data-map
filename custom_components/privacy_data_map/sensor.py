"""Sensors summarising the privacy report."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import PrivacyConfigEntry, PrivacyDataMapCoordinator
from .entity import device_info
from .scanner import Report

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class PrivacySensorDescription(SensorEntityDescription):
    """Describe a Privacy Data Map sensor."""

    value_fn: Callable[[Report], int]
    attrs_fn: Callable[[Report], dict[str, Any]]


SENSORS: tuple[PrivacySensorDescription, ...] = (
    PrivacySensorDescription(
        key="cloud_integrations",
        translation_key="cloud_integrations",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda r: len(r.cloud_integrations),
        attrs_fn=lambda r: {
            "integrations": [i.domain for i in r.cloud_integrations],
            "categories_leaving": r.categories_leaving,
        },
    ),
    PrivacySensorDescription(
        key="unknown_integrations",
        translation_key="unknown_integrations",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda r: len(r.unknown_integrations),
        attrs_fn=lambda r: {
            "integrations": [i.domain for i in r.unknown_integrations],
        },
    ),
    PrivacySensorDescription(
        key="exposed_entities",
        translation_key="exposed_entities",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda r: len(r.exposed_entity_ids),
        attrs_fn=lambda r: {
            a.assistant: len(a.entity_ids) for a in r.assistants if a.enabled
        },
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PrivacyConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            *(PrivacySensor(coordinator, description) for description in SENSORS),
            ToReviewSensor(coordinator),
        ]
    )


class PrivacySensor(CoordinatorEntity[PrivacyDataMapCoordinator], SensorEntity):
    """A count taken from the latest report."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    entity_description: PrivacySensorDescription

    def __init__(
        self,
        coordinator: PrivacyDataMapCoordinator,
        description: PrivacySensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{description.key}"
        self._attr_device_info = device_info(entry_id)

    @property
    def available(self) -> bool:
        """Available once the first scan has finished."""
        return super().available and self.coordinator.data is not None

    @property
    def native_value(self) -> int | None:
        """Return the count."""
        if (report := self.coordinator.data) is None:
            return None
        return self.entity_description.value_fn(report)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return supporting detail (domains and counts only)."""
        if (report := self.coordinator.data) is None:
            return None
        return self.entity_description.attrs_fn(report)


class ToReviewSensor(CoordinatorEntity[PrivacyDataMapCoordinator], SensorEntity):
    """How many alerts are waiting for the user. Counts only."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_translation_key = "to_review"

    def __init__(self, coordinator: PrivacyDataMapCoordinator) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_to_review"
        self._attr_device_info = device_info(entry_id)

    @property
    def available(self) -> bool:
        """Available once the first scan has finished."""
        return super().available and self.coordinator.data is not None

    @property
    def native_value(self) -> int:
        """Return the total."""
        return sum(self.coordinator.to_review().values())

    @property
    def extra_state_attributes(self) -> dict[str, int]:
        """Return the count of each kind."""
        return self.coordinator.to_review()
