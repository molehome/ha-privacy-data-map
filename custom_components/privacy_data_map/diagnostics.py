"""Diagnostics: counts and labels only, never entity ids."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import PrivacyConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: PrivacyConfigEntry
) -> dict[str, Any]:
    """Return diagnostics: no names of entities, hosts or people.

    They do list the integrations set up here, so sharing them is the user's choice.
    """
    coordinator = entry.runtime_data
    report = coordinator.data
    if report is None:
        return {"scanned": False}
    return {
        "scanned": True,
        "ha_version": report.ha_version,
        "integrations": [
            {
                "domain": i.domain,
                "iot_class": i.iot_class,
                "custom": i.custom,
                "categories": i.categories,
            }
            for i in report.integrations
        ],
        "assistants": {
            a.assistant: {
                "enabled": a.enabled,
                "exposed": len(a.entity_ids),
                "undecided": a.undecided,
            }
            for a in report.assistants
        },
        "llm_agents": [
            {"domain": a.domain, "can_control": a.can_control}
            for a in report.llm_agents
        ],
        "incoming_tools": len(report.incoming),
        "voice_pipelines": len(report.voice_pipelines),
        "remote_access": report.remote_access,
        "backup_locations": None
        if report.backups is None
        else [
            {"off_site": b.off_site, "encrypted": b.encrypted} for b in report.backups
        ],
        "companion_devices": len(report.companion_devices),
        "recorder_keep_days": report.recorder_keep_days,
        "pending_flows": len(coordinator.baseline["pending"]),
        "live_medals": report.live_medals,
        # Counts only: hostnames can say a lot about a home.
        "dns": coordinator.dns.counts() if coordinator.dns else None,
        "sharing": coordinator.sharing.on if coordinator.sharing else None,
    }
