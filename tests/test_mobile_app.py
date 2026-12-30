"""The Companion app: cloud when a phone uses a push service, and quietly so."""

from __future__ import annotations

from pathlib import Path

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import yaml

from custom_components.privacy_data_map import kb
from custom_components.privacy_data_map.scanner import async_scan

from .test_automations import phone


async def _record(hass: HomeAssistant, domain: str):
    report = await async_scan(hass)
    return report, next(i for i in report.integrations if i.domain == domain)


@pytest.mark.parametrize(
    ("pushes", "cloud"), [([True], True), ([False], False), ([False, True], True)]
)
async def test_depends_on_the_phones(hass: HomeAssistant, home, pushes, cloud) -> None:
    """One phone with a push service is enough; none keeps it local."""
    for n, push in enumerate(pushes):
        phone(f"p{n}", push=push).add_to_hass(hass)
    report, record = await _record(hass, "mobile_app")
    assert (record.connection == "cloud") is cloud
    assert ("integration:mobile_app" in report.flows) is cloud
    if cloud:
        assert "Google" in record.note
        assert record.evidence == "setup"


async def test_locations_come_in_not_out(hass: HomeAssistant, home) -> None:
    """Notifications leave; the phone's location isn't sent out with them."""
    entry = phone("p")
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "device_tracker", "mobile_app", "p", config_entry=entry
    )
    report, record = await _record(hass, "mobile_app")
    assert record.categories == ["location"]
    assert "location" not in report.categories_leaving


async def test_receives_by_what_it_provides(hass: HomeAssistant, home) -> None:
    """Any integration with an AI, notify or speech entity, known to us or not."""
    entry = MockConfigEntry(domain="somebodys_own")
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "conversation", "somebodys_own", "a", config_entry=entry
    )
    assert (await _record(hass, "somebodys_own"))[1].receives
    assert not (await _record(hass, "hive"))[1].receives


async def test_our_correction_raises_no_alert(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """Updating changes our label, not the home. A first phone later is news."""
    coordinator = loaded.runtime_data
    coordinator.baseline["relabelled"] = []  # As stored by 0.2.0b12.
    phone("p").add_to_hass(hass)
    await coordinator.async_refresh()
    assert coordinator.baseline["pending"] == {}
    assert "integration:mobile_app" in coordinator.baseline["acknowledged"]


async def test_first_phone_later_does_alert(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """The quiet pass happens once."""
    coordinator = loaded.runtime_data
    phone("p").add_to_hass(hass)
    await coordinator.async_refresh()
    assert "integration:mobile_app" in coordinator.baseline["pending"]


async def test_no_entry_says_it_depends_on_the_setup(hass: HomeAssistant, home) -> None:
    """Integrations we never write an entry for don't look as if one is missing."""
    phone("p").add_to_hass(hass)
    for domain in ("radio_browser", "somebodys_own"):
        MockConfigEntry(domain=domain).add_to_hass(hass)
    for domain, expected in (
        ("mobile_app", True),
        ("radio_browser", True),
        ("somebodys_own", False),
        ("hive", False),
    ):
        record = (await _record(hass, domain))[1]
        assert record.your_setup is expected, domain
        assert not (record.your_setup and record.kb)


def test_the_list_is_the_one_in_the_docs() -> None:
    """And none of them has an entry."""
    root = Path(__file__).parents[1]
    listed = yaml.safe_load((root / "docs" / "kb-no-vendor.yaml").read_text())
    assert set(listed) == kb.YOUR_SETUP
    assert not kb.YOUR_SETUP & {p.stem for p in (root / "kb").glob("*.yaml")}
