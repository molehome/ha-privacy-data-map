"""Adapters around Home Assistant internals.

Every call into a part of Home Assistant that is not a stable public API
lives here, so a change between Home Assistant releases is fixed in one
place. Each adapter degrades to "unknown" instead of raising: a privacy
report with a gap is better than no report.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
import hashlib
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_LLM_HASS_API
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.loader import Integration, async_get_integrations

_LOGGER = logging.getLogger(__name__)

ASSISTANT_LABELS: dict[str, str] = {
    "cloud.alexa": "Amazon Alexa (via Home Assistant Cloud)",
    "cloud.google_assistant": "Google Assistant (via Home Assistant Cloud)",
    "conversation": "Assist and LLM agents",
}

LOCAL_BACKUP_AGENT_PREFIXES = ("backup.", "hassio.")


async def integrations(
    hass: HomeAssistant, domains: Iterable[str]
) -> dict[str, Integration | Exception]:
    """Look integrations up, finishing even if whoever asked is cancelled.

    Home Assistant marks a lookup as in progress and clears that only at its end. A
    reload cancels a running scan; cancelled in the middle, the mark would stay, and
    everything in Home Assistant that asks for the same integration would wait until
    the next restart.
    """
    return await asyncio.shield(
        hass.async_create_task(
            async_get_integrations(hass, set(domains)),
            f"{__package__} integration lookup",
        )
    )


@dataclass(slots=True)
class AssistantExposure:
    """Entities exposed to one voice assistant."""

    assistant: str
    label: str
    enabled: bool | None
    entity_ids: list[str] = field(default_factory=list)
    # How many entities have no saved answer for this assistant yet.
    undecided: int = 0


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
    """One place automatic backups are sent.

    Never Home Assistant's own id for it: Google Drive's holds the account's email
    address, and others an account number.
    """

    # The integration and a fingerprint, to tell two accounts apart. See backup_key.
    key: str
    name: str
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
    """Return what each known assistant can see, from the saved settings only.

    Never ask Home Assistant whether an entity should be exposed: without a saved answer
    it works out the default and saves it. Looking must not decide.
    """
    try:
        from homeassistant.components.homeassistant.exposed_entities import (
            KNOWN_ASSISTANTS,
            async_get_entity_settings,
        )
    except ImportError:
        _LOGGER.debug("Exposed entities API not available")
        return []

    cloud_enabled = _cloud_assistant_flags(hass)
    settings: dict[str, Mapping[str, Mapping[str, Any]]] = {}
    try:
        for entity_id in hass.states.async_entity_ids():
            try:
                settings[entity_id] = async_get_entity_settings(hass, entity_id)
            except HomeAssistantError:
                settings[entity_id] = {}  # Nothing saved for it.
    except (KeyError, AttributeError) as err:
        _LOGGER.debug("Could not read exposures: %s", err)
    results: list[AssistantExposure] = []
    for assistant in KNOWN_ASSISTANTS:
        enabled = True if assistant == "conversation" else cloud_enabled.get(assistant)
        saved = {
            entity_id: found.get(assistant, {}).get("should_expose")
            for entity_id, found in settings.items()
        }
        results.append(
            AssistantExposure(
                assistant=assistant,
                label=ASSISTANT_LABELS.get(assistant, assistant),
                enabled=enabled,
                entity_ids=sorted(e for e, answer in saved.items() if answer),
                undecided=sum(answer is None for answer in saved.values()),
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


def backup_key(agent_id: str, salt: str) -> str:
    """A name for a backup location that doesn't say whose account it is.

    salt is random for each home, so the fingerprint can't be guessed from outside.
    """
    digest = hashlib.sha256(f"{salt}\n{agent_id}".encode()).hexdigest()
    return f"{agent_id.partition('.')[0]}:{digest[:12]}"


def is_raw_backup_id(value: str) -> bool:
    """Whether this is Home Assistant's own id, which 0.1.0 stored, not a key."""
    return "." in value.partition(":")[0]


def _backup_name(agent_id: str) -> str:
    domain, _, rest = agent_id.partition(".")
    if domain in ("backup", "hassio"):
        return "This machine" if rest == "local" else "Network storage"
    if domain == "cloud":
        return "Home Assistant Cloud"
    return domain.replace("_", " ").title()


def backup_locations(
    hass: HomeAssistant, salt: str = "", names: Mapping[str, str] | None = None
) -> list[BackupLocation] | None:
    """Return where automatic backups go, or None if unknown.

    names are those of the integrations set up here.
    """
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
    count: dict[str, int] = {}
    for agent_id in sorted(agent_ids):
        off_site = agent_id not in local_ids and not agent_id.startswith(
            LOCAL_BACKUP_AGENT_PREFIXES
        )
        agent_config = agent_configs.get(agent_id)
        protected = getattr(agent_config, "protected", True)
        name = (names or {}).get(agent_id.partition(".")[0]) or _backup_name(agent_id)
        count[name] = count.get(name, 0) + 1
        locations.append(
            BackupLocation(
                key=backup_key(agent_id, salt),
                name=name if count[name] == 1 else f"{name} ({count[name]})",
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
