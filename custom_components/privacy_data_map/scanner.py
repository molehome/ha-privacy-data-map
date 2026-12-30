"""Build the privacy report from the running Home Assistant instance.

The report is held in memory and returned to the admin-only panel. Only
flow keys (integration domains, assistant ids, backup agent ids) are ever
written to disk, by the coordinator, for change detection.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime
import logging
from typing import Any

from homeassistant.config_entries import SOURCE_IGNORE, ConfigEntry
from homeassistant.const import SERVICE_RELOAD
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import Integration
from homeassistant.util import dt as dt_util

from . import adapters, kb as kb_module
from .addresses import Found, judge_addresses
from .categories import (
    CATEGORY_LABELS,
    EntityFacts,
    categorise,
    sort_categories,
)
from .const import (
    ANSWER_HOME,
    CONNECTION_CLOUD,
    CONNECTION_INTERNAL,
    CONNECTION_LOCAL,
    CONNECTION_UNKNOWN,
    DATA_LIVE_MEDALS,
    DOMAIN,
    EVIDENCE_DECLARED,
    EVIDENCE_LIKELY,
    EVIDENCE_SETUP,
    EVIDENCE_TOLD,
    EVIDENCE_UNKNOWN,
)
from .self_hosted import judge

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class IntegrationRecord:
    """One row of the record of processing."""

    domain: str
    name: str
    iot_class: str | None
    connection: str
    custom: bool
    entry_count: int
    entity_count: int
    categories: list[str]
    evidence: str
    leaves_home: bool | None
    note: str | None = None
    kb: dict[str, Any] | None = None
    # Takes content: an AI agent, a notification service or speech. What it is given
    # depends on the home, so its entities can't show it.
    receives: bool = False
    # What its entities hold comes in and doesn't go out through it (Companion app).
    entities_stay: bool = False
    # Declares a cloud, but is set up with a server on the user's own network.
    own_server: bool = False
    # Set up in configuration.yaml, with no entry in the interface.
    yaml: bool = False
    # No knowledge-base entry, and none to expect: it depends on how it is set up.
    your_setup: bool = False


# Entity domains that are handed something to say, read or answer.
_RECEIVING = frozenset({"ai_task", "conversation", "notify", "stt", "tts"})


@dataclass(slots=True)
class Report:
    """A full scan result."""

    scanned_at: datetime
    ha_version: str
    integrations: list[IntegrationRecord]
    assistants: list[adapters.AssistantExposure]
    manual_assistants: list[str]
    llm_agents: list[adapters.LlmAgent]
    voice_pipelines: list[dict[str, Any]]
    remote_access: dict[str, Any]
    backups: list[adapters.BackupLocation] | None
    companion_devices: list[adapters.CompanionDevice]
    recorder_keep_days: int | None
    flows: dict[str, str] = field(default_factory=dict)
    # None unless the user turned on live medal updates.
    live_medals: dict[str, Any] | None = None
    # Whether lookups are read from the user's DNS server.
    dns: bool = False
    # Whether DNS community sharing is on.
    sharing: bool = False
    # Integrations that let outside AI tools in: name and whether only what Assist
    # may see is open to them.
    incoming: list[dict[str, Any]] = field(default_factory=list)
    access_tokens: int | None = None
    # Whether configuration.yaml could be read for integrations set up there.
    yaml_read: bool = False
    # What the setup and code of those that don't say "cloud" show. For the panel and
    # the alerts; never in the dictionary below, which feeds the download.
    found: dict[str, Found] = field(default_factory=dict)

    @property
    def cloud_integrations(self) -> list[IntegrationRecord]:
        """Cloud integrations that are actually sending data."""
        return [
            i
            for i in self.integrations
            if i.connection == CONNECTION_CLOUD and i.leaves_home is not False
        ]

    @property
    def unknown_integrations(self) -> list[IntegrationRecord]:
        """Integrations that do not declare how they connect."""
        return [i for i in self.integrations if i.connection == CONNECTION_UNKNOWN]

    @property
    def exposed_entity_ids(self) -> set[str]:
        """Entities exposed to at least one enabled assistant."""
        exposed: set[str] = set()
        for assistant in self.assistants:
            if assistant.enabled is not False:
                exposed.update(assistant.entity_ids)
        return exposed

    @property
    def categories_leaving(self) -> list[str]:
        """Data categories held by at least one cloud integration."""
        found: set[str] = set()
        for record in self.cloud_integrations:
            if not record.entities_stay:
                found.update(record.categories)
        return sort_categories(found)

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-safe representation for the panel."""
        data = asdict(self)
        del data["found"]
        data["scanned_at"] = self.scanned_at.isoformat()
        data["category_labels"] = CATEGORY_LABELS
        data["summary"] = {
            "integrations": len(self.integrations),
            "cloud": len(self.cloud_integrations),
            "local": sum(
                1 for i in self.integrations if i.connection == CONNECTION_LOCAL
            ),
            "unknown": len(self.unknown_integrations),
            "internal": sum(
                1 for i in self.integrations if i.connection == CONNECTION_INTERNAL
            ),
            "categories_leaving": self.categories_leaving,
            "exposed_entities": len(self.exposed_entity_ids),
        }
        return data


HARDWARE_NOTE = "Built-in hardware integration; may check online for firmware updates"


def connection_for(iot_class: str | None) -> str:
    """Map a manifest iot_class to a connection label."""
    if not iot_class:
        return CONNECTION_UNKNOWN
    if iot_class.startswith("cloud"):
        return CONNECTION_CLOUD
    if iot_class.startswith("local") or iot_class == "assumed_state":
        return CONNECTION_LOCAL
    if iot_class == "calculated":
        return CONNECTION_INTERNAL
    return CONNECTION_UNKNOWN


LIVE_MEDALS_NOTE = (
    "You turned on live medal updates: once a day, or as often as you chose, a "
    "request to privacydatamap.org (hosted by Cloudflare) for review medals. It sends your IP address and nothing "
    "else. Turn it off in Privacy Data Map's options."
)
SHARE_NOTE = (
    "You turned on DNS community sharing: once a week, how well DNS lookups work here, "
    "and as a hash, which integration looks up an address nothing else explains. See "
    "the Sharing tab for each message."
)


YAML_NOTE = "Set up in configuration.yaml"
TOLD_HOME_NOTE = "You said it stays in your home"
TOLD_OUT_NOTE = "You said it goes to the internet"


def _apply_answers(
    records: list[IntegrationRecord],
    answers: Mapping[str, Mapping[str, Any]],
    found: Mapping[str, Found],
) -> None:
    """Where we can't tell, or not for certain, use what the user said."""
    for record in records:
        answer = answers.get(record.domain)
        if not answer or record.evidence not in (EVIDENCE_LIKELY, EVIDENCE_UNKNOWN):
            continue
        facts = found[record.domain].facts if record.domain in found else set()
        if not facts <= set(answer["basis"]):
            continue
        home = answer["choice"] == ANSWER_HOME
        record.connection = CONNECTION_LOCAL if home else CONNECTION_CLOUD
        record.leaves_home = not home
        record.note = TOLD_HOME_NOTE if home else TOLD_OUT_NOTE
        record.evidence = EVIDENCE_TOLD


def _takes_actions(hass: HomeAssistant, domain: str) -> bool:
    """Offers actions of its own, which carry what the user puts in them."""
    return bool(set(hass.services.async_services_for_domain(domain)) - {SERVICE_RELOAD})


def _worth_listing(integration: Integration | Exception | None) -> bool:
    """An integration that connects to something, not a part of Home Assistant."""
    if not isinstance(integration, Integration):
        return False
    if integration.integration_type in ("entity", "helper", "system", "virtual"):
        return False
    return bool(integration.iot_class) or not integration.is_built_in


def _receiving(hass: HomeAssistant, registry: er.EntityRegistry) -> set[str]:
    """Integrations that are handed content, by what they provide, not by name."""
    return adapters.notify_integrations(hass) | {
        entity.platform
        for entity in registry.entities.values()
        if entity.disabled_by is None and entity.domain in _RECEIVING
    }


async def async_scan(  # noqa: PLR0912, PLR0915
    hass: HomeAssistant,
    *,
    live_medals: dict[str, Any] | None = None,
    dns: bool = False,
    sharing: bool = False,
    answers: Mapping[str, Mapping[str, Any]] | None = None,
    seen: Collection[str] = (),
) -> Report:
    """Scan the instance and return a report.

    live_medals is the status of the opt-in medal download, or None when off.
    dns says whether the user added a DNS server to read lookups from.
    sharing says whether the user turned on DNS community sharing.
    answers is what the user said about connections we can't be sure of.
    seen are integrations that a DNS lookup probably belongs to.
    """
    # An ignored discovery isn't set up: Home Assistant only remembers to stay quiet.
    entries = [
        entry
        for entry in hass.config_entries.async_entries()
        if entry.domain != DOMAIN and entry.source != SOURCE_IGNORE
    ]
    entries_by_domain: dict[str, int] = defaultdict(int)
    config_entries_by_domain: dict[str, list] = defaultdict(list)
    for entry in entries:
        entries_by_domain[entry.domain] += 1
        config_entries_by_domain[entry.domain].append(entry)
    knowledge = await kb_module.async_get_kb(hass)
    live = hass.data.get(DATA_LIVE_MEDALS) if live_medals is not None else None

    entity_reg = er.async_get(hass)
    platform_by_entity: dict[str, str] = {
        entity.entity_id: entity.platform for entity in entity_reg.entities.values()
    }
    entities_by_entry: dict[str, list[str]] = defaultdict(list)
    categories_by_domain: dict[str, set[str]] = defaultdict(set)
    entity_count_by_domain: dict[str, int] = defaultdict(int)
    for entity in entity_reg.entities.values():
        if entity.disabled_by is not None or entity.platform == DOMAIN:
            continue
        if entity.config_entry_id:
            entities_by_entry[entity.config_entry_id].append(entity.entity_id)
        entity_count_by_domain[entity.platform] += 1
        category = categorise(
            EntityFacts(
                entity_id=entity.entity_id,
                device_class=entity.device_class or entity.original_device_class,
            )
        )
        if category:
            categories_by_domain[entity.platform].add(category)

    receiving = _receiving(hass, entity_reg)
    in_yaml = await adapters.yaml_setup(hass)
    only_yaml = (
        (in_yaml.domains if in_yaml else set()) - set(entries_by_domain) - {DOMAIN}
    )
    integrations = await adapters.integrations(hass, set(entries_by_domain) | only_yaml)
    only_yaml = {d for d in only_yaml if _worth_listing(integrations.get(d))}
    domains = set(entries_by_domain) | only_yaml

    where = await adapters.places(hass)
    found: dict[str, Found] = {}
    records: list[IntegrationRecord] = []
    for domain in sorted(domains):
        integration = integrations.get(domain)
        note = None
        if isinstance(integration, Integration):
            name = integration.name
            iot_class = integration.iot_class
            custom = not integration.is_built_in
        else:
            _LOGGER.debug("Integration %s not loaded: %s", domain, integration)
            name, iot_class, custom = domain, None, True
        connection = connection_for(iot_class)
        if (
            connection == CONNECTION_UNKNOWN
            and not custom
            and isinstance(integration, Integration)
            and integration.integration_type == "hardware"
        ):
            # Built-in board and adapter integrations (Green, Yellow, Connect
            # ZBT) declare no iot_class. They describe local hardware; at most
            # they check online for firmware, which carries no personal data.
            connection = CONNECTION_LOCAL
            note = HARDWARE_NOTE
        evidence = EVIDENCE_DECLARED
        says_cloud = connection == CONNECTION_CLOUD
        if domain in only_yaml:
            note = YAML_NOTE
        if connection in (CONNECTION_LOCAL, CONNECTION_UNKNOWN):
            shown = (
                in_yaml.found[domain]
                if in_yaml and domain in only_yaml
                else adapters.entry_addresses(
                    domain, config_entries_by_domain[domain], where
                )
            )
            if connection == CONNECTION_UNKNOWN and isinstance(
                integration, Integration
            ):
                shown.code = await adapters.code_hosts(hass, integration, where)
                for host in shown.code:
                    shown.note_fact(domain, host)
            found[domain] = shown
            verdict = judge_addresses(connection, shown, seen=domain in seen)
            connection, evidence = verdict.connection, verdict.evidence
            note = verdict.note or note
        entry_kb = knowledge.get(domain)
        rules = entry_kb or kb_module.SETUP_RULES.get(domain)
        from_setup = own_server = False
        if rules and not says_cloud:
            override = kb_module.connection_override(
                rules, config_entries_by_domain.get(domain, [])
            )
            if override:
                connection, note = CONNECTION_CLOUD, override
                from_setup = True
                # Settled by what we know of the vendor, not by addresses.
                found.pop(domain, None)
        elif says_cloud and domain not in only_yaml:
            own_server, note = judge(
                domain, config_entries_by_domain[domain], known_vendor=bool(entry_kb)
            )
            if own_server:
                connection, from_setup = CONNECTION_LOCAL, True
        records.append(
            IntegrationRecord(
                domain=domain,
                name=name,
                iot_class=iot_class,
                connection=connection,
                custom=custom,
                entry_count=entries_by_domain.get(domain, 0),
                entity_count=entity_count_by_domain.get(domain, 0),
                categories=sort_categories(categories_by_domain.get(domain, set())),
                evidence=EVIDENCE_SETUP if from_setup else evidence,
                leaves_home=(
                    None
                    if connection == CONNECTION_UNKNOWN
                    else connection == CONNECTION_CLOUD
                ),
                note=note,
                receives=domain in receiving
                or (domain in only_yaml and _takes_actions(hass, domain)),
                own_server=own_server,
                yaml=domain in only_yaml,
                entities_stay=bool(
                    from_setup and rules and kb_module.entities_stay(rules)
                )
                or bool(
                    in_yaml
                    and not says_cloud
                    and domain in only_yaml
                    and domain in in_yaml.read_only
                ),
                kb=kb_module.summarise(
                    entry_kb,
                    live=live,
                    region=kb_module.region_for_country(hass.config.country),
                    country_set=bool(hass.config.country),
                )
                if entry_kb
                else None,
                your_setup=not entry_kb and domain in kb_module.YOUR_SETUP,
            )
        )

    _apply_answers(records, answers or {}, found)

    # The integration's own internet calls, listed like any other flow while on.
    records.extend(
        [_own_record(knowledge.get(DOMAIN), live, live_medals is not None, sharing)]
        if live_medals is not None or sharing
        else []
    )

    _apply_opt_ins(hass, records, dns, config_entries_by_domain)
    records.sort(key=_record_sort_key)

    report = Report(
        scanned_at=dt_util.utcnow(),
        ha_version=_ha_version(),
        integrations=records,
        assistants=adapters.exposed_entities(hass),
        manual_assistants=adapters.manual_assistants(hass, in_yaml),
        llm_agents=adapters.llm_agents(hass, entities_by_entry),
        voice_pipelines=[
            _describe_pipeline(pipeline, integrations_iot(records), platform_by_entity)
            for pipeline in adapters.voice_pipelines(hass)
        ],
        remote_access=adapters.remote_access(hass),
        backups=adapters.backup_locations(
            hass, home_salt(hass), {r.domain: r.name for r in records}
        ),
        companion_devices=adapters.companion_devices(hass, entities_by_entry),
        recorder_keep_days=adapters.recorder_keep_days(hass),
        live_medals=dict(live_medals) if live_medals is not None else None,
        dns=dns,
        sharing=sharing,
        incoming=[
            {
                "domain": tool.domain,
                "name": getattr(integrations.get(tool.domain), "name", tool.domain),
                "assist_only": tool.assist_only,
            }
            for tool in adapters.incoming_tools(hass)
        ],
        access_tokens=await adapters.long_lived_tokens(hass),
        yaml_read=in_yaml is not None,
        found=found,
    )
    report.flows = flow_keys(report)
    return report


def _own_record(
    own_kb: dict[str, Any] | None,
    live: dict[str, Any] | None,
    medals: bool,
    sharing: bool,
) -> IntegrationRecord:
    """Privacy Data Map itself, while anything that uses the internet is on."""
    on = [
        (name, note)
        for used, name, note in (
            (medals, "live medal updates", LIVE_MEDALS_NOTE),
            (sharing, "DNS community sharing", SHARE_NOTE),
        )
        if used
    ]
    return IntegrationRecord(
        domain=DOMAIN,
        name=f"Privacy Data Map ({', '.join(name for name, _ in on)})",
        iot_class="cloud_polling",
        connection=CONNECTION_CLOUD,
        custom=True,
        entry_count=1,
        entity_count=0,
        categories=[],
        evidence=EVIDENCE_SETUP,
        leaves_home=True,
        note=" ".join(note for _, note in on),
        kb=kb_module.summarise(own_kb, live=live) if own_kb else None,
    )


def _apply_turned_off(
    records: list[IntegrationRecord], entries: dict[str, list[ConfigEntry]]
) -> None:
    """An integration disabled in Home Assistant doesn't run, so it sends nothing."""
    for record in records:
        found = entries.get(record.domain)
        if found and all(entry.disabled_by is not None for entry in found):
            record.leaves_home = False
            record.note = "Turned off in Home Assistant"
            record.evidence = EVIDENCE_SETUP


DNS_NOTE = (
    "You added your DNS server: every 15 minutes, Privacy Data Map reads Home "
    "Assistant's own lookups from it, on your local network. Turn it off in Privacy "
    "Data Map's options."
)


def _dns_record() -> IntegrationRecord:
    """Privacy Data Map itself, while it reads the user's DNS server."""
    return IntegrationRecord(
        domain=DOMAIN,
        name="Privacy Data Map (DNS lookups)",
        iot_class="local_polling",
        connection=CONNECTION_LOCAL,
        custom=True,
        entry_count=1,
        entity_count=0,
        categories=[],
        evidence=EVIDENCE_SETUP,
        leaves_home=False,
        note=DNS_NOTE,
    )


def _apply_opt_ins(
    hass: HomeAssistant,
    records: list[IntegrationRecord],
    dns: bool,
    entries: dict[str, list[ConfigEntry]],
) -> None:
    """What the user turned on or off: DNS lookups, analytics, whole integrations."""
    _apply_turned_off(records, entries)
    if dns:
        records.append(_dns_record())
    for record in records:
        if record.domain == "analytics":
            sharing = adapters.analytics_sharing(hass)
            if sharing is False:
                record.leaves_home = False
                record.note = "Sharing is turned off"
                record.evidence = EVIDENCE_SETUP
            elif sharing:
                record.note = "Sharing is turned on"
                record.evidence = EVIDENCE_SETUP


def _record_sort_key(record: IntegrationRecord) -> tuple[int, str]:
    order = {
        CONNECTION_CLOUD: 0,
        CONNECTION_UNKNOWN: 1,
        CONNECTION_LOCAL: 2,
        CONNECTION_INTERNAL: 3,
    }
    return (order.get(record.connection, 4), record.name.lower())


def integrations_iot(records: list[IntegrationRecord]) -> dict[str, str]:
    """Map integration domain to connection label."""
    return {record.domain: record.connection for record in records}


def engine_connection(
    engine: str | None,
    by_domain: dict[str, str],
    platform_by_entity: dict[str, str],
) -> str | None:
    """Work out whether a speech engine runs locally or in a cloud.

    An engine is either an entity id (stt.example) whose owning integration
    decides, or a legacy provider name that is itself an integration domain.
    """
    if not engine:
        return None
    if engine in ("homeassistant", "conversation.home_assistant"):
        return CONNECTION_LOCAL
    platform = platform_by_entity.get(engine, engine.split(".", 1)[0])
    if "." in engine and engine not in platform_by_entity:
        return None
    return by_domain.get(platform)


def _describe_pipeline(
    pipeline: adapters.VoicePipeline,
    by_domain: dict[str, str],
    platform_by_entity: dict[str, str],
) -> dict[str, Any]:
    return {
        "name": pipeline.name,
        "stt_engine": pipeline.stt_engine,
        "stt_connection": engine_connection(
            pipeline.stt_engine, by_domain, platform_by_entity
        ),
        "tts_engine": pipeline.tts_engine,
        "tts_connection": engine_connection(
            pipeline.tts_engine, by_domain, platform_by_entity
        ),
        "conversation_engine": pipeline.conversation_engine,
        "conversation_connection": engine_connection(
            pipeline.conversation_engine, by_domain, platform_by_entity
        ),
    }


def home_salt(hass: HomeAssistant) -> str:
    """Something random that belongs to this home, for fingerprints."""
    entries = hass.config_entries.async_entries(DOMAIN)
    return entries[0].entry_id if entries else ""


def flow_keys(report: Report) -> dict[str, str]:
    """Return a key per outbound data flow, with a human label.

    They are stored, sent as events and shown on phones, so neither holds personal data:
    integration domains and names, assistant ids, fingerprints and fixed words only.
    """
    flows: dict[str, str] = {}
    for record in report.cloud_integrations:
        kind = "likely" if record.evidence == EVIDENCE_LIKELY else "cloud integration"
        flows[f"integration:{record.domain}"] = f"{record.name} ({kind})"
    for assistant in report.assistants:
        if (
            assistant.enabled
            and assistant.entity_ids
            and assistant.assistant != ("conversation")
        ):
            flows[f"assistant:{assistant.assistant}"] = (
                f"Entities exposed to {assistant.label}"
            )
    home = {r.domain for r in report.integrations if r.leaves_home is False}
    names = {r.domain: r.name for r in report.integrations}
    for agent in report.llm_agents:
        if agent.domain in home:
            continue  # A model at home.
        # Not its title: people write their own.
        name = names.get(agent.domain, agent.domain)
        flows[f"llm:{agent.domain}"] = f"{name} (LLM agent)"
    for tool in report.incoming:
        flows[f"incoming:{tool['domain']}"] = (
            f"AI tools can connect through {tool['name']}"
        )
    if report.remote_access.get("nabu_casa_remote_ui"):
        flows["remote:nabu_casa"] = "Home Assistant Cloud remote access"
    for backup in report.backups or []:
        if backup.off_site:
            flows[f"backup:{backup.key}"] = f"Off-site backups to {backup.name}"
    return flows


def _ha_version() -> str:
    from homeassistant.const import __version__

    return __version__
