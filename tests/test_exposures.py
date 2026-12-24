"""Active exposures: which count, and how long "I'm fine with this" holds."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.privacy_data_map import adapters
from custom_components.privacy_data_map.addresses import Found, YamlSetup
from custom_components.privacy_data_map.exposures import (
    active_exposures,
    exposures_view,
)


@pytest.fixture
def report(loaded: MockConfigEntry):
    """A home with none of them."""
    found = loaded.runtime_data.data
    found.assistants = [
        adapters.AssistantExposure("cloud.alexa", "Alexa", True, []),
        adapters.AssistantExposure("conversation", "Assist", True, ["light.a"]),
    ]
    found.manual_assistants = []
    found.llm_agents = []
    found.voice_pipelines = []
    found.remote_access = {"nabu_casa_remote_ui": False, "external_url_set": False}
    found.backups = [adapters.BackupLocation("hassio:1", "This machine", False, False)]
    found.incoming = []
    found.access_tokens = 0
    return found


def _pipeline(**connections):
    return {
        f"{part}_connection": connections.get(part)
        for part in ("stt", "tts", "conversation")
    }


def test_nothing_active(report) -> None:
    """What is off, empty or at home isn't an exposure."""
    report.assistants[0].enabled = False
    report.assistants[0].entity_ids = ["light.a"]
    report.voice_pipelines = [_pipeline(conversation="local")]
    assert active_exposures(report) == {}


def test_everything_active(report) -> None:
    """Each kind counts, the ones the old number left out too."""
    report.assistants[0].entity_ids = ["light.a", "lock.b"]
    report.manual_assistants = ["homekit"]
    report.llm_agents = [
        adapters.LlmAgent("e1", "anthropic", "Claude", True),
        adapters.LlmAgent("e2", "zha", "At home", True),
    ]
    zha = next(i for i in report.integrations if i.domain == "zha")
    assert zha.leaves_home is False
    report.voice_pipelines = [_pipeline(stt="cloud", conversation="local")]
    report.remote_access["external_url_set"] = True
    report.backups.append(adapters.BackupLocation("cloud:1", "Cloud", True, True))
    report.incoming = [{"domain": "mcp_server", "name": "MCP", "assist_only": None}]
    report.access_tokens = 2
    assert active_exposures(report) == {
        "assistant:cloud.alexa": {"light", "lock"},
        "manual:homekit": set(),
        "llm:e1": {"light", "control"},
        "voice": {"stt"},
        "backup:cloud:1": set(),
        "remote": {"external_url_set"},
        "incoming:mcp_server": {"everything"},
        "tokens": {"1", "2"},
    }


def test_accepting_holds_until_it_reaches_further(report) -> None:
    """Fewer entities, or more of the same kind, don't ask again. A new kind does."""
    alexa = report.assistants[0]
    alexa.entity_ids = ["light.a", "switch.b"]
    accepted = {"assistant:cloud.alexa": ["light", "switch"]}
    for entities, expected in (
        (["light.a", "switch.b"], True),
        (["light.a", "light.c"], True),
        (["light.a", "camera.d"], False),
    ):
        alexa.entity_ids = entities
        assert exposures_view(report, accepted) == [
            {"key": "assistant:cloud.alexa", "accepted": expected}
        ]
    assert exposures_view(report, {})[0]["accepted"] is False

    alexa.entity_ids = []
    report.backups = [adapters.BackupLocation("cloud:1", "Cloud", True, False)]
    assert exposures_view(report, {"backup:cloud:1": []})[0]["accepted"] is False


async def test_accept_over_websocket(
    hass: HomeAssistant,
    report,
    hass_ws_client,
    hass_storage,
    hass_admin_user,
) -> None:
    """Accept, keep it on disk without entity ids, undo it."""
    coordinator = hass.config_entries.async_loaded_entries("privacy_data_map")[
        0
    ].runtime_data
    report.assistants[0].entity_ids = ["lock.front_door"]
    client = await hass_ws_client(hass)

    async def accept(accepted, key="assistant:cloud.alexa"):
        await client.send_json_auto_id(
            {
                "type": "privacy_data_map/exposure_accept",
                "key": key,
                "accepted": accepted,
            }
        )
        return await client.receive_json()

    assert (await accept(True))["result"]["exposures"] == [
        {"key": "assistant:cloud.alexa", "accepted": True}
    ]
    stored = hass_storage["privacy_data_map.baseline"]["data"]["accepted"]
    assert stored == {"assistant:cloud.alexa": ["lock"]}
    await coordinator.async_load_baseline()
    assert coordinator.exposures()[0]["accepted"]

    assert not (await accept(False))["result"]["exposures"][0]["accepted"]
    assert (await accept(True, "remote"))["error"]["code"] == "not_found"
    hass_admin_user.groups = []
    assert (await accept(True))["error"]["code"] == "unauthorized"


async def test_assistants_the_user_set_up(hass: HomeAssistant) -> None:
    """Home Assistant Cloud loads Alexa's and Google's itself. That isn't the user."""
    hass.config.components.update({"alexa", "google_assistant", "emulated_hue"})
    found = adapters.manual_assistants
    assert found(hass, YamlSetup({"rest": Found()})) == []
    assert found(hass, YamlSetup({"alexa": Found()})) == ["alexa"]
    # The file couldn't be read.
    assert found(hass, None) == ["alexa", "emulated_hue", "google_assistant"]
    hass.config.components.add("cloud")
    assert found(hass, None) == ["emulated_hue"]
    # Set up in the interface.
    hass.config.components.add("homekit")
    MockConfigEntry(domain="homekit").add_to_hass(hass)
    assert found(hass, YamlSetup()) == ["homekit"]
