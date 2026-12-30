"""Answers to the fixed questions in the panel, and the card that asks for reviews."""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser
import yaml

from custom_components.privacy_data_map import kb

FIXTURE = Path(__file__).parent / "fixtures" / "kb" / "asked.yaml"


def test_answers_for_the_homes_region() -> None:
    """The region's own, and never another region's."""
    entry = yaml.safe_load(FIXTURE.read_text())
    uk = kb.summarise(entry, region="GB")
    assert uk["answers"].keys() == entry["answers"].keys() - {"purposes"}
    assert uk["answers"]["sold"] == {
        "answer": "no",
        "statement": "It says it doesn't sell personal data.",
        "source": "https://lumenfold.example/privacy",
    }
    assert uk["answers"]["requests"]["answer"] is None
    assert uk["training"]["statement"].startswith("It says it doesn't train")
    us = kb.summarise(entry, region="US")
    assert us["answers"] == {}
    assert us["training"] is None
    assert kb.summarise({**entry, "scope": ["global"]}, region="US")["answers"]


def test_an_entry_not_asked_yet() -> None:
    """Nothing is made up for it. The older AI field answers its question."""
    entry = {"domain": "x", "scope": ["global"]}
    assert kb.summarise(entry)["answers"] == {}
    entry["training"] = {"statement": "Not used.", "source": "https://x.example/"}
    said = kb.summarise(entry)
    assert said["training"]["statement"] == "Not used."
    assert said["answers"]["ai_training"]["statement"] == "Not used."
    assert said["answers"]["ai_training"]["answer"] is None


async def test_review_card(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    hass_ws_client,
    hass_storage,
    hass_admin_user: MockUser,
) -> None:
    """Closed for good, until an integration that wasn't on it needs a review."""
    client = await hass_ws_client(hass)

    async def send(command: str) -> dict:
        await client.send_json_auto_id({"type": f"privacy_data_map/{command}"})
        return await client.receive_json()

    async def domains(command: str = "report") -> list[str]:
        rows = (await send(command))["result"]["needs_review"]
        return [row["domain"] for row in rows]

    [hive] = (await send("report"))["result"]["needs_review"]
    assert hive["url"].startswith("https://privacydatamap.org/review/hive/")
    assert await domains("needs_review_close") == []
    stored = hass_storage["privacy_data_map.baseline"]["data"]
    assert stored["reviews_closed"] == ["hive"]
    coordinator = loaded.runtime_data
    await coordinator.async_load_baseline()
    assert await domains("rescan") == []

    MockConfigEntry(domain="tado", title="My flat").add_to_hass(hass)
    assert await domains("rescan") == ["hive", "tado"]
    assert "My flat" not in json.dumps(coordinator.needs_review())
    assert await domains("needs_review_close") == []

    # A medal that is lost again is no news about this home.
    for record in coordinator.data.integrations:
        if record.domain == "hive":
            record.kb = {**record.kb, "medal": "bronze"}
    assert coordinator.needs_review() == []
    await coordinator.async_close_needs_review()
    assert coordinator.baseline["reviews_closed"] == ["hive", "tado"]

    hass_admin_user.groups = []
    assert (await send("needs_review_close"))["error"]["code"] == "unauthorized"


async def test_card_stays_out_of_entities(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """Any signed-in user can read those. The card is for administrators."""
    assert loaded.runtime_data.needs_review()
    for state in hass.states.async_all():
        text = json.dumps(state.as_dict(), default=str)
        assert "privacydatamap.org/review" not in text
        assert "needs_review" not in text
