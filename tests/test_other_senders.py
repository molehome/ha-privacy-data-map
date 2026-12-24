"""Beyond automations: helpers, dashboards, alerts, voice commands, AI instructions,
integrations set up in YAML, and tools that connect in. Uses the real integrations.
"""

from __future__ import annotations

import json
from types import MappingProxyType
from unittest.mock import patch

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    mock_integration,
)

from custom_components.privacy_data_map import adapters
from custom_components.privacy_data_map.automation_scan import async_scan_automations
from custom_components.privacy_data_map.automations import AutomationWatch
from custom_components.privacy_data_map.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.privacy_data_map.scanner import async_scan

from .test_automations import PORCH, ask, rooms, scan  # noqa: F401

pytestmark = pytest.mark.usefixtures("rooms")

TELL_ANN = {"action": "notify.send_message", "target": {"entity_id": "notify.ann"}}


async def found(hass: HomeAssistant) -> dict[tuple[str, str], dict]:
    """Everything that sends, as {(kind, name): sends}."""
    await hass.async_block_till_done()
    senders, _ = await async_scan_automations(hass, await async_scan(hass))
    return {(s.kind, s.name): s.sends for s in senders if s.sends}


async def template_entry(hass: HomeAssistant, name: str, **options) -> MockConfigEntry:
    """A template helper made in the interface."""
    entry = MockConfigEntry(
        domain="template", title=name, options={"name": name, **options}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_text_helper_is_named(hass: HomeAssistant) -> None:
    """We say which helper the text came from, not what we think is in it."""
    hass.states.async_set(
        "input_text.cars", "AB12 CDE", {"friendly_name": "Household cars"}
    )
    sends = await scan(
        hass,
        [
            {
                "actions": [
                    ask(
                        "ai_task.cloud_ai",
                        instructions="Not {{ states('input_text.cars') }}",
                    )
                ]
            },
            {
                "conditions": [
                    {
                        "condition": "state",
                        "entity_id": "input_text.cars",
                        "state": "x",
                    }
                ],
                "actions": [{**TELL_ANN, "data": {"message": "fixed"}}],
            },
        ],
    )
    send = sends["A0"]["anthropic"]
    assert send.certain == {"text", "helper"}
    assert send.helpers == {"Household cars"}
    looked_at = sends["A1"]["mobile_app"]
    assert (looked_at.certain, looked_at.likely) == ({"text"}, set())


async def test_data_followed_through_helpers(hass: HomeAssistant) -> None:
    """A template sensor made of a person's location gives the location away."""
    await template_entry(
        hass, "Where", template_type="sensor", state="{{ states('person.ann') }}"
    )
    await template_entry(
        hass,
        "Second hand",
        template_type="sensor",
        state="{{ states('sensor.where') }}",
    )
    await template_entry(hass, "Harmless", template_type="sensor", state="{{ 1 + 1 }}")
    sends = await scan(
        hass,
        [
            {"actions": [{**TELL_ANN, "data": {"message": f"{{{{ states('{e}') }}}}"}}]}
            for e in ("sensor.where", "sensor.second_hand", "sensor.harmless")
        ],
    )
    assert sends["A0"]["mobile_app"].certain == {"text", "location"}
    assert sends["A1"]["mobile_app"].certain == {"text", "location"}
    assert sends["A2"]["mobile_app"].certain == {"text"}


async def test_helpers_in_a_circle(hass: HomeAssistant) -> None:
    """Two helpers that refer to each other don't hang the scan."""
    await template_entry(
        hass, "One", template_type="sensor", state="{{ states('sensor.two') }}"
    )
    await template_entry(
        hass, "Two", template_type="sensor", state="{{ states('sensor.one') }}"
    )
    sends = await scan(
        hass,
        [
            {
                "actions": [
                    {**TELL_ANN, "data": {"message": "{{ states('sensor.one') }}"}}
                ]
            }
        ],
    )
    assert sends["A0"]["mobile_app"].certain == {"text"}


async def test_calculated_helper_made_in_the_interface(hass: HomeAssistant) -> None:
    """Any helper integration: read from the settings it was given."""
    mock_integration(
        hass, MockModule("anyhelper", partial_manifest={"integration_type": "helper"})
    )
    entry = MockConfigEntry(domain="anyhelper", options={"entity_id": "person.ann"})
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, "anyhelper", {})
    er.async_get(hass).async_get_or_create(
        "sensor",
        "anyhelper",
        "x",
        config_entry=entry,
        suggested_object_id="time_at_home",
    )
    sends = await scan(
        hass,
        [
            {
                "actions": [
                    {
                        **TELL_ANN,
                        "data": {"message": "{{ states('sensor.time_at_home') }}"},
                    }
                ]
            }
        ],
    )
    assert sends["A0"]["mobile_app"].certain == {"text", "location"}


async def test_template_button_from_interface_and_yaml(hass: HomeAssistant) -> None:
    """A template button can do all that an automation can."""
    await template_entry(
        hass,
        "Look outside",
        template_type="button",
        press=[ask("ai_task.cloud_ai", attachments=[PORCH])],
    )
    await template_entry(
        hass,
        "Lamp",
        template_type="switch",
        turn_on=[{"action": "light.turn_on", "target": {"entity_id": "light.x"}}],
        turn_off=[{"action": "light.turn_off", "target": {"entity_id": "light.x"}}],
    )
    assert await found(hass) == {
        ("helper", "Look outside"): await _only(hass, "Look outside")
    }
    assert (await _only(hass, "Look outside"))["anthropic"].certain == {
        "text",
        "images",
    }


async def _only(hass: HomeAssistant, name: str) -> dict:
    return next(v for (_, n), v in (await found(hass)).items() if n == name)


async def test_template_yaml_with_triggers(hass: HomeAssistant) -> None:
    """A trigger-based block in YAML, with one set of actions for two sensors."""
    assert await async_setup_component(
        hass,
        "template",
        {
            "template": [
                {
                    "triggers": [{"trigger": "state", "entity_id": "zone.home"}],
                    "actions": [{**TELL_ANN, "data": {"message": "x"}}],
                    "sensor": [
                        {"name": "Block one", "state": "{{ states('person.ann') }}"},
                        {"name": "Block two", "state": "1"},
                    ],
                }
            ]
        },
    )
    sends = await found(hass)
    assert list(sends) == [("helper", "Block one")]
    send = sends[("helper", "Block one")]["mobile_app"]
    assert (send.certain, send.likely) == ({"text"}, {"occupancy"})


async def test_alert(hass: HomeAssistant) -> None:
    """The alert integration: who it notifies, and what it watches."""
    hass.states.async_set("lock.front_door", "locked")
    assert await async_setup_component(
        hass,
        "alert",
        {
            "alert": {
                "door": {
                    "name": "Door left open",
                    "entity_id": "lock.front_door",
                    "repeat": 30,
                    "message": "{{ states('person.ann') }}",
                    "notifiers": ["somewhere_gone"],
                }
            }
        },
    )
    sends = await found(hass)
    send = sends[("alert", "Door left open")]["unknown"]
    assert send.certain == {"text", "location"}
    assert send.likely == {"security"}


async def test_voice_command(hass: HomeAssistant) -> None:
    """intent_script runs actions when something is said."""
    assert await async_setup_component(
        hass,
        "intent_script",
        {
            "intent_script": {
                "WhoIsThere": {
                    "action": [ask("ai_task.cloud_ai", attachments=[PORCH])],
                    "speech": {"text": "ok"},
                },
                "Quiet": {"speech": {"text": "ok"}},
            }
        },
    )
    sends = await found(hass)
    assert list(sends) == [("intent", "WhoIsThere")]
    assert "images" in sends[("intent", "WhoIsThere")]["anthropic"].certain


@pytest.mark.parametrize(
    ("prompt", "certain"),
    [
        ("You are a pirate.", None),
        ("Ann is {{ states('person.ann') }}.", {"text", "location"}),
        ("{% for s in states %}{{ s.name }}{% endfor %}", {"text", "everything"}),
        ("It is {{ now() }}.", None),
    ],
)
async def test_agent_instructions(hass: HomeAssistant, prompt, certain) -> None:
    """Listed only if they carry more than fixed words. One for each set."""
    entry = MockConfigEntry(
        domain="openai_conversation",
        title="ChatGPT",
        subentries_data=[
            ConfigSubentryData(
                data=MappingProxyType({"prompt": prompt}),
                subentry_type="conversation",
                title="Kitchen helper",
                unique_id=None,
            )
        ],
    )
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "conversation", "openai_conversation", "x", config_entry=entry
    )
    sends = await found(hass)
    if certain is None:
        assert sends == {}
        return
    send = sends[("agent", "Kitchen helper")]["openai_conversation"]
    assert send.certain == certain


async def test_local_agent_instructions_stay(hass: HomeAssistant, rooms) -> None:  # noqa: F811
    """The same instructions to a model at home aren't listed."""
    entry = rooms["ollama"]
    hass.config_entries.async_update_entry(
        entry, options={"prompt": "{{ states('person.ann') }}"}
    )
    assert await found(hass) == {}


class FakeDashboard:
    """As Home Assistant keeps one."""

    def __init__(self, title, config) -> None:
        self.config = {"title": title} if title else None
        self._config = config

    async def async_load(self, _force):
        if self._config is None:
            raise HomeAssistantError("generated")
        return self._config


async def test_dashboard_taps(hass: HomeAssistant) -> None:
    """New and old spelling, custom cards, at any depth. Other taps are ignored."""

    class Lovelace:
        dashboards = {  # noqa: RUF012
            None: FakeDashboard(None, None),
            "wall": FakeDashboard(
                "Wall tablet",
                {
                    "views": [
                        {
                            "cards": [
                                {
                                    "type": "custom:whatever",
                                    "inner": {
                                        "hold_action": {
                                            "action": "perform-action",
                                            "perform_action": "ai_task.generate_data",
                                            "data": ask(
                                                "ai_task.cloud_ai", attachments=[PORCH]
                                            )["data"],
                                        }
                                    },
                                },
                                {
                                    "tap_action": {
                                        "action": "call-service",
                                        "service": "notify.send_message",
                                        "target": {"entity_id": "notify.ann"},
                                        "data": {"message": "Dinner"},
                                    }
                                },
                                {"tap_action": {"action": "navigate"}},
                            ]
                        }
                    ]
                },
            ),
            "plain": FakeDashboard(
                "Plain",
                {"views": [{"cards": [{"tap_action": {"action": "toggle"}}]}]},
            ),
        }

    hass.data["lovelace"] = Lovelace()
    hass.config.components.add("lovelace")
    sends = await found(hass)
    assert list(sends) == [("dashboard", "Wall tablet")]
    wall = sends[("dashboard", "Wall tablet")]
    assert wall["anthropic"].certain == {"text", "images"}
    assert wall["mobile_app"].certain == {"text"}


async def test_one_part_failing_leaves_the_rest(hass: HomeAssistant) -> None:
    """Something unexpected in one place doesn't hide the others."""
    hass.data["lovelace"] = object()
    hass.config.components |= {"lovelace", "alert"}
    items, read = await adapters.other_senders(hass, {})
    assert "agent" in read
    assert not read & {"alert", "dashboard"}
    assert isinstance(items, list)


async def test_new_kinds_get_a_silent_baseline(
    hass: HomeAssistant, hass_storage
) -> None:
    """Updating from 0.2.0b13 lists what it didn't read, without alerts."""
    hass_storage["privacy_data_map.automations"] = {
        "version": 1,
        "minor_version": 1,
        "key": "privacy_data_map.automations",
        "data": {"first": "2026-12-24T10:00:00+00:00", "known": {}, "log": []},
    }
    await template_entry(
        hass,
        "Look outside",
        template_type="button",
        press=[ask("ai_task.cloud_ai", attachments=[PORCH])],
    )
    watch = AutomationWatch(hass)
    await watch.async_load()
    await watch.async_update(await async_scan(hass))
    view = watch.view()
    assert [(r["name"], r["how"]) for r in view["rows"]] == [
        ("Look outside", "baseline")
    ]
    assert view["log"] == []

    await template_entry(
        hass,
        "Shout",
        template_type="button",
        press=[{**TELL_ANN, "data": {"message": "x"}}],
    )
    await watch.async_update(await async_scan(hass))
    assert [(e["name"], e["what"], e["open"]) for e in watch.view()["log"]] == [
        ("Shout", "added", True)
    ]


async def test_same_after_a_restart(hass: HomeAssistant) -> None:
    """What we compare doesn't depend on objects that differ each run."""
    config = {
        "template": [
            {
                "button": [
                    {
                        "name": "B",
                        "press": [
                            {"delay": {"seconds": 5}},
                            {**TELL_ANN, "data": {"message": "{{ 1 }}"}},
                        ],
                    }
                ]
            }
        ]
    }
    assert await async_setup_component(hass, "template", config)
    await hass.async_block_till_done()
    text = json.dumps(adapters.template_entities(hass)["button.b"])
    assert "object at 0x" not in text
    assert "0:00:05" in text


# --- Set up in YAML ---


async def _yaml(hass: HomeAssistant, config, loaded):
    hass.data.pop("privacy_data_map_yaml_domains", None)
    hass.config.components.update(loaded)
    with patch(
        "homeassistant.config.async_hass_config_yaml", side_effect=config
    ) as read:
        report = await async_scan(hass)
        await async_scan(hass)
    return report, read.call_count


async def test_yaml_integrations_are_listed(hass: HomeAssistant) -> None:
    """Cloud, anywhere and local ones; not parts of Home Assistant or failures."""

    async def config(_hass):
        return {
            "default_config": None,
            "logger": {"default": "info"},
            "input_text": {"a": None},
            "google_pubsub": {"project_id": "x"},
            "rest_command": {"x": {"url": "https://example.org"}},
            "splunk": {},
            "command_line": [{"sensor": {"command": "date"}}],
            "sensor": [{"platform": "rest"}],
            "sensor extra": [{"platform": "statsd_nope"}],
        }

    report, reads = await _yaml(
        hass,
        config,
        {"default_config", "logger", "input_text", "google_pubsub", "rest_command"}
        | {"rest.sensor", "command_line"},
    )
    rows = {i.domain: i for i in report.integrations if i.yaml}
    assert set(rows) == {"google_pubsub", "rest_command", "rest", "command_line"}
    assert rows["google_pubsub"].connection == "cloud"
    assert "integration:google_pubsub" in report.flows
    assert rows["rest_command"].connection == "cloud"
    for domain in ("rest", "command_line"):
        assert rows[domain].connection == "unknown"
        assert "can go anywhere" in rows[domain].note
    assert reads == 1, "read once for each run"


async def test_unreadable_yaml(hass: HomeAssistant) -> None:
    """A broken file gives the report without them."""
    report, _ = await _yaml(hass, HomeAssistantError("bad"), set())
    assert report.yaml_read is False
    assert not [i for i in report.integrations if i.yaml]


async def test_correction_waits_until_yaml_was_read(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """The first time they are seen raises no alert, whenever that is."""
    coordinator = loaded.runtime_data
    coordinator.baseline["relabelled"] = ["mobile_app_push"]
    hass.config.components.add("google_pubsub")

    async def config(_hass):
        return {"google_pubsub": {}}

    for side_effect in (HomeAssistantError("bad"), config):
        hass.data.pop("privacy_data_map_yaml_domains", None)
        with patch(
            "homeassistant.config.async_hass_config_yaml", side_effect=side_effect
        ):
            await coordinator.async_refresh()
    assert coordinator.baseline["pending"] == {}
    assert "integration:google_pubsub" in coordinator.baseline["acknowledged"]


# --- Tools that connect in ---


@pytest.mark.parametrize(
    ("domain", "data", "expected"),
    [
        ("mcp_server", {"llm_hass_api": ["assist"]}, [("mcp_server", True)]),
        ("mcp_server", {"llm_hass_api": "assist"}, [("mcp_server", True)]),
        ("mcp_server", {"llm_hass_api": ["assist", "x"]}, [("mcp_server", None)]),
        (
            "mcp_server",
            {"llm_hass_api": ["assist"], "all_llm_apis": True},
            [("mcp_server", None)],
        ),
        ("somebodys_mcp_tools", {}, [("somebodys_mcp_tools", None)]),
        ("mcp", {}, []),
    ],
)
async def test_incoming(hass: HomeAssistant, domain, data, expected) -> None:
    """Servers let tools in; `mcp` alone is Home Assistant reaching out."""
    MockConfigEntry(domain=domain, data=data).add_to_hass(hass)
    report = await async_scan(hass)
    assert [(t["domain"], t["assist_only"]) for t in report.incoming] == expected
    assert [k for k in report.flows if k.startswith("incoming:")] == [
        f"incoming:{d}" for d, _ in expected
    ]


async def test_tokens_are_counted_only(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_admin_user
) -> None:
    """How many, never whose or what they are called; not in the diagnostics."""
    await hass.auth.async_create_refresh_token(
        hass_admin_user,
        client_name="Secret gadget",
        token_type="long_lived_access_token",
    )
    await loaded.runtime_data.async_refresh()
    report = loaded.runtime_data.data
    assert report.access_tokens >= 1
    assert "Secret gadget" not in json.dumps(report.as_dict(), default=str)
    diagnostics = await async_get_config_entry_diagnostics(hass, loaded)
    assert "token" not in json.dumps(diagnostics)
