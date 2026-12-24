"""Privacy Data Map: see what personal data leaves your house."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.start import async_at_started

from .const import (
    CONF_DNS,
    CONF_DNS_TOKEN,
    CONF_DNS_USERNAME,
    CONF_LIVE_MEDALS,
    CONF_SHARE_DNS,
    CONF_SHARE_OLD,
    DATA_DNS_TOKEN,
    DATA_DNS_USERNAME,
    DOMAIN,
    ISSUE_AUTOMATIONS,
    ISSUE_NEW_FLOWS,
    SERVICE_RESCAN,
)
from .coordinator import PrivacyConfigEntry, PrivacyDataMapCoordinator
from .live_medals import async_remove_medals_store
from .observation import DnsObserver, async_dns_available, async_remove_store
from .panel import async_register_panel, async_unregister_panel
from .sharing import Sharing, async_remove_sharing_store
from .websocket import async_register_websocket

PLATFORMS: list[Platform] = [Platform.EVENT, Platform.SENSOR]


def _move_token(hass: HomeAssistant, entry: PrivacyConfigEntry) -> None:
    """0.2.0b1 kept the DNS token in the options; move it out of them."""
    dns = entry.options.get(CONF_DNS)
    if not dns or CONF_DNS_TOKEN not in dns:
        return
    dns = dict(dns)
    token = dns.pop(CONF_DNS_TOKEN)
    hass.config_entries.async_update_entry(
        entry,
        # A token already in the data is newer.
        data={DATA_DNS_TOKEN: token, **entry.data},
        options={**entry.options, CONF_DNS: dns},
    )


@callback
def _settle_sharing(hass: HomeAssistant, entry: PrivacyConfigEntry) -> None:
    """One choice, that goes when DNS lookups do, so that adding them asks again.

    Before 0.2.0b21 there were two. Only a yes to both is a yes to the one.
    """
    options = dict(entry.options)
    old = [options.pop(key, None) for key in CONF_SHARE_OLD]
    if all(old):
        options.setdefault(CONF_SHARE_DNS, True)
    if not options.get(CONF_DNS):
        options.pop(CONF_SHARE_DNS, None)
    if options != entry.options:
        hass.config_entries.async_update_entry(entry, options=options)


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
        # Off by default. Only when the user has turned it on: a regular signed
        # download of medal levels, the integration's one internet call.
        await coordinator.async_create_live_medals().async_load()
    else:
        await async_remove_medals_store(hass)
    # The panel can turn it on or off later, so look for it when unloading.
    entry.async_on_unload(coordinator.async_stop_live_medals)

    _move_token(hass, entry)
    dns = entry.options.get(CONF_DNS)
    if dns and await async_dns_available(hass):
        # Off by default, and only offered in beta versions. Only when the user has
        # added their own DNS server: reads Home Assistant's lookups from it, on
        # the local network.
        coordinator.dns = DnsObserver(
            hass,
            {
                **dns,
                CONF_DNS_TOKEN: entry.data.get(DATA_DNS_TOKEN, ""),
                CONF_DNS_USERNAME: entry.data.get(DATA_DNS_USERNAME, ""),
            },
            coordinator.async_update_listeners,
            coordinator.connections,
        )
        await coordinator.dns.async_load()
        entry.async_on_unload(coordinator.dns.async_stop)
    elif not dns:
        # Turned off, or never on: keep nothing that was learned.
        await async_remove_store(hass)

    if await async_dns_available(hass):
        # On trial with DNS lookups, in beta versions only. Sends nothing unless the
        # user turned it on; the panel shows what it would send.
        _settle_sharing(hass, entry)
        coordinator.sharing = Sharing(
            hass,
            coordinator,
            agreed=bool(entry.options.get(CONF_SHARE_DNS, False)),
        )
        await coordinator.sharing.async_load()
        entry.async_on_unload(coordinator.sharing.async_stop)

    async def _first_scan(_hass: HomeAssistant) -> None:
        # Runs once Home Assistant has started, so the first scan (the
        # baseline) sees every integration, not just those loaded so far.
        await coordinator.async_refresh()
        coordinator.async_start_listeners()
        if coordinator.live_medals is not None:
            coordinator.live_medals.async_start()
        if coordinator.dns is not None:
            coordinator.dns.async_start()
        if coordinator.sharing is not None:
            coordinator.sharing.async_start()

    # Entities first, so the activity entity hears what the first scan finds.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(async_at_started(hass, _first_scan))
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
    await async_remove_store(hass)
    await async_remove_sharing_store(hass)
    await async_remove_medals_store(hass)
    ir.async_delete_issue(hass, DOMAIN, ISSUE_NEW_FLOWS)
    ir.async_delete_issue(hass, DOMAIN, ISSUE_AUTOMATIONS)
