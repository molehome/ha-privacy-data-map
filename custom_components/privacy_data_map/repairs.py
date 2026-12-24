"""Repair flows: confirming marks what was listed as reviewed or expected."""

from __future__ import annotations

from homeassistant.components.repairs import (
    ConfirmRepairFlow,
    RepairsFlow,
    RepairsFlowResult,
)
from homeassistant.core import HomeAssistant

from .const import (
    DOMAIN,
    ISSUE_AUTOMATIONS,
    ISSUE_DNS_LOCAL,
    ISSUE_DNS_NEW,
    ISSUE_NEW_FLOWS,
)


class NewFlowsRepairFlow(ConfirmRepairFlow):
    """Confirming the issue acknowledges every pending flow."""

    async def async_step_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Acknowledge on confirm."""
        if user_input is not None:
            entries = self.hass.config_entries.async_loaded_entries(DOMAIN)
            if entries:
                await entries[0].runtime_data.async_acknowledge()
        return await super().async_step_confirm(user_input)


class AutomationsRepairFlow(ConfirmRepairFlow):
    """Confirming marks what automations and scripts send as reviewed."""

    async def async_step_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Mark as reviewed on confirm."""
        if user_input is not None:
            entries = self.hass.config_entries.async_loaded_entries(DOMAIN)
            if entries:
                coordinator = entries[0].runtime_data
                await coordinator.automations.async_review()
                coordinator.async_update_listeners()
        return await super().async_step_confirm(user_input)


class DnsRepairFlow(ConfirmRepairFlow):
    """Confirming says the lookups listed are expected."""

    def __init__(self, issue: str) -> None:
        """Remember which of the two DNS repairs this is."""
        super().__init__()
        self._issue = issue

    async def async_step_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Mark as expected on confirm."""
        if user_input is not None:
            entries = self.hass.config_entries.async_loaded_entries(DOMAIN)
            if entries and entries[0].runtime_data.dns:
                await entries[0].runtime_data.dns.async_accept_issue(self._issue)
        return await super().async_step_confirm(user_input)


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Create the fix flow for an issue."""
    if issue_id == ISSUE_NEW_FLOWS:
        return NewFlowsRepairFlow()
    if issue_id == ISSUE_AUTOMATIONS:
        return AutomationsRepairFlow()
    if issue_id in (ISSUE_DNS_LOCAL, ISSUE_DNS_NEW):
        return DnsRepairFlow(issue_id)
    return ConfirmRepairFlow()
