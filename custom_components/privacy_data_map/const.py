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

# What automations and scripts send. See automation_scan.py and automations.py.
AUTOMATIONS_STORAGE_KEY: Final = f"{DOMAIN}.automations"
ISSUE_AUTOMATIONS: Final = "automation_sends"

# What the activity event entity reports. Sent inside Home Assistant only.
SIGNAL_ACTIVITY: Final = f"{DOMAIN}_activity"
ACTIVITY_NEW_FLOW: Final = "new_data_flow"
ACTIVITY_AUTOMATION: Final = "automation_sends"
# These two only while DNS lookups are on.
ACTIVITY_NEW_LOOKUP: Final = "new_lookup"
ACTIVITY_LOCAL_LOOKUP: Final = "local_looked_up_vendor"

SERVICE_RESCAN: Final = "rescan"

# Opt-in live medal updates (off by default): the integration's only internet
# call. See live_medals.py.
CONF_LIVE_MEDALS: Final = "live_medals"
# How often, in days. A signed file is ignored after 45, so never less often than 30.
CONF_LIVE_MEDALS_DAYS: Final = "live_medals_days"
LIVE_MEDALS_DAYS: Final = 1
LIVE_MEDALS_MAX_DAYS: Final = 30
DATA_LIVE_MEDALS: Final = f"{DOMAIN}_live_medals"
LIVE_MEDALS_URL: Final = "https://privacydatamap.org/api/live-medals"
# Ed25519 public key; the private key exists only as a Cloudflare Worker secret.
LIVE_MEDALS_PUBLIC_KEY: Final = "57iHZvtHtqegjDeus5F2DBFa5bQOE2tlg+yUwmshmuM="

# DNS community sharing (opt-in, off by default). See sharing.py.
CONF_SHARE_DNS: Final = "share_dns"
# Two separate choices before 0.2.0b21.
CONF_SHARE_OLD: Final = ("share_health", "share_answers")
SHARE_HEALTH_URL: Final = "https://privacydatamap.org/api/share/health"
SHARE_ANSWER_URL: Final = "https://privacydatamap.org/api/share/answer"
SHARE_NAME_URL: Final = "https://privacydatamap.org/api/share/name"
# Links for the user's browser, never opened here: the privacy notice, and the code of
# the version they run.
SHARE_SITE: Final = "privacydatamap.org"
KB_LINK: Final = "https://privacydatamap.org/kb/"
LIVE_MEDALS_PRIVACY_LINK: Final = "https://privacydatamap.org/privacy/#live-medals"
SHARE_PRIVACY_LINK: Final = "https://privacydatamap.org/privacy/#sharing"
SHARE_CODE_LINK: Final = (
    "https://github.com/molehome/ha-privacy-data-map/blob/v{version}"
    "/custom_components/privacy_data_map/sharing.py"
)

# Opt-in DNS observation (off by default): reads Home Assistant's own lookups from
# the user's DNS server on the local network. See dns_source.py and observation.py.
CONF_DNS: Final = "dns"
# Which kind of server; TelltaleDNS if missing, as in betas before 0.2.0b4.
CONF_DNS_SERVER: Final = "server"
CONF_DNS_URL: Final = "url"
CONF_DNS_TOKEN: Final = "token"
CONF_DNS_USERNAME: Final = "username"
CONF_DNS_PASSWORD: Final = "password"
# Where the token or password is kept, and the user name: the entry's data, never
# its options. Home Assistant hands options to connected tools (such as an MCP
# server) as they are.
DATA_DNS_TOKEN: Final = "dns_token"
DATA_DNS_USERNAME: Final = "dns_username"
CONF_DNS_ADDRESSES: Final = "addresses"
CONF_DNS_VERIFY_SSL: Final = "verify_ssl"
CONF_DNS_HISTORY: Final = "learn_from_history"
# Home Assistant's addresses when the user set this up, to notice a change.
CONF_DNS_DETECTED: Final = "detected"
DNS_STORAGE_KEY: Final = f"{DOMAIN}.dns"
DNS_READ_INTERVAL: Final = timedelta(minutes=15)
DNS_LEARNING_DAYS: Final = 14
ISSUE_DNS_ADDRESS: Final = "dns_address_changed"
ISSUE_DNS_LOCAL: Final = "dns_says_local"
ISSUE_DNS_NEW: Final = "dns_new_lookups"

# Connection labels derived from the manifest iot_class.
CONNECTION_CLOUD: Final = "cloud"
CONNECTION_LOCAL: Final = "local"
# Manifest iot_class "calculated": works only inside Home Assistant.
CONNECTION_INTERNAL: Final = "internal"
CONNECTION_UNKNOWN: Final = "unknown"

# How each connection is known.
# declared: the integration's own manifest says how it connects.
# setup: your configuration changes that answer (cloud API chosen, sharing on).
# observed: Home Assistant looked up a host this cloud integration is known to use
# (only while DNS lookups are on).
EVIDENCE_DECLARED: Final = "declared"
EVIDENCE_SETUP: Final = "setup"
EVIDENCE_OBSERVED: Final = "observed"
# likely: addresses in its setup or code point there, and nothing proves it.
EVIDENCE_LIKELY: Final = "likely"
# told: the user said where it goes, because nothing else could tell.
EVIDENCE_TOLD: Final = "told"
EVIDENCE_UNKNOWN: Final = "unknown"

# What the user can say about an integration whose connection is unknown.
ANSWER_HOME: Final = "home"
ANSWER_INTERNET: Final = "internet"
ANSWER_CLEAR: Final = "clear"
