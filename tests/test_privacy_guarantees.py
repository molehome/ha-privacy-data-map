"""Static checks for the promises in the README."""

from __future__ import annotations

import json
from pathlib import Path
import re

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

COMPONENT = Path(__file__).parents[1] / "custom_components" / "privacy_data_map"

FORBIDDEN_PYTHON = re.compile(
    r"\b(aiohttp\.ClientSession|async_get_clientsession|async_create_clientsession|"
    r"httpx|requests|urllib\.request|socket\.|asyncio\.open_connection|"
    r"http\.client)\b"
)
FORBIDDEN_JS = re.compile(
    r"\b(fetch\s*\(|XMLHttpRequest|WebSocket\s*\(|import\s*\(|https?://)"
)


# The one exception: opt-in live medal updates, off unless the user turns them on.
NETWORK_MODULE = "live_medals.py"


def test_python_makes_no_network_calls() -> None:
    """No module but the opt-in live medal module opens a network connection."""
    for path in COMPONENT.rglob("*.py"):
        if path.name == NETWORK_MODULE:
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
    assert urls == ["https://privacydatamap.org/api/live-medals"]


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
