"""Tests for the panel's websocket commands."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser


async def test_report(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_ws_client
) -> None:
    """Admins get the report."""
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "privacy_data_map/report"})
    msg = await client.receive_json()
    assert msg["success"]
    report = msg["result"]["report"]
    assert report["summary"]["cloud"] == 1
    assert report["summary"]["unknown"] == 1
    assert "category_labels" in report
    assert msg["result"]["baseline"]["pending"] == {}


async def test_rescan_and_acknowledge(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_ws_client
) -> None:
    """Rescan finds a new flow and acknowledge clears it."""
    MockConfigEntry(domain="tado", title="Tado").add_to_hass(hass)
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({"type": "privacy_data_map/rescan"})
    msg = await client.receive_json()
    assert msg["success"]
    assert "integration:tado" in msg["result"]["baseline"]["pending"]

    await client.send_json_auto_id({"type": "privacy_data_map/acknowledge"})
    msg = await client.receive_json()
    assert msg["success"]
    assert msg["result"]["baseline"]["pending"] == {}


async def test_non_admin_refused(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    hass_ws_client,
    hass_admin_user: MockUser,
) -> None:
    """Non-admin users cannot read the report."""
    hass_admin_user.groups = []
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "privacy_data_map/report"})
    msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "unauthorized"
