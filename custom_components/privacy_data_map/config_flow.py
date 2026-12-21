"""Config and options flows for Privacy Data Map."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
import probatio

from .const import CONF_LIVE_MEDALS, DOMAIN, NAME


class PrivacyDataMapConfigFlow(ConfigFlow, domain=DOMAIN):
    """Single-step setup: nothing to configure."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm setup."""
        if user_input is not None:
            return self.async_create_entry(title=NAME, data={})
        return self.async_show_form(step_id="user")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> PrivacyDataMapOptionsFlow:
        """Return the options flow."""
        return PrivacyDataMapOptionsFlow()


class PrivacyDataMapOptionsFlow(OptionsFlowWithReload):
    """One option: live medal updates, off unless the user turns it on."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the option and what turning it on means."""
        if user_input is not None:
            return self.async_create_entry(
                data={CONF_LIVE_MEDALS: bool(user_input.get(CONF_LIVE_MEDALS))}
            )
        current = bool(self.config_entry.options.get(CONF_LIVE_MEDALS, False))
        return self.async_show_form(
            step_id="init",
            description_placeholders={
                "site": "privacydatamap.org",
                "privacy_url": "https://privacydatamap.org/privacy/#live-medals",
            },
            data_schema=probatio.Schema(
                {probatio.Optional(CONF_LIVE_MEDALS, default=current): bool}
            ),
        )
