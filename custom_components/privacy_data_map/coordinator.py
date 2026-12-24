"""Coordinator: runs scans, keeps the baseline and raises change alerts."""

from __future__ import annotations

import logging
from typing import Any, TypedDict

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
)
from homeassistant.const import (
    ATTR_DOMAIN,
    ATTR_SERVICE,
    EVENT_CALL_SERVICE,
)
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from . import adapters
from .automations import AutomationWatch
from .const import (
    ACTIVITY_NEW_FLOW,
    ANSWER_CLEAR,
    CONNECTION_CLOUD,
    CONNECTION_UNKNOWN,
    DOMAIN,
    EVENT_NEW_FLOW,
    EVIDENCE_TOLD,
    ISSUE_NEW_FLOWS,
    RESCAN_DEBOUNCE_SECONDS,
    SCAN_INTERVAL,
    SIGNAL_ACTIVITY,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from .exposures import active_exposures, exposures_view
from .live_medals import LiveMedals
from .observation import DnsObserver
from .scanner import IntegrationRecord, Report, answer_basis, async_scan
from .sharing import Sharing
from .yaml_setup import ANYWHERE

_LOGGER = logging.getLogger(__name__)

# Home Assistant events after which the picture may have changed.
_RESCAN_EVENTS = (
    "component_loaded",
    "entity_registry_updated",
    # Saving in the editor, or reloading YAML.
    "automation_reloaded",
    # Saving a dashboard.
    "lovelace_updated",
)
# Actions that change what automations and scripts do, and fire no event of their own.
_RESCAN_ACTIONS = frozenset(
    {
        ("alert", "reload"),
        ("automation", "toggle"),
        ("automation", "turn_on"),
        ("homeassistant", "reload_all"),
        ("intent_script", "reload"),
        ("script", "reload"),
        ("template", "reload"),
    }
)
# Actions that load configuration.yaml again for integrations whose addresses we read.
_YAML_ACTIONS = frozenset(
    {("homeassistant", "reload_all"), *((domain, "reload") for domain in ANYWHERE)}
)

# Corrections of ours that turn something already in the home into a flow. Nothing
# changed there, so the first scan with one adds it to the baseline without an alert.
_RELABELLED = (
    "mobile_app_push",
    "yaml_integrations",
    "incoming_tools",
    "yaml_addresses",
)


def _relabelled_flows(name: str, report: Report) -> list[str] | None:
    """The flows one correction added, or None if it can't be told yet."""
    if name == "mobile_app_push":
        return ["integration:mobile_app"]
    if name == "yaml_integrations":
        if not report.yaml_read:
            return None
        return [f"integration:{i.domain}" for i in report.integrations if i.yaml]
    if name == "yaml_addresses":
        return (
            [f"integration:{domain}" for domain in ANYWHERE]
            if report.yaml_read
            else None
        )
    return [key for key in report.flows if key.startswith("incoming:")]


@callback
def _changes_automations(data: Any) -> bool:
    return (data.get(ATTR_DOMAIN), data.get(ATTR_SERVICE)) in _RESCAN_ACTIONS


@callback
def _changes_yaml(data: Any) -> bool:
    return (data.get(ATTR_DOMAIN), data.get(ATTR_SERVICE)) in _YAML_ACTIONS


class Answer(TypedDict):
    """Where the user said an integration goes."""

    choice: str
    # A fingerprint of its YAML, or empty. See scanner.answer_basis.
    basis: str


class Baseline(TypedDict):
    """What is stored on disk: flow keys and labels only, no personal data."""

    acknowledged: dict[str, str]
    pending: dict[str, str]
    first_scan: str | None
    # Which of _RELABELLED have been dealt with.
    relabelled: list[str]
    # Integration domain to what the user said about it.
    answers: dict[str, Answer]
    # Exposure key to its facts when the user said it is fine. See exposures.py.
    accepted: dict[str, list[str]]


type PrivacyConfigEntry = ConfigEntry[PrivacyDataMapCoordinator]


class PrivacyDataMapCoordinator(DataUpdateCoordinator[Report]):
    """Scan on a schedule and when the setup changes."""

    config_entry: PrivacyConfigEntry

    def __init__(self, hass: HomeAssistant, entry: PrivacyConfigEntry) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
            request_refresh_debouncer=Debouncer(
                hass,
                _LOGGER,
                cooldown=RESCAN_DEBOUNCE_SECONDS,
                immediate=False,
            ),
        )
        self._store: Store[Baseline] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.baseline: Baseline = {
            "acknowledged": {},
            "pending": {},
            "first_scan": None,
            "relabelled": [],
            "answers": {},
            "accepted": {},
        }
        self._unsubs: list[CALLBACK_TYPE] = []
        self.automations = AutomationWatch(hass)
        # Set only when the user turned on live medal updates.
        self.live_medals: LiveMedals | None = None
        # Set only when the user added a DNS server.
        self.dns: DnsObserver | None = None
        # Set in beta versions; sends only what the user turned on.
        self.sharing: Sharing | None = None

    async def async_load_baseline(self) -> None:
        """Load the stored baselines."""
        await self.automations.async_load()
        if stored := await self._store.async_load():
            self.baseline = {
                "acknowledged": dict(stored.get("acknowledged", {})),
                "pending": dict(stored.get("pending", {})),
                "first_scan": stored.get("first_scan"),
                "relabelled": list(stored.get("relabelled", [])),
                "answers": dict(stored.get("answers", {})),
                "accepted": dict(stored.get("accepted", {})),
            }

    @callback
    def async_start_listeners(self) -> None:
        """Rescan (debounced) when integrations or entities change."""

        @callback
        def _changed(_event: Event) -> None:
            self.hass.async_create_task(self.async_request_refresh(), eager_start=True)

        for event_type in _RESCAN_EVENTS:
            self._unsubs.append(self.hass.bus.async_listen(event_type, _changed))
        self._unsubs.append(
            self.hass.bus.async_listen(
                EVENT_CALL_SERVICE, _changed, event_filter=_changes_automations
            )
        )

        @callback
        def _yaml_changed(event: Event) -> None:
            adapters.forget_yaml(self.hass)
            _changed(event)

        self._unsubs.append(
            self.hass.bus.async_listen(
                EVENT_CALL_SERVICE, _yaml_changed, event_filter=_changes_yaml
            )
        )

        @callback
        def _entry_changed(change: ConfigEntryChange, entry: ConfigEntry) -> None:
            # A helper's formula or an AI agent's instructions were edited.
            if change is ConfigEntryChange.UPDATED and (
                entry.domain == "template" or getattr(entry, "subentries", None)
            ):
                self.hass.async_create_task(
                    self.async_request_refresh(), eager_start=True
                )

        self._unsubs.append(
            async_dispatcher_connect(
                self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, _entry_changed
            )
        )

        try:
            from homeassistant.components.homeassistant.exposed_entities import (
                KNOWN_ASSISTANTS,
                async_listen_entity_updates,
            )

            for assistant in KNOWN_ASSISTANTS:
                self._unsubs.append(
                    async_listen_entity_updates(
                        self.hass,
                        assistant,
                        lambda: _changed(None),  # type: ignore[arg-type]
                    )
                )
        except (ImportError, KeyError, AttributeError) as err:
            _LOGGER.debug("Cannot listen for exposure changes: %s", err)

    @callback
    def async_stop_listeners(self) -> None:
        """Remove listeners."""
        while self._unsubs:
            self._unsubs.pop()()

    async def _async_update_data(self) -> Report:
        """Run a scan and compare it with the baseline."""
        report = await async_scan(
            self.hass,
            live_medals=self.live_medals.status if self.live_medals else None,
            dns=self.dns is not None,
            sharing=self.sharing.on if self.sharing else [],
            answers=self.baseline["answers"],
        )
        await self._async_compare(report)
        await self.automations.async_update(report)
        return report

    async def _async_compare(self, report: Report) -> None:
        baseline = self.baseline
        flows = report.flows
        if baseline["first_scan"] is None:
            # First run: everything already in place is the starting point.
            baseline["first_scan"] = dt_util.utcnow().isoformat()
            baseline["acknowledged"] = dict(flows)
            baseline["pending"] = {}
            baseline["relabelled"] = [
                name
                for name in _RELABELLED
                if _relabelled_flows(name, report) is not None
            ]
            await self._store.async_save(baseline)
            return

        for name in _RELABELLED:
            if name in baseline["relabelled"]:
                continue
            if (keys := _relabelled_flows(name, report)) is None:
                continue
            baseline["relabelled"].append(name)
            for key in keys:
                if key in flows and key not in baseline["pending"]:
                    baseline["acknowledged"][key] = flows[key]

        # Forget flows that have gone, so they alert again if they return.
        for store_key in ("acknowledged", "pending"):
            for key in list(baseline[store_key]):
                if key not in flows:
                    del baseline[store_key][key]

        new = {
            key: label
            for key, label in flows.items()
            if key not in baseline["acknowledged"] and key not in baseline["pending"]
        }
        if new:
            baseline["pending"].update(new)
            for key, label in new.items():
                self.hass.bus.async_fire(
                    EVENT_NEW_FLOW, {"flow": key, "description": label}
                )
            async_dispatcher_send(
                self.hass, SIGNAL_ACTIVITY, ACTIVITY_NEW_FLOW, list(new.values())
            )
            _LOGGER.info("New outbound data flows: %s", ", ".join(new.values()))

        self._async_update_issue()
        await self._store.async_save(baseline)

    @callback
    def _async_update_issue(self) -> None:
        pending = self.baseline["pending"]
        if not pending:
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_NEW_FLOWS)
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            ISSUE_NEW_FLOWS,
            is_fixable=True,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_NEW_FLOWS,
            translation_placeholders={
                "count": str(len(pending)),
                "flows": "\n".join(f"- {label}" for label in pending.values()),
            },
        )

    async def async_acknowledge(self) -> None:
        """Mark every pending flow as reviewed."""
        self.baseline["acknowledged"].update(self.baseline["pending"])
        self.baseline["pending"] = {}
        await self._store.async_save(self.baseline)
        self._async_update_issue()
        self.async_update_listeners()

    def _answerable(self, domain: str) -> IntegrationRecord | None:
        """The record, if only the user can say where it goes."""
        for record in self.data.integrations if self.data else ():
            if record.domain == domain and (
                record.connection == CONNECTION_UNKNOWN
                or record.evidence == EVIDENCE_TOLD
            ):
                return record
        return None

    async def async_answer(self, domain: str, choice: str) -> bool:
        """Record where the user says an integration goes, or forget it."""
        if (record := self._answerable(domain)) is None:
            return False
        if choice == ANSWER_CLEAR:
            self.baseline["answers"].pop(domain, None)
        else:
            setup = await adapters.yaml_setup(self.hass)
            self.baseline["answers"][domain] = {
                "choice": choice,
                "basis": answer_basis(record, setup),
            }
        # The user's own words are no news to them. The scan drops what isn't a flow.
        for kind in ("integration", "llm"):
            if (key := f"{kind}:{domain}") not in self.baseline["pending"]:
                self.baseline["acknowledged"].setdefault(key, record.name)
        await self._store.async_save(self.baseline)
        await self.async_refresh()
        return True

    async def async_accept_exposure(self, key: str, accepted: bool) -> bool:
        """Record that the user is fine with an exposure as it is now, or undo that."""
        facts = active_exposures(self.data).get(key) if self.data else None
        if facts is None:
            return False
        if accepted:
            self.baseline["accepted"][key] = sorted(facts)
        else:
            self.baseline["accepted"].pop(key, None)
        await self._store.async_save(self.baseline)
        return True

    def exposures(self) -> list[dict[str, Any]]:
        """The active exposures for the panel."""
        if self.data is None:
            return []
        return exposures_view(self.data, self.baseline["accepted"])

    async def async_addresses(self) -> dict[str, Any]:
        """Hosts in configuration.yaml, for the panel only. Never stored or shared."""
        setup = await adapters.yaml_setup(self.hass)
        if setup is None or self.data is None:
            return {}
        return {
            record.domain: [
                {"host": host, "home": home}
                for host, home in sorted(setup.hosts[record.domain].items())
            ]
            for record in self.data.integrations
            if record.yaml and record.domain in setup.hosts
        }

    def to_review(self) -> dict[str, int]:
        """How many alerts are still open, by kind."""
        counts = {
            "new_data_flows": len(self.baseline["pending"]),
            "automations": self.automations.open_alerts,
        }
        if self.dns is not None:
            counts["dns_lookups"] = self.dns.open_alerts
        return counts

    def connections(self) -> dict[str, str]:
        """Each integration's connection label, from the latest scan."""
        if self.data is None:
            return {}

        # What each says about itself. One we call local because of its address still
        # says cloud, so a lookup by it is no broken promise. Nor is one by an integration
        # that promised nothing: the user, or an address, said where it goes.
        def says(record: IntegrationRecord) -> str:
            if record.own_server:
                return CONNECTION_CLOUD
            if record.evidence == EVIDENCE_TOLD or (
                record.yaml and record.domain in ANYWHERE
            ):
                return CONNECTION_UNKNOWN
            return record.connection

        return {i.domain: says(i) for i in self.data.integrations}

    def baseline_view(self) -> dict[str, Any]:
        """Return the baseline for the panel."""
        return {
            "pending": self.baseline["pending"],
            "first_scan": self.baseline["first_scan"],
        }

    async def async_remove_store(self) -> None:
        """Delete stored data when the integration is removed."""
        await self.automations.async_remove()
        await self._store.async_remove()
