"""Constants for Privacy Data Map."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "privacy_data_map"
NAME: Final = "Privacy Data Map"

STORAGE_KEY: Final = f"{DOMAIN}.baseline"
STORAGE_VERSION: Final = 1

SCAN_INTERVAL: Final = timedelta(hours=6)
RESCAN_DEBOUNCE_SECONDS: Final = 30

PANEL_URL_PATH: Final = "privacy-data-map"
PANEL_COMPONENT: Final = "privacy-data-map-panel"
PANEL_STATIC_URL: Final = "/privacy_data_map_static"
PANEL_TITLE: Final = "Privacy"
PANEL_ICON: Final = "mdi:shield-home-outline"

EVENT_NEW_FLOW: Final = f"{DOMAIN}_new_flow"
ISSUE_NEW_FLOWS: Final = "new_data_flows"

SERVICE_RESCAN: Final = "rescan"

# Opt-in live medal updates (off by default): the integration's only network
# call. See live_medals.py.
CONF_LIVE_MEDALS: Final = "live_medals"
DATA_LIVE_MEDALS: Final = f"{DOMAIN}_live_medals"
LIVE_MEDALS_URL: Final = "https://privacydatamap.org/api/live-medals"
# Ed25519 public key; the private key exists only as a Cloudflare Worker secret.
LIVE_MEDALS_PUBLIC_KEY: Final = "57iHZvtHtqegjDeus5F2DBFa5bQOE2tlg+yUwmshmuM="

# Connection labels derived from the manifest iot_class.
CONNECTION_CLOUD: Final = "cloud"
CONNECTION_LOCAL: Final = "local"
# Manifest iot_class "calculated": works only inside Home Assistant.
CONNECTION_INTERNAL: Final = "internal"
CONNECTION_UNKNOWN: Final = "unknown"

# How each connection is known.
# declared: the integration's own manifest says how it connects.
# setup: your configuration changes that answer (cloud API chosen, sharing on).
# observed: reserved for traffic actually seen in DNS logs (Phase 3).
EVIDENCE_DECLARED: Final = "declared"
EVIDENCE_SETUP: Final = "setup"
EVIDENCE_OBSERVED: Final = "observed"
EVIDENCE_UNKNOWN: Final = "unknown"
