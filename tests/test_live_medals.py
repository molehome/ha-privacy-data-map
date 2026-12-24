"""Opt-in live medal updates: off by default, honest when on."""

from __future__ import annotations

import base64
from datetime import timedelta
import json
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.privacy_data_map import kb as kb_module
from custom_components.privacy_data_map.const import (
    CONF_LIVE_MEDALS,
    DATA_LIVE_MEDALS,
    DOMAIN,
    LIVE_MEDALS_URL,
)
from custom_components.privacy_data_map.live_medals import SignatureError, verify
from custom_components.privacy_data_map.scanner import LIVE_MEDALS_NOTE

KEY = Ed25519PrivateKey.generate()
PUB = base64.b64encode(
    KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
).decode()


def signed(payload: dict, key: Ed25519PrivateKey = KEY) -> bytes:
    raw = json.dumps(payload).encode()
    return json.dumps(
        {
            "v": 1,
            "payload": base64.b64encode(raw).decode(),
            "sig": base64.b64encode(key.sign(raw)).decode(),
        }
    ).encode()


def payload(medal: str = "gold", age: timedelta = timedelta()) -> dict:
    return {
        "as_of": (dt_util.utcnow() - age).isoformat(),
        "entries": {"hive": {"medal": medal}, "evil": {"medal": "<script>"}},
    }


def test_verify_accepts_signed_file() -> None:
    data = verify(signed(payload()), PUB)
    assert data["entries"] == {"hive": {"medal": "gold"}}


def test_verify_rejects_other_key() -> None:
    with pytest.raises(SignatureError):
        verify(signed(payload(), Ed25519PrivateKey.generate()), PUB)


def test_verify_rejects_tampering() -> None:
    envelope = json.loads(signed(payload()))
    envelope["payload"] = base64.b64encode(
        json.dumps(payload("bronze")).encode()
    ).decode()
    with pytest.raises(SignatureError):
        verify(json.dumps(envelope).encode(), PUB)


@pytest.mark.parametrize("body", [b"", b"{}", b"not json", b'{"payload":1,"sig":2}'])
def test_verify_rejects_garbage(body: bytes) -> None:
    with pytest.raises(ValueError):
        verify(body, PUB)


def test_verify_rejects_stale_file() -> None:
    with pytest.raises(ValueError):
        verify(signed(payload(age=timedelta(days=60))), PUB)


def test_effective_medal_prefers_newer_live() -> None:
    entry = {"domain": "hive", "_medal": {"medal": "bronze", "as_of": "2026-12-20"}}
    assert kb_module.effective_medal(entry) == ("bronze", "2026-12-20", "release")
    live = {
        "as_of": "2026-12-21T03:00:00+00:00",
        "entries": {"hive": {"medal": "gold"}},
    }
    assert kb_module.effective_medal(entry, live) == ("gold", "2026-12-21", "live")
    old = {"as_of": "2026-12-01T03:00:00+00:00", "entries": {}}
    assert kb_module.effective_medal(entry, old)[2] == "release"


async def test_options_flow_defaults_off(hass: HomeAssistant, loaded) -> None:
    """The option starts off and can be turned on."""
    result = await hass.config_entries.options.async_init(loaded.entry_id)
    if result["type"] is FlowResultType.MENU:  # beta versions offer more
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "medals"}
        )
    assert result["type"] is FlowResultType.FORM
    schema_default = next(
        k.default() for k in result["data_schema"].schema if k == CONF_LIVE_MEDALS
    )
    assert schema_default is False
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_LIVE_MEDALS: True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded.options == {CONF_LIVE_MEDALS: True}
    # Saving reloads the integration; let that finish, then stop its timers.
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(loaded.entry_id)


async def test_off_by_default_makes_no_request(
    hass: HomeAssistant, home, aioclient_mock: AiohttpClientMocker
) -> None:
    """With the option off, nothing is ever fetched, even after days."""
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    for days in range(1, 4):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(days=days))
        await hass.async_block_till_done()
    assert aioclient_mock.call_count == 0
    assert entry.runtime_data.live_medals is None
    report = entry.runtime_data.data
    assert report.live_medals is None
    assert DOMAIN not in {i.domain for i in report.integrations}


async def test_on_fetches_bare_request_and_lists_itself(
    hass: HomeAssistant, home, aioclient_mock: AiohttpClientMocker
) -> None:
    """When on: one bare GET, medals applied, and the flow shown in the map."""
    aioclient_mock.get(LIVE_MEDALS_URL, content=signed(payload("gold")))
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, options={CONF_LIVE_MEDALS: True})
    entry.add_to_hass(hass)
    with patch(
        "custom_components.privacy_data_map.live_medals.LIVE_MEDALS_PUBLIC_KEY", PUB
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=11))
        await hass.async_block_till_done()
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=12))
        await hass.async_block_till_done()

    assert aioclient_mock.call_count >= 1
    method, url, data, headers = aioclient_mock.mock_calls[0][:4]
    assert method == "GET"
    assert str(url) == LIVE_MEDALS_URL
    assert url.query_string == ""
    assert data is None
    assert headers["User-Agent"] == "privacy-data-map"
    assert set(headers) <= {"Accept", "User-Agent", "If-None-Match"}

    assert hass.data[DATA_LIVE_MEDALS]["entries"]["hive"] == {"medal": "gold"}
    report = entry.runtime_data.data
    assert report.live_medals["last_result"] == "updated"
    own = next(i for i in report.integrations if i.domain == DOMAIN)
    assert own.connection == "cloud"
    assert own.leaves_home is True
    assert own.note == LIVE_MEDALS_NOTE
    assert f"integration:{DOMAIN}" in report.flows
    hive = next(i for i in report.integrations if i.domain == "hive")
    assert hive.kb["medal"] == "gold"
    assert hive.kb["medal_source"] == "live"


async def test_bad_signature_is_ignored(
    hass: HomeAssistant, home, aioclient_mock: AiohttpClientMocker
) -> None:
    """A file not signed by the project's key changes nothing."""
    aioclient_mock.get(
        LIVE_MEDALS_URL, content=signed(payload("gold"), Ed25519PrivateKey.generate())
    )
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, options={CONF_LIVE_MEDALS: True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    result = await entry.runtime_data.live_medals.async_fetch()
    assert result == "rejected"
    assert DATA_LIVE_MEDALS not in hass.data


async def test_turning_off_stops_and_forgets(
    hass: HomeAssistant, home, aioclient_mock: AiohttpClientMocker
) -> None:
    """Turning the option off reloads without live medals or the self-listing."""
    aioclient_mock.get(LIVE_MEDALS_URL, status=503)
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, options={CONF_LIVE_MEDALS: True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.data[DATA_LIVE_MEDALS] = {"as_of": "2026-12-21T00:00:00+00:00", "entries": {}}

    result = await hass.config_entries.options.async_init(entry.entry_id)
    if result["type"] is FlowResultType.MENU:
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "medals"}
        )
    await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_LIVE_MEDALS: False}
    )
    await hass.async_block_till_done()
    assert DATA_LIVE_MEDALS not in hass.data
    assert entry.runtime_data.live_medals is None
    calls = aioclient_mock.call_count
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(days=2))
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == calls


async def test_switch_on_the_sharing_tab(
    hass: HomeAssistant, home, aioclient_mock, hass_ws_client, hass_admin_user
) -> None:
    """The same option as under Configure, applied at once and without a reload."""
    aioclient_mock.get(LIVE_MEDALS_URL, content=signed(payload("gold")))
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    client = await hass_ws_client(hass)

    async def switch(on):
        await client.send_json_auto_id({"type": f"{DOMAIN}/live_medals_set", "on": on})
        return await client.receive_json()

    def fire(**later):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(**later))
        return hass.async_block_till_done()

    with patch(
        "custom_components.privacy_data_map.live_medals.LIVE_MEDALS_PUBLIC_KEY", PUB
    ):
        report = (await switch(True))["result"]["report"]
        assert entry.options == {CONF_LIVE_MEDALS: True}
        assert entry.runtime_data is coordinator
        assert report["live_medals"]["last_attempt"] is None
        assert DOMAIN in {i["domain"] for i in report["integrations"]}
        assert aioclient_mock.call_count == 0
        await fire(minutes=11)
        await hass.async_block_till_done()
        assert aioclient_mock.call_count == 1
        assert hass.data[DATA_LIVE_MEDALS]["entries"]["hive"] == {"medal": "gold"}

        # Turning it on twice doesn't leave two timers.
        await switch(True)
        first = coordinator.live_medals
        report = (await switch(False))["result"]["report"]
        assert entry.options == {CONF_LIVE_MEDALS: False}
        assert report["live_medals"] is None
        assert DOMAIN not in {i["domain"] for i in report["integrations"]}
        assert DATA_LIVE_MEDALS not in hass.data
        # One already on its way when it was turned off changes nothing.
        await first.async_fetch()
        assert DATA_LIVE_MEDALS not in hass.data
        calls = aioclient_mock.call_count
        await fire(days=2)
        assert aioclient_mock.call_count == calls

    hass_admin_user.groups = []
    assert (await switch(True))["error"]["code"] == "unauthorized"
    assert entry.options == {CONF_LIVE_MEDALS: False}
    # Switched on from the panel, it stops with the integration too.
    await coordinator.async_set_live_medals(True)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert coordinator.live_medals is None


def test_the_tab_asks_in_the_words_of_the_options_screen() -> None:
    """The panel reads the wording from the options screen's own translation."""
    part = Path(__file__).parents[1] / "custom_components" / "privacy_data_map"
    strings = json.loads((part / "translations" / "en.json").read_text())
    step = strings["options"]["step"]["medals"]
    panel = (part / "www" / "privacy-data-map-panel.js").read_text()
    assert '"component.privacy_data_map.options.step.medals"' in panel
    assert set(step["data"]) == set(step["data_description"]) == {CONF_LIVE_MEDALS}
    assert "Daily medal download" in panel


async def test_options_text_says_when_it_connects(hass: HomeAssistant) -> None:
    """The options screen states plainly when anything goes to the internet."""
    strings = json.loads(
        (
            Path(__file__).parents[1]
            / "custom_components/privacy_data_map/translations/en.json"
        ).read_text()
    )
    text = strings["options"]["step"]["medals"]["description"]
    assert "no internet connection unless you turn on this" in text
    assert "http" not in text  # links go in placeholders (hassfest)
    assert "Off by default" in text
    assert "only if you choose it" in text
    assert config_entries  # imported for flow types


def test_worker_signature_verifies_in_python() -> None:
    """A file signed by the site's Worker code verifies in the integration."""
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    worker = Path(__file__).parents[1] / "site" / "worker" / "index.js"
    script = (
        f'import {{ signedMedals }} from "{worker.as_uri()}";'
        'const k = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);'
        'const r = await signedMedals({ hive: "gold", ring: "none" }, k.privateKey);'
        'const pub = Buffer.from(await crypto.subtle.exportKey("raw", k.publicKey)).toString("base64");'
        "console.log(JSON.stringify({ pub, body: r.body }));"
    )
    out = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout
    result = json.loads(out)
    data = verify(result["body"].encode(), result["pub"])
    assert data["entries"] == {"hive": {"medal": "gold"}}
