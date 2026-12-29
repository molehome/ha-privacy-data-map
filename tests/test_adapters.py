"""Tests for the adapters around Home Assistant internals."""

from __future__ import annotations

from types import SimpleNamespace

from homeassistant.components.homeassistant.exposed_entities import (
    async_expose_entity,
    async_set_assistant_option,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.privacy_data_map import adapters
from custom_components.privacy_data_map.scanner import connection_for, engine_connection


async def test_exposed_entities(hass: HomeAssistant, home) -> None:
    """An entity exposed to Assist is reported; cloud assistants are off."""
    hass.states.async_set("light.kitchen", "on")
    async_expose_entity(hass, "conversation", "light.kitchen", True)
    results = {a.assistant: a for a in adapters.exposed_entities(hass)}
    assert "light.kitchen" in results["conversation"].entity_ids
    assert results["conversation"].enabled is True
    assert results["cloud.alexa"].enabled is False
    assert results["cloud.google_assistant"].enabled is False


async def test_exposures_without_a_saved_answer_are_undecided(
    hass: HomeAssistant, entity_registry: er.EntityRegistry, home
) -> None:
    """No saved answer is neither exposed nor "not exposed", with or without an id."""
    registered = entity_registry.async_get_or_create("light", "zha", "lamp").entity_id
    for entity_id in (registered, "light.no_id", "light.said_yes", "light.said_no"):
        hass.states.async_set(entity_id, "on")
    async_expose_entity(hass, "cloud.alexa", "light.said_yes", True)
    async_expose_entity(hass, "cloud.alexa", "light.said_no", False)
    # A setting that isn't about exposure is no answer.
    async_set_assistant_option(hass, "cloud.alexa", registered, "other", True)

    results = {a.assistant: a for a in adapters.exposed_entities(hass)}
    assert results["cloud.alexa"].entity_ids == ["light.said_yes"]
    assert results["cloud.alexa"].undecided == 2
    assert results["conversation"].entity_ids == []
    assert results["conversation"].undecided == 4


async def test_llm_agents(
    hass: HomeAssistant, entity_registry: er.EntityRegistry
) -> None:
    """An LLM entry with the Assist API can control the home."""
    controlling = MockConfigEntry(
        domain="anthropic", title="Claude", options={"llm_hass_api": ["assist"]}
    )
    controlling.add_to_hass(hass)
    passive = MockConfigEntry(domain="openai_conversation", title="ChatGPT", options={})
    passive.add_to_hass(hass)
    entity_registry.async_get_or_create(
        "conversation", "anthropic", "a", config_entry=controlling
    )
    entity_registry.async_get_or_create(
        "ai_task", "openai_conversation", "b", config_entry=passive
    )
    entities = {
        controlling.entry_id: ["conversation.claude"],
        passive.entry_id: ["ai_task.chatgpt"],
    }
    agents = {a.domain: a for a in adapters.llm_agents(hass, entities)}
    assert agents["anthropic"].can_control is True
    assert agents["openai_conversation"].can_control is False


def test_truthy_api() -> None:
    """LLM API values in their various shapes."""
    assert adapters._truthy_api(["assist"])
    assert adapters._truthy_api("assist")
    assert not adapters._truthy_api("none")
    assert not adapters._truthy_api([])
    assert not adapters._truthy_api(None)


async def test_backups(hass: HomeAssistant) -> None:
    """Off-site and encryption are worked out per agent."""
    from homeassistant.components.backup.const import DATA_MANAGER

    hass.config.components.add("backup")
    hass.data[DATA_MANAGER] = SimpleNamespace(
        config=SimpleNamespace(
            data=SimpleNamespace(
                create_backup=SimpleNamespace(
                    agent_ids=["backup.local", "cloud.cloud"], password="secret"
                ),
                agents={"backup.local": SimpleNamespace(protected=False)},
            )
        ),
        local_backup_agents={"backup.local": object()},
    )
    locations = {b.name: b for b in adapters.backup_locations(hass)}
    assert locations["This machine"].off_site is False
    assert locations["This machine"].encrypted is False
    assert locations["Home Assistant Cloud"].off_site is True
    assert locations["Home Assistant Cloud"].encrypted is True


async def test_backups_unreadable(hass: HomeAssistant) -> None:
    """Missing backup internals give None, not an error."""
    hass.config.components.add("backup")
    assert adapters.backup_locations(hass) is None


async def test_companion_devices(hass: HomeAssistant) -> None:
    """Companion apps sending location are found."""
    entry = MockConfigEntry(
        domain="mobile_app", title="iMole", data={"webhook_id": "abc"}
    )
    entry.add_to_hass(hass)
    devices = adapters.companion_devices(
        hass,
        {entry.entry_id: ["device_tracker.imole", "sensor.imole_battery"]},
    )
    assert len(devices) == 1
    assert devices[0].sends_location is True
    assert devices[0].sensor_count == 1
    assert devices[0].via_cloud_relay is False


async def test_remote_access_without_cloud(hass: HomeAssistant) -> None:
    """No cloud means no Nabu Casa remote access."""
    assert adapters.remote_access(hass) == {
        "nabu_casa_remote_ui": False,
        "external_url_set": False,
    }


async def test_recorder_absent(hass: HomeAssistant) -> None:
    """Without the recorder the retention is unknown."""
    assert adapters.recorder_keep_days(hass) is None


async def test_voice_pipelines_absent(hass: HomeAssistant) -> None:
    """No assist pipeline component means no pipelines."""
    assert adapters.voice_pipelines(hass) == []


def test_connection_for() -> None:
    """iot_class maps to a connection label."""
    assert connection_for("cloud_polling") == "cloud"
    assert connection_for("cloud_push") == "cloud"
    assert connection_for("local_push") == "local"
    assert connection_for("assumed_state") == "local"
    assert connection_for("calculated") == "internal"
    assert connection_for(None) == "unknown"


def test_engine_connection() -> None:
    """Speech engines resolve through their owning integration."""
    by_domain = {"cloud": "cloud", "wyoming": "local"}
    platforms = {"stt.home_assistant_cloud": "cloud", "stt.faster_whisper": "wyoming"}
    assert (
        engine_connection("stt.home_assistant_cloud", by_domain, platforms) == "cloud"
    )
    assert engine_connection("stt.faster_whisper", by_domain, platforms) == "local"
    assert (
        engine_connection("conversation.home_assistant", by_domain, platforms)
        == "local"
    )
    assert engine_connection("cloud", by_domain, platforms) == "cloud"
    assert engine_connection("stt.unknown", by_domain, platforms) is None
    assert engine_connection(None, by_domain, platforms) is None


async def test_analytics_opt_out(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    """Analytics only counts as sending data when sharing is on."""
    from homeassistant.components.analytics import DATA_COMPONENT

    MockConfigEntry(domain="analytics").add_to_hass(hass)
    hass.config.components.add("analytics")
    hass.data[DATA_COMPONENT] = SimpleNamespace(preferences={"base": False})
    await loaded.runtime_data.async_refresh()
    report = loaded.runtime_data.data
    record = next(i for i in report.integrations if i.domain == "analytics")
    assert record.connection == "cloud"
    assert record.leaves_home is False
    assert record.evidence == "setup"
    assert "analytics" not in [i.domain for i in report.cloud_integrations]
    assert "integration:analytics" not in report.flows

    hass.data[DATA_COMPONENT] = SimpleNamespace(preferences={"base": True})
    await loaded.runtime_data.async_refresh()
    assert "integration:analytics" in loaded.runtime_data.data.flows
