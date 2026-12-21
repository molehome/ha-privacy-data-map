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
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.util import dt as dt_util
import probatio

from .const import (
    CONF_DNS,
    CONF_DNS_ADDRESSES,
    CONF_DNS_DETECTED,
    CONF_DNS_HISTORY,
    CONF_DNS_TOKEN,
    CONF_DNS_URL,
    CONF_DNS_VERIFY_SSL,
    CONF_LIVE_MEDALS,
    DATA_DNS_TOKEN,
    DNS_LEARNING_DAYS,
    DOMAIN,
    NAME,
)
from .dns_source import DnsSourceError, async_check, clean_url, parse_ip
from .observation import async_detect_addresses, async_dns_available

# Leave the saved DNS token as it is.
_KEEP = "<keep>"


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
    """Two options, both off unless the user turns them on."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose what to change."""
        options = ["medals"]
        if await async_dns_available(self.hass):
            options.append("dns")
        if self.config_entry.options.get(CONF_DNS):
            options.append("dns_off")
        if options == ["medals"]:
            return await self.async_step_medals()
        return self.async_show_menu(step_id="init", menu_options=options)

    async def async_step_medals(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show live medal updates and what turning them on means."""
        if user_input is not None:
            return self._save(
                {CONF_LIVE_MEDALS: bool(user_input.get(CONF_LIVE_MEDALS))}
            )
        current = bool(self.config_entry.options.get(CONF_LIVE_MEDALS, False))
        return self.async_show_form(
            step_id="medals",
            description_placeholders={
                "site": "privacydatamap.org",
                "privacy_url": "https://privacydatamap.org/privacy/#live-medals",
            },
            data_schema=probatio.Schema(
                {probatio.Optional(CONF_LIVE_MEDALS, default=current): bool}
            ),
        )

    async def async_step_dns(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add or change the DNS server, after one test read."""
        saved = dict(self.config_entry.options.get(CONF_DNS) or {})
        detected = await async_detect_addresses(self.hass)
        errors: dict[str, str] = {}
        if user_input is not None:
            config, error = await self._async_check_dns(user_input, saved)
            if error is None:
                token = config.pop(CONF_DNS_TOKEN)
                return self._save(
                    {CONF_DNS: {**config, CONF_DNS_DETECTED: detected}}, token=token
                )
            errors["base"] = error
        shown = user_input or {
            **saved,
            CONF_DNS_ADDRESSES: ", ".join(saved.get(CONF_DNS_ADDRESSES) or detected),
        }
        text = TextSelector()
        return self.async_show_form(
            step_id="dns",
            errors=errors,
            description_placeholders={
                "days": str(DNS_LEARNING_DAYS),
                "example": "http://192.168.1.10:8053",
            },
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        CONF_DNS_URL, default=shown.get(CONF_DNS_URL, "")
                    ): text,
                    # Never sent back to the browser, so it isn't pre-filled.
                    probatio.Optional(CONF_DNS_TOKEN): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    probatio.Required(
                        CONF_DNS_ADDRESSES, default=shown.get(CONF_DNS_ADDRESSES, "")
                    ): text,
                    probatio.Optional(
                        CONF_DNS_VERIFY_SSL,
                        default=bool(shown.get(CONF_DNS_VERIFY_SSL, True)),
                    ): bool,
                    probatio.Optional(
                        CONF_DNS_HISTORY,
                        default=bool(shown.get(CONF_DNS_HISTORY, False)),
                    ): bool,
                }
            ),
        )

    async def async_step_dns_off(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm; setup deletes what was learned when the option is gone."""
        if user_input is None:
            return self.async_show_form(step_id="dns_off")
        return self._save({CONF_DNS: None}, token=None)

    async def _async_check_dns(
        self, user_input: dict[str, Any], saved: dict[str, Any]
    ) -> tuple[dict[str, Any], str | None]:
        """Return the settings to save, or the error to show."""
        parts = [p for p in str(user_input[CONF_DNS_ADDRESSES]).split(",") if p.strip()]
        addresses = [parse_ip(part) for part in parts]
        if not addresses or None in addresses:
            return {}, "invalid_addresses"
        try:
            url = clean_url(str(user_input[CONF_DNS_URL]))
        except DnsSourceError as err:
            return {}, err.key
        token = str(user_input.get(CONF_DNS_TOKEN) or "").strip()
        if not token and url == saved.get(CONF_DNS_URL):
            # A saved token is only ever sent to the server it was entered for.
            token = str(self.config_entry.data.get(DATA_DNS_TOKEN) or "")
        if not token:
            return {}, "token_needed"
        config = {
            CONF_DNS_URL: url,
            CONF_DNS_TOKEN: token,
            CONF_DNS_ADDRESSES: [str(a) for a in addresses],
            CONF_DNS_VERIFY_SSL: bool(user_input.get(CONF_DNS_VERIFY_SSL, True)),
            CONF_DNS_HISTORY: bool(user_input.get(CONF_DNS_HISTORY, False)),
        }
        try:
            await async_check(
                url,
                token,
                config[CONF_DNS_ADDRESSES],
                config[CONF_DNS_VERIFY_SSL],
                dt_util.utcnow(),
            )
        except DnsSourceError as err:
            return {}, err.key
        return config, None

    def _save(
        self, changes: dict[str, Any], token: str | None = _KEEP
    ) -> ConfigFlowResult:
        """Save one option without touching the other, and the DNS token apart."""
        entry = self.config_entry
        options = {**entry.options, **changes}
        options = {key: value for key, value in options.items() if value is not None}
        if token is not _KEEP:
            data = {k: v for k, v in entry.data.items() if k != DATA_DNS_TOKEN}
            if token:
                data[DATA_DNS_TOKEN] = token
            if (
                self.hass.config_entries.async_update_entry(entry, data=data)
                and options == entry.options
            ):
                # Only changed options reload by themselves, not a new token.
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_create_entry(data=options)
