"""Integrations that declare a cloud but are often pointed at your own server.

Uptime Kuma's manifest says `cloud_polling`, yet most people run it at home. For the
integrations below, the address in the setup decides. Nothing is looked up: an address
counts as home only if it can't be anywhere else.

A list, not a rule for every integration. Others keep a local address beside a real
cloud (Telegram's webhook), or a short code where a host is expected (Dexcom's region).
Calling a cloud local is the worse mistake. Mail servers are left out because they pass
messages on.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
import ipaddress
from typing import Any, Final
from urllib.parse import urlsplit

from homeassistant.config_entries import ConfigEntry

# Integration: where its setup keeps the address.
ADDRESS_KEY: Final[dict[str, str]] = {
    "aws_s3": "endpoint_url",
    "caldav": "url",
    "cert_expiry": "host",
    "extended_openai_conversation": "base_url",
    "feedreader": "url",
    "geo_json_events": "url",
    "ghost": "api_url",
    "habitica": "url",
    "imap": "server",
    "litellm": "url",
    "nextcloud": "url",
    "nightscout": "url",
    "ntfy": "url",
    "remote_calendar": "url",
    "thethingsnetwork": "host",
    "uptime_kuma": "url",
    "webdav": "url",
}

HOME_NOTE: Final = "Set up with a server on your own network"
CHOSEN_NOTE: Final = (
    "Goes to the server you set it up with. If that is your own, no company gets it"
)
SOME_NOTE: Final = (
    "Some of its servers are on your own network, but at least one isn't, or has a "
    "public address"
)
UNSURE_NOTE: Final = (
    "It calls itself a cloud integration, but is set up with an address on your own "
    "network, so it may stay in your home"
)

# Reserved for use at home, or never handed out on the internet.
_HOME_SUFFIXES: Final = (
    ".home",
    ".home.arpa",
    ".internal",
    ".lan",
    ".local",
    ".localdomain",
    ".localhost",
)


def host_of(address: Any) -> str | None:
    """The host in a URL, or in a bare `host:port`."""
    if not isinstance(address, str) or not (text := address.strip()):
        return None
    try:
        return urlsplit(text if "://" in text else f"//{text}").hostname
    except ValueError:
        return None


def is_home_address(address: Any, *, short_names: bool = True) -> bool:
    """Whether an address can only be on the user's own network.

    A name with no dot (`uptime-kuma`) can't be on the internet. Shared address space
    (100.64.0.0/10) stays out: a provider or a VPN company may be behind it.
    """
    host = (host_of(address) or "").rstrip(".").lower()
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        if "." not in host:
            return short_names
        return host.endswith(_HOME_SUFFIXES)
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return not ip.is_unspecified and (
        ip.is_loopback
        or ip.is_link_local
        or any(ip in net for net in _PRIVATE[ip.version])
    )


_PRIVATE: Final = {
    4: [
        ipaddress.ip_network(net)
        for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    ],
    6: [ipaddress.ip_network("fc00::/7")],
}


def _settings(entry: ConfigEntry) -> Mapping[str, Any]:
    return {**entry.data, **entry.options}


def judge(
    domain: str, entries: Iterable[ConfigEntry], *, known_vendor: bool
) -> tuple[bool, str | None]:
    """For a cloud-declared integration: does it stay home, and a note for the user."""
    settings = [_settings(e) for e in entries if e.disabled_by is None]
    if not settings:
        return False, None
    if key := ADDRESS_KEY.get(domain):
        addresses = [data[key] for data in settings if data.get(key)]
        home = [is_home_address(address) for address in addresses]
        if home and len(home) == len(settings) and all(home):
            return True, HOME_NOTE
        if any(home):
            return False, SOME_NOTE
        return False, CHOSEN_NOTE if addresses else None
    if known_vendor:
        return False, None
    # Not one we have checked: say what we see, and leave it as a cloud.
    unsure = all(
        any(
            is_home_address(data.get(key), short_names=False)
            for key in ("url", "host", "base_url")
        )
        for data in settings
    )
    return False, UNSURE_NOTE if unsure else None
