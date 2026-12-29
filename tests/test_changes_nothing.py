"""Privacy Data Map only looks: a scan must not change anybody's settings."""

from __future__ import annotations

from pathlib import Path
import re

from homeassistant.components.homeassistant.const import DATA_EXPOSED_ENTITIES
from homeassistant.components.homeassistant.exposed_entities import (
    async_expose_entity,
    async_should_expose,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

SOURCE = Path(__file__).parent.parent / "custom_components" / "privacy_data_map"


async def test_a_scan_saves_no_exposure_settings(
    hass: HomeAssistant, entity_registry: er.EntityRegistry, loaded
) -> None:
    """Entities nobody has decided about stay undecided, with a unique id or without."""
    registered = entity_registry.async_get_or_create("light", "zha", "lamp").entity_id
    for entity_id in (registered, "switch.no_id", "light.decided"):
        hass.states.async_set(entity_id, "on")
    async_expose_entity(hass, "conversation", "light.decided", True)
    await hass.async_block_till_done()

    # Only settings of other integrations: our own entities may come and go.
    def others() -> dict:
        return {
            entity_id: entry.options
            for entity_id, entry in entity_registry.entities.items()
            if entry.platform != "privacy_data_map"
        }

    exposed = hass.data[DATA_EXPOSED_ENTITIES]
    before = others(), dict(exposed.entities)
    await loaded.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert loaded.runtime_data.last_update_success
    assert (others(), dict(exposed.entities)) == before
    assert not entity_registry.async_get(registered).options
    assert "switch.no_id" not in exposed.entities


async def test_turning_on_new_entities_later_still_works(
    hass: HomeAssistant, entity_registry: er.EntityRegistry, loaded
) -> None:
    """What the bug broke: a scan pinned entities as not exposed to Alexa."""
    lamp = entity_registry.async_get_or_create("light", "zha", "lamp").entity_id
    hass.states.async_set(lamp, "on")
    await loaded.runtime_data.async_refresh()
    hass.data[DATA_EXPOSED_ENTITIES].async_set_expose_new_entities("cloud.alexa", True)
    assert async_should_expose(hass, "cloud.alexa", lamp) is True


def test_nothing_that_saves_exposure_settings_is_used() -> None:
    """async_should_expose reads like a question, but saves the answer."""
    saves = re.compile(
        r"\b(async_should_expose|async_expose_entity|async_set_assistant_option"
        r"|async_set_expose_new_entities|async_update_entity_options)\b"
    )
    for path in SOURCE.rglob("*.py"):
        assert not saves.search(path.read_text()), path.name
