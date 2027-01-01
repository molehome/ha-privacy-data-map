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
from datetime import datetime, time as dt_time, timedelta
from enum import Enum
import hashlib
import inspect
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_LLM_HASS_API
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.helpers.template import Template
from homeassistant.loader import (
    Integration,
    IntegrationNotLoaded,
    async_get_integrations,
    async_get_loaded_integration,
)

from .addresses import Found, Places, Reader, YamlSetup, hosts_in_code, read_yaml
from .categories import WEIGHT, EntityFacts, measures_body
from .endpoints import load_suffixes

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


def entity_facts(
    entities: er.EntityRegistry,
    entity: er.RegistryEntry,
    device_class: str | None = None,
) -> EntityFacts:
    """Gather what the category rules need to know about a registered entity.

    Only a weight needs more than the entity itself: what else its device measures
    tells a person's scale from a parcel's. Switched-off sensors count, because the
    device measures them all the same.
    """
    device_class = device_class or entity.device_class or entity.original_device_class
    if device_class != WEIGHT:
        return EntityFacts(entity.entity_id, device_class)
    beside_body = entity.device_id is not None and any(
        other.domain == "sensor"
        and measures_body((other.entity_id.partition(".")[2], *_keys(other)))
        for other in er.async_entries_for_device(
            entities, entity.device_id, include_disabled_entities=True
        )
    )
    return EntityFacts(entity.entity_id, device_class, _keys(entity), beside_body)


def _keys(entity: er.RegistryEntry) -> tuple[str, ...]:
    """Names an integration gives a sensor, the same in every language."""
    return tuple(str(key) for key in (entity.translation_key, entity.unique_id) if key)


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


def manual_assistants(hass: HomeAssistant, setup: YamlSetup | None) -> list[str]:
    """Return voice assistant integrations the user set up outside the cloud.

    Being loaded isn't enough: Home Assistant Cloud loads Alexa's and Google's itself.
    """
    loaded = {
        domain
        for domain in ("alexa", "google_assistant", "emulated_hue", "homekit")
        if domain in hass.config.components
    }
    if setup is None:
        # Can't tell who loaded them. Only the cloud's own are in doubt.
        cloud = "cloud" in hass.config.components
        named = loaded - ({"alexa", "google_assistant"} if cloud else set())
    else:
        named = loaded & setup.domains
    return sorted(named | {d for d in loaded if hass.config_entries.async_entries(d)})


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
    # For an AI agent's instructions: the integration they go to.
    to: str | None = None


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


# --- Other things a user sets up that can send data ----------------------------


def plain(node: Any) -> Any:  # noqa: PLR0911
    """A validated configuration as text, lists and dicts, templates included.

    Gives the same result after every restart, so that it can be compared.
    """
    if node is None or isinstance(node, (str, int, float, bool)):
        return node
    if isinstance(node, Template):
        return node.template
    if isinstance(node, Mapping):
        return {str(plain(key)): plain(value) for key, value in node.items()}
    if isinstance(node, (list, tuple)):
        return [plain(value) for value in node]
    if isinstance(node, (set, frozenset)):
        return sorted(str(plain(value)) for value in node)
    if isinstance(node, Enum):
        return str(node.value)
    if isinstance(node, (timedelta, datetime, dt_time)):
        return str(node)
    if isinstance(sequence := getattr(node, "sequence", None), list):
        return plain(sequence)  # A Script.
    return type(node).__name__


def template_entities(hass: HomeAssistant) -> dict[str, dict[str, Any]]:
    """Every template helper's configuration, from the interface or YAML."""
    found: dict[str, dict[str, Any]] = {}
    try:
        from homeassistant.helpers.entity_platform import async_get_platforms

        for platform in async_get_platforms(hass, "template"):
            for entity in list(platform.entities.values()):
                if isinstance(config := getattr(entity, "_config", None), Mapping):
                    node = plain(config)
                    # One set off by triggers shares them with others in its block.
                    shared = getattr(
                        getattr(entity, "coordinator", None), "config", None
                    )
                    if isinstance(shared, Mapping):
                        node["_shared"] = {
                            key: plain(shared[key])
                            for key in ("triggers", "variables", "actions")
                            if key in shared
                        }
                    found[entity.entity_id] = node
    except (ImportError, AttributeError, KeyError, TypeError) as err:
        _LOGGER.debug("Could not read template helpers: %s", err)
    return found


def _template_helpers(
    hass: HomeAssistant, templates: dict[str, dict[str, Any]]
) -> list[ConfiguredItem]:
    registry = er.async_get(hass)
    items: list[ConfiguredItem] = []
    shared_seen: list[Any] = []
    for entity_id, config in templates.items():
        shared = config.get("_shared") or {}
        actions = [
            value
            for key, value in config.items()
            if key != "_shared" and isinstance(value, list)
        ]
        # Several entities can share one block's actions: count them once.
        if shared.get("actions") and shared["actions"] not in shared_seen:
            shared_seen.append(shared["actions"])
            actions.append(shared["actions"])
        if not any(isinstance(step, dict) for sequence in actions for step in sequence):
            continue
        entry = registry.async_get(entity_id)
        state = hass.states.get(entity_id)
        items.append(
            ConfiguredItem(
                key=f"helper:{(entry and entry.unique_id) or entity_id}",
                kind="helper",
                entity_id=entity_id,
                name=state.name if state else entity_id,
                is_on=True,
                config={
                    "triggers": shared.get("triggers", []),
                    "variables": {
                        **_mapping(shared.get("variables")),
                        **_mapping(config.get("variables")),
                    },
                    "actions": actions,
                },
            )
        )
    return items


def _mapping(node: Any) -> dict[str, Any]:
    return node if isinstance(node, dict) else {}


def _alerts(hass: HomeAssistant) -> list[ConfiguredItem]:
    items = []
    for entity in list(hass.data["entity_components"]["alert"].entities):
        said = {
            "message": plain(entity._message_template) or entity.name,
            "title": plain(entity._title_template),
            "done": {"message": plain(entity._done_message_template)},
            "data": plain(entity._data),
        }
        items.append(
            ConfiguredItem(
                key=f"alert:{entity.entity_id}",
                kind="alert",
                entity_id=entity.entity_id,
                name=str(entity.name),
                is_on=True,
                config={
                    "triggers": [
                        {"trigger": "state", "entity_id": entity._watched_entity_id}
                    ],
                    "actions": [
                        {"action": f"notify.{name}", "data": said}
                        for name in entity._notifiers
                    ],
                },
            )
        )
    return items


def _intents(hass: HomeAssistant) -> list[ConfiguredItem]:
    return [
        ConfiguredItem(
            key=f"intent:{name}",
            kind="intent",
            entity_id="",
            name=str(name),
            is_on=True,
            config={"actions": plain(config.get("action")) or []},
        )
        for name, config in hass.data["intent_script"].items()
    ]


def _agents(hass: HomeAssistant) -> list[ConfiguredItem]:
    """The instructions sent to an AI agent with every question."""
    registry = er.async_get(hass)
    items = []
    for entry in hass.config_entries.async_entries(include_disabled=False):
        if entry.domain == "conversation" or not any(
            entity.domain in ("ai_task", "conversation")
            for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        ):
            continue
        sources = [("", entry.title, {**entry.data, **entry.options})]
        for sub_id, sub in (getattr(entry, "subentries", None) or {}).items():
            sources.append((f":{sub_id}", sub.title, sub.data))
        for suffix, title, data in sources:
            prompts = {
                k: plain(data[k]) for k in ("prompt", "instructions") if k in data
            }
            if prompts:
                items.append(
                    ConfiguredItem(
                        key=f"agent:{entry.entry_id}{suffix}",
                        kind="agent",
                        entity_id="",
                        name=title,
                        is_on=True,
                        config=prompts,
                        to=entry.domain,
                    )
                )
    return items


async def _dashboards(hass: HomeAssistant) -> list[ConfiguredItem]:
    """Actions behind taps, on any card, built in or custom."""
    data = hass.data["lovelace"]
    items = []
    seen: set[int] = set()
    for url_path, dashboard in list(data.dashboards.items()):
        if id(dashboard) in seen:
            continue
        seen.add(id(dashboard))
        try:
            config = await dashboard.async_load(False)
        except HomeAssistantError:
            continue  # Made by Home Assistant itself; nothing was set up.
        items.append(
            ConfiguredItem(
                key=f"dashboard:{url_path or 'default'}",
                kind="dashboard",
                entity_id="",
                name=str((dashboard.config or {}).get("title") or "Overview"),
                is_on=True,
                config={"actions": _taps(config)},
            )
        )
    return items


def _taps(node: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if {node.get("action"), node.get("type")} & {
            "perform-action",
            "call-service",
        } and (
            name := node.get("perform_action")
            or node.get("service")
            or (node.get("action") if node.get("type") else None)
        ):
            found.append(
                {
                    "action": str(name),
                    "data": node.get("data") or node.get("service_data") or {},
                    "target": node.get("target") or {},
                }
            )
        for value in node.values():
            found += _taps(value)
    elif isinstance(node, list):
        for value in node:
            found += _taps(value)
    return found


async def other_senders(
    hass: HomeAssistant, templates: dict[str, dict[str, Any]]
) -> tuple[list[ConfiguredItem], set[str]]:
    """Helpers, dashboards, alerts, voice commands and AI agents, and which were read."""
    items: list[ConfiguredItem] = []
    read: set[str] = set()
    for kind, needs, reader in (
        ("helper", None, lambda h: _template_helpers(h, templates)),
        ("alert", "alert", _alerts),
        ("intent", "intent_script", _intents),
        ("agent", None, _agents),
        ("dashboard", "lovelace", _dashboards),
    ):
        try:
            if needs is None or needs in hass.config.components:
                found = reader(hass)
                items += await found if inspect.isawaitable(found) else found
            read.add(kind)
        except Exception as err:
            # A gap is better than no report.
            _LOGGER.debug("Could not read %s: %s", kind, err)
    return items, read


def helper_sources(hass: HomeAssistant, entry_id: str | None) -> dict[str, Any] | None:
    """What a helper made in the interface is calculated from, or None if no helper."""
    entry = hass.config_entries.async_get_entry(entry_id) if entry_id else None
    if entry is None:
        return None
    try:
        integration = async_get_loaded_integration(hass, entry.domain)
    except IntegrationNotLoaded:
        return None
    if integration.integration_type != "helper":
        return None
    return {**entry.data, **entry.options}


# --- YAML -----------------------------------------------------------------------

_YAML_DOMAINS = "privacy_data_map_yaml_domains"


_SUFFIXES = "privacy_data_map_suffixes"
_CODE_HOSTS = "privacy_data_map_code_hosts"


async def places(hass: HomeAssistant) -> Places:
    """What tells home from internet here."""
    if (suffixes := hass.data.get(_SUFFIXES)) is None:
        suffixes = await hass.async_add_executor_job(load_suffixes)
        hass.data[_SUFFIXES] = suffixes
    return Places.make(suffixes, (hass.config.external_url, hass.config.internal_url))


def entry_addresses(
    domain: str, entries: Iterable[ConfigEntry], where: Places
) -> Found:
    """The addresses an integration was set up with in the interface."""
    reader = Reader(domain, where)
    for entry in entries:
        if entry.disabled_by is None:
            reader.read(entry.data)
            reader.read(entry.options)
            for subentry in getattr(entry, "subentries", {}).values():
                reader.read(subentry.data)
    return reader.found


async def code_hosts(
    hass: HomeAssistant, integration: Integration, where: Places
) -> set[str]:
    """Internet hosts in an integration's own code. Read once for each version."""
    cache: dict[tuple[str, str], set[str]] = hass.data.setdefault(_CODE_HOSTS, {})
    key = (integration.domain, str(integration.version))
    if key not in cache:
        cache[key] = await hass.async_add_executor_job(
            hosts_in_code,
            integration.file_path,
            (integration.documentation, integration.issue_tracker),
            where,
        )
    return cache[key]


async def yaml_setup(hass: HomeAssistant) -> YamlSetup | None:
    """Integrations named in configuration.yaml that are running, or None if unread.

    Read once for each run of Home Assistant, and again after a reload. Only names,
    hosts and fingerprints are kept, in memory.
    """
    if (cached := hass.data.get(_YAML_DOMAINS)) is not None:
        return cached
    try:
        from homeassistant.config import async_hass_config_yaml

        config = await async_hass_config_yaml(hass)
    except Exception as err:
        _LOGGER.debug("Could not read configuration.yaml: %s", err)
        return None
    loaded = hass.config.components
    platforms = {name.split(".", 1)[0] for name in loaded if "." in name}
    found = read_yaml(config, set(loaded) | platforms, await places(hass))
    hass.data[_YAML_DOMAINS] = found
    return found


def forget_yaml(hass: HomeAssistant) -> None:
    """Read configuration.yaml again next time."""
    hass.data.pop(_YAML_DOMAINS, None)


# --- Ways in for other tools ------------------------------------------------------


@dataclass(slots=True)
class IncomingTool:
    """An integration that lets outside AI tools read or control the home."""

    domain: str
    # Limited to what is exposed to Assist. None: can't tell.
    assist_only: bool | None


def incoming_tools(hass: HomeAssistant) -> list[IncomingTool]:
    """Integrations that serve the Model Context Protocol (MCP) to outside tools.

    `mcp` itself is the other way round: Home Assistant using a tool elsewhere.
    """
    found: dict[str, IncomingTool] = {}
    for entry in hass.config_entries.async_entries(include_disabled=False):
        if entry.domain == "mcp" or "mcp" not in entry.domain.split("_"):
            continue
        assist_only = None
        if entry.domain == "mcp_server":
            data = {**entry.data, **entry.options}
            apis = data.get(CONF_LLM_HASS_API) or []
            apis = [apis] if isinstance(apis, str) else list(apis)
            everything = any(
                value is True for key, value in data.items() if key.startswith("all_")
            )
            assist_only = (apis == ["assist"] and not everything) or None
        if entry.domain in found and assist_only is None:
            found[entry.domain].assist_only = None
        else:
            found.setdefault(entry.domain, IncomingTool(entry.domain, assist_only))
    return sorted(found.values(), key=lambda tool: tool.domain)


async def long_lived_tokens(hass: HomeAssistant) -> int | None:
    """How many long-lived access tokens exist. Never whose, or what they are called."""
    try:
        return sum(
            1
            for user in await hass.auth.async_get_users()
            for token in user.refresh_tokens.values()
            if token.token_type == "long_lived_access_token"
        )
    except (AttributeError, TypeError):
        return None
