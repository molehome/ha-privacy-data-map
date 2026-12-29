"""Privacy Data Map: see what personal data leaves your house."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.start import async_at_started

from .const import CONF_LIVE_MEDALS, DOMAIN, ISSUE_NEW_FLOWS, SERVICE_RESCAN
from .coordinator import PrivacyConfigEntry, PrivacyDataMapCoordinator
from .live_medals import LiveMedals
from .panel import async_register_panel, async_unregister_panel
from .websocket import async_register_websocket

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: PrivacyConfigEntry) -> bool:
    """Set up Privacy Data Map from a config entry."""
    coordinator = PrivacyDataMapCoordinator(hass, entry)
    await coordinator.async_load_baseline()
    entry.runtime_data = coordinator

    async_register_websocket(hass)
    await async_register_panel(hass)

    async def _rescan(_call: ServiceCall) -> None:
        await coordinator.async_refresh()

    async_register_admin_service(hass, DOMAIN, SERVICE_RESCAN, _rescan)

    if entry.options.get(CONF_LIVE_MEDALS, False):
        # Off by default. Only when the user has turned it on: a daily signed
        # download of medal levels, the integration's one network call.
        coordinator.live_medals = LiveMedals(
            hass, lambda: hass.async_create_task(coordinator.async_request_refresh())
        )
        entry.async_on_unload(coordinator.live_medals.async_stop)

    async def _first_scan(_hass: HomeAssistant) -> None:
        # Runs once Home Assistant has started, so the first scan (the
        # baseline) sees every integration, not just those loaded so far.
        await coordinator.async_refresh()
        coordinator.async_start_listeners()
        if coordinator.live_medals is not None:
            coordinator.live_medals.async_start()

    entry.async_on_unload(async_at_started(hass, _first_scan))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: PrivacyConfigEntry) -> bool:
    """Unload a config entry."""
    entry.runtime_data.async_stop_listeners()
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.services.async_remove(DOMAIN, SERVICE_RESCAN)
        async_unregister_panel(hass)
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: PrivacyConfigEntry) -> None:
    """Remove stored data when the integration is deleted."""
    coordinator = PrivacyDataMapCoordinator(hass, entry)
    await coordinator.async_remove_store()
    ir.async_delete_issue(hass, DOMAIN, ISSUE_NEW_FLOWS)
