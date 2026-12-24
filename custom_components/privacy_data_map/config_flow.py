"""Config and options flows for Privacy Data Map."""

from __future__ import annotations

import json
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers.hassio import is_hassio
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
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
    CONF_DNS_PASSWORD,
    CONF_DNS_SERVER,
    CONF_DNS_TOKEN,
    CONF_DNS_URL,
    CONF_DNS_USERNAME,
    CONF_DNS_VERIFY_SSL,
    CONF_LIVE_MEDALS,
    CONF_LIVE_MEDALS_DAYS,
    CONF_SHARE_ANSWERS,
    CONF_SHARE_HEALTH,
    DATA_DNS_TOKEN,
    DATA_DNS_USERNAME,
    DNS_LEARNING_DAYS,
    DOMAIN,
    KB_LINK,
    LIVE_MEDALS_DAYS,
    LIVE_MEDALS_MAX_DAYS,
    LIVE_MEDALS_PRIVACY_LINK,
    NAME,
    SHARE_PRIVACY_LINK,
    SHARE_SITE,
)
from .dns_source import (
    SERVER_ADGUARD,
    SERVER_PIHOLE,
    SERVER_TELLTALE,
    SOURCES,
    DnsSourceError,
    async_check,
    clean_url,
    parse_ip,
)
from .observation import async_detect_addresses, async_dns_available

# An address with the usual port, for each kind of server.
_EXAMPLES = {
    SERVER_TELLTALE: "http://192.168.1.10:8053",
    SERVER_ADGUARD: "http://192.168.1.10:3000",
    SERVER_PIHOLE: "https://192.168.1.10",
}
# Home Assistant OS passes its lookups through its own DNS service at this fixed
# address, which is what a DNS server on the same machine sees.
_SUPERVISOR_DNS = "172.30.32.3"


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
    """Every option is off unless the user turns it on."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose what to change."""
        options = ["medals"]
        if await async_dns_available(self.hass):
            options += ["dns", "sharing"]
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
                {
                    CONF_LIVE_MEDALS: bool(user_input.get(CONF_LIVE_MEDALS)),
                    CONF_LIVE_MEDALS_DAYS: int(
                        user_input.get(CONF_LIVE_MEDALS_DAYS, LIVE_MEDALS_DAYS)
                    ),
                }
            )
        options = self.config_entry.options
        current = bool(options.get(CONF_LIVE_MEDALS, False))
        days = options.get(CONF_LIVE_MEDALS_DAYS, LIVE_MEDALS_DAYS)
        return self.async_show_form(
            step_id="medals",
            description_placeholders={
                "site": "privacydatamap.org",
                "privacy_url": LIVE_MEDALS_PRIVACY_LINK,
                "kb_url": KB_LINK,
            },
            data_schema=probatio.Schema(
                {
                    probatio.Optional(CONF_LIVE_MEDALS, default=current): bool,
                    probatio.Optional(
                        CONF_LIVE_MEDALS_DAYS, default=days
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=1,
                            max=LIVE_MEDALS_MAX_DAYS,
                            step=1,
                            mode=NumberSelectorMode.BOX,
                            unit_of_measurement="days",
                        )
                    ),
                }
            ),
        )

    async def async_step_sharing(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Two choices about sharing, with exactly what each would send."""
        if user_input is not None:
            return self._save(
                {
                    key: bool(user_input.get(key))
                    for key in (CONF_SHARE_HEALTH, CONF_SHARE_ANSWERS)
                }
            )
        options = self.config_entry.options
        health, answers = "", []
        coordinator = getattr(self.config_entry, "runtime_data", None)
        if coordinator is not None and coordinator.sharing is not None:
            preview = await coordinator.sharing.async_preview()
            health, answers = (
                json.dumps(preview["health"], indent=1),
                preview["answers"],
            )
        return self.async_show_form(
            step_id="sharing",
            description_placeholders={
                "site": SHARE_SITE,
                "privacy_url": SHARE_PRIVACY_LINK,
                "health": health or "-",
                "answers": ", ".join(a.replace("|", " → ") for a in answers) or "-",
            },
            data_schema=probatio.Schema(
                {
                    probatio.Optional(key, default=bool(options.get(key, False))): bool
                    for key in (CONF_SHARE_HEALTH, CONF_SHARE_ANSWERS)
                }
            ),
        )

    async def async_step_dns(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the kind of DNS server."""
        return self.async_show_menu(
            step_id="dns", menu_options=[f"dns_{server}" for server in SOURCES]
        )

    async def async_step_dns_telltale(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add or change a TelltaleDNS server."""
        return await self._async_dns_form(SERVER_TELLTALE, user_input)

    async def async_step_dns_adguard(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add or change an AdGuard Home."""
        return await self._async_dns_form(SERVER_ADGUARD, user_input)

    async def async_step_dns_pihole(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add or change a Pi-hole."""
        return await self._async_dns_form(SERVER_PIHOLE, user_input)

    async def _async_dns_form(
        self, server: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Ask for the server's details, and save them after one test read."""
        saved = dict(self.config_entry.options.get(CONF_DNS) or {})
        if saved.get(CONF_DNS_SERVER, SERVER_TELLTALE) != server:
            saved = {}
        detected = await async_detect_addresses(self.hass)
        errors: dict[str, str] = {}
        if user_input is not None:
            config, secrets, error = await self._async_check_dns(
                server, user_input, saved
            )
            if error is None:
                return self._save(
                    {CONF_DNS: {**config, CONF_DNS_DETECTED: detected}}, secrets
                )
            errors["base"] = error
        addresses = saved.get(CONF_DNS_ADDRESSES) or [
            *detected,
            *([_SUPERVISOR_DNS] if self._may_share_machine(server) else []),
        ]
        username = self.config_entry.data.get(DATA_DNS_USERNAME, "") if saved else ""
        shown = user_input or {
            **saved,
            CONF_DNS_USERNAME: username,
            CONF_DNS_ADDRESSES: ", ".join(addresses),
        }
        text = TextSelector()
        # Never sent back to the browser, so it isn't pre-filled.
        secret = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
        fields: dict[Any, Any] = {
            probatio.Required(CONF_DNS_URL, default=shown.get(CONF_DNS_URL, "")): text
        }
        if server == SERVER_TELLTALE:
            fields[probatio.Optional(CONF_DNS_TOKEN)] = secret
        else:
            if server == SERVER_ADGUARD:
                # Suggested, not a default, so that it can be emptied.
                fields[
                    probatio.Optional(
                        CONF_DNS_USERNAME,
                        description={
                            "suggested_value": shown.get(CONF_DNS_USERNAME, "")
                        },
                    )
                ] = text
            fields[probatio.Optional(CONF_DNS_PASSWORD)] = secret
        fields |= {
            probatio.Required(
                CONF_DNS_ADDRESSES, default=shown.get(CONF_DNS_ADDRESSES, "")
            ): text,
            probatio.Optional(
                CONF_DNS_VERIFY_SSL,
                default=bool(shown.get(CONF_DNS_VERIFY_SSL, True)),
            ): bool,
            probatio.Optional(
                CONF_DNS_HISTORY, default=bool(shown.get(CONF_DNS_HISTORY, False))
            ): bool,
        }
        return self.async_show_form(
            step_id=f"dns_{server}",
            errors=errors,
            description_placeholders={
                "days": str(DNS_LEARNING_DAYS),
                "example": _EXAMPLES[server],
                "server": SOURCES[server].name,
                "app_address": "http://127.0.0.1:45158",
                "app_client": _SUPERVISOR_DNS,
            },
            data_schema=probatio.Schema(fields),
        )

    def _may_share_machine(self, server: str) -> bool:
        """AdGuard Home is often installed as a Home Assistant app."""
        return server == SERVER_ADGUARD and is_hassio(self.hass)

    async def async_step_dns_off(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm; setup deletes what was learned when the option is gone."""
        if user_input is None:
            return self.async_show_form(step_id="dns_off")
        return self._save({CONF_DNS: None}, {})

    async def _async_check_dns(
        self, server: str, user_input: dict[str, Any], saved: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, str], str | None]:
        """Return the settings and sign-in to save, or the error to show."""
        parts = [p for p in str(user_input[CONF_DNS_ADDRESSES]).split(",") if p.strip()]
        addresses = [parse_ip(part) for part in parts]
        if not addresses or None in addresses:
            return {}, {}, "invalid_addresses"
        try:
            url = clean_url(str(user_input[CONF_DNS_URL]))
        except DnsSourceError as err:
            return {}, {}, err.key
        username = str(user_input.get(CONF_DNS_USERNAME) or "").strip()
        if server == SERVER_TELLTALE:
            secret = str(user_input.get(CONF_DNS_TOKEN) or "").strip()
        else:
            secret = str(user_input.get(CONF_DNS_PASSWORD) or "")
        data = self.config_entry.data
        if (
            not secret
            and url == saved.get(CONF_DNS_URL)
            and username == data.get(DATA_DNS_USERNAME, "")
        ):
            # A saved one is only ever sent to the server it was entered for.
            secret = str(data.get(DATA_DNS_TOKEN) or "")
        if not secret and server == SERVER_TELLTALE:
            return {}, {}, "token_needed"
        if bool(username) != bool(secret) and server == SERVER_ADGUARD:
            return {}, {}, "sign_in_needed"
        config = {
            CONF_DNS_SERVER: server,
            CONF_DNS_URL: url,
            CONF_DNS_ADDRESSES: [str(a) for a in addresses],
            CONF_DNS_VERIFY_SSL: bool(user_input.get(CONF_DNS_VERIFY_SSL, True)),
            CONF_DNS_HISTORY: bool(user_input.get(CONF_DNS_HISTORY, False)),
        }
        source = SOURCES[server](
            url,
            secret,
            config[CONF_DNS_ADDRESSES],
            config[CONF_DNS_VERIFY_SSL],
            username,
        )
        try:
            await async_check(source, dt_util.utcnow())
        except DnsSourceError as err:
            return {}, {}, err.key
        secrets = {DATA_DNS_TOKEN: secret, DATA_DNS_USERNAME: username}
        return config, {k: v for k, v in secrets.items() if v}, None

    def _save(
        self, changes: dict[str, Any], secrets: dict[str, str] | None = None
    ) -> ConfigFlowResult:
        """Save one option without touching the other, and the DNS sign-in apart.

        secrets replaces the saved sign-in; None leaves it as it is.
        """
        entry = self.config_entry
        options = {**entry.options, **changes}
        options = {key: value for key, value in options.items() if value is not None}
        if secrets is not None:
            kept = {
                k: v
                for k, v in entry.data.items()
                if k not in (DATA_DNS_TOKEN, DATA_DNS_USERNAME)
            }
            if (
                self.hass.config_entries.async_update_entry(
                    entry, data={**kept, **secrets}
                )
                and options == entry.options
            ):
                # Only changed options reload by themselves, not a new token.
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_create_entry(data=options)
