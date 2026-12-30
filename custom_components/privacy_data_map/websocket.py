"""Admin-only websocket commands used by the panel."""

from __future__ import annotations

from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
import probatio

from .const import (
    ANSWER_CLEAR,
    ANSWER_HOME,
    ANSWER_INTERNET,
    DOMAIN,
    LIVE_MEDALS_MAX_DAYS,
)
from .coordinator import PrivacyDataMapCoordinator
from .observation import CHOICES

_REGISTERED = f"{DOMAIN}_ws_registered"


@callback
def async_register_websocket(hass: HomeAssistant) -> None:
    """Register commands once per Home Assistant run."""
    if hass.data.get(_REGISTERED):
        return
    websocket_api.async_register_command(hass, ws_report)
    websocket_api.async_register_command(hass, ws_rescan)
    websocket_api.async_register_command(hass, ws_acknowledge)
    websocket_api.async_register_command(hass, ws_connection_answer)
    websocket_api.async_register_command(hass, ws_exposure_accept)
    websocket_api.async_register_command(hass, ws_needs_review_close)
    websocket_api.async_register_command(hass, ws_automations_review)
    websocket_api.async_register_command(hass, ws_automations_clear)
    websocket_api.async_register_command(hass, ws_sharing_preview)
    websocket_api.async_register_command(hass, ws_sharing_set)
    websocket_api.async_register_command(hass, ws_live_medals_set)
    websocket_api.async_register_command(hass, ws_dns_choice)
    websocket_api.async_register_command(hass, ws_dns_close_summary)
    hass.data[_REGISTERED] = True


def _coordinator(hass: HomeAssistant) -> PrivacyDataMapCoordinator | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return entries[0].runtime_data if entries else None


def _payload(coordinator: PrivacyDataMapCoordinator) -> dict[str, Any]:
    report = coordinator.data.as_dict() if coordinator.data else None
    if report and coordinator.dns:
        coordinator.dns.apply_to(report)
    return {
        "report": report,
        "baseline": coordinator.baseline_view(),
        # Beside the report, never in it: the report goes into the download and the
        # diagnostics, and this describes what one home does.
        "automations": coordinator.automations.view(),
        "exposures": coordinator.exposures(),
        "needs_review": coordinator.needs_review(),
        # Also beside it: hosts can say a lot about a home.
        "addresses": coordinator.addresses(),
        # None unless the user added a DNS server.
        "dns": coordinator.dns.view() if coordinator.dns else None,
        # What would be sent, and what was. Nothing goes unless the user turned it on.
        "sharing": coordinator.sharing.view() if coordinator.sharing else None,
        # Kept while the download is off, for when it goes on.
        "medal_days": coordinator.medal_days(),
    }


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/report"})
@websocket_api.require_admin
@callback
def ws_report(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return the latest report."""
    if (coordinator := _coordinator(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "Privacy Data Map is not loaded")
        return
    connection.send_result(msg["id"], _payload(coordinator))


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/rescan"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_rescan(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Scan now and return the new report."""
    if (coordinator := _coordinator(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "Privacy Data Map is not loaded")
        return
    await coordinator.async_refresh()
    connection.send_result(msg["id"], _payload(coordinator))


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/acknowledge"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_acknowledge(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Mark new data flows as reviewed."""
    if (coordinator := _coordinator(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "Privacy Data Map is not loaded")
        return
    await coordinator.async_acknowledge()
    connection.send_result(msg["id"], _payload(coordinator))


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/connection_answer",
        probatio.Required("domain"): str,
        probatio.Required("choice"): probatio.In(
            (ANSWER_HOME, ANSWER_INTERNET, ANSWER_CLEAR)
        ),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_connection_answer(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Record where the user says an integration with an unknown connection goes."""
    if (coordinator := _coordinator(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "Privacy Data Map is not loaded")
        return
    if not await coordinator.async_answer(msg["domain"], msg["choice"]):
        connection.send_error(msg["id"], "not_found", "Its connection is known now")
        return
    connection.send_result(msg["id"], _payload(coordinator))


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/exposure_accept",
        probatio.Required("key"): str,
        probatio.Required("accepted"): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_exposure_accept(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Record that the user is fine with an exposure, or undo that."""
    if (coordinator := _coordinator(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "Privacy Data Map is not loaded")
        return
    if not await coordinator.async_accept_exposure(msg["key"], msg["accepted"]):
        connection.send_error(msg["id"], "not_found", "That exposure is off now")
        return
    connection.send_result(msg["id"], _payload(coordinator))


@websocket_api.websocket_command(
    {probatio.Required("type"): f"{DOMAIN}/needs_review_close"}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_needs_review_close(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Close the card that asks for reviews."""
    if (coordinator := _coordinator(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "Privacy Data Map is not loaded")
        return
    await coordinator.async_close_needs_review()
    connection.send_result(msg["id"], _payload(coordinator))


@websocket_api.websocket_command(
    {probatio.Required("type"): f"{DOMAIN}/automations_review"}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_automations_review(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Mark what automations and scripts send as reviewed."""
    if (coordinator := _coordinator(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "Privacy Data Map is not loaded")
        return
    await coordinator.automations.async_review()
    coordinator.async_update_listeners()
    connection.send_result(msg["id"], _payload(coordinator))


@websocket_api.websocket_command(
    {probatio.Required("type"): f"{DOMAIN}/automations_clear"}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_automations_clear(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Empty the list of changes. The baseline stays, so nothing alerts twice."""
    if (coordinator := _coordinator(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "Privacy Data Map is not loaded")
        return
    await coordinator.automations.async_clear()
    coordinator.async_update_listeners()
    connection.send_result(msg["id"], _payload(coordinator))


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/dns_choice",
        probatio.Required("key"): str,
        probatio.Required("choice"): probatio.In(CHOICES),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_dns_choice(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Record what the user said about one row of DNS lookups."""
    coordinator = _coordinator(hass)
    if coordinator is None or coordinator.dns is None:
        connection.send_error(msg["id"], "not_loaded", "DNS lookups are off")
        return
    if not await coordinator.dns.async_choose([msg["key"]], msg["choice"]):
        connection.send_error(msg["id"], "not_found", "That lookup is no longer listed")
        return
    connection.send_result(msg["id"], _payload(coordinator))


@websocket_api.websocket_command(
    {probatio.Required("type"): f"{DOMAIN}/sharing_preview"}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_sharing_preview(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Work out what would be sent now, to show before asking for consent."""
    coordinator = _coordinator(hass)
    if coordinator is None or coordinator.sharing is None or coordinator.dns is None:
        connection.send_error(msg["id"], "not_loaded", "Sharing isn't available")
        return
    await coordinator.sharing.async_preview()
    connection.send_result(msg["id"], _payload(coordinator))


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/sharing_set",
        probatio.Required("on"): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_sharing_set(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Turn DNS community sharing on or off."""
    coordinator = _coordinator(hass)
    if coordinator is None or not await coordinator.async_share(msg["on"]):
        connection.send_error(msg["id"], "not_loaded", "Sharing isn't available")
        return
    connection.send_result(msg["id"], _payload(coordinator))


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/live_medals_set",
        probatio.Required("on"): bool,
        probatio.Optional("days"): probatio.All(
            int, probatio.Range(min=1, max=LIVE_MEDALS_MAX_DAYS)
        ),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_live_medals_set(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Turn the medal download on or off, and choose how often."""
    coordinator = _coordinator(hass)
    if coordinator is None:
        connection.send_error(msg["id"], "not_loaded", "Privacy Data Map isn't loaded")
        return
    await coordinator.async_set_live_medals(msg["on"], msg.get("days"))
    connection.send_result(msg["id"], _payload(coordinator))


@websocket_api.websocket_command(
    {probatio.Required("type"): f"{DOMAIN}/dns_close_summary"}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_dns_close_summary(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Close the end-of-learning summary."""
    coordinator = _coordinator(hass)
    if coordinator is None or coordinator.dns is None:
        connection.send_error(msg["id"], "not_loaded", "DNS lookups are off")
        return
    await coordinator.dns.async_close_summary()
    connection.send_result(msg["id"], _payload(coordinator))
