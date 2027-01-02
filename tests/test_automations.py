"""What automations and scripts send: reading them, the baseline and alerts.

Every home here is invented: phones of both kinds, local and cloud AI, YAML, editor,
blueprints and scripts.
"""

from __future__ import annotations

import json
from pathlib import Path
import time

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.privacy_data_map import adapters, automation_scan
from custom_components.privacy_data_map.automation_scan import async_scan_automations
from custom_components.privacy_data_map.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.privacy_data_map.scanner import async_scan

ACTIVITY = "event.privacy_data_map_activity"
COMPONENT = Path(__file__).parents[1] / "custom_components" / "privacy_data_map"


def phone(name: str, *, push: bool = True, maker: str = "Apple") -> MockConfigEntry:
    """A Companion app that uses a push service, or only the local connection."""
    app_data = (
        {"push_token": "t", "push_url": "https://push.example/send"}
        if push
        else {"push_websocket_channel": True}
    )
    return MockConfigEntry(
        domain="mobile_app",
        title=name,
        data={
            "webhook_id": f"hook-{name}",
            "manufacturer": maker,
            "app_data": app_data,
        },
    )


@pytest.fixture
async def rooms(hass: HomeAssistant, entity_registry: er.EntityRegistry):
    """Integrations and entities for automations to use."""
    assert await async_setup_component(hass, "homeassistant", {})
    made = {}
    for domain, entity, unique in (
        ("anthropic", "ai_task", "cloud_ai"),
        ("anthropic", "conversation", "cloud_chat"),
        ("ollama", "ai_task", "local_ai"),
        ("telegram_bot", "notify", "family_chat"),
        ("unifiprotect", "camera", "porch"),
        ("zha", "lock", "front_door"),
        ("zha", "sensor", "attic"),
    ):
        if domain not in made:
            made[domain] = MockConfigEntry(domain=domain, title=domain)
            made[domain].add_to_hass(hass)
        entity_registry.async_get_or_create(
            entity,
            domain,
            unique,
            config_entry=made[domain],
            suggested_object_id=unique,
        )
    for name, push, maker in (
        ("ann", True, "Apple"),
        ("ben", True, "Google"),
        ("cat", False, "Google"),
    ):
        made[name] = phone(name, push=push, maker=maker)
        made[name].add_to_hass(hass)
        entity_registry.async_get_or_create(
            "notify",
            "mobile_app",
            name,
            config_entry=made[name],
            suggested_object_id=name,
        )
    for domain, service in (
        ("notify", "send_message"),
        ("ai_task", "generate_data"),
        ("conversation", "process"),
        ("telegram_bot", "send_photo"),
        ("shell_command", "sync"),
        ("tts", "speak"),
    ):
        async_mock_service(hass, domain, service)
    hass.states.async_set("person.ann", "home")
    hass.states.async_set("zone.home", "1")
    return made


async def scan(hass: HomeAssistant, automations=None, scripts=None) -> dict:
    """Load these and return {name: {recipient: Send}}."""
    if scripts:
        assert await async_setup_component(hass, "script", {"script": scripts})
    items = [
        {"id": f"id{n}", "alias": f"A{n}", "triggers": [], **item}
        for n, item in enumerate(automations or [])
    ]
    assert await async_setup_component(hass, "automation", {"automation": items})
    await hass.async_block_till_done()
    report = await async_scan(hass)
    senders, _ = await async_scan_automations(hass, report)
    assert all(s.fingerprint for s in senders)
    return {s.name: s.sends for s in senders}


def ask(entity: str, **data) -> dict:
    """An AI Task action."""
    return {
        "action": "ai_task.generate_data",
        "data": {"entity_id": entity, "task_name": "t", "instructions": "Hi", **data},
    }


PORCH = {
    "media_content_id": "media-source://camera/camera.porch",
    "media_content_type": "image/jpeg",
}


async def test_picture_to_cloud_ai(hass: HomeAssistant, rooms) -> None:
    """The case that started this: a camera picture handed to an AI service."""
    found = await scan(
        hass, [{"actions": [ask("ai_task.cloud_ai", attachments=[PORCH])]}]
    )
    send = found["A0"]["anthropic"]
    assert send.certain == {"text", "images"}
    assert send.name == "Anthropic"
    assert send.sure


async def test_local_ai_is_not_listed(hass: HomeAssistant, rooms) -> None:
    """The same picture to a model at home doesn't leave it."""
    found = await scan(
        hass, [{"actions": [ask("ai_task.local_ai", attachments=[PORCH])]}]
    )
    assert found["A0"] == {}


@pytest.mark.parametrize(
    ("target", "leaves"),
    [("notify.ann", True), ("notify.ben", True), ("notify.cat", False)],
)
async def test_each_phone(hass: HomeAssistant, rooms, target, leaves) -> None:
    """A phone on the local connection only gets nothing through a push service."""
    found = await scan(
        hass,
        [
            {
                "actions": [
                    {
                        "action": "notify.send_message",
                        "target": {"entity_id": target},
                        "data": {"message": "Bonjour"},
                    }
                ]
            }
        ],
    )
    assert set(found["A0"]) == ({"mobile_app"} if leaves else set())


async def test_phone_named_by_device(hass: HomeAssistant, rooms) -> None:
    """The device action, and a target given as a device."""
    devices = dr.async_get(hass)
    ids = {
        name: devices.async_get_or_create(
            config_entry_id=rooms[name].entry_id, identifiers={("mobile_app", name)}
        ).id
        for name in ("ann", "cat")
    }
    er.async_get(hass).async_update_entity("notify.ann", device_id=ids["ann"])
    item = {
        "key": "automation:x",
        "kind": "automation",
        "entity_id": "automation.x",
        "name": "X",
        "is_on": True,
    }
    from custom_components.privacy_data_map.automation_scan import Scan

    def read(action: dict) -> dict:
        return Scan(hass).sends(
            adapters.ConfiguredItem(**item, config={"actions": [action]})
        )

    sends = read(
        {
            "device_id": ids["ann"],
            "domain": "mobile_app",
            "type": "notify",
            "message": "x",
        }
    )
    assert sends["mobile_app"].entries == {rooms["ann"].entry_id}
    sends = read(
        {
            "action": "notify.send_message",
            "target": {"device_id": ids["ann"]},
            "data": {"message": "x"},
        }
    )
    assert sends["mobile_app"].entries == {rooms["ann"].entry_id}


async def test_what_a_message_gives_away(hass: HomeAssistant, rooms) -> None:
    """States in the text are certain; the trigger behind fixed text is likely."""
    to_ann = {"action": "notify.send_message", "target": {"entity_id": "notify.ann"}}
    found = await scan(
        hass,
        [
            {
                "triggers": [{"trigger": "state", "entity_id": "zone.home", "to": "0"}],
                "actions": [{**to_ann, "data": {"message": "Personne à la maison"}}],
            },
            {
                "actions": [
                    {"variables": {"where": "{{ states('person.ann') }}"}},
                    {"variables": {"text": "Ann: {{ where }}"}},
                    {**to_ann, "data": {"message": "{{ text }}"}},
                ]
            },
            {
                "triggers": [{"trigger": "state", "entity_id": "lock.front_door"}],
                "actions": [
                    {**to_ann, "data": {"message": "{{ trigger.to_state.state }}"}}
                ],
            },
            {
                "actions": [
                    {**ask("ai_task.cloud_ai"), "response_variable": "answer"},
                    {**to_ann, "data": {"message": "{{ answer.data }}"}},
                ]
            },
            {
                "actions": [
                    {
                        **to_ann,
                        "data": {"message": "{{ state_attr('event.g','plate') }}"},
                    }
                ]
            },
        ],
    )
    empty = found["A0"]["mobile_app"]
    assert (empty.certain, empty.likely) == ({"text"}, {"occupancy"})
    assert found["A1"]["mobile_app"].certain == {"text", "location"}
    lock = found["A2"]["mobile_app"]
    assert (lock.certain, lock.likely) == ({"text", "security"}, set())
    assert found["A3"]["mobile_app"].certain == {"text", "ai_text"}
    assert found["A4"]["mobile_app"].likely == {"vehicle"}


async def test_a_camera_that_triggers_sends_no_picture(
    hass: HomeAssistant, rooms
) -> None:
    """Fixed text set off by a camera carries text only."""
    found = await scan(
        hass,
        [
            {
                "triggers": [{"trigger": "state", "entity_id": "camera.porch"}],
                "actions": [
                    {
                        "action": "notify.send_message",
                        "target": {"entity_id": "notify.ann"},
                        "data": {"message": "x"},
                    }
                ],
            }
        ],
    )
    send = found["A0"]["mobile_app"]
    assert (send.certain, send.likely) == ({"text"}, set())


async def test_nested_steps_old_spelling_and_disabled(
    hass: HomeAssistant, rooms
) -> None:
    """Found however deep, with the older keys; a step turned off sends nothing."""
    send = {
        "service": "telegram_bot.send_photo",
        "data": {"url": "http://x/api/camera_proxy/camera.porch", "caption": "Hoi"},
    }
    found = await scan(
        hass,
        [
            {
                "action": [
                    {
                        "choose": [
                            {
                                "conditions": [],
                                "sequence": [
                                    {
                                        "if": [],
                                        "then": [
                                            {
                                                "repeat": {
                                                    "count": 2,
                                                    "sequence": [{"parallel": [send]}],
                                                }
                                            }
                                        ],
                                    }
                                ],
                            }
                        ]
                    }
                ]
            },
            {"actions": [{**send, "enabled": False}]},
        ],
    )
    assert found["A0"]["telegram_bot"].certain == {"text", "images"}
    assert found["A1"] == {}


async def test_switching_things_is_not_sending(hass: HomeAssistant, rooms) -> None:
    """Commands to a cloud device belong to the record, not here."""
    async_mock_service(hass, "climate", "set_temperature")
    found = await scan(
        hass,
        [
            {
                "actions": [
                    {
                        "action": "climate.set_temperature",
                        "target": {"entity_id": "climate.hall"},
                        "data": {"temperature": "{{ states('sensor.attic') }}"},
                    },
                    {
                        "action": "homeassistant.update_entity",
                        "data": {"entity_id": "x.y"},
                    },
                    {
                        "action": "persistent_notification.create",
                        "data": {"message": "Hi"},
                    },
                ]
            }
        ],
    )
    assert found["A0"] == {}


async def test_cannot_tell_where(hass: HomeAssistant, rooms) -> None:
    """Unknown is shown as unknown, never as nothing."""
    found = await scan(
        hass,
        [
            {"actions": [{"action": "shell_command.sync"}]},
            {
                "actions": [
                    {
                        "action": "notify.send_message",
                        "target": {"entity_id": "{{ who }}"},
                        "data": {"message": "x"},
                    }
                ]
            },
            {"actions": [{"action": "notify.gone", "data": {"message": "x"}}]},
            {"actions": [{"action": "{{ which }}", "data": {"message": "x"}}]},
        ],
    )
    assert found["A0"]["shell_command"].sure is False
    for name in ("A1", "A2", "A3"):
        assert found[name]["unknown"].sure is False


async def test_through_a_script(hass: HomeAssistant, rooms) -> None:
    """What is handed to a script goes where the script sends it, even in a loop."""
    found = await scan(
        hass,
        [
            {
                "actions": [
                    {
                        "action": "script.tell",
                        "data": {"text": "{{ states('person.ann') }}"},
                    }
                ]
            },
            {"actions": [{"action": "script.tell"}]},
        ],
        {
            "tell": {
                "sequence": [
                    {
                        "action": "notify.send_message",
                        "target": {"entity_id": "notify.ben"},
                        "data": {"message": "{{ text }}"},
                    },
                    {"action": "script.tell", "data": {"text": "again"}},
                ]
            }
        },
    )
    assert found["tell"]["mobile_app"].certain == {"text"}
    assert found["A0"]["mobile_app"].certain == {"location"}
    assert found["A1"] == {}


async def test_notify_service_and_groups(hass: HomeAssistant, rooms) -> None:
    """notify.<name> actions, alone and through a notify group."""
    from homeassistant.components.notify.legacy import NOTIFY_SERVICES

    class Service:
        def __init__(self, name, targets, entities=()):
            self._service_name = name
            self.registered_targets = targets
            self.entities = entities

    hass.data[NOTIFY_SERVICES] = {
        "mobile_app": [
            Service(
                "notify", {"mobile_app_ann": "hook-ann", "mobile_app_cat": "hook-cat"}
            )
        ],
        "group": [Service("everyone", {}, [{"action": "mobile_app_ann"}])],
    }
    for name in ("mobile_app_ann", "mobile_app_cat", "everyone"):
        async_mock_service(hass, "notify", name)
    say = {"data": {"message": "x"}}
    found = await scan(
        hass,
        [
            {"actions": [{"action": "notify.mobile_app_ann", **say}]},
            {"actions": [{"action": "notify.mobile_app_cat", **say}]},
            {"actions": [{"action": "notify.everyone", **say}]},
            {
                "actions": [
                    {
                        "action": "notify.mobile_app_ann",
                        "data": {"message": "clear_notification", "data": {"tag": "a"}},
                    }
                ]
            },
            {
                "actions": [
                    {
                        "action": "notify.mobile_app_ann",
                        "data": {
                            "message": "x",
                            "data": {
                                "image": "/api/camera_proxy/camera.porch",
                                "entity_id": "camera.porch",
                                "actions": [{"action": "OPEN", "title": "Open"}],
                            },
                        },
                    }
                ]
            },
        ],
    )
    assert "mobile_app" in found["A0"]
    assert found["A1"] == {}
    assert "mobile_app" in found["A2"]
    assert found["A3"] == {}, "an instruction to the app carries nothing"
    # The phone fetches the picture from Home Assistant itself.
    assert found["A4"]["mobile_app"].certain == {"text"}


async def test_large_home_is_quick(hass: HomeAssistant, rooms) -> None:
    """Five hundred automations are read well within a second or two."""
    many = [
        {
            "triggers": [{"trigger": "state", "entity_id": "person.ann"}],
            "actions": [
                ask("ai_task.cloud_ai", attachments=[PORCH]),
                {
                    "action": "notify.send_message",
                    "target": {"entity_id": "notify.ann"},
                    "data": {"message": "{{ states('sensor.attic') }} " * 20},
                },
            ],
        }
        for _ in range(500)
    ]
    await scan(hass, many)
    report = await async_scan(hass)
    start = time.perf_counter()
    assert len((await async_scan_automations(hass, report))[0]) == 500
    assert time.perf_counter() - start < 2


# --- Baseline and alerts ---


class Home:
    """A running Privacy Data Map whose automations can be edited."""

    def __init__(self, hass, monkeypatch) -> None:
        self.hass = hass
        self.items: dict[str, adapters.ConfiguredItem] = {}
        monkeypatch.setattr(
            adapters, "automations_and_scripts", lambda _h: list(self.items.values())
        )
        self.entry = MockConfigEntry(
            domain="privacy_data_map", title="Privacy Data Map"
        )

    def put(self, key: str, *actions, on=True, name=None, kind="automation", **config):
        self.items[key] = adapters.ConfiguredItem(
            f"{kind}:{key}",
            kind,
            f"{kind}.{key}",
            name or f"Secret {key}",
            on,
            {"alias": name, "actions": list(actions), **config},
        )

    async def start(self):
        assert await async_setup_component(self.hass, "http", {})
        self.entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.hass.async_block_till_done()

    async def scan(self) -> list[dict]:
        """Scan again; return the log, newest first."""
        await self.entry.runtime_data.async_refresh()
        await self.hass.async_block_till_done()
        return self.view["log"]

    @property
    def watch(self):
        return self.entry.runtime_data.automations

    @property
    def view(self):
        return self.watch.view()


@pytest.fixture
def house(hass: HomeAssistant, rooms, monkeypatch) -> Home:
    """Not started yet."""
    return Home(hass, monkeypatch)


TELL = {
    "action": "notify.send_message",
    "target": {"entity_id": "notify.ann"},
    "data": {"message": "one"},
}
SHOW = ask("ai_task.cloud_ai", attachments=[PORCH])


async def test_baseline_is_shown_and_silent(hass: HomeAssistant, house: Home) -> None:
    """Everything in place at install is on the page, and raises nothing."""
    house.put("door", SHOW)
    house.put("lights", {"action": "light.turn_on"})
    await house.start()
    view = house.view
    assert [(r["name"], r["how"]) for r in view["rows"]] == [
        ("Secret door", "baseline")
    ]
    assert view["first"]
    assert view["total"] == 2
    assert view["log"] == []
    assert hass.states.get(ACTIVITY).state == "unknown"
    assert house.watch.open_alerts == 0


async def test_addition_alerts_once(
    hass: HomeAssistant, house: Home, issue_registry
) -> None:
    """One alert, without the automation's name where it is recorded or sent on."""
    await house.start()
    house.put("door", SHOW)
    log = await house.scan()
    assert [(e["what"], e["open"]) for e in log] == [("added", True)]
    state = hass.states.get(ACTIVITY)
    assert state.attributes["event_type"] == "automation_sends"
    assert state.attributes["description"] == (
        "An automation now sends message text and images or video to Anthropic"
    )
    assert "Secret" not in json.dumps(dict(state.attributes))
    issue = issue_registry.async_get_issue("privacy_data_map", "automation_sends")
    assert "An automation now sends" in issue.translation_placeholders["sends"]
    assert "Secret door" not in str(issue.translation_placeholders)

    assert len(await house.scan()) == 1
    assert hass.states.get(ACTIVITY).state == state.state

    await house.watch.async_review()
    assert house.view["log"][0]["open"] is False
    assert not issue_registry.async_get_issue("privacy_data_map", "automation_sends")
    await house.watch.async_clear()
    assert await house.scan() == []


async def test_only_edits_that_matter_alert(hass: HomeAssistant, house: Home) -> None:
    """Rewording is quiet; a new kind of data or a new recipient is not."""
    house.put("door", TELL)
    await house.start()

    house.put("door", {**TELL, "data": {"message": "two"}}, name="Renamed")
    assert await house.scan() == []

    seen = {**TELL, "data": {"message": "{{ states('person.ann') }}"}}
    house.put("door", seen)
    log = await house.scan()
    assert (log[0]["what"], log[0]["changes"][0]["before"]) == ("changed", ["text"])
    assert log[0]["changes"][0]["after"] == ["text", "location"]

    house.put("door", seen, SHOW)
    log = await house.scan()
    assert [c["to"] for c in log[0]["changes"]] == ["anthropic"]

    # Taken out, then put back by a later edit: news again.
    house.put("door", seen)
    assert len(await house.scan()) == 2
    house.put("door", seen, SHOW)
    assert len(await house.scan()) == 3


async def test_turned_off_waits(hass: HomeAssistant, house: Home) -> None:
    """Added while off: told when it is first turned on, and only then."""
    await house.start()
    house.put("door", SHOW, on=False)
    assert await house.scan() == []
    assert await house.scan() == []
    house.put("door", SHOW)
    assert [e["what"] for e in await house.scan()] == ["added"]
    house.put("door", SHOW, on=False)
    await house.scan()
    house.put("door", SHOW)
    assert len(await house.scan()) == 1


async def test_recognised_later_is_quiet(hass: HomeAssistant, house: Home) -> None:
    """No edit, no alert: its recipient was set up after it."""
    say = ask("ai_task.cloud_chat_two")
    house.put("door", say)
    await house.start()
    assert house.view["rows"][0]["sends"][0]["to"] == "unknown"
    er.async_get(hass).async_get_or_create(
        "ai_task", "anthropic", "two", suggested_object_id="cloud_chat_two"
    )
    log = await house.scan()
    assert [(e["what"], e["open"]) for e in log] == [("recognised", False)]
    assert hass.states.get(ACTIVITY).state == "unknown"


async def test_renamed_removed_and_unreadable(hass: HomeAssistant, house: Home) -> None:
    """A renamed YAML automation isn't new; a broken one isn't gone."""
    house.put("old", SHOW)
    house.put("other", TELL)
    await house.start()
    house.items.pop("old")
    house.put("new", SHOW)
    assert await house.scan() == []
    assert {r["how"] for r in house.view["rows"]} == {"baseline"}

    house.items["new"].config = None
    assert await house.scan() == []
    assert house.view["unread"] == ["Secret new"]
    house.put("new", SHOW)
    assert await house.scan() == []

    kept = dict(house.items)
    house.items.clear()  # Nothing loaded: a broken file, not an empty home.
    assert await house.scan() == []
    house.items.update(kept)
    house.items.pop("new")
    assert [(e["what"], e["open"]) for e in await house.scan()] == [("removed", False)]


@pytest.mark.parametrize("before", ["0.2.1", "now"])
async def test_readable_at_last_is_quiet(
    hass: HomeAssistant, house: Home, before: str
) -> None:
    """We got better at reading it. The user did nothing, so there is no alert.

    0.2.1 and earlier couldn't read a mapping with null and words as keys, as in the
    NSPanel blueprint, and didn't remember which ones they couldn't read.
    """
    house.put("lights", TELL)
    house.put("panel", SHOW, variables={"icons": {None: "a", "blank": "b"}})
    readable = house.items["panel"].config
    house.items["panel"].config = None
    await house.start()
    assert house.view["unread"] == ["Secret panel"]
    if before == "0.2.1":
        del house.watch._data["unread"]
    house.items["panel"].config = readable
    log = await house.scan()
    assert [(e["what"], e["open"]) for e in log] == [("recognised", False)]
    assert house.view["unread"] == []
    assert house.watch.open_alerts == 0

    # A new one with such keys does alert, and so does an edit of the first.
    house.put("second", SHOW, variables={"icons": {None: "a", "blank": "b"}})
    assert next(e["what"] for e in await house.scan()) == "added"
    house.put("panel", SHOW, TELL, variables={"icons": {None: "a", "blank": "b"}})
    assert next(e["what"] for e in await house.scan()) == "changed"


async def test_a_name_after_a_dot_is_no_variable(hass: HomeAssistant, rooms) -> None:
    """Issue #24: in left.entity, "entity" has nothing to do with a variable called that."""
    variables = {
        "entity": "{{ states('person.ann') }}",
        "left": {"entity": "{{ states('lock.front_door') }}"},
    }
    found = await scan(
        hass,
        [
            one_message(variables, "{{ left.entity }}"),
            one_message(variables, "{{ left['x'] ~ entity }}"),
            one_message(variables, "{{entity}}.{{left}}"),
            one_message({}, "{{ trigger.event.data.plate }}"),
        ],
    )
    first, second, third, plate = (found[f"A{n}"]["mobile_app"] for n in range(4))
    assert "location" not in first.certain
    assert len(first.certain) == 2  # The text, and what the lock says.
    assert second.certain == third.certain == first.certain | {"location"}
    assert plate.likely == {"vehicle"}  # Said by the name itself, after a dot too.


async def test_reading_less_into_one_is_quiet(hass: HomeAssistant, house: Home) -> None:
    """An update that corrects an overstatement raises nothing, and shows the new answer."""
    house.put("door", TELL)
    await house.start()
    known = house.watch._data["known"]["automation:door"]
    known["sent"] = {"mobile_app": ["text", "location"], "anthropic": ["text"]}
    assert await house.scan() == []
    assert house.watch.open_alerts == 0
    (row,) = house.view["rows"]
    assert [(s["to"], s["certain"]) for s in row["sends"]] == [("mobile_app", ["text"])]


async def test_survives_a_reload_and_is_deleted(
    hass: HomeAssistant, house: Home, hass_storage
) -> None:
    """The baseline is kept across restarts, holds no message, and goes on removal."""
    house.put("door", {**TELL, "data": {"message": "words nobody should keep"}})
    await house.start()
    assert await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done()
    assert house.view["log"] == []
    stored = json.dumps(hass_storage["privacy_data_map.automations"])
    assert "Secret door" in stored
    assert "words nobody" not in stored
    assert await hass.config_entries.async_remove(house.entry.entry_id)
    assert "privacy_data_map.automations" not in hass_storage


async def test_websocket(hass: HomeAssistant, house: Home, hass_ws_client) -> None:
    """On the page beside the report, and reviewed or cleared from there."""
    await house.start()
    house.put("door", SHOW)
    await house.scan()
    client = await hass_ws_client(hass)

    async def call(command: str) -> dict:
        await client.send_json_auto_id({"type": f"privacy_data_map/{command}"})
        return (await client.receive_json())["result"]

    result = await call("report")
    assert result["automations"]["log"][0]["open"]
    assert "Secret" not in json.dumps(result["report"])
    assert not (await call("automations_review"))["automations"]["log"][0]["open"]
    assert (await call("automations_clear"))["automations"]["log"] == []


# --- The promise that this is never shared ---


async def test_not_in_diagnostics_sensors_or_shared(
    hass: HomeAssistant, house: Home
) -> None:
    """Names and findings reach no file or message that leaves by our doing."""
    await house.start()
    house.put("door", SHOW)
    await house.scan()
    diagnostics = await async_get_config_entry_diagnostics(hass, house.entry)
    assert "Secret" not in json.dumps(diagnostics)
    assert "automation" not in json.dumps(diagnostics)
    for state in hass.states.async_all(("sensor", "event")):
        assert "Secret" not in json.dumps(state.as_dict(), default=str)


@pytest.mark.parametrize(
    "module", ["sharing.py", "diagnostics.py", "live_medals.py", "dns_source.py"]
)
def test_modules_that_send_never_touch_it(module: str) -> None:
    """Sharing, diagnostics and anything with a connection can't reach the findings."""
    source = (COMPONENT / module).read_text()
    for word in (".automations", "automation_scan", "AutomationWatch"):
        assert word not in source


def test_download_leaves_it_out() -> None:
    """The report people save and pass on is built from the report alone."""
    panel = (COMPONENT / "www" / "privacy-data-map-panel.js").read_text()
    markdown = panel.split("function buildMarkdown(report)")[1].split("const STYLES")[0]
    assert "utomation" not in markdown


def test_recent_changes_come_first() -> None:
    """What's new is at the top of the page, above the full list."""
    panel = (COMPONENT / "www" / "privacy-data-map-panel.js").read_text()
    page = panel.split("  _renderAutomations(a) {")[1].split("\n  }\n")[0]
    assert "<h2>Recent changes" in page
    returned = page.rsplit("return `", 1)[1]
    assert returned.startswith("${changes}")
    assert "What you have set up to send" in returned


def chained(length: int, first: str) -> dict[str, str]:
    """Variables that each use every one before them."""
    variables = {"v0": first}
    for n in range(1, length):
        variables[f"v{n}"] = "{{ " + " + ".join(f"v{i}" for i in range(n)) + " }}"
    return variables


def one_message(variables: dict, message: str) -> dict:
    """An automation with these variables and one notification."""
    return {
        "variables": variables,
        "actions": [
            {
                "action": "notify.send_message",
                "target": {"entity_id": "notify.ann"},
                "data": {"message": message},
            }
        ],
    }


async def test_variables_that_share_variables(hass: HomeAssistant, rooms) -> None:
    """Issue #24: the work doubled with each variable, and Home Assistant stood still.

    With 60, following every route would take longer than anybody lives.
    """
    hass.states.async_set("input_text.note", "x", {"friendly_name": "Note"})
    first = "{{ states('person.ann') }} {{ states('input_text.note') }}"
    started = time.monotonic()
    found = await scan(hass, [one_message(chained(60, first), "{{ v59 }}")])
    assert time.monotonic() - started < 10
    send = found["A0"]["mobile_app"]
    assert send.certain == {"text", "location", "helper"}
    assert send.helpers == {"Note"}


async def test_variables_in_a_circle(hass: HomeAssistant, rooms) -> None:
    """Whichever one is read first, each gives away what all of them hold."""
    variables = {
        "a": "{{ b }}",
        "b": "{{ c }} {{ states('person.ann') }}",
        "c": "{{ a }} {{ states('lock.front_door') }}",
    }
    found = await scan(
        hass, [one_message(variables, f"{{{{ {name} }}}}") for name in "abc"]
    )
    kinds = [found[f"A{n}"]["mobile_app"].certain for n in range(3)]
    assert kinds[0] >= {"text", "location"}
    assert kinds[0] == kinds[1] == kinds[2]


async def test_each_step_keeps_its_helpers(hass: HomeAssistant, rooms) -> None:
    """What is remembered about a variable includes the helpers it names."""
    hass.states.async_set("input_text.note", "x", {"friendly_name": "Note"})
    item = one_message({"note": "{{ states('input_text.note') }}"}, "{{ note }}")
    item["actions"].append(
        {
            "action": "telegram_bot.send_photo",
            "data": {"caption": "{{ note }}"},
        }
    )
    found = await scan(hass, [item])
    assert found["A0"]["mobile_app"].helpers == {"Note"}
    assert found["A0"]["telegram_bot"].helpers == {"Note"}


async def test_too_complex_is_said_to_be_unread(
    hass: HomeAssistant, rooms, monkeypatch, caplog
) -> None:
    """Past the limit: never shown as sending nothing. The rest is still read."""
    monkeypatch.setattr(automation_scan, "MAX_LOOKUPS", 20)
    hard = one_message(chained(30, "{{ states('person.ann') }}"), "{{ v29 }}")
    assert await async_setup_component(
        hass,
        "script",
        {
            "script": {
                "hard": {"variables": hard["variables"], "sequence": hard["actions"]}
            }
        },
    )
    easy = one_message({}, "{{ states('person.ann') }}")
    calls = {"actions": [{"action": "script.hard", "data": {"x": "Hi"}}]}
    items = [
        {"id": f"id{n}", "alias": f"A{n}", "triggers": [], **item}
        for n, item in enumerate((hard, easy, calls))
    ]
    assert await async_setup_component(hass, "automation", {"automation": items})
    await hass.async_block_till_done()
    senders, _ = await async_scan_automations(hass, await async_scan(hass))
    read = {s.name: s.fingerprint is not None for s in senders}
    assert read == {"A0": False, "A1": True, "A2": False, "hard": False}
    assert caplog.text.count("is too complex to read") == 3
    assert "Traceback" not in caplog.text
