"""Work out what a home has been set up to send, and to which integration.

Automations and scripts, template helpers with actions, dashboard buttons, alerts,
voice commands (intent_script) and the instructions given to AI agents.

Reads the configuration Home Assistant has loaded. Nothing is run, no template is
rendered and no message text is kept: only which integration is on the receiving
end and which kinds of data go to it.

Two levels of certainty. **Certain**: the action itself carries it (text, a picture,
an entity's state in the message). **Likely**: it can be told from what sets the
automation off, such as fixed text sent when the last person leaves.

Never reads meaning into words a person wrote, so it works in any language.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass, field
import hashlib
from itertools import pairwise
import json
import logging
import re
import time
from typing import Any, Final

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.loader import Integration

from . import adapters
from .categories import (
    CATEGORY_LABELS,
    IMAGES,
    LOCATION,
    OCCUPANCY,
    EntityFacts,
    categorise,
)
from .const import CONNECTION_CLOUD, CONNECTION_UNKNOWN, EVIDENCE_LIKELY
from .scanner import Report, connection_for

_LOGGER = logging.getLogger(__name__)

TEXT: Final = "text"
AI_TEXT: Final = "ai_text"
VEHICLE: Final = "vehicle"
HELPER: Final = "helper"
EVERYTHING: Final = "everything"

# In display order. Kept apart from the record's categories: those describe what an
# integration holds, these what one home sends.
SENT_LABELS: Final[dict[str, str]] = {
    TEXT: "Message text",
    AI_TEXT: "AI-written text",
    HELPER: "Text kept in a helper",
    EVERYTHING: "Every entity's state",
    **CATEGORY_LABELS,
    IMAGES: "Images or video",
    VEHICLE: "Vehicles and number plates",
}

# The recipient when it can't be worked out.
UNKNOWN: Final = "unknown"

# Kinds of entity whose actions carry content, rather than switch something.
_CONTENT_DOMAINS: Final = frozenset(
    {"ai_task", "assist_satellite", "calendar", "conversation", "notify", "todo", "tts"}
)
# Actions in those that read, remove or tick off, and send nothing new.
_READS: Final = ("get_", "remove_", "delete_", "clear", "reload")
# Can go anywhere, and what they do is out of sight.
_OPAQUE: Final = frozenset(
    {"command_line", "pyscript", "python_script", "rest_command", "shell_command"}
)
# Only inside Home Assistant.
_INSIDE: Final = frozenset({"persistent_notification"})
_AI: Final = frozenset({"ai_task", "conversation"})

# Where an action is aimed, as opposed to what it carries.
_AIM_KEYS: Final = frozenset(
    {
        "agent_id",
        "area_id",
        "config_entry",
        "config_entry_id",
        "conversation_id",
        "device_id",
        "entity_id",
        "floor_id",
        "label_id",
        "media_player_entity_id",
        "target",
    }
)
_TARGET_KEYS: Final = ("entity_id", "device_id", "area_id", "floor_id", "label_id")
# Keys that hold something to say, in an integration's own actions.
_TEXT_KEYS: Final = frozenset(
    {
        "body",
        "caption",
        "content",
        "description",
        "instructions",
        "message",
        "payload",
        "prompt",
        "question",
        "summary",
        "text",
        "title",
    }
)
_IMAGE_KEYS: Final = frozenset(
    {
        "image",
        "image_entity",
        "image_file",
        "image_path",
        "images",
        "photo",
        "photos",
        "picture",
        "snapshot",
        "video",
        "video_file",
    }
)
# The Companion app fetches these from Home Assistant itself; the push service only
# carries the reference.
_PHONE_FETCHES: Final = frozenset(
    {"attachment", "audio", "clickAction", "entity_id", "image", "url", "video"}
)
# Messages the Companion app takes as instructions.
_PHONE_COMMANDS: Final = frozenset(
    {
        "clear_badge",
        "clear_notification",
        "delete_alert",
        "remove_channel",
        "request_location_update",
        "update_complications",
        "update_widgets",
    }
)
_PLATES: Final = frozenset(
    {"license_plate", "licence_plate", "number_plate", "numberplate", "plate"}
)
_NESTED: Final = (
    "sequence",
    "then",
    "else",
    "default",
    "choose",
    "parallel",
    "repeat",
    "actions",
)

# {% for state in states %}, with no domain named.
_ALL_STATES = re.compile(r"\bin\s+states\b(?!\s*[.(\[])")
# Starts at the beginning of a word only. Trying every letter of a long one, such as a
# code for an infrared remote, takes four times as long when it is twice the length.
_CHAIN = re.compile(r"(?<!\w)[A-Za-z_]\w*(?:\.\w+)+")
_NAME = re.compile(r"[A-Za-z_]\w*")
# A name that can be a variable: in left.entity, only "left" can.
_VARIABLE = re.compile(r"(?<![\w.])[A-Za-z_]\w*")
_PICTURE = re.compile(
    r"media-source://(camera|image)/|/api/(camera|image)_proxy|"
    r"\.(jpe?g|png|gif|webp|heic|mp4|mov|webm)(\?|$)",
    re.IGNORECASE,
)
_SPEECH = re.compile(r"media-source://tts/([\w.]+)")

# How many variables may be looked at for one automation or script. Everything runs in
# Home Assistant's own loop, so one that needs more is left unread and said to be. The
# largest public blueprint we know of, with 216 variables, needs about 7,000.
MAX_LOOKUPS: Final = 250_000
# Seconds for one automation or script, whatever the reason it is slow. Home Assistant
# waits that long at most. The slowest public blueprint needs about a tenth of one.
MAX_SECONDS: Final = 2.0
# Between two of them, Home Assistant gets its turn after this many seconds.
TURN_SECONDS: Final = 0.05


class TooComplexError(Exception):
    """One automation or script needs more work than a scan may do."""


@dataclass(frozen=True, slots=True)
class _Said:
    """What a text says, by itself or with the variables it uses."""

    certain: frozenset[str] = frozenset()
    likely: frozenset[str] = frozenset()
    # Names of text helpers met on the way.
    helpers: frozenset[str] = frozenset()
    # Variables it uses.
    uses: frozenset[str] = frozenset()


def _together(parts: list[_Said]) -> _Said:
    return _Said(
        frozenset().union(*(part.certain for part in parts)),
        frozenset().union(*(part.likely for part in parts)),
        frozenset().union(*(part.helpers for part in parts)),
        frozenset().union(*(part.uses for part in parts)),
    )


@dataclass(slots=True)
class Send:
    """What one automation sends to one integration."""

    to: str
    certain: set[str] = field(default_factory=set)
    likely: set[str] = field(default_factory=set)
    actions: set[str] = field(default_factory=set)
    # Names of text helpers whose content goes with it. Shown, never compared.
    helpers: set[str] = field(default_factory=set)
    # For the Companion app: which phones.
    entries: set[str] = field(default_factory=set)
    name: str = ""
    # False: whether it leaves the home can't be told.
    sure: bool = True


@dataclass(slots=True)
class Sender:
    """One thing the user set up, and everything it sends out of the home."""

    key: str
    kind: str
    entity_id: str
    name: str
    is_on: bool
    fingerprint: str | None
    sends: dict[str, Send] = field(default_factory=dict)
    # Sends something, but only to integrations that stay in the home.
    stays: bool = False
    # Version 0.2.1 and earlier couldn't read it.
    new_to_us: bool = False


def _body(config: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in config.items() if k not in ("alias", "description", "id")}


def mixed_keys(config: dict[str, Any]) -> bool:
    """Numbers, null and words as keys side by side, which 0.2.1 couldn't read."""
    try:
        json.dumps(_body(config), sort_keys=True, default=str)
    except TypeError:
        return True
    return False


def fingerprint(config: dict[str, Any]) -> str:
    """Tells whether a configuration was edited. Its name and notes don't count."""
    body = _body(config)
    try:
        text = json.dumps(body, sort_keys=True, default=str)
    except TypeError:
        # YAML allows numbers and words as keys side by side. They can't be sorted.
        text = json.dumps(_word_keys(body), sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def _word_keys(node: Any) -> Any:
    """The same, with every key as text. 1 and "1" stay different."""
    if isinstance(node, dict):
        return {repr(key): _word_keys(value) for key, value in node.items()}
    if isinstance(node, (list, tuple)):
        return [_word_keys(value) for value in node]
    return node


def _is_template(value: str) -> bool:
    # The last is how some custom cards write one.
    return "{{" in value or "{%" in value or "[[[" in value


def _strings(node: Any) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, (list, tuple, set)):
        for value in node:
            yield from _strings(value)


def _listed(value: Any) -> list[str]:
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(part) for part in value]
    return []


def _steps(node: Any) -> Iterator[dict[str, Any]]:
    """Every step of a sequence, however deeply nested, that isn't turned off."""
    if isinstance(node, (list, tuple)):
        for item in node:
            yield from _steps(item)
    elif isinstance(node, dict) and node.get("enabled") is not False:
        yield node
        # An action's own data can hold a key called "actions" (phone buttons).
        if not _action_name(node):
            for key in _NESTED:
                if key in node:
                    yield from _steps(node[key])


def _action_name(step: dict[str, Any]) -> str | None:
    for key in ("action", "service", "service_template"):
        if isinstance(step.get(key), str):
            return step[key]
    return None


class _Item:
    """One automation or script while it is being read."""

    def __init__(self, scan: Scan, item: adapters.ConfiguredItem) -> None:
        self.scan = scan
        config = item.config or {}
        self.before = [
            config.get(key)
            for key in ("trigger", "triggers", "condition", "conditions")
            if key in config
        ]
        self.triggers = [config[k] for k in ("trigger", "triggers") if k in config]
        actions = (
            config.get("sequence")
            if item.kind == "script"
            else [config[k] for k in ("action", "actions") if k in config]
        )
        self.steps = list(_steps(actions))
        self.variables: dict[str, list[Any]] = {}
        self.answers: set[str] = set()
        for source in (config, *self.steps):
            variables = source.get("variables")
            if isinstance(variables, dict) and not _action_name(source):
                for name, value in variables.items():
                    self.variables.setdefault(str(name), []).append(value)
        for step in self.steps:
            answer = step.get("response_variable")
            if (
                isinstance(answer, str)
                and (_action_name(step) or "").split(".")[0] in _AI
            ):
                self.answers.add(answer)
        self._trigger_categories: set[str] | None = None
        self._own: dict[str, _Said] = {}
        self._defined: dict[str, _Said] = {}
        self._with_variables: dict[str, _Said] = {}
        self._lookups = 0

    def trigger_categories(self) -> set[str]:
        """What the triggers are about."""
        if self._trigger_categories is None:
            self._trigger_categories = self._about(self.triggers)
        return self._trigger_categories

    def likely(self) -> set[str]:
        """What a message can give away just by being sent."""
        return self._about(self.before)

    def _about(self, node: Any) -> set[str]:
        found: set[str] = set()
        for text in _strings(node):
            found |= self.scan.categories_in(text)
        for part in _dicts(node):
            if (part.get("trigger") or part.get("platform")) in (
                "geo_location",
                "zone",
            ):
                found.add(LOCATION)
        # A camera that sets something off doesn't put its picture in the message.
        # Nor is what a helper holds sent because a condition looked at it.
        return found - {IMAGES, HELPER}

    def read(self, text: str) -> tuple[set[str], set[str]]:
        """Categories in one string, and in every variable it uses: certain, likely."""
        own = self._read_own(text)
        certain, likely = set(own.certain), set(own.likely)
        helpers = set(own.helpers)
        for name in own.uses:
            said = self._variable(name)
            certain |= said.certain
            likely |= said.likely
            helpers |= said.helpers
        self.scan.named |= helpers
        return certain, likely

    def _variable(self, name: str) -> _Said:
        """What a variable holds, with all it is made from. Worked out once.

        Each variable on the way is visited once, however many others use it.
        Following every route to it instead takes twice as long per variable added.
        """
        if name in self._with_variables:
            return self._with_variables[name]
        seen = {name}
        waiting = [name]
        parts: list[_Said] = []
        while waiting:
            self.scan.check_time()
            self._lookups += 1
            if self._lookups > MAX_LOOKUPS:
                raise TooComplexError
            part = self._definitions(waiting.pop())
            parts.append(part)
            waiting.extend(part.uses - seen)
            seen |= part.uses
        said = self._with_variables[name] = _together(parts)
        return said

    def _definitions(self, name: str) -> _Said:
        """What a variable says by itself, in all the places that set it. Read once."""
        if name not in self._defined:
            self._defined[name] = _together(
                [self._read_own(text) for text in _strings(self.variables[name])]
            )
        return self._defined[name]

    def _read_own(self, text: str) -> _Said:
        """What one string says by itself. Worked out once."""
        if not _is_template(text):
            return _Said()
        if text in self._own:
            return self._own[text]
        self.scan.check_time()
        # The names of helpers belong to this text, so keep them with it.
        outer, self.scan.named = self.scan.named, set()
        try:
            certain = set(self.scan.categories_in(text))
            helpers = frozenset(self.scan.named)
            likely: set[str] = set()
            if _ALL_STATES.search(text):
                certain.add(EVERYTHING)
            names = set(_NAME.findall(text))
            if names & self.answers:
                certain.add(AI_TEXT)
            if names & _PLATES:
                likely.add(VEHICLE)
            if "trigger" in names and re.search(r"\btrigger\b(?!\.id\b)", text):
                certain |= self.trigger_categories()
        finally:
            self.scan.named = outer
        said = _Said(
            frozenset(certain),
            frozenset(likely),
            helpers,
            frozenset(self.variables.keys() & set(_VARIABLE.findall(text))),
        )
        self._own[text] = said
        return said


def _dicts(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _dicts(value)
    elif isinstance(node, (list, tuple)):
        for value in node:
            yield from _dicts(value)


class Scan:
    """One pass over every automation and script."""

    def __init__(
        self, hass: HomeAssistant, templates: dict[str, dict[str, Any]] | None = None
    ) -> None:
        """Look things up once per pass."""
        self._templates = templates or {}
        self._derived: dict[str, set[str]] = {}
        # Text helpers met while reading one step.
        self.named: set[str] = set()
        self.hass = hass
        self.entities = er.async_get(hass)
        self.devices = dr.async_get(hass)
        self._scripts: dict[str, adapters.ConfiguredItem] = {}
        self._script_sends: dict[str, dict[str, Send]] = {}
        self._reading: set[str] = set()
        # Scripts that need too much work. What calls one can't be read either.
        self._too_complex: set[str] = set()
        self._stop_at = float("inf")

    def check_time(self) -> None:
        """Give up on this automation or script when it has had its time."""
        if time.monotonic() > self._stop_at:
            raise TooComplexError

    # --- What it is about ---

    def categories_in(self, text: str) -> set[str]:
        """Categories of the entities a string names."""
        found: set[str] = set()
        for chain in _CHAIN.findall(text):
            parts = chain.split(".")
            for domain, object_id in pairwise(parts):
                if domain == "states":
                    # states.person: every person.
                    if category := categorise(EntityFacts(f"{object_id}.any")):
                        found.add(category)
                    continue
                found |= self._entity_categories(f"{domain}.{object_id}")
        # Device triggers name an entity by its registry id.
        if (
            not found
            and re.fullmatch(r"[0-9a-f]{32}", text)
            and (entry := self.entities.async_get(text))
        ):
            found |= self._entity_categories(entry.entity_id)
        return found

    def _entity_categories(self, entity_id: str, depth: int = 0) -> set[str]:
        entry = self.entities.async_get(entity_id)
        state = self.hass.states.get(entity_id)
        if entry is None and state is None:
            return set()
        if state and depth < 3 and self._platform(entity_id) in (None, "group"):
            members = state.attributes.get("entity_id")
            if isinstance(members, (list, tuple)):
                return {
                    category
                    for member in members
                    for category in self._entity_categories(str(member), depth + 1)
                }
        device_class = (
            (entry.device_class or entry.original_device_class) if entry else None
        )
        if device_class is None and state:
            device_class = state.attributes.get("device_class")
        domain = entity_id.split(".", 1)[0]
        if domain == "zone" or (
            domain == "event" and device_class in ("doorbell", "motion")
        ):
            return {OCCUPANCY}
        if (
            entry
            and entry.platform == "mobile_app"
            and entry.unique_id.endswith("geocoded_location")
        ):
            return {LOCATION}
        if domain == "input_text":
            self.named.add(state.name if state else entity_id)
            return {HELPER}
        category = categorise(
            adapters.entity_facts(self.entities, entry, device_class)
            if entry
            else EntityFacts(entity_id, device_class)
        )
        return ({category} if category else set()) | self._from_sources(
            entity_id, entry
        )

    def _from_sources(self, entity_id: str, entry: er.RegistryEntry | None) -> set[str]:
        """What a helper gives away because of what it is calculated from."""
        source = self._templates.get(entity_id)
        if source is None and entry is not None:
            source = adapters.helper_sources(self.hass, entry.config_entry_id)
        if source is None:
            return set()
        if entity_id not in self._derived:
            self._derived[entity_id] = set()  # So that a circle of helpers ends.
            found: set[str] = set()
            for text in _strings(source):
                found |= self.categories_in(text)
            # A camera's state in a calculation isn't its picture.
            self._derived[entity_id] = found - {IMAGES}
        if HELPER in self._derived[entity_id]:
            state = self.hass.states.get(entity_id)
            self.named.add(state.name if state else entity_id)
        return self._derived[entity_id]

    # --- Who receives it ---

    def _platform(self, entity_id: str) -> str | None:
        entry = self.entities.async_get(entity_id)
        return entry.platform if entry else None

    def _owners(
        self, entity_ids: set[str], depth: int = 0
    ) -> list[tuple[str, str | None]]:
        """(integration, config entry) behind each entity, through groups."""
        owners: list[tuple[str, str | None]] = []
        for entity_id in entity_ids:
            entry = self.entities.async_get(entity_id)
            state = self.hass.states.get(entity_id)
            members = state.attributes.get("entity_id") if state else None
            if (
                isinstance(members, (list, tuple))
                and depth < 3
                and (entry is None or entry.platform == "group")
            ):
                owners += self._owners({str(m) for m in members}, depth + 1)
            elif entry is not None:
                owners.append((entry.platform, entry.config_entry_id))
            elif entity_id != "conversation.home_assistant":
                owners.append((UNKNOWN, None))
        return owners

    def _recipients(  # noqa: PLR0911
        self, domain: str, service: str, step: dict[str, Any], data: dict[str, Any]
    ) -> list[tuple[str, str | None]]:
        """Which integrations an action hands its content to."""
        if domain not in _CONTENT_DOMAINS:
            return [(domain, None)]

        if domain == "notify" and service not in ("send_message", "reload"):
            if service == "persistent_notification":
                return [("persistent_notification", None)]
            owners = adapters.notify_service_owners(self.hass, service)
            return [
                (owner, self._phone(target) if owner == "mobile_app" else None)
                for owner, target in owners
            ] or [(UNKNOWN, None)]
        if domain == "tts" and service.endswith("_say"):
            return [(service.removesuffix("_say"), None)]
        if domain == "conversation":
            return self._agent(data.get("agent_id"))

        target = step.get("target")
        aim = {
            key: value
            for source in (step, data, target if isinstance(target, dict) else {})
            for key in _TARGET_KEYS
            if (value := source.get(key))
        }
        if domain == "ai_task" and not aim:
            preferred = adapters.preferred_ai_task_entity(self.hass)
            aim = {"entity_id": preferred} if preferred else {}
        if isinstance(target, str) or any(_is_template(t) for t in _strings(aim)):
            return [(UNKNOWN, None)]
        if "entity_id" in aim:
            aim["entity_id"] = _listed(aim["entity_id"])
        named = set(aim.get("entity_id") or ())
        if "all" in named:
            named = set(self.hass.states.async_entity_ids(domain))
        elif aim:
            named = {
                e
                for e in adapters.target_entities(self.hass, aim) | named
                if e.startswith((f"{domain}.", "group."))
            }
        return self._owners(named) or [(UNKNOWN, None)]

    def _agent(self, agent: Any) -> list[tuple[str, str | None]]:
        if agent is None or agent in ("homeassistant", "conversation.home_assistant"):
            return []  # Home Assistant's own agent.
        if not isinstance(agent, str) or _is_template(agent):
            return [(UNKNOWN, None)]
        if "." in agent:
            return self._owners({agent})
        entry = self.hass.config_entries.async_get_entry(agent)
        return [(entry.domain, agent)] if entry else [(UNKNOWN, None)]

    def _phone(self, webhook_id: str | None) -> str | None:
        for entry in self.hass.config_entries.async_entries("mobile_app"):
            if webhook_id and entry.data.get("webhook_id") == webhook_id:
                return entry.entry_id
        return None

    # --- What it carries ---

    def _content(
        self, item: _Item, domain: str, to: str, data: dict[str, Any]
    ) -> tuple[set[str], set[str]] | None:
        """Categories an action's data holds: certain, likely. None if no content."""
        own_action = domain not in _CONTENT_DOMAINS
        certain: set[str] = set()
        likely: set[str] = set()
        carried = {k: v for k, v in data.items() if k not in _AIM_KEYS}
        if to == "mobile_app":
            message = str(carried.get("message") or carried.get("title") or "")
            if message in _PHONE_COMMANDS or message.startswith("command_"):
                return None
            if isinstance(extra := carried.get("data"), dict):
                carried["data"] = {
                    k: v for k, v in extra.items() if k not in _PHONE_FETCHES
                }
        for part in _dicts(carried):
            for key, value in part.items():
                if value in (None, "", [], {}):
                    continue
                if key in _TEXT_KEYS and isinstance(value, str):
                    certain.add(TEXT)
                elif key in _IMAGE_KEYS or (
                    key == "media_content_type"
                    and str(value).startswith(("image", "video"))
                ):
                    certain.add(IMAGES)
        for text in _strings(carried):
            if _PICTURE.search(text) or (
                not _is_template(text) and self.categories_in(text) == {IMAGES}
            ):
                certain.add(IMAGES)
            more, maybe = item.read(text)
            certain |= more
            likely |= maybe
        if not own_action and not certain and carried:
            certain.add(TEXT)
        return (certain, likely) if certain else None

    def sends(self, configured: adapters.ConfiguredItem) -> dict[str, Send]:
        """Everything one item hands to an integration."""
        if configured.to:
            return self._instructions(configured)
        item = _Item(self, configured)
        outer = self.named
        found: dict[str, Send] = {}
        about = item.likely()
        for step in item.steps:
            self.check_time()
            self.named = set()
            for to, entry_id, certain, likely, action in self._step(item, step):
                send = found.setdefault(to, Send(to))
                send.certain |= certain
                send.likely |= likely | about
                send.actions.add(action)
                if HELPER in certain:
                    send.helpers |= self.named
                if entry_id:
                    send.entries.add(entry_id)
        self.named = outer
        for send in found.values():
            send.likely -= send.certain
        return found

    def _instructions(self, configured: adapters.ConfiguredItem) -> dict[str, Send]:
        """What an AI agent is told with every question, beyond fixed words."""
        item = _Item(self, configured)
        self.named = set()
        certain: set[str] = set()
        likely: set[str] = set()
        for text in _strings(configured.config):
            more, maybe = item.read(text)
            certain |= more
            likely |= maybe
        if not certain or configured.to is None:
            return {}
        return {
            configured.to: Send(
                configured.to,
                {TEXT, *certain},
                likely - certain,
                {"prompt"},
                helpers=set(self.named),
            )
        }

    def _step(  # noqa: PLR0911, PLR0912
        self, item: _Item, step: dict[str, Any]
    ) -> Iterator[tuple[str, str | None, set[str], set[str], str]]:
        name = _action_name(step)
        data: dict[str, Any] = {}
        for key in ("data", "data_template"):
            if isinstance(step.get(key), dict):
                data |= step[key]
        if name is None:
            yield from self._device_step(item, step)
            return
        if _is_template(name) or "." not in name:
            # Only when it carries something: a templated light.turn_on doesn't.
            if content := self._content(item, UNKNOWN, UNKNOWN, data):
                yield UNKNOWN, None, *content, "template"
            return
        domain, service = name.lower().split(".", 1)
        if domain == "script":
            yield from self._script_step(item, service, step, data)
            return
        if domain in _OPAQUE:
            content = self._content(item, domain, domain, data) or (set(), set())
            yield domain, None, *content, name
            return
        if domain == "media_player" and service == "play_media":
            for text in _strings(data):
                if spoken := _SPEECH.search(text):
                    engine = spoken[1]
                    owners = (
                        self._owners({engine}) if "." in engine else [(engine, None)]
                    )
                    certain, likely = item.read(text)
                    for to, entry_id in owners:
                        yield to, entry_id, certain | {TEXT}, likely, name
            return
        if domain in _CONTENT_DOMAINS and service.startswith(_READS):
            return
        if not self.hass.services.has_service(domain, service):
            if domain in _CONTENT_DOMAINS and (
                content := self._content(item, domain, UNKNOWN, data)
            ):
                yield UNKNOWN, None, *content, name
            return
        if domain not in _CONTENT_DOMAINS and not self._is_integration(domain):
            return
        for to, entry_id in self._recipients(domain, service, step, data):
            if content := self._content(item, domain, to, data):
                yield to, entry_id, *content, name

    def _is_integration(self, domain: str) -> bool:
        """An integration's own action, not one that switches entities."""
        return domain not in self.hass.data.get("entity_components", {})

    def _device_step(
        self, item: _Item, step: dict[str, Any]
    ) -> Iterator[tuple[str, str | None, set[str], set[str], str]]:
        """A device action, such as "Send a notification" to a phone."""
        domain = step.get("domain")
        if not isinstance(domain, str) or "device_id" not in step:
            return
        data = {k: v for k, v in step.items() if k not in ("domain", "type")}
        entry_id = None
        if domain == "mobile_app":
            device = self.devices.async_get(str(step["device_id"]))
            entry_id = adapters.device_entry_id(device) if device else None
        elif domain not in _CONTENT_DOMAINS:
            return
        if content := self._content(item, domain, domain, data):
            if domain == "mobile_app":
                yield domain, entry_id, *content, f"{domain}.notify"
            else:
                entity = self.entities.async_get(str(step.get("entity_id")))
                to = entity.platform if entity else UNKNOWN
                yield to, None, *content, f"{domain}.device"

    def _script_step(
        self, item: _Item, service: str, step: dict[str, Any], data: dict[str, Any]
    ) -> Iterator[tuple[str, str | None, set[str], set[str], str]]:
        """What is handed to a script goes wherever that script sends things."""
        if service in ("reload", "turn_off", "toggle"):
            return
        targets = [f"script.{service}"]
        if service == "turn_on":
            target = step.get("target")
            aim = target if isinstance(target, dict) else {}
            targets = _listed(
                aim.get("entity_id") or data.get("entity_id") or step.get("entity_id")
            )
            variables = data.get("variables")
            data = variables if isinstance(variables, dict) else {}
        if not data:
            return
        certain: set[str] = set()
        likely: set[str] = set()
        for text in _strings(data):
            more, maybe = item.read(text)
            certain |= more
            likely |= maybe
            if _PICTURE.search(text):
                certain.add(IMAGES)
        for script in targets:
            for send in self.script_sends(script).values():
                for entry_id in send.entries or {None}:
                    yield (
                        send.to,
                        entry_id,
                        certain or {TEXT},
                        set(likely),
                        script,
                    )

    def script_sends(self, entity_id: str) -> dict[str, Send]:
        """What a script sends, worked out once; a script that calls itself adds nothing."""
        if entity_id in self._script_sends:
            return self._script_sends[entity_id]
        if entity_id in self._too_complex:
            raise TooComplexError
        if entity_id not in self._scripts or entity_id in self._reading:
            return {}
        self._reading.add(entity_id)
        try:
            found = self.sends(self._scripts[entity_id])
        except TooComplexError:
            self._too_complex.add(entity_id)
            raise
        finally:
            self._reading.discard(entity_id)
        self._script_sends[entity_id] = found
        return found

    async def async_run(self, items: list[adapters.ConfiguredItem]) -> list[Sender]:
        """Read them all. One that can't be read has no fingerprint.

        Home Assistant gets a turn in between, so a home with a lot of them, or several
        slow ones, never waits for more than one.
        """
        self._scripts = {
            i.entity_id: i for i in items if i.kind == "script" and i.config
        }
        senders = [
            Sender(item.key, item.kind, item.entity_id, item.name, item.is_on, None)
            for item in items
        ]
        # Scripts first: an automation that calls one shouldn't spend its time on it.
        order = sorted(range(len(items)), key=lambda n: items[n].kind != "script")
        turn = time.monotonic()
        for n in order:
            if items[n].config is not None:
                self._read(items[n], senders[n])
            if time.monotonic() - turn > TURN_SECONDS:
                await asyncio.sleep(0)
                turn = time.monotonic()
        return senders

    def _read(self, item: adapters.ConfiguredItem, sender: Sender) -> None:
        """Fill in what one of them sends."""
        self._stop_at = time.monotonic() + MAX_SECONDS
        try:
            sends = (
                self.script_sends(item.entity_id)
                if item.kind == "script"
                else self.sends(item)
            )
            sender.sends = {
                to: Send(
                    to,
                    set(s.certain),
                    set(s.likely),
                    set(s.actions),
                    set(s.helpers),
                    set(s.entries),
                )
                for to, s in sends.items()
            }
            sender.fingerprint = fingerprint(item.config or {})
            sender.new_to_us = mixed_keys(item.config or {})
        except TooComplexError:
            _LOGGER.warning(
                "%s is too complex to read, so what it sends isn't shown",
                item.entity_id or item.key,
            )
        except Exception:
            # A gap is better than no report.
            _LOGGER.exception("Could not read %s", item.entity_id)
        finally:
            self._stop_at = float("inf")


async def async_scan_automations(
    hass: HomeAssistant, report: Report
) -> tuple[list[Sender], set[str]] | None:
    """Everything the user set up, with only the sends that leave the home."""
    items = adapters.automations_and_scripts(hass)
    if items is None:
        return None
    templates = adapters.template_entities(hass)
    others, read = await adapters.other_senders(hass, templates)
    senders = await Scan(hass, templates).async_run([*items, *others])
    records = {r.domain: r for r in report.integrations}
    wanted = {to for s in senders for to in s.sends if to != UNKNOWN}
    integrations = await adapters.integrations(hass, wanted) if wanted else {}

    def leaves(send: Send) -> bool | None:  # noqa: PLR0911
        if send.to in _INSIDE:
            return False
        if send.to == UNKNOWN or send.to in _OPAQUE:
            return None
        if send.to == "mobile_app":
            return bool(adapters.cloud_push_phones(hass, send.entries))
        if record := records.get(send.to):
            sure = record.evidence != EVIDENCE_LIKELY
            return record.leaves_home if sure or not record.leaves_home else None
        integration = integrations.get(send.to)
        if not isinstance(integration, Integration):
            return None
        connection = connection_for(integration.iot_class)
        if connection == CONNECTION_UNKNOWN:
            # Parts of Home Assistant itself (logbook, system log) declare nothing.
            return False if integration.is_built_in else None
        return connection == CONNECTION_CLOUD

    for sender in senders:
        kept: dict[str, Send] = {}
        for to, send in sender.sends.items():
            out = leaves(send)
            if out is False:
                continue
            integration = integrations.get(to)
            send.name = integration.name if isinstance(integration, Integration) else to
            send.sure = out is True
            kept[to] = send
        sender.stays = bool(sender.sends) and not kept
        sender.sends = kept
    return senders, read | {"automation", "script"}


def sort_sent(categories: set[str]) -> list[str]:
    """In display order."""
    order = list(SENT_LABELS)
    return sorted((c for c in categories if c in SENT_LABELS), key=order.index)
