"""Repair flow: reviewing new data flows marks them as acknowledged."""

from __future__ import annotations

from homeassistant.components.repairs import (
    ConfirmRepairFlow,
    RepairsFlow,
    RepairsFlowResult,
)
from homeassistant.core import HomeAssistant

from .const import DOMAIN, ISSUE_NEW_FLOWS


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


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Create the fix flow for an issue."""
    if issue_id == ISSUE_NEW_FLOWS:
        return NewFlowsRepairFlow()
    return ConfirmRepairFlow()
