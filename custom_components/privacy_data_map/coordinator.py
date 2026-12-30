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
    SERVICE_RELOAD,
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
    CONF_LIVE_MEDALS,
    CONF_LIVE_MEDALS_DAYS,
    CONF_SHARE_DNS,
    CONNECTION_CLOUD,
    CONNECTION_UNKNOWN,
    DOMAIN,
    EVENT_NEW_FLOW,
    EVIDENCE_DECLARED,
    EVIDENCE_LIKELY,
    EVIDENCE_TOLD,
    EVIDENCE_UNKNOWN,
    ISSUE_NEW_FLOWS,
    LIVE_MEDALS_DAYS,
    RESCAN_DEBOUNCE_SECONDS,
    SCAN_INTERVAL,
    SIGNAL_ACTIVITY,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from .exposures import active_exposures, exposures_view
from .live_medals import LiveMedals, async_remove_medals_store
from .observation import DnsObserver
from .scanner import IntegrationRecord, Report, async_scan, home_salt
from .sharing import Sharing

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
# Corrections of ours that turn something already in the home into a flow. Nothing
# changed there, so the first scan with one adds it to the baseline without an alert.
_RELABELLED = (
    "mobile_app_push",
    "yaml_integrations",
    "incoming_tools",
    "addresses",
)


def _relabelled_flows(name: str, report: Report) -> list[str] | None:
    """The flows one correction added, or None if it can't be told yet."""
    if name == "mobile_app_push":
        return ["integration:mobile_app"]
    if name == "yaml_integrations":
        if not report.yaml_read:
            return None
        return [f"integration:{i.domain}" for i in report.integrations if i.yaml]
    if name == "addresses":
        if not report.yaml_read:
            return None
        return [f"integration:{domain}" for domain in report.found]
    return [key for key in report.flows if key.startswith("incoming:")]


def _without_accounts[T](stored: dict[str, T], salt: str) -> dict[str, T]:
    """Replace backup ids stored by 0.1.0, which can hold an email address."""
    kind = "backup:"
    return {
        f"{kind}{adapters.backup_key(key.removeprefix(kind), salt)}"
        if key.startswith(kind) and adapters.is_raw_backup_id(key.removeprefix(kind))
        else key: value
        for key, value in stored.items()
    }


@callback
def _changes_automations(data: Any) -> bool:
    return (data.get(ATTR_DOMAIN), data.get(ATTR_SERVICE)) in _RESCAN_ACTIONS


@callback
def _changes_yaml(data: Any) -> bool:
    """Whatever is reloaded, configuration.yaml may say something new about it."""
    return data.get(ATTR_SERVICE) in (SERVICE_RELOAD, "reload_all")


class Answer(TypedDict):
    """Where the user said an integration goes."""

    choice: str
    # Fingerprints of its addresses and commands then. See addresses.py.
    basis: list[str]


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
    # Integrations on the "still need a review" card when the user closed it.
    reviews_closed: list[str]
    # The same fingerprints for each integration we read, to tell a change in the home
    # from us getting better at reading it.
    setups: dict[str, list[str]]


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
        self._store: Store[Baseline] = Store(
            hass, STORAGE_VERSION, STORAGE_KEY, private=True
        )
        self.baseline: Baseline = {
            "acknowledged": {},
            "pending": {},
            "first_scan": None,
            "relabelled": [],
            "answers": {},
            "accepted": {},
            "reviews_closed": [],
            "setups": {},
        }
        self._unsubs: list[CALLBACK_TYPE] = []
        self.automations = AutomationWatch(hass)
        # Set only when the user turned on live medal updates.
        self.live_medals: LiveMedals | None = None
        # Set only when the user added a DNS server.
        self.dns: DnsObserver | None = None
        # Sends only what the user turned on.
        self.sharing: Sharing | None = None

    async def async_load_baseline(self) -> None:
        """Load the stored baselines."""
        await self.automations.async_load()
        if stored := await self._store.async_load():
            salt = home_salt(self.hass)
            self.baseline = {
                "acknowledged": _without_accounts(stored.get("acknowledged", {}), salt),
                "pending": _without_accounts(stored.get("pending", {}), salt),
                "first_scan": stored.get("first_scan"),
                "relabelled": list(stored.get("relabelled", [])),
                # 0.2.0b16 kept one fingerprint of another kind: ask those again.
                "answers": {
                    domain: answer
                    for domain, answer in stored.get("answers", {}).items()
                    if isinstance(answer["basis"], list)
                },
                "accepted": _without_accounts(stored.get("accepted", {}), salt),
                "reviews_closed": list(stored.get("reviews_closed", [])),
                "setups": dict(stored.get("setups", {})),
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
            sharing=bool(self.sharing and self.sharing.on),
            answers=self.baseline["answers"],
            seen=self.dns.probable_owners() if self.dns else (),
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
            self._keep_setups(report)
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

        self._accept_corrections(report)
        self._keep_setups(report)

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

        # The words may have changed since: 0.1.0 put account names in some.
        for stored in (baseline["acknowledged"], baseline["pending"]):
            stored.update({key: flows[key] for key in stored})
        self._async_update_issue()
        await self._store.async_save(baseline)

    @callback
    def _accept_corrections(self, report: Report) -> None:
        """We found out more about one that hasn't changed: no news about the home."""
        baseline = self.baseline
        # Nothing to compare with until configuration.yaml has been read once.
        first = "addresses" not in baseline["relabelled"]
        for domain, found in report.found.items():
            key = f"integration:{domain}"
            if key not in report.flows or key in baseline["pending"]:
                continue
            known = baseline["setups"].get(domain)
            if first or (known is not None and found.facts <= set(known)):
                baseline["acknowledged"].setdefault(key, report.flows[key])

    @callback
    def _keep_setups(self, report: Report) -> None:
        setups = {domain: sorted(f.facts) for domain, f in report.found.items()}
        if not report.yaml_read:
            # Those set up in YAML are missing for now, not gone.
            setups = {**self.baseline["setups"], **setups}
        self.baseline["setups"] = setups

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
        """The record, if the user may know better than we do."""
        for record in self.data.integrations if self.data else ():
            if record.domain == domain and record.evidence in (
                EVIDENCE_LIKELY,
                EVIDENCE_TOLD,
                EVIDENCE_UNKNOWN,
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
            found = self.data.found.get(domain)
            self.baseline["answers"][domain] = {
                "choice": choice,
                "basis": sorted(found.facts) if found else [],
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

    async def async_share(self, on: bool) -> bool:
        """Turn sharing on or off: the same option as under Configure."""
        if self.sharing is None or self.dns is None:
            return False
        options = {**self.config_entry.options, CONF_SHARE_DNS: on}
        self.hass.config_entries.async_update_entry(self.config_entry, options=options)
        await self.sharing.async_agree(on)
        # It is in the user's own record of processing while on.
        await self.async_refresh()
        return True

    def medal_days(self) -> int:
        """How many days between medal downloads."""
        return int(
            self.config_entry.options.get(CONF_LIVE_MEDALS_DAYS, LIVE_MEDALS_DAYS)
        )

    @callback
    def async_create_live_medals(self) -> LiveMedals:
        """Prepare the medal download. Nothing is fetched until it starts."""
        self.live_medals = LiveMedals(
            self.hass,
            lambda: self.hass.async_create_task(self.async_request_refresh()),
            self.medal_days(),
        )
        return self.live_medals

    @callback
    def async_stop_live_medals(self) -> None:
        """Stop the medal download, if it is on; the bundled medals apply again."""
        if self.live_medals is not None:
            self.live_medals.async_stop()
            self.live_medals = None

    async def async_set_live_medals(self, on: bool, days: int | None = None) -> None:
        """Turn the medal download on or off, or change how often.

        The same options as under Configure.
        """
        options = {**self.config_entry.options, CONF_LIVE_MEDALS: on}
        if days is not None:
            options[CONF_LIVE_MEDALS_DAYS] = days
        self.hass.config_entries.async_update_entry(self.config_entry, options=options)
        if not on:
            self.async_stop_live_medals()
            await async_remove_medals_store(self.hass)
        elif self.live_medals is None:
            self.async_create_live_medals().async_start()
        elif self.live_medals.days != self.medal_days():
            await self.live_medals.async_set_days(self.medal_days())
        # It is in the user's own record of processing while on.
        await self.async_refresh()

    def exposures(self) -> list[dict[str, Any]]:
        """The active exposures for the panel."""
        if self.data is None:
            return []
        return exposures_view(self.data, self.baseline["accepted"])

    def needs_review(self) -> list[dict[str, Any]]:
        """Integrations here that send data out, whose entry no person has reviewed.

        From the medals already on this system: nothing is looked up. Empty once the
        user closed it, until there is one that wasn't on the list then.
        """
        rows = [
            {
                "domain": record.domain,
                "name": record.name,
                "url": record.kb["review_url"],
                "entities": record.entity_count,
            }
            for record in (self.data.integrations if self.data else ())
            if record.kb
            and record.connection == CONNECTION_CLOUD
            and record.leaves_home is not False
            and record.kb["medal"] in {"none", "bronze"}
            and record.kb["review_url"]
        ]
        if {row["domain"] for row in rows} <= set(self.baseline["reviews_closed"]):
            return []
        return sorted(rows, key=lambda r: (-r["entities"], r["name"].lower()))

    async def async_close_needs_review(self) -> None:
        """Hide the card for the integrations on it now."""
        closed = {row["domain"] for row in self.needs_review()}
        self.baseline["reviews_closed"] = sorted(
            closed | set(self.baseline["reviews_closed"])
        )
        await self._store.async_save(self.baseline)

    def addresses(self) -> dict[str, list[dict[str, str]]]:
        """Hosts found in setups and code, for the panel only. Never stored or shared.

        Only where they decide something, or were written by the user in YAML.
        """
        shown: dict[str, list[dict[str, str]]] = {}
        for record in self.data.integrations if self.data else ():
            if (found := self.data.found.get(record.domain)) is None:
                continue
            if record.evidence == EVIDENCE_DECLARED and not record.yaml:
                continue
            rows = [{"host": h, "where": w} for h, w in sorted(found.hosts.items())]
            rows += [
                {"host": host, "where": "code"}
                for host in sorted(found.code - found.hosts.keys())
            ]
            if rows:
                shown[record.domain] = rows
        return shown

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
            if record.evidence in (EVIDENCE_LIKELY, EVIDENCE_TOLD):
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
