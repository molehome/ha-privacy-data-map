"""One start of an invented home. upgrade_versions.py copies this next to each version as a test.

STAGE=old   a new home with that version: accept what is there, then add an integration nobody has seen.
Otherwise   the home that IN describes, started with this version. OUT gets what it looks like afterwards.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import re
import sys

import pytest

sys.path.insert(0, os.getcwd())  # the version under test, not an installed one

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
)

import custom_components.privacy_data_map  # noqa: F401

DOMAIN = "privacy_data_map"
HOME = ("hive", "zha", "anthropic", "mobile_app", "ring", "not_real")
LATER = ("sonos", "tado")


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations) -> None:
    return


def add(hass, domains) -> None:
    for domain in domains:
        MockConfigEntry(
            domain=domain, title=domain, entry_id=f"e_{domain}", unique_id=domain
        ).add_to_hass(hass)


async def test_stage(
    hass, entity_registry, hass_storage, caplog, hass_ws_client
) -> None:
    source = os.environ.get("IN")
    old = json.loads(Path(source).read_text()) if source else None
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "http", {})
    add(hass, HOME + (LATER if old else ()))
    for domain in HOME:
        entity_registry.async_get_or_create(
            "sensor",
            domain,
            f"{domain}-1",
            config_entry=hass.config_entries.async_get_entry(f"e_{domain}"),
            suggested_object_id=f"{domain}_x",
        )
    if old:
        hass_storage.update(old["storage"])
        entry = MockConfigEntry(domain=DOMAIN, **old["entry"])
    else:
        entry = MockConfigEntry(
            domain=DOMAIN,
            title="Privacy Data Map",
            entry_id="pdm1",
            **json.loads(os.environ["SETUP"]),
        )
    entry.add_to_hass(hass)
    for e in old["entities"] if old else ():
        entity_registry.async_get_or_create(
            e["domain"],
            DOMAIN,
            e["unique_id"],
            config_entry=entry,
            suggested_object_id=e["entity_id"].split(".")[1],
        )

    alerts = async_capture_events(hass, "privacy_data_map_new_flow")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    coordinator = entry.runtime_data
    if not old:
        await coordinator.async_acknowledge()
        add(hass, LATER)
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    baseline = json.loads(json.dumps(coordinator.baseline))

    # The panel's first question has to work. Its name changed between versions.
    code = Path(f"custom_components/{DOMAIN}/websocket.py").read_text()
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/{re.findall(r'{DOMAIN}/([a-z_]+)', code)[0]}"}
    )
    answer = await client.receive_json()
    assert answer["success"], answer

    entities = [
        {
            "entity_id": e.entity_id,
            "domain": e.domain,
            "unique_id": e.unique_id,
            "state": state.state if (state := hass.states.get(e.entity_id)) else None,
        }
        for e in er.async_entries_for_config_entry(entity_registry, entry.entry_id)
    ]
    issues = sorted(i for d, i in ir.async_get(hass).issues if d == DOMAIN)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    log = [
        r.getMessage()[:200]
        for r in caplog.records
        if r.levelno >= logging.WARNING
        and (DOMAIN in r.name or DOMAIN in r.getMessage())
        and "custom integration" not in r.getMessage()
    ]
    result = {
        "alerts": [dict(e.data) for e in alerts],
        "entities": entities,
        "issues": issues,
        "log": log,
        "acknowledged": sorted(baseline["acknowledged"]),
        "pending": sorted(baseline["pending"]),
        "entry": {
            "title": entry.title,
            "entry_id": entry.entry_id,
            "data": dict(entry.data),
            "options": dict(entry.options),
            "version": entry.version,
            "minor_version": entry.minor_version,
        },
        "storage": {k: v for k, v in hass_storage.items() if k.startswith(DOMAIN)},
    }
    Path(os.environ["OUT"]).write_text(json.dumps(result, default=str))
