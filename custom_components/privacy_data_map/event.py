"""An event entity for alerts, so automations need no YAML."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    ACTIVITY_AUTOMATION,
    ACTIVITY_LOCAL_LOOKUP,
    ACTIVITY_NEW_FLOW,
    ACTIVITY_NEW_LOOKUP,
    SIGNAL_ACTIVITY,
)
from .coordinator import PrivacyConfigEntry
from .entity import device_info

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PrivacyConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the activity entity."""
    async_add_entities([PrivacyActivity(entry)])


class PrivacyActivity(EventEntity):
    """Fires once for each kind of alert in a scan or DNS read.

    Its attributes are kept in Home Assistant's history, so they name integrations
    but never the addresses looked up, nor any automation or script.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "activity"

    def __init__(self, entry: PrivacyConfigEntry) -> None:
        """Initialise the entity."""
        self._attr_unique_id = f"{entry.entry_id}_activity"
        self._attr_device_info = device_info(entry.entry_id)
        self._attr_event_types = [ACTIVITY_NEW_FLOW, ACTIVITY_AUTOMATION]
        if entry.runtime_data.dns is not None:
            self._attr_event_types += [ACTIVITY_NEW_LOOKUP, ACTIVITY_LOCAL_LOOKUP]

    async def async_added_to_hass(self) -> None:
        """Listen for alerts."""
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_ACTIVITY, self._activity)
        )

    @callback
    def _activity(self, kind: str, labels: list[str]) -> None:
        self._trigger_event(
            kind,
            {
                "count": len(labels),
                "description": ", ".join(sorted(set(labels))),
            },
        )
        self.async_write_ha_state()
