"""Static checks for the promises in the README."""

from __future__ import annotations

import json
from pathlib import Path
import re

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.privacy_data_map.dns_source import SOURCES
from custom_components.privacy_data_map.sharing import HEALTH_FIELDS

COMPONENT = Path(__file__).parents[1] / "custom_components" / "privacy_data_map"

FORBIDDEN_PYTHON = re.compile(
    r"\b(aiohttp\.ClientSession|async_get_clientsession|async_create_clientsession|"
    r"httpx|requests|urllib\.request|socket\.|asyncio\.open_connection|"
    r"http\.client)\b"
)
FORBIDDEN_JS = re.compile(
    r"\b(fetch\s*\(|XMLHttpRequest|WebSocket\s*\(|import\s*\(|https?://)"
)


# The three exceptions, all off unless the user turns them on: live medal updates and
# sharing with the project, both with one site on the internet, and the user's own DNS
# server on the local network.
NETWORK_MODULE = "live_medals.py"
SHARING_MODULE = "sharing.py"
LOCAL_NETWORK_MODULE = "dns_source.py"


def test_python_makes_no_network_calls() -> None:
    """No module but the three opt-in ones opens a network connection."""
    for path in COMPONENT.rglob("*.py"):
        if path.name in (NETWORK_MODULE, LOCAL_NETWORK_MODULE, SHARING_MODULE):
            continue
        assert not FORBIDDEN_PYTHON.search(path.read_text()), path.name


def test_live_medal_module_calls_one_fixed_address() -> None:
    """The opt-in module fetches one constant URL and builds no other."""
    source = (COMPONENT / NETWORK_MODULE).read_text()
    assert "session.get(\n                    LIVE_MEDALS_URL," in source
    assert source.count("session.") == 1
    assert not re.search(r"https?://", source)
    const = (COMPONENT / "const.py").read_text()
    urls = re.findall(r"https?://[^\s\"']+", const)
    # Links shown to the user, which only their browser opens.
    assert urls.pop().startswith("https://github.com/molehome/ha-privacy-data-map/")
    assert urls.pop() == "https://privacydatamap.org/privacy/#sharing"
    assert urls.pop() == "https://privacydatamap.org/privacy/#live-medals"
    assert urls.pop() == "https://privacydatamap.org/kb/"
    assert "LIVE_MEDALS_PRIVACY_LINK" not in source
    assert "KB_LINK" not in source
    assert source.count("SHARE_CODE_LINK") == source.count("SHARE_PRIVACY_LINK") == 0
    assert urls == [
        "https://privacydatamap.org/api/live-medals",
        "https://privacydatamap.org/api/share/health",
        "https://privacydatamap.org/api/share/answer",
        "https://privacydatamap.org/api/share/name",
    ]


def test_sharing_module_sends_three_fixed_messages() -> None:
    """One request, to fixed addresses, never redirected; fields are pinned."""
    source = (COMPONENT / SHARING_MODULE).read_text()
    assert source.count("session.post(") == source.count("session.") == 1
    assert source.count("await self._send(") == 3
    assert source.count("self._post(") == 1
    assert "allow_redirects=False" in source
    assert not re.search(r"https?://", source)
    assert HEALTH_FIELDS == (
        "v",
        "pdm",
        "dns",
        "reading",
        "unidentified",
        "reload_right",
        "reload_wrong",
    )


def test_requests_to_the_site_carry_no_cookies() -> None:
    """Both go through a session of their own that keeps none."""
    for module in (NETWORK_MODULE, SHARING_MODULE):
        source = (COMPONENT / module).read_text()
        assert "async_get_clientsession" not in source, module
        assert source.count("with fresh_session(self.hass) as session:") == 1, module
    assert (
        "cookie_jar=aiohttp.DummyCookieJar()"
        in (COMPONENT / NETWORK_MODULE).read_text()
    )


def test_everything_stored_is_private() -> None:
    """Readable only by the account Home Assistant runs as."""
    stores = [
        call
        for path in COMPONENT.glob("*.py")
        for call in re.findall(
            r"\bStore\(\s*(?:self\.)?hass,.*?\)", path.read_text(), re.S
        )
    ]
    assert len(stores) == 5
    assert all("private=True" in call for call in stores)


def test_download_leaves_out_names_people_wrote() -> None:
    """The report gets passed on."""
    panel = (COMPONENT / "www" / "privacy-data-map-panel.js").read_text()
    download = panel[
        panel.index("function buildMarkdown") : panel.index("const STYLES")
    ]
    for name in ("agent.title", "p.name", "d.title", "entity_ids.map"):
        assert name not in download, name


def test_dns_module_stays_on_the_local_network() -> None:
    """One connection, through the local-only resolver, never redirected.

    The only requests are the ones each reader lists, and those only read, apart
    from signing in to and out of Pi-hole.
    """
    source = (COMPONENT / LOCAL_NETWORK_MODULE).read_text()
    assert source.count("ClientSession(") == 1
    assert source.count("self._session.request(") == 1
    assert source.count("self._session.") == 2  # and closing it
    assert "resolver=LocalResolver()" in source
    assert "allow_redirects=False" in source
    assert "trust_env=False" in source
    assert not re.search(r"\.(get|post|put|patch|delete)\(\s*(self\._base|url)", source)
    assert {name: reader.calls for name, reader in SOURCES.items()} == {
        "telltale": {("GET", "api/v1/queries")},
        "adguard": {("GET", "control/querylog"), ("GET", "control/querylog/config")},
        "pihole": {
            ("POST", "api/auth"),
            ("DELETE", "api/auth"),
            ("GET", "api/info/ftl"),
            ("GET", "api/queries"),
        },
    }
    assert not re.search(r"https?://", source)


def test_panel_makes_no_network_calls() -> None:
    """The panel only talks to Home Assistant's own websocket."""
    source = (COMPONENT / "www" / "privacy-data-map-panel.js").read_text()
    assert not FORBIDDEN_JS.search(source)


def test_manifest() -> None:
    """The manifest declares no requirements and a calculated iot_class."""
    manifest = json.loads((COMPONENT / "manifest.json").read_text())
    assert manifest["requirements"] == []
    assert manifest["iot_class"] == "calculated"


async def test_store_holds_flow_keys_only(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_storage
) -> None:
    """The stored baseline contains no entity ids."""
    stored = json.dumps(hass_storage["privacy_data_map.baseline"])
    assert "integration:hive" in stored
    assert "climate." not in stored
    assert "camera." not in stored
