"""The readers against a real AdGuard Home and a real Pi-hole.

Skipped unless scripts/dns_lab.sh has started them. Run it before a release that
changes dns_source.py, and when either server has a new major version.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import os
import socket
import time
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.privacy_data_map.dns_source import (
    AdGuardSource,
    AuthError,
    CertificateError,
    HiddenClientsError,
    LogOffError,
    PiholeHiddenError,
    PiholeSource,
)

from .test_dns_servers import address_fixture, open_form, submit  # noqa: F401

ADGUARD = os.environ.get("PDM_REAL_ADGUARD", "")
PIHOLE = os.environ.get("PDM_REAL_PIHOLE", "")
PASSWORD = "lab-password"
OTHER = "127.0.0.77"

pytestmark = [
    pytest.mark.usefixtures("socket_enabled"),
    pytest.mark.skipif(not (ADGUARD and PIHOLE), reason="needs scripts/dns_lab.sh"),
]


async def wait_for_dns(port: int) -> None:
    """Pi-hole restarts its DNS service after some changes of setting."""
    # It can answer once more before it stops.
    await asyncio.sleep(3)
    for _attempt in range(30):
        try:
            look_up(port, OTHER, "ready.example")
        except OSError:
            await asyncio.sleep(1)
            continue
        return
    pytest.fail("the DNS server didn't come back")


def look_up(port: int, client: str, *names: str) -> None:
    """Ask for each name, as if from another address on this machine."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((client, 0))
        sock.settimeout(5)
        for name in names:
            question = b"".join(
                bytes([len(part)]) + part.encode() for part in name.split(".")
            )
            sock.sendto(
                b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00"
                + question
                + b"\x00\x00\x01\x00\x01",
                ("127.0.0.1", port),
            )
            sock.recv(4096)
    # Pi-hole's own API lags a second or so behind.
    time.sleep(3)


@pytest.fixture(name="client")
def client_fixture(request: pytest.FixtureRequest) -> str:
    """An address no earlier test used, so each starts with an empty log."""
    number = abs(hash((request.node.nodeid, dt_util.utcnow()))) % (250 * 250)
    return f"127.1.{number // 250}.{number % 250 + 1}"


async def set_adguard(**change: Any) -> None:
    """Change the query log's settings, as the owner."""
    config = {
        "enabled": True,
        "anonymize_client_ip": False,
        "interval": 7776000000,
        "ignored": [],
        **change,
    }
    async with (
        aiohttp.ClientSession(auth=aiohttp.BasicAuth("admin", PASSWORD)) as session,
        session.put(f"{ADGUARD}/control/querylog/config/update", json=config) as res,
    ):
        assert res.status == 200, await res.text()


async def pihole_admin(*requests: tuple[str, str, Any]) -> list[Any]:
    """Make requests as the owner, then sign out."""
    answers = []
    async with aiohttp.ClientSession() as session:
        async with session.post(
            f"{PIHOLE}/api/auth", json={"password": PASSWORD}
        ) as res:
            headers = {"X-FTL-SID": (await res.json())["session"]["sid"]}
        for method, path, body in requests:
            async with session.request(
                method, f"{PIHOLE}/api/{path}", json=body, headers=headers
            ) as res:
                assert res.status in (200, 204), await res.text()
                answers.append(await res.json() if res.status == 200 else None)
        async with session.delete(f"{PIHOLE}/api/auth", headers=headers):
            pass
    return answers


async def pihole_sessions() -> int:
    """Sessions open, not counting the one that asks."""
    ((found),) = await pihole_admin(("GET", "auth/sessions", None))
    return sum(s["valid"] and not s["current_session"] for s in found["sessions"])


def period(minutes: int = 10) -> tuple[datetime, datetime]:
    now = dt_util.utcnow()
    return now - timedelta(minutes=minutes), now + timedelta(seconds=1)


async def test_adguard(client: str) -> None:
    """Only this address, over many pages, from the log on disk and in memory."""
    names = [f"n{n}.many-example.com" for n in range(1300)]
    look_up(5301, client, "beekeeper.hivehome.com", "blocked-example.com", *names)
    look_up(5301, OTHER, "private.tv.example")
    async with AdGuardSource(ADGUARD, PASSWORD, [client], username="admin") as source:
        result = await source.async_read(*period())
        assert set(result.hosts) == {
            "beekeeper.hivehome.com",
            "blocked-example.com",
            *names,
        }
        assert not result.truncated
        blocked = [name for name, host in result.hosts.items() if host.blocked]
        assert blocked == ["blocked-example.com"]
        # Carrying on from a place kept on the way back finds the rest.
        marks = sorted(source._marks[client])
        assert marks
        until = marks[-1][0]
        start = period()[0]
        earlier = await source.async_read(start, until)
        expected = {n for n, h in result.hosts.items() if h.first < until}
        assert set(earlier.hosts) == expected
        assert expected
    async with AdGuardSource(ADGUARD, "wrong", [client], username="admin") as source:
        with pytest.raises(AuthError):
            await source.async_read(*period())


async def test_adguard_settings(client: str) -> None:
    """The log turned off, or addresses hidden, is noticed."""
    try:
        for change, error in (
            ({"enabled": False}, LogOffError),
            ({"anonymize_client_ip": True}, HiddenClientsError),
        ):
            await set_adguard(**change)
            async with AdGuardSource(
                ADGUARD, PASSWORD, [client], username="admin"
            ) as source:
                with pytest.raises(error):
                    await source.async_read(*period())
    finally:
        await set_adguard()


async def test_pihole(client: str) -> None:
    """Only this address, over many pages, with an app password."""
    app = (await pihole_admin(("GET", "auth/app", None)))[0]["app"]
    config = {"config": {"webserver": {"api": {"app_pwhash": app["hash"]}}}}
    await pihole_admin(("PATCH", "config", config))
    await wait_for_dns(5302)
    names = [f"n{n}.many-example.com" for n in range(2100)]
    look_up(5302, client, "beekeeper.hivehome.com", *names)
    look_up(5302, OTHER, "private.tv.example")
    for password in (app["password"], PASSWORD):
        async with PiholeSource(PIHOLE, password, [client]) as source:
            result = await source.async_read(*period())
            assert set(result.hosts) == {"beekeeper.hivehome.com", *names}
            assert not result.truncated
            assert await pihole_sessions() == 1
        assert await pihole_sessions() == 0
    # Older than memory: also asks the disk, and still gets everything.
    async with PiholeSource(PIHOLE, app["password"], [client]) as source:
        result = await source.async_read(*period(minutes=5 * 24 * 60))
        assert len(result.hosts) == 2101
    async with PiholeSource(PIHOLE, "wrong", [client]) as source:
        with pytest.raises(AuthError):
            await source.async_read(*period())


async def test_pihole_own_certificate(client: str) -> None:
    """Pi-hole makes its own certificate, which is refused until the user agrees."""
    await wait_for_dns(5302)
    look_up(5302, client, "beekeeper.hivehome.com")
    url = os.environ["PDM_REAL_PIHOLE_HTTPS"]
    async with PiholeSource(url, PASSWORD, [client]) as source:
        with pytest.raises(CertificateError):
            await source.async_read(*period())
    async with PiholeSource(url, PASSWORD, [client], verify_ssl=False) as source:
        assert (await source.async_read(*period())).hosts


async def test_pihole_privacy_level(client: str) -> None:
    """Any level that hides something is noticed."""
    try:
        for level in (1, 2, 3):
            body = {"config": {"misc": {"privacylevel": level}}}
            await pihole_admin(("PATCH", "config", body))
            await wait_for_dns(5302)
            async with PiholeSource(PIHOLE, PASSWORD, [client]) as source:
                with pytest.raises(PiholeHiddenError):
                    await source.async_read(*period())
            assert await pihole_sessions() == 0
    finally:
        body = {"config": {"misc": {"privacylevel": 0}}}
        await pihole_admin(("PATCH", "config", body))
        await wait_for_dns(5302)


@pytest.mark.parametrize(
    ("server", "url", "port", "sign_in"),
    [
        ("adguard", ADGUARD, 5301, {"username": "admin", "password": PASSWORD}),
        ("pihole", f"{PIHOLE}/admin/", 5302, {"password": PASSWORD}),
    ],
)
async def test_from_options_to_panel(  # noqa: PLR0917 - fixtures
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    client: str,
    server: str,
    url: str,
    port: int,
    sign_in: dict[str, str],
) -> None:
    """Set up on the options screen, then see who looked up what."""
    await wait_for_dns(port)
    look_up(port, client, "beekeeper.hivehome.com")
    result = await open_form(hass, loaded, server)
    form = {"url": url, "addresses": client, **sign_in}
    result = await submit(hass, result, {**form, "addresses": "127.3.3.3"})
    assert result["errors"] == {"base": "no_lookups"}
    result = await submit(hass, result, form)
    assert result["type"] is FlowResultType.CREATE_ENTRY

    observer = loaded.runtime_data.dns
    look_up(
        port,
        client,
        "beekeeper.hivehome.com",
        "version.home-assistant.io",
        "odd.unexplained-example.com",
    )
    look_up(port, OTHER, "private.tv-example.com")
    await observer.async_read()
    view = observer.view()
    assert view["status"]["error"] is None
    assert {r["domain"]: r["owners"] for r in view["rows"]} == {
        "hivehome.com": ["Hive"],
        "home-assistant.io": ["Home Assistant itself"],
        "unexplained-example.com": [],
    }
    if server == "pihole":
        assert await pihole_sessions() == 0
