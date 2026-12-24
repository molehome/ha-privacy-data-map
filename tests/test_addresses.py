"""Where integrations go, by one set of rules for all of them.

The names below are invented on purpose: nothing may depend on which integration it is.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from unittest.mock import patch

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    async_capture_events,
    mock_integration,
)

from custom_components.privacy_data_map import adapters, addresses
from custom_components.privacy_data_map.addresses import (
    HOME,
    INTERNET,
    OWN,
    Found,
    Places,
    Reader,
    hosts_in_code,
    judge_addresses,
    read_yaml,
)
from custom_components.privacy_data_map.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.privacy_data_map.endpoints import load_suffixes

OUT = "https://api.vendor.org/postcode/AB12?key=hunter2"
AT_HOME = "http://10.1.2.3:8765/api"
PLACES = Places.make(load_suffixes(), ["https://ha.smith.co.uk:8123", None])


def _read(settings, domain="anything") -> Found:
    reader = Reader(domain, PLACES)
    reader.read(settings)
    return reader.found


# --- Finding addresses ---


@pytest.mark.parametrize(
    ("settings", "hosts"),
    [
        ({"resource": AT_HOME}, {"10.1.2.3": HOME}),
        ({"url": OUT}, {"api.vendor.org": INTERNET}),
        ({"url": "  https://user:pw@Vendor.org.:8443/\n"}, {"vendor.org": INTERNET}),
        ({"url": "https://vendor.org/?at={{ now() }}"}, {"vendor.org": INTERNET}),
        # A whole URL is one, whatever the setting is called.
        ({"stream": "rtsp://cam.vendor.org/1"}, {"cam.vendor.org": INTERNET}),
        ({"a": [{"b": {"broker": "mqtt.vendor.org"}}]}, {"mqtt.vendor.org": INTERNET}),
        ({"mqttHost": "mqtt.vendor.org:8883"}, {"mqtt.vendor.org": INTERNET}),
        ({"host": "8.8.8.8"}, {"8.8.8.8": INTERNET}),
        ({"ip_address": "2606:4700::1"}, {"2606:4700::1": INTERNET}),
        ({"host": "fd00::1"}, {"fd00::1": HOME}),
        ({"url": "http://[fd00::1]:80/"}, {"fd00::1": HOME}),
        ({"host": "localhost"}, {"localhost": HOME}),
        ({"url": "ws://core-matter:5580/ws"}, {"core-matter": HOME}),
        ({"host": "printer.local"}, {"printer.local": HOME}),
        ({"host": "fritz.box"}, {"fritz.box": HOME}),
        ({"host": "notfritz.box"}, {"notfritz.box": INTERNET}),
        # A home address in a public name, and the user's own domain.
        (
            {"url": "https://192-168-1-5.ab12.plex.direct:32400"},
            {"192-168-1-5.ab12.plex.direct": HOME},
        ),
        ({"url": "https://nvr.smith.co.uk"}, {"nvr.smith.co.uk": OWN}),
        # Not told apart from words, or not where it goes.
        ({"server": "europe"}, {}),
        ({"host": "0.0.0.0"}, {}),
        ({"host": "100.64.1.2"}, {}),
        ({"address": "AA:BB:CC:DD:EE:FF"}, {}),
        ({"address": "ann@vendor.org"}, {}),
        ({"username": "ann@vendor.org", "name": "vendor.org"}, {}),
        ({"source_entity": "script.run", "entity_id": "camera.tv"}, {}),
        (
            {
                "webhook_url": OUT,
                "external_url": OUT,
                "icon": OUT,
                "entity_picture": OUT,
            },
            {},
        ),
        ({"message": OUT, "headers": {"Referer": OUT}}, {}),
        ({"path": "file:///config/x", "media": "media-source://camera/x"}, {}),
        ({"url": "http://[bad", "host": "a..b", "port": 80, "x": None}, {}),
    ],
)
def test_addresses(settings, hosts) -> None:
    """Every way to write one, and what only looks like one."""
    found = _read(settings)
    assert found.hosts == hosts
    assert not found.open_ended
    assert len(found.facts) == len(hosts)


@pytest.mark.parametrize(
    "settings",
    [
        {"url": "{{ states('input_text.address') }}"},
        {"url": "http://{{ host }}/x"},
        {"resource": "https://{{ name }}.vendor.org/x"},
        {"host": "{% if a %}b{% endif %}"},
        {"command": "python3 send.py"},
        {"switches": {"x": {"command_on": "/config/on.sh"}}},
    ],
)
def test_open_ended(settings) -> None:
    """What only a template or a command knows stays in doubt."""
    found = _read(settings)
    assert found.open_ended
    assert found.hosts == {}
    assert found.facts


def test_words_that_look_like_commands() -> None:
    """A remote's button names aren't shell commands."""
    for settings in ({"command": "TV_ON"}, {"payload_command": "a b"}):
        assert not _read(settings).open_ended


@pytest.mark.parametrize("value", [None, "x", [], ["x"], {}, {"a": None}, 3])
def test_odd_configuration(value) -> None:
    """Half-written YAML never fails, and shows no addresses."""
    config = {"some_thing": value, "some_command": value}
    setup = read_yaml(config, set(config), PLACES)
    assert setup.domains == set(config)
    assert not any(found.hosts for found in setup.found.values())


def test_yaml_places() -> None:
    """The same integration, however it was written in YAML."""
    for config in (
        {"thing": [{"resource": OUT}]},
        {"thing kitchen": {"url": OUT}},
        {"sensor": [{"platform": "thing", "resource": OUT}]},
        {"sensor 2": {"platform": "thing", "resource": OUT}},
        {"thing": {"my_action": {"url": OUT}}},
        {"thing_command": {"tell": f"curl -s '{OUT}' | cat"}},
    ):
        setup = read_yaml(config, {"thing", "thing_command", "sensor"}, PLACES)
        found = next(f for d, f in setup.found.items() if d.startswith("thing"))
        assert found.hosts == {"api.vendor.org": INTERNET}


def test_what_only_reads() -> None:
    """A sensor brings data in. A switch or a notification also sends."""
    for config, expected in (
        ({"thing": [{"resource": OUT}]}, True),
        ({"sensor": [{"platform": "thing"}]}, True),
        ({"notify": [{"platform": "thing"}]}, False),
        ({"thing": [], "switch": [{"platform": "thing"}]}, False),
        ({"thing": [{"sensor": {}}, {"notify": {}}]}, False),
    ):
        assert ("thing" in read_yaml(config, {"thing"}, PLACES).read_only) is expected


def test_code(tmp_path: Path) -> None:
    """Calls in code count. Links, comments and docstrings don't."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text('A = "https://in-tests.org"')
    (tmp_path / "broken.py").write_text("def (")
    (tmp_path / "api.py").write_text(
        '''"""See https://in-docstring.org."""
# https://in-comment.org
BASE = "https://api.vendor.org/v1"
REGION = f"https://{region}.cloud.vendor2.org:443/x"
OLD = "wss://%s.push.vendor3.org/x"
WHOLE = f"https://{host}/x"
DOCS = "https://docs.vendor-help.org/x"
HELP = "https://www.home-assistant.io/x"
CODE = "https://github.com/a/b"
PAGES = "https://thing.github.io/x"
MANUAL = "https://support.vendor4.org/x"
API_DOCS = "https://vendor5-api-docs.vendor5.org/x"
SITE = "https://www.vendor6.org/"
HINT = "http://192.168.4.1"
MINE = "https://nvr.smith.co.uk"
TEXT = "Read more at https://in-text.org"
'''
    )
    links = ("https://docs.vendor-help.org", None)
    assert hosts_in_code(tmp_path, links, PLACES) == {
        "api.vendor.org",
        "cloud.vendor2.org",
        "push.vendor3.org",
    }


# --- The rules ---


@pytest.mark.parametrize(
    ("declared", "hosts", "open_ended", "code", "seen", "expected"),
    [
        ("local", {}, False, False, False, ("local", "declared")),
        ("local", {"a": HOME}, False, False, False, ("local", "declared")),
        ("local", {"a": OWN}, False, False, False, ("local", "declared")),
        ("local", {"a": HOME, "b": INTERNET}, False, False, False, ("cloud", "likely")),
        ("local", {"b": INTERNET}, True, False, False, ("cloud", "likely")),
        ("local", {"a": HOME}, True, False, False, ("unknown", "unknown")),
        ("local", {}, True, False, True, ("cloud", "likely")),
        # Its own alert handles one that says it's local.
        ("local", {}, False, False, True, ("local", "declared")),
        ("unknown", {}, False, False, False, ("unknown", "unknown")),
        ("unknown", {}, False, True, False, ("cloud", "likely")),
        ("unknown", {"a": HOME}, False, True, False, ("cloud", "likely")),
        ("unknown", {"a": HOME}, False, False, False, ("local", "likely")),
        ("unknown", {"a": HOME}, False, False, True, ("cloud", "likely")),
        ("unknown", {"a": HOME}, True, False, False, ("unknown", "unknown")),
        ("unknown", {}, False, False, True, ("cloud", "likely")),
    ],
)
def test_rules(  # noqa: PLR0917
    declared, hosts, open_ended, code, seen, expected
) -> None:
    """Never "local" on a guess when there is any sign of the internet."""
    found = Found(hosts, {"x.org"} if code else set(), open_ended)
    verdict = judge_addresses(declared, found, seen=seen)
    assert (verdict.connection, verdict.evidence) == expected


def test_no_integration_is_named() -> None:
    """The rules hold for every integration, so none may be mentioned in the code."""
    source = Path(addresses.__file__).read_text()
    code = re.sub(r'""".*?"""|#[^\n]*', "", source, flags=re.S)
    listed = json.loads(
        (Path(addresses.__file__).parent / "endpoints.json").read_text()
    )["integrations"]
    names = {*listed, "rest", "rest_command", "command_line", "shell_command"}
    assert not {n for n in names if re.search(rf"[\"' ]{n}[\"' ]", code)}


# --- In a home ---


async def _scan(hass, coordinator, config, running=("rest", "command_line")):
    adapters.forget_yaml(hass)
    hass.config.components.update(running)
    await _again(coordinator, config)


async def _again(coordinator, config):
    async def read(_hass):
        return config

    with patch("homeassistant.config.async_hass_config_yaml", side_effect=read):
        await coordinator.async_refresh()


def _row(coordinator, domain):
    row = next(i for i in coordinator.data.integrations if i.domain == domain)
    return row.connection, row.evidence, row.leaves_home


def _custom(hass, domain, iot_class=None):
    manifest = {"iot_class": iot_class} if iot_class else {}
    mock_integration(
        hass, MockModule(domain, partial_manifest=manifest), built_in=False
    )


async def _send(client, command, **extra):
    await client.send_json_auto_id({"type": f"privacy_data_map/{command}", **extra})
    return await client.receive_json()


async def test_built_in_sender_pointed_outside(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """Graphite says it's local, also when the server is on the internet."""
    coordinator = loaded.runtime_data
    running = ("graphite",)
    await _scan(hass, coordinator, {"graphite": {"host": "10.0.0.2"}}, running)
    assert _row(coordinator, "graphite") == ("local", "declared", False)
    await _scan(hass, coordinator, {"graphite": {"host": "g.vendor.org"}}, running)
    assert _row(coordinator, "graphite") == ("cloud", "likely", True)


async def test_set_up_in_the_interface(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """The same rules read config entries, their options and subentries."""
    coordinator = loaded.runtime_data
    await _scan(hass, coordinator, {})
    events = async_capture_events(hass, "privacy_data_map_new_flow")
    _custom(hass, "says_local", "local_push")
    _custom(hass, "says_nothing")
    entry = MockConfigEntry(domain="says_local", data={"host": "10.0.0.2"})
    entry.add_to_hass(hass)
    MockConfigEntry(domain="says_nothing", data={"host": "10.0.0.3"}).add_to_hass(hass)
    await coordinator.async_refresh()
    assert _row(coordinator, "says_local") == ("local", "declared", False)
    assert _row(coordinator, "says_nothing") == ("local", "likely", False)
    assert not events

    hass.config_entries.async_update_entry(entry, options={"broker": "b.vendor.org"})
    await coordinator.async_refresh()
    assert _row(coordinator, "says_local") == ("cloud", "likely", True)
    assert [e.data["flow"] for e in events] == ["integration:says_local"]


async def test_update_raises_no_alert_but_a_change_does(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """Reading addresses is our correction. A new one leaving home is news."""
    coordinator = loaded.runtime_data
    events = async_capture_events(hass, "privacy_data_map_new_flow")
    # As 0.2.0b16 left it.
    coordinator.baseline["relabelled"] = ["mobile_app_push", "yaml_addresses"]
    coordinator.baseline["setups"] = {}
    _custom(hass, "says_local", "local_push")
    MockConfigEntry(domain="says_local", data={"url": OUT}).add_to_hass(hass)
    out, home = {"rest": [{"resource": OUT}]}, {"rest": [{"resource": AT_HOME}]}

    # The file can't be read yet: still no alert for the one in the interface.
    adapters.forget_yaml(hass)
    with patch("homeassistant.config.async_hass_config_yaml", side_effect=ValueError):
        await coordinator.async_refresh()
    await _scan(hass, coordinator, out)
    assert _row(coordinator, "rest") == ("cloud", "likely", True)
    assert _row(coordinator, "says_local") == ("cloud", "likely", True)
    assert not events

    await _scan(hass, coordinator, home)
    assert _row(coordinator, "rest") == ("local", "declared", False)
    await _scan(hass, coordinator, out)
    assert [e.data["flow"] for e in events] == ["integration:rest"]


async def test_learning_more_raises_no_alert(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """DNS settling an unknown says something about us, not about the home."""
    coordinator = loaded.runtime_data
    _custom(hass, "says_nothing")
    MockConfigEntry(domain="says_nothing").add_to_hass(hass)
    await _scan(hass, coordinator, {})
    assert _row(coordinator, "says_nothing")[0] == "unknown"
    events = async_capture_events(hass, "privacy_data_map_new_flow")

    class Dns:
        open_alerts = 0

        def probable_owners(self):
            return {"says_nothing"}

    coordinator.dns = Dns()
    await _scan(hass, coordinator, {})
    coordinator.dns = None
    assert _row(coordinator, "says_nothing") == ("cloud", "likely", True)
    assert not events


async def test_reload_reads_again(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    """Reloading any integration takes effect without a restart."""
    coordinator = loaded.runtime_data
    await _scan(hass, coordinator, {"rest": [{"resource": AT_HOME}]})
    out = {"rest": [{"resource": OUT}]}
    await _again(coordinator, out)
    assert _row(coordinator, "rest")[0] == "local", "kept until a reload"
    hass.services.async_register("whatever", "reload", lambda call: None)
    await hass.services.async_call("whatever", "reload", blocking=True)
    await hass.async_block_till_done()
    await _again(coordinator, out)
    assert _row(coordinator, "rest")[0] == "cloud"


async def test_hosts_reach_only_the_panel(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_ws_client, hass_storage
) -> None:
    """Shown to administrators; not in the report, diagnostics, storage or entities."""
    coordinator = loaded.runtime_data
    _custom(hass, "says_local", "local_push")
    MockConfigEntry(domain="says_local", data={"host": "10.7.7.7"}).add_to_hass(hass)
    await _scan(hass, coordinator, {"rest": [{"resource": OUT}, {"resource": AT_HOME}]})
    result = (await _send(await hass_ws_client(hass), "report"))["result"]
    # Nothing to decide for the one that says it's local and is.
    assert result["addresses"] == {
        "rest": [
            {"host": "10.1.2.3", "where": "home"},
            {"host": "api.vendor.org", "where": "internet"},
        ]
    }
    for secret in ("AB12", "hunter2", "10.7.7.7"):
        assert secret not in json.dumps(result)
    elsewhere = json.dumps(
        [
            result["report"],
            await async_get_config_entry_diagnostics(hass, loaded),
            hass_storage["privacy_data_map.baseline"],
            [state.as_dict() for state in hass.states.async_all()],
        ],
        default=str,
    )
    for host in ("api.vendor.org", "10.1.2.3", "10.7.7.7"):
        assert host not in elsewhere


async def test_answers(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_ws_client, hass_storage
) -> None:
    """The user can settle an unknown, undo it, and is asked again after a change."""
    coordinator = loaded.runtime_data
    events = async_capture_events(hass, "privacy_data_map_new_flow")
    config = {"command_line": [{"sensor": {"command": "python3 a.py"}}]}
    await _scan(hass, coordinator, config)
    client = await hass_ws_client(hass)
    before = coordinator.data.as_dict()["summary"]["unknown"]

    async def answer(choice, domain="command_line"):
        return await _send(client, "connection_answer", domain=domain, choice=choice)

    summary = (await answer("home"))["result"]["report"]["summary"]
    assert summary["unknown"] == before - 1
    assert _row(coordinator, "command_line") == ("local", "told", False)
    # It promised nothing itself, so a lookup by it is no broken promise.
    assert coordinator.connections()["command_line"] == "unknown"

    # A different answer needs no undo first, and isn't news to the one who gave it.
    await answer("internet")
    assert _row(coordinator, "command_line") == ("cloud", "told", True)
    assert not events
    stored = hass_storage["privacy_data_map.baseline"]["data"]
    assert stored["answers"]["command_line"]["choice"] == "internet"
    assert "a.py" not in json.dumps(stored)

    # Kept over a restart.
    await coordinator.async_load_baseline()
    await _scan(hass, coordinator, config)
    assert _row(coordinator, "command_line")[1] == "told"

    await answer("clear")
    assert _row(coordinator, "command_line")[0] == "unknown"
    assert "integration:command_line" not in coordinator.baseline["acknowledged"]

    await answer("home")
    changed = {"command_line": [{"sensor": {"command": "python3 b.py"}}]}
    await _scan(hass, coordinator, changed)
    assert _row(coordinator, "command_line")[0] == "unknown"


async def test_a_guess_can_be_corrected(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """A server at home under a public name: say so once, until there's a new one."""
    coordinator = loaded.runtime_data
    one = {"rest": [{"resource": "https://nas.jones.org"}]}
    await _scan(hass, coordinator, one)
    assert _row(coordinator, "rest") == ("cloud", "likely", True)
    with patch("homeassistant.config.async_hass_config_yaml", return_value=one):
        assert await coordinator.async_answer("rest", "home")
    assert _row(coordinator, "rest") == ("local", "told", False)
    # Removing one asks nothing. Adding one does.
    await _scan(hass, coordinator, {"rest": []})
    assert await coordinator.async_answer("rest", "home") is False
    await _scan(hass, coordinator, one)
    assert _row(coordinator, "rest")[1] == "told"
    await _scan(hass, coordinator, {"rest": [*one["rest"], {"resource": OUT}]})
    assert _row(coordinator, "rest") == ("cloud", "likely", True)


async def test_declaring_wins_over_an_answer(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """One that declares nothing can be settled. If it says cloud later, that wins."""
    coordinator = loaded.runtime_data
    _custom(hass, "says_nothing")
    MockConfigEntry(domain="says_nothing").add_to_hass(hass)
    await coordinator.async_refresh()
    assert await coordinator.async_answer("says_nothing", "home")
    assert _row(coordinator, "says_nothing") == ("local", "told", False)
    _custom(hass, "says_nothing", "cloud_polling")
    await coordinator.async_refresh()
    assert _row(coordinator, "says_nothing") == ("cloud", "declared", True)


async def test_answer_refused(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_ws_client, hass_admin_user
) -> None:
    """Not where the connection is known, not for nonsense, and only for admins."""
    client = await hass_ws_client(hass)
    for domain in ("hive", "not_here"):
        msg = await _send(client, "connection_answer", domain=domain, choice="home")
        assert msg["error"]["code"] == "not_found"
    msg = await _send(client, "connection_answer", domain="hive", choice="maybe")
    assert msg["error"]["code"] == "invalid_format"
    assert loaded.runtime_data.baseline["answers"] == {}
    hass_admin_user.groups = []
    msg = await _send(client, "connection_answer", domain="hive", choice="home")
    assert msg["error"]["code"] == "unauthorized"


async def test_answers_of_the_previous_beta(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_storage
) -> None:
    """0.2.0b16 kept one fingerprint of another kind. Those are asked again."""
    coordinator = loaded.runtime_data
    stored = hass_storage["privacy_data_map.baseline"]["data"]
    stored["answers"] = {"command_line": {"choice": "home", "basis": "abc"}}
    await coordinator.async_load_baseline()
    assert coordinator.baseline["answers"] == {}
