"""Reloading while a scan is running must not leave Home Assistant waiting for ever."""

from __future__ import annotations

import asyncio
from pathlib import Path
import threading
from unittest.mock import patch

from homeassistant import loader
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.privacy_data_map.const import DOMAIN


async def test_reload_during_a_scan(hass: HomeAssistant, home) -> None:
    """The six-hourly scan is cancelled by a reload, in the middle of a lookup.

    Home Assistant keeps a marker while it looks an integration up. If whoever asked
    is cancelled, nothing clears it, and everyone who asks later waits for ever.
    """
    # Left behind by an integration that is no longer installed: looked up every time.
    MockConfigEntry(domain="gone_away").add_to_hass(hass)
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    asked, carry_on = threading.Event(), threading.Event()
    resolve = loader._resolve_integrations_from_root

    def _slow(*args):
        asked.set()
        carry_on.wait(5)
        return resolve(*args)

    with patch.object(loader, "_resolve_integrations_from_root", _slow):
        # As the update coordinator starts it.
        entry.async_create_background_task(
            hass, entry.runtime_data.async_refresh(), "six-hourly scan"
        )
        assert await hass.async_add_executor_job(asked.wait, 5)
        reload = hass.async_create_task(
            hass.config_entries.async_reload(entry.entry_id)
        )
        await asyncio.sleep(0.1)
        carry_on.set()
        async with asyncio.timeout(5):
            assert await reload
    async with asyncio.timeout(5):
        await entry.runtime_data.async_refresh()
        # Anyone else in Home Assistant who asks gets an answer too.
        await loader.async_get_integrations(hass, ["gone_away"])
    assert entry.runtime_data.last_update_success
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)


def test_every_lookup_goes_through_the_adapter() -> None:
    """The plain function is only safe where nothing can cancel it."""
    part = Path(__file__).parents[1] / "custom_components" / "privacy_data_map"
    users = [
        p.name for p in part.glob("*.py") if "async_get_integrations" in p.read_text()
    ]
    assert users == ["adapters.py"]
