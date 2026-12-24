"""Adapters around Home Assistant internals.

Every call into a part of Home Assistant that is not a stable public API
lives here, so a change between Home Assistant releases is fixed in one
place. Each adapter degrades to "unknown" instead of raising: a privacy
report with a gap is better than no report.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_LLM_HASS_API
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry

_LOGGER = logging.getLogger(__name__)

ASSISTANT_LABELS: dict[str, str] = {
    "cloud.alexa": "Amazon Alexa (via Home Assistant Cloud)",
    "cloud.google_assistant": "Google Assistant (via Home Assistant Cloud)",
    "conversation": "Assist and LLM agents",
}

LOCAL_BACKUP_AGENT_PREFIXES = ("backup.", "hassio.")


@dataclass(slots=True)
class AssistantExposure:
    """Entities exposed to one voice assistant."""

    assistant: str
    label: str
    enabled: bool | None
    entity_ids: list[str] = field(default_factory=list)


@dataclass(slots=True)
class LlmAgent:
    """A config entry that provides an LLM conversation or AI Task agent."""

    entry_id: str
    domain: str
    title: str
    can_control: bool
    agent_entities: list[str] = field(default_factory=list)


@dataclass(slots=True)
class BackupLocation:
    """One place automatic backups are sent."""

    agent_id: str
    off_site: bool
    encrypted: bool | None


@dataclass(slots=True)
class VoicePipeline:
    """One Assist pipeline and where its speech engines run."""

    name: str
    stt_engine: str | None
    tts_engine: str | None
    conversation_engine: str | None


@dataclass(slots=True)
class CompanionDevice:
    """A Companion app registration."""

    entry_id: str
    title: str
    sends_location: bool
    sensor_count: int
    via_cloud_relay: bool | None


# --- Voice assistants -------------------------------------------------------


def exposed_entities(hass: HomeAssistant) -> list[AssistantExposure]:
    """Return what each known assistant can see."""
    try:
        from homeassistant.components.homeassistant.exposed_entities import (
            KNOWN_ASSISTANTS,
            async_should_expose,
        )
    except ImportError:
        _LOGGER.debug("Exposed entities API not available")
        return []

    cloud_enabled = _cloud_assistant_flags(hass)
    entity_ids = hass.states.async_entity_ids()
    results: list[AssistantExposure] = []
    for assistant in KNOWN_ASSISTANTS:
        enabled = True if assistant == "conversation" else cloud_enabled.get(assistant)
        try:
            exposed = sorted(
                entity_id
                for entity_id in entity_ids
                if async_should_expose(hass, assistant, entity_id)
            )
        except (KeyError, AttributeError) as err:
            _LOGGER.debug("Could not read exposures for %s: %s", assistant, err)
            exposed = []
        results.append(
            AssistantExposure(
                assistant=assistant,
                label=ASSISTANT_LABELS.get(assistant, assistant),
                enabled=enabled,
                entity_ids=exposed,
            )
        )
    return results


def manual_assistants(hass: HomeAssistant) -> list[str]:
    """Return voice assistant integrations configured outside the cloud."""
    return sorted(
        domain
        for domain in ("alexa", "google_assistant", "emulated_hue", "homekit")
        if domain in hass.config.components
    )


def _cloud_prefs(hass: HomeAssistant) -> Any | None:
    if "cloud" not in hass.config.components:
        return None
    try:
        from homeassistant.components.cloud.const import DATA_CLOUD

        return hass.data[DATA_CLOUD].client.prefs
    except (ImportError, KeyError, AttributeError):
        return None


def _cloud_logged_in(hass: HomeAssistant) -> bool | None:
    if "cloud" not in hass.config.components:
        return False
    try:
        from homeassistant.components.cloud import async_is_logged_in

        return bool(async_is_logged_in(hass))
    except (ImportError, KeyError, AttributeError):
        return None


def _cloud_assistant_flags(hass: HomeAssistant) -> dict[str, bool | None]:
    prefs = _cloud_prefs(hass)
    logged_in = _cloud_logged_in(hass)
    if prefs is None or logged_in is False:
        return {"cloud.alexa": False, "cloud.google_assistant": False}
    try:
        return {
            "cloud.alexa": bool(prefs.alexa_enabled) and bool(logged_in),
            "cloud.google_assistant": bool(prefs.google_enabled) and bool(logged_in),
        }
    except AttributeError:
        return {"cloud.alexa": None, "cloud.google_assistant": None}


# --- Remote access ----------------------------------------------------------


def remote_access(hass: HomeAssistant) -> dict[str, Any]:
    """Return how the instance can be reached from outside the home."""
    nabu_casa: bool | None = False
    prefs = _cloud_prefs(hass)
    logged_in = _cloud_logged_in(hass)
    if prefs is not None:
        try:
            nabu_casa = bool(prefs.remote_enabled) and bool(logged_in)
        except AttributeError:
            nabu_casa = None
    return {
        "nabu_casa_remote_ui": nabu_casa,
        "external_url_set": bool(hass.config.external_url),
    }


def _cloudhook_ids(hass: HomeAssistant) -> set[str] | None:
    prefs = _cloud_prefs(hass)
    if prefs is None:
        return set()
    try:
        return set(prefs.cloudhooks)
    except (AttributeError, TypeError):
        return None


# --- LLM agents -------------------------------------------------------------


def llm_agents(
    hass: HomeAssistant, entities_by_entry: dict[str, list[str]]
) -> list[LlmAgent]:
    """Return config entries that provide conversation or AI Task agents."""
    agents: list[LlmAgent] = []
    for entry in hass.config_entries.async_entries():
        agent_entities = [
            entity_id
            for entity_id in entities_by_entry.get(entry.entry_id, [])
            if entity_id.split(".", 1)[0] in ("conversation", "ai_task")
        ]
        if not agent_entities or entry.domain == "conversation":
            continue
        agents.append(
            LlmAgent(
                entry_id=entry.entry_id,
                domain=entry.domain,
                title=entry.title,
                can_control=_entry_has_llm_api(entry),
                agent_entities=sorted(agent_entities),
            )
        )
    return agents


def _entry_has_llm_api(entry: ConfigEntry) -> bool:
    sources: list[Any] = [entry.options, entry.data]
    subentries = getattr(entry, "subentries", None) or {}
    for subentry in subentries.values():
        sources.append(getattr(subentry, "data", {}))
    for source in sources:
        value = source.get(CONF_LLM_HASS_API) if hasattr(source, "get") else None
        if _truthy_api(value):
            return True
    return False


def _truthy_api(value: Any) -> bool:
    if not value:
        return False
    if isinstance(value, str):
        return value.lower() != "none"
    if isinstance(value, Iterable):
        return any(_truthy_api(item) for item in value)
    return bool(value)


# --- Voice pipelines --------------------------------------------------------


def voice_pipelines(hass: HomeAssistant) -> list[VoicePipeline]:
    """Return Assist pipelines and their speech engines."""
    if "assist_pipeline" not in hass.config.components:
        return []
    try:
        from homeassistant.components.assist_pipeline import (
            async_get_pipelines,
        )

        pipelines = async_get_pipelines(hass)
    except (ImportError, KeyError, AttributeError) as err:
        _LOGGER.debug("Could not read voice pipelines: %s", err)
        return []
    return [
        VoicePipeline(
            name=getattr(pipeline, "name", "Pipeline"),
            stt_engine=getattr(pipeline, "stt_engine", None),
            tts_engine=getattr(pipeline, "tts_engine", None),
            conversation_engine=getattr(pipeline, "conversation_engine", None),
        )
        for pipeline in pipelines
    ]


# --- Backups ----------------------------------------------------------------


def backup_locations(hass: HomeAssistant) -> list[BackupLocation] | None:
    """Return where automatic backups go, or None if unknown."""
    if "backup" not in hass.config.components:
        return []
    try:
        from homeassistant.components.backup.const import DATA_MANAGER

        manager = hass.data[DATA_MANAGER]
        config = manager.config.data
        agent_ids: list[str] = list(config.create_backup.agent_ids)
        password_set = bool(config.create_backup.password)
        agent_configs: dict[str, Any] = dict(config.agents)
        local_ids = set(getattr(manager, "local_backup_agents", {}))
    except (ImportError, KeyError, AttributeError) as err:
        _LOGGER.debug("Could not read backup configuration: %s", err)
        return None

    locations: list[BackupLocation] = []
    for agent_id in agent_ids:
        off_site = agent_id not in local_ids and not agent_id.startswith(
            LOCAL_BACKUP_AGENT_PREFIXES
        )
        agent_config = agent_configs.get(agent_id)
        protected = getattr(agent_config, "protected", True)
        locations.append(
            BackupLocation(
                agent_id=agent_id,
                off_site=off_site,
                encrypted=password_set and bool(protected),
            )
        )
    return locations


# --- Companion apps ---------------------------------------------------------


def companion_devices(
    hass: HomeAssistant, entities_by_entry: dict[str, list[str]]
) -> list[CompanionDevice]:
    """Return Companion app registrations and what they send."""
    cloudhooks = _cloudhook_ids(hass)
    devices: list[CompanionDevice] = []
    for entry in hass.config_entries.async_entries("mobile_app"):
        entity_ids = entities_by_entry.get(entry.entry_id, [])
        webhook_id = entry.data.get("webhook_id")
        via_cloud: bool | None
        if cloudhooks is None:
            via_cloud = None
        else:
            via_cloud = bool(webhook_id) and webhook_id in cloudhooks
        devices.append(
            CompanionDevice(
                entry_id=entry.entry_id,
                title=entry.title,
                sends_location=any(e.startswith("device_tracker.") for e in entity_ids),
                sensor_count=sum(
                    1 for e in entity_ids if e.startswith(("sensor.", "binary_sensor."))
                ),
                via_cloud_relay=via_cloud,
            )
        )
    return devices


# --- Opt-in integrations -----------------------------------------------------


def analytics_sharing(hass: HomeAssistant) -> bool | None:
    """Return whether Home Assistant analytics sharing is switched on."""
    if "analytics" not in hass.config.components:
        return False
    try:
        from homeassistant.components.analytics import DATA_COMPONENT

        return bool(hass.data[DATA_COMPONENT].preferences.get("base", False))
    except (ImportError, KeyError, AttributeError):
        return None


# --- Recorder ---------------------------------------------------------------


def recorder_keep_days(hass: HomeAssistant) -> int | None:
    """Return how many days of history the recorder keeps, if known."""
    if "recorder" not in hass.config.components:
        return None
    try:
        from homeassistant.helpers.recorder import get_instance

        return int(get_instance(hass).keep_days)
    except (ImportError, KeyError, AttributeError, TypeError, ValueError):
        return None


# --- Automations and scripts --------------------------------------------------


@dataclass(slots=True)
class ConfiguredItem:
    """One automation or script as Home Assistant has loaded it."""

    key: str
    kind: str
    entity_id: str
    name: str
    is_on: bool
    # None when Home Assistant couldn't read it.
    config: dict[str, Any] | None


def automations_and_scripts(hass: HomeAssistant) -> list[ConfiguredItem] | None:
    """Every automation and script, wherever it is defined, or None if unknown.

    Home Assistant's own loaded copy covers the editor, YAML, packages and
    blueprints (with their inputs filled in).
    """
    items: list[ConfiguredItem] = []
    try:
        for kind in ("automation", "script"):
            if kind not in hass.config.components:
                continue
            for entity in list(hass.data[kind].entities):
                unique = entity.unique_id
                config = entity.raw_config
                state = hass.states.get(entity.entity_id)
                items.append(
                    ConfiguredItem(
                        key=f"{kind}:{unique or entity.entity_id}",
                        kind=kind,
                        entity_id=entity.entity_id,
                        name=state.name if state else str(entity.name),
                        # A script has no off switch: "off" means not running now.
                        is_on=kind == "script" or bool(state and state.state == "on"),
                        config=dict(config) if config else None,
                    )
                )
    except (KeyError, AttributeError, TypeError) as err:
        _LOGGER.debug("Could not read automations: %s", err)
        return None
    return items


def notify_service_owners(
    hass: HomeAssistant, service: str
) -> list[tuple[str, str | None]]:
    """Who gets a `notify.<service>` message: (integration, its target) pairs."""
    try:
        from homeassistant.components.notify.legacy import NOTIFY_SERVICES

        registered = hass.data.get(NOTIFY_SERVICES) or {}
        found: list[tuple[str, str | None]] = []
        seen: set[str] = set()
        queue = [service]
        while queue:
            name = queue.pop()
            if name in seen:
                continue
            seen.add(name)
            for owner, services in registered.items():
                for item in services:
                    if name in item.registered_targets:
                        found.append((owner, str(item.registered_targets[name])))
                    elif name == item._service_name:
                        if owner == "group":
                            queue.extend(
                                str(m.get("action") or m.get("service")).split(".")[-1]
                                for m in item.entities
                            )
                        else:
                            found.append((owner, None))
    except (ImportError, AttributeError, TypeError) as err:
        _LOGGER.debug("Could not read notification services: %s", err)
        return []
    return found


def notify_integrations(hass: HomeAssistant) -> set[str]:
    """Integrations that provide a `notify.<name>` action."""
    try:
        from homeassistant.components.notify.legacy import NOTIFY_SERVICES

        return set(hass.data.get(NOTIFY_SERVICES) or {})
    except ImportError:
        return set()


def preferred_ai_task_entity(hass: HomeAssistant) -> str | None:
    """The AI Task entity used when an action doesn't name one."""
    try:
        from homeassistant.components.ai_task.const import DATA_PREFERENCES

        return hass.data[DATA_PREFERENCES].gen_data_entity_id
    except (ImportError, KeyError, AttributeError):
        return None


def uses_cloud_push(entry: ConfigEntry) -> bool:
    """Whether this Companion app can be sent notifications through a push service."""
    app_data = entry.data.get("app_data")
    return isinstance(app_data, dict) and bool(app_data.get("push_url"))


def cloud_push_phones(
    hass: HomeAssistant, entry_ids: set[str] | None = None
) -> list[ConfigEntry]:
    """Companion apps, or those named, that use a push service."""
    return [
        entry
        for entry in hass.config_entries.async_entries("mobile_app")
        if entry.disabled_by is None
        and uses_cloud_push(entry)
        and (not entry_ids or entry.entry_id in entry_ids)
    ]


def device_entry_id(device: DeviceEntry) -> str | None:
    """The device's config entry. Newer versions keep one; older ones a set."""
    if hasattr(device, "config_entry_id"):
        return device.config_entry_id
    return next(iter(device.config_entries), None)


def target_entities(hass: HomeAssistant, target: dict[str, Any]) -> set[str]:
    """Entities an action's target means, through devices, areas, floors and labels."""
    try:
        from homeassistant.helpers.target import (
            TargetSelection,
            async_extract_referenced_entity_ids,
        )

        found = async_extract_referenced_entity_ids(hass, TargetSelection(target))
        return found.referenced | found.indirectly_referenced
    except Exception as err:
        _LOGGER.debug("Could not read a target: %s", err)
        return set()
