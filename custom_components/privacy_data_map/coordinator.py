"""Coordinator: runs scans, keeps the baseline and raises change alerts."""

from __future__ import annotations

import logging
from typing import Any, TypedDict

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    ACTIVITY_NEW_FLOW,
    DOMAIN,
    EVENT_NEW_FLOW,
    ISSUE_NEW_FLOWS,
    RESCAN_DEBOUNCE_SECONDS,
    SCAN_INTERVAL,
    SIGNAL_ACTIVITY,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from .live_medals import LiveMedals
from .observation import DnsObserver
from .scanner import Report, async_scan
from .sharing import Sharing

_LOGGER = logging.getLogger(__name__)

# Home Assistant events after which the picture may have changed.
_RESCAN_EVENTS = (
    "component_loaded",
    "entity_registry_updated",
)


class Baseline(TypedDict):
    """What is stored on disk: flow keys and labels only, no personal data."""

    acknowledged: dict[str, str]
    pending: dict[str, str]
    first_scan: str | None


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
        }
        self._unsubs: list[CALLBACK_TYPE] = []
        # Set only when the user turned on live medal updates.
        self.live_medals: LiveMedals | None = None
        # Set only when the user added a DNS server.
        self.dns: DnsObserver | None = None
        # Set in beta versions; sends only what the user turned on.
        self.sharing: Sharing | None = None

    async def async_load_baseline(self) -> None:
        """Load the stored baseline."""
        if stored := await self._store.async_load():
            self.baseline = {
                "acknowledged": dict(stored.get("acknowledged", {})),
                "pending": dict(stored.get("pending", {})),
                "first_scan": stored.get("first_scan"),
            }

    @callback
    def async_start_listeners(self) -> None:
        """Rescan (debounced) when integrations or entities change."""

        @callback
        def _changed(_event: Event) -> None:
            self.hass.async_create_task(self.async_request_refresh(), eager_start=True)

        for event_type in _RESCAN_EVENTS:
            self._unsubs.append(self.hass.bus.async_listen(event_type, _changed))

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
        )
        await self._async_compare(report.flows)
        return report

    async def _async_compare(self, flows: dict[str, str]) -> None:
        baseline = self.baseline
        if baseline["first_scan"] is None:
            # First run: everything already in place is the starting point.
            baseline["first_scan"] = dt_util.utcnow().isoformat()
            baseline["acknowledged"] = dict(flows)
            baseline["pending"] = {}
            await self._store.async_save(baseline)
            return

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

    def to_review(self) -> dict[str, int]:
        """How many alerts are still open, by kind."""
        counts = {"new_data_flows": len(self.baseline["pending"])}
        if self.dns is not None:
            counts["dns_lookups"] = self.dns.open_alerts
        return counts

    def connections(self) -> dict[str, str]:
        """Each integration's connection label, from the latest scan."""
        if self.data is None:
            return {}
        return {i.domain: i.connection for i in self.data.integrations}

    def baseline_view(self) -> dict[str, Any]:
        """Return the baseline for the panel."""
        return {
            "pending": self.baseline["pending"],
            "first_scan": self.baseline["first_scan"],
        }

    async def async_remove_store(self) -> None:
        """Delete stored data when the integration is removed."""
        await self._store.async_remove()
