"""Cloud-declared integrations pointed at the user's own server (issue #5)."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    mock_integration,
)

from custom_components.privacy_data_map.observation import STEP_MATCHED, _says_local
from custom_components.privacy_data_map.scanner import async_scan
from custom_components.privacy_data_map.self_hosted import (
    CHOSEN_NOTE,
    HOME_NOTE,
    SOME_NOTE,
    UNSURE_NOTE,
    is_home_address,
)


@pytest.mark.parametrize(
    "address",
    [
        "http://192.168.1.20:3001",
        "https://10.1.2.3/path",
        "172.31.0.9:8080",
        "http://[fd00::12]:3001",
        "http://[fe80::1%25eth0]/",
        "[::ffff:192.168.1.2]:80",
        "127.0.0.1",
        "http://localhost:3001",
        "http://uptime-kuma:3001",
        "a0d7b954-uptime-kuma",
        "https://kuma.local",
        "https://KUMA.Home.Arpa.",
        "kuma.internal",
        "http://kuma.lan:3001",
    ],
)
def test_home_addresses(address) -> None:
    """These can't be anywhere else."""
    assert is_home_address(address)


@pytest.mark.parametrize(
    "address",
    [
        "https://status.example.org",
        "http://8.8.8.8",
        "http://172.32.0.1",
        "http://100.100.1.1",  # Shared: a provider or VPN.
        "http://0.0.0.0",
        "http://[2001:db8::1]",
        "https://local.example.org",
        "https://notlocal",  # A short name, but not allowed below.
        "https://user:pw@evil.org/192.168.1.1",
        "http://192.168.1.1.example.org",
        "",
        None,
        5,
        "http://[broken",
    ],
)
def test_other_addresses(address) -> None:
    """Anything that could be on the internet stays a cloud."""
    assert not is_home_address(address, short_names=False)


async def _record(hass: HomeAssistant, domain: str):
    report = await async_scan(hass)
    return report, next(i for i in report.integrations if i.domain == domain)


async def test_the_reported_case(hass: HomeAssistant, home) -> None:
    """Uptime Kuma at home is local and raises no flow."""
    MockConfigEntry(
        domain="uptime_kuma", data={"url": "http://192.168.1.20:3001"}
    ).add_to_hass(hass)
    report, record = await _record(hass, "uptime_kuma")
    assert record.iot_class == "cloud_polling"
    assert (record.connection, record.leaves_home) == ("local", False)
    assert (record.note, record.evidence) == (HOME_NOTE, "setup")
    assert "integration:uptime_kuma" not in report.flows
    assert "uptime_kuma" not in {i.domain for i in report.cloud_integrations}


async def test_public_or_mixed_stays_cloud(hass: HomeAssistant, home) -> None:
    """One server elsewhere is enough. A disabled one doesn't count."""
    away = MockConfigEntry(
        domain="uptime_kuma", data={"url": "https://status.example.org"}
    )
    away.add_to_hass(hass)
    _, record = await _record(hass, "uptime_kuma")
    assert (record.connection, record.note) == ("cloud", CHOSEN_NOTE)

    MockConfigEntry(domain="uptime_kuma", data={"url": "http://kuma"}).add_to_hass(hass)
    _, record = await _record(hass, "uptime_kuma")
    assert (record.connection, record.note) == ("cloud", SOME_NOTE)

    await hass.config_entries.async_set_disabled_by(
        away.entry_id, ConfigEntryDisabler.USER
    )
    _, record = await _record(hass, "uptime_kuma")
    assert record.connection == "local"


@pytest.mark.parametrize(
    ("domain", "data"),
    [
        ("telegram_bot", {"url": "http://192.168.1.5:8123"}),
        ("smtp", {"server": "192.168.1.9"}),
        ("dexcom", {"server": "us"}),
        ("namecheapdns", {"host": "www"}),
    ],
)
async def test_real_clouds_are_not_fooled(
    hass: HomeAssistant, home, domain, data
) -> None:
    """A local address or short word beside a real cloud changes nothing."""
    MockConfigEntry(domain=domain, data=data).add_to_hass(hass)
    _, record = await _record(hass, domain)
    assert record.connection == "cloud"
    assert record.note is None


async def test_unchecked_one_is_flagged(hass: HomeAssistant, home) -> None:
    """Not on our list: still a cloud, with what we saw."""
    mock_integration(
        hass,
        MockModule("somebodys_own", partial_manifest={"iot_class": "cloud_polling"}),
        built_in=False,
    )
    MockConfigEntry(domain="somebodys_own", data={"host": "192.168.1.7"}).add_to_hass(
        hass
    )
    _, record = await _record(hass, "somebodys_own")
    assert (record.connection, record.note) == ("cloud", UNSURE_NOTE)


async def test_no_broken_promise(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    """DNS lookups: we call it local, it never did, so a lookup raises no alert."""
    MockConfigEntry(
        domain="uptime_kuma", data={"url": "http://192.168.1.20:3001"}
    ).add_to_hass(hass)
    await loaded.runtime_data.async_refresh()
    connections = loaded.runtime_data.connections()
    assert connections["uptime_kuma"] == "cloud"
    assert connections["zha"] == "local"
    row = {"step": STEP_MATCHED, "owners": ["uptime_kuma"], "optional": False}
    assert not _says_local(row, connections)
    # The same lookup by one that does say it is local still counts.
    assert _says_local({**row, "owners": ["zha"]}, connections)


async def test_moving_it_out_alerts(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """Pointed at a server elsewhere later: that is new data leaving."""
    entry = MockConfigEntry(domain="uptime_kuma", data={"url": "http://kuma.lan"})
    entry.add_to_hass(hass)
    await loaded.runtime_data.async_refresh()
    assert loaded.runtime_data.baseline["pending"] == {}
    hass.config_entries.async_update_entry(entry, data={"url": "https://x.example.org"})
    await loaded.runtime_data.async_refresh()
    assert "integration:uptime_kuma" in loaded.runtime_data.baseline["pending"]


async def test_model_at_home_is_no_flow(hass: HomeAssistant, home) -> None:
    """The same mistake for AI: a local model isn't data leaving home."""
    for domain in ("ollama", "anthropic"):
        entry = MockConfigEntry(domain=domain)
        entry.add_to_hass(hass)
        er.async_get(hass).async_get_or_create(
            "conversation", domain, "x", config_entry=entry
        )
    flows = (await async_scan(hass)).flows
    assert "llm:anthropic" in flows
    assert "llm:ollama" not in flows
