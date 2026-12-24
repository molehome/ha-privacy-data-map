"""Where YAML-only integrations go: read from their addresses, or said by the user."""

from __future__ import annotations

import json
from unittest.mock import patch

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    async_capture_events,
    mock_integration,
)

from custom_components.privacy_data_map import adapters
from custom_components.privacy_data_map.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.privacy_data_map.yaml_setup import read_setup

OUT = "https://api.example.org/postcode/AB12?key=hunter2"
HOME = "http://10.1.2.3:8765/api"
TEMPLATED = "{{ states('input_text.address') }}"


@pytest.mark.parametrize(
    ("addresses", "hosts", "out"),
    [
        ([HOME], {"10.1.2.3": True}, False),
        (
            ["http://nas/x", "http://[fd00::1]:80/"],
            {"nas": True, "fd00::1": True},
            False,
        ),
        ([HOME, OUT], {"10.1.2.3": True, "api.example.org": False}, True),
        (["\n  https://a.org/x?from={{ now() }}\n"], {"a.org": False}, True),
        (["https://user:pw@a.org:8443/"], {"a.org": False}, True),
        ([TEMPLATED], {}, None),
        ([HOME, TEMPLATED], {"10.1.2.3": True}, None),
        (["http://{{ host }}/x"], {}, None),
        (["https://{{ name }}.a.org/x"], {}, None),
        ([OUT, TEMPLATED], {"api.example.org": False}, True),
        ([None], {}, None),
        (["http://[bad"], {}, None),
    ],
)
def test_addresses(addresses, hosts, out) -> None:
    """Every way to write one gives the same answer, and doubt stays doubt."""
    for config in (
        {"rest": [{"resource": a} for a in addresses]},
        {"rest kitchen": [{"resource_template": a} for a in addresses]},
        {"sensor": [{"platform": "rest", "resource": a} for a in addresses]},
        {"rest_command": {f"c{i}": {"url": a} for i, a in enumerate(addresses)}},
    ):
        setup = read_setup(config, {"rest", "rest_command", "sensor"})
        domain = "rest_command" if "rest_command" in config else "rest"
        assert setup.hosts.get(domain, {}) == hosts
        assert setup.goes_out(domain) is out


@pytest.mark.parametrize("value", [None, "x", [], ["x"], {}, {"a": None}, 3])
def test_odd_configuration(value) -> None:
    """Half-written YAML is unknown, never an error."""
    config = {"rest": value, "rest_command": value, "shell_command": value}
    setup = read_setup(config, set(config))
    assert all(setup.goes_out(domain) is None for domain in config)


def test_what_only_reads() -> None:
    """A sensor brings data in. A switch or a notification also sends."""
    running = {"rest", "command_line"}
    for config, expected in (
        ({"rest": [{"resource": OUT}]}, {"rest"}),
        ({"sensor": [{"platform": "rest"}]}, {"rest"}),
        ({"notify": [{"platform": "rest"}]}, set()),
        ({"rest": [], "switch": [{"platform": "rest"}]}, set()),
        ({"command_line": [{"sensor": {}}]}, {"command_line"}),
        ({"command_line": [{"sensor": {}}, {"notify": {}}]}, set()),
    ):
        assert read_setup(config, running).read_only == expected


async def _scan(hass, coordinator, config):
    adapters.forget_yaml(hass)
    hass.config.components.update({"rest", "rest_command", "command_line"})
    await _again(coordinator, config)


async def _again(coordinator, config):
    async def read(_hass):
        return config

    with patch("homeassistant.config.async_hass_config_yaml", side_effect=read):
        await coordinator.async_refresh()


def _row(coordinator, domain):
    return next(i for i in coordinator.data.integrations if i.domain == domain)


async def _send(client, command, **extra):
    await client.send_json_auto_id({"type": f"privacy_data_map/{command}", **extra})
    return await client.receive_json()


async def test_update_raises_no_alert_but_a_change_does(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """Reading addresses is our correction. A new one leaving home is news."""
    coordinator = loaded.runtime_data
    events = async_capture_events(hass, "privacy_data_map_new_flow")
    coordinator.baseline["relabelled"] = ["mobile_app_push"]
    out, home = {"rest": [{"resource": OUT}]}, {"rest": [{"resource": HOME}]}

    await _scan(hass, coordinator, out)
    row = _row(coordinator, "rest")
    assert (row.connection, row.evidence, row.leaves_home) == ("cloud", "setup", True)
    assert row.entities_stay
    assert not events

    await _scan(hass, coordinator, home)
    row = _row(coordinator, "rest")
    assert (row.connection, row.evidence, row.leaves_home) == ("local", "setup", False)

    await _scan(hass, coordinator, out)
    assert [e.data["flow"] for e in events] == ["integration:rest"]


async def test_reload_reads_again(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    """Reloading REST in Home Assistant takes effect without a restart."""
    coordinator = loaded.runtime_data
    await _scan(hass, coordinator, {"rest": [{"resource": HOME}]})
    out = {"rest": [{"resource": OUT}]}
    await _again(coordinator, out)
    assert _row(coordinator, "rest").connection == "local", "kept until a reload"

    hass.services.async_register("rest", "reload", lambda call: None)
    await hass.services.async_call("rest", "reload", blocking=True)
    await hass.async_block_till_done()
    await _again(coordinator, out)
    assert _row(coordinator, "rest").connection == "cloud"


async def test_hosts_reach_only_the_panel(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_ws_client, hass_storage
) -> None:
    """Shown to administrators; not in the report, diagnostics, storage or entities."""
    coordinator = loaded.runtime_data
    await _scan(hass, coordinator, {"rest": [{"resource": OUT}, {"resource": HOME}]})
    result = (await _send(await hass_ws_client(hass), "report"))["result"]
    assert result["addresses"] == {
        "rest": [
            {"host": "10.1.2.3", "home": True},
            {"host": "api.example.org", "home": False},
        ]
    }
    for secret in ("AB12", "hunter2"):
        assert secret not in json.dumps(result)
    elsewhere = json.dumps(
        [
            result["report"],
            await async_get_config_entry_diagnostics(hass, loaded),
            hass_storage["privacy_data_map.baseline"],
            [state.as_dict() for state in hass.states.async_all()],
        ],
        default=str,
    )
    for host in ("api.example.org", "10.1.2.3"):
        assert host not in elsewhere


async def test_answers(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_ws_client, hass_storage
) -> None:
    """The user can settle an unknown, undo it, and is asked again after a change."""
    coordinator = loaded.runtime_data
    events = async_capture_events(hass, "privacy_data_map_new_flow")
    config = {"command_line": [{"sensor": {"command": "curl example.org"}}]}
    await _scan(hass, coordinator, config)
    client = await hass_ws_client(hass)
    before = coordinator.data.as_dict()["summary"]["unknown"]

    async def answer(choice, domain="command_line"):
        return await _send(client, "connection_answer", domain=domain, choice=choice)

    summary = (await answer("home"))["result"]["report"]["summary"]
    assert summary["unknown"] == before - 1
    row = _row(coordinator, "command_line")
    assert (row.connection, row.evidence, row.leaves_home) == ("local", "told", False)
    # It promised nothing itself, so a lookup by it is no broken promise.
    assert coordinator.connections()["command_line"] == "unknown"

    # A different answer needs no undo first, and isn't news to the one who gave it.
    await answer("internet")
    row = _row(coordinator, "command_line")
    assert (row.connection, row.evidence, row.leaves_home) == ("cloud", "told", True)
    assert "integration:command_line" in coordinator.baseline["acknowledged"]
    assert not events
    stored = hass_storage["privacy_data_map.baseline"]["data"]["answers"]
    assert stored["command_line"]["choice"] == "internet"
    assert "example.org" not in json.dumps(stored)

    # Kept over a restart.
    await coordinator.async_load_baseline()
    await _scan(hass, coordinator, config)
    assert _row(coordinator, "command_line").evidence == "told"

    await answer("clear")
    assert _row(coordinator, "command_line").connection == "unknown"
    assert "integration:command_line" not in coordinator.baseline["acknowledged"]

    await answer("home")
    changed = {"command_line": [{"sensor": {"command": "curl other.org"}}]}
    await _scan(hass, coordinator, changed)
    assert _row(coordinator, "command_line").connection == "unknown"


async def test_custom_integration_can_be_answered(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_ws_client
) -> None:
    """One that declares nothing can be settled. If it declares later, that wins."""
    coordinator = loaded.runtime_data
    mock_integration(hass, MockModule("says_nothing"), built_in=False)
    MockConfigEntry(domain="says_nothing").add_to_hass(hass)
    await coordinator.async_refresh()
    assert _row(coordinator, "says_nothing").connection == "unknown"
    assert await coordinator.async_answer("says_nothing", "home")
    assert _row(coordinator, "says_nothing").connection == "local"

    mock_integration(
        hass,
        MockModule("says_nothing", partial_manifest={"iot_class": "cloud_polling"}),
        built_in=False,
    )
    await coordinator.async_refresh()
    row = _row(coordinator, "says_nothing")
    assert (row.connection, row.evidence) == ("cloud", "declared")


async def test_answer_refused(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_ws_client, hass_admin_user
) -> None:
    """Not where the connection is known, not for nonsense, and only for admins."""
    client = await hass_ws_client(hass)
    for domain in ("hive", "not_here"):
        msg = await _send(client, "connection_answer", domain=domain, choice="home")
        assert msg["error"]["code"] == "not_found"
    msg = await _send(client, "connection_answer", domain="hive", choice="maybe")
    assert msg["error"]["code"] == "invalid_format"
    assert loaded.runtime_data.baseline["answers"] == {}
    hass_admin_user.groups = []
    msg = await _send(client, "connection_answer", domain="hive", choice="home")
    assert msg["error"]["code"] == "unauthorized"
