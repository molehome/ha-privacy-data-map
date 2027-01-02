"""Automations nobody would write in a test: huge, deep, in circles, or malformed.

Everything here runs in Home Assistant's own loop, so being slow is as bad as being wrong:
issue #24 froze real homes with a blueprint that gave the right answer, in the end.
"""

from __future__ import annotations

import asyncio
import importlib
import pkgutil
import random
import re
import time

from homeassistant.core import HomeAssistant
import pytest

from custom_components import privacy_data_map
from custom_components.privacy_data_map import automation_scan
from custom_components.privacy_data_map.adapters import ConfiguredItem
from custom_components.privacy_data_map.automation_scan import Scan, Sender


def item(config: dict, name: str = "a", kind: str = "automation") -> ConfiguredItem:
    """One as Home Assistant has loaded it."""
    return ConfiguredItem(f"{kind}:{name}", kind, f"{kind}.{name}", name, True, config)


def say(message: object) -> dict:
    """A notification."""
    return {"action": "notify.someone", "data": {"message": message}}


async def read(hass: HomeAssistant, *items: ConfiguredItem) -> list[Sender]:
    """Scan them, and fail when Home Assistant would have had to wait."""
    started = time.monotonic()
    senders = await Scan(hass).async_run(list(items))
    # Generous, for slow test machines. Each of these took minutes or more when it was wrong.
    assert time.monotonic() - started < 5
    return senders


# Units that make a pattern start again at every character, if it can.
UNITS = ("a", "a1f0", "a.", "a_", "a-", "aA", "1.", "{{ ", "in ", "http://", "/", "x/")


def patterns() -> list:
    """Every pattern searched for anywhere in a text, in the whole integration."""
    # These two are only ever tried at the start of a text, which is quick.
    at_start = {"_WHOLE_URL", "_FOR_READING"}
    found = []
    for module in pkgutil.iter_modules(privacy_data_map.__path__):
        loaded = importlib.import_module(f"{privacy_data_map.__name__}.{module.name}")
        found += [
            pytest.param(value, id=f"{module.name}.{name}")
            for name, value in vars(loaded).items()
            if isinstance(value, re.Pattern) and name not in at_start
        ]
    return found


@pytest.mark.parametrize("pattern", patterns())
def test_long_words_are_quick(pattern: re.Pattern) -> None:
    """Twice the text may take twice as long, not four times."""
    for unit in UNITS:
        text: str | bytes = unit * (60_000 // len(unit))
        if isinstance(pattern.pattern, bytes):
            text = text.encode()
        started = time.monotonic()
        for _ in pattern.finditer(text):
            pass
        assert time.monotonic() - started < 2, unit


async def test_a_very_long_word(hass: HomeAssistant) -> None:
    """Such as a code for an infrared remote, next to something that is sent."""
    hass.states.async_set("person.ann", "home")
    message = "{{ states('person.ann') }} " + "a1f0" * 50_000
    (sender,) = await read(hass, item({"actions": [say(message)]}))
    assert sender.sends["unknown"].certain >= {"location"}


async def test_very_deep(hass: HomeAssistant) -> None:
    """Steps and data inside each other."""
    hass.states.async_set("person.ann", "home")
    steps: list = [say("{{ states('person.ann') }}")]
    data: object = "{{ states('person.ann') }}"
    for _ in range(60):
        steps = [{"choose": [{"sequence": steps}]}]
        data = {"data": [data]}
    first, second = await read(
        hass, item({"actions": steps}), item({"actions": [say(data)]}, "b")
    )
    assert first.sends["unknown"].certain >= {"location"}
    assert second.sends["unknown"].certain >= {"location"}
    # Too deep to read at all: said to be unread, and the next one still is.
    for _ in range(20_000):
        data = [data]
    gone, fine = await read(
        hass, item({"actions": [say(data)]}), item({"actions": steps}, "b")
    )
    assert gone.fingerprint is None
    assert fine.sends


async def test_scripts_in_a_circle(hass: HomeAssistant) -> None:
    """Each calls all the others, and sends something itself."""
    names = [f"s{n}" for n in range(40)]
    scripts = [
        item(
            {
                "sequence": [
                    *(
                        {"action": f"script.{other}", "data": {"x": 1}}
                        for other in names
                    ),
                    say("Hi"),
                ]
            },
            name,
            "script",
        )
        for name in names
    ]
    senders = await read(hass, *scripts)
    assert all(sender.sends for sender in senders)


async def test_out_of_time(hass: HomeAssistant, monkeypatch, caplog) -> None:
    """Slow for a reason nobody thought of: given up, said so, and the rest is read."""
    slow = Scan.categories_in

    def _slow(self: Scan, text: str) -> set[str]:
        if "slow" in text:
            time.sleep(0.02)
        return slow(self, text)

    monkeypatch.setattr(Scan, "categories_in", _slow)
    monkeypatch.setattr(automation_scan, "MAX_SECONDS", 0.2)
    many = [say(f"{{{{ slow{n} }}}}") for n in range(1000)]
    started = time.monotonic()
    first, second = await read(
        hass, item({"actions": many}), item({"actions": [say("Hi")]}, "b")
    )
    assert time.monotonic() - started < 2
    assert first.fingerprint is None
    assert second.sends
    assert "automation.a is too complex to read" in caplog.text


async def test_home_assistant_gets_its_turn(hass: HomeAssistant, monkeypatch) -> None:
    """Many slow ones after each other don't add up to one long wait."""
    monkeypatch.setattr(Scan, "sends", lambda self, configured: time.sleep(0.03) or {})
    longest, done = 0.0, False

    async def _other_work() -> None:
        nonlocal longest
        last = time.monotonic()
        while not done:
            await asyncio.sleep(0)
            longest = max(longest, time.monotonic() - last)
            last = time.monotonic()

    work = hass.async_create_task(_other_work())
    await asyncio.sleep(0)
    await Scan(hass).async_run([item({"actions": []}, str(n)) for n in range(50)])
    done = True
    await work
    assert longest < 0.75  # 1.5 seconds without a turn


KEYS = [
    "action",
    "service",
    "data",
    "data_template",
    "target",
    "entity_id",
    "variables",
    "choose",
    "sequence",
    "then",
    "else",
    "repeat",
    "parallel",
    "default",
    "message",
    "enabled",
    "v1",
    "domain",
    "device_id",
    "agent_id",
    "response_variable",
    "trigger",
]
WORDS = [
    "{{ a.b }}",
    "{{ v1 }}",
    "{{",
    "{% for s in states %}",
    "[[[ x ]]]",
    "states.person.x",
    "script.a",
    "all",
    ",",
    "x",
    "",
    "{{ trigger }}",
    "notify.a",
    "ai_task.b",
    "script.turn_on",
    "media_player.play_media",
]


def anything(luck: random.Random, depth: int = 0) -> object:
    """Whatever YAML can hold."""
    kind = luck.randrange(10 if depth < 4 else 7)
    if kind < 4:
        return luck.choice(WORDS)
    if kind < 7:
        return luck.choice([None, True, False, 0, -1, 2.5])
    if kind == 7:
        return [anything(luck, depth + 1) for _ in range(luck.randrange(4))]
    return {
        luck.choice([*KEYS, 1, None]): anything(luck, depth + 1)
        for _ in range(luck.randrange(5))
    }


async def test_malformed(hass: HomeAssistant, caplog) -> None:
    """The same 3,000 each time. None may raise an error."""
    luck = random.Random(24)
    made = [
        {
            **{key: anything(luck) for key in ("triggers", "conditions", "variables")},
            "actions": [
                {"action": luck.choice(WORDS), "data": anything(luck)},
                anything(luck),
            ],
        }
        for _ in range(3000)
    ]
    await read(hass, *(item(config, str(n)) for n, config in enumerate(made)))
    assert "Could not read" not in caplog.text


def test_numbers_and_words_as_keys() -> None:
    """A mapping such as {1: on, default: off}. An edit still shows."""
    one = automation_scan.fingerprint({"variables": {1: "on", "default": "off"}})
    assert one == automation_scan.fingerprint(
        {"variables": {"default": "off", 1: "on"}, "alias": "x"}
    )
    assert one != automation_scan.fingerprint({"variables": {1: "on", "default": "on"}})
    # What is stored for everything else must not change: it would look edited.
    assert automation_scan.fingerprint({"actions": [{"delay": 1}]}) == (
        "41db078d4c91d85b555c49ede11fa4da2b41001ee1e416b6d0c636990fe84a84"
    )
