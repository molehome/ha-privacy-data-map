"""Where an integration goes, worked out from the addresses it holds.

One set of rules for every integration, with no list of names. Used when its manifest
says "local" or nothing at all, because the user decides where it really goes: a REST
sensor, a message broker, a metrics server. In order:

1. An internet address in its setup (YAML or the interface): likely goes out.
2. A command, or an address only a template can tell: can't be told.
3. It says it is local: it is.
4. It says nothing, but its own code holds internet addresses: likely goes out.
5. It says nothing, but is set up with an address at home: likely stays.

Nothing is looked up and no template is run. Only hosts are kept, in memory: the rest of
an address may hold a postcode or a key. What is stored is a fingerprint of each.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
import hashlib
import ipaddress
import logging
from pathlib import Path
import re
from typing import Any, Final

from .code_search import source_files
from .const import (
    CONNECTION_CLOUD,
    CONNECTION_LOCAL,
    CONNECTION_UNKNOWN,
    EVIDENCE_DECLARED,
    EVIDENCE_LIKELY,
    EVIDENCE_UNKNOWN,
)
from .endpoints import PublicSuffixes, normalise, personal_in
from .self_hosted import host_of, is_home_address

_LOGGER = logging.getLogger(__name__)

# Where a host is.
HOME: Final = "home"
# Under the domain Home Assistant itself is reached at: the user's own.
OWN: Final = "own"
INTERNET: Final = "internet"

# Words in a setting's name. What people call an address:
_ADDRESS: Final = frozenset(
    [
        "address",
        "addresses",
        "broker",
        "endpoint",
        "host",
        "hostname",
        "hosts",
        "ip",
        "resource",
        "server",
        "servers",
        "uri",
        "url",
        "urls",
    ]
)
# An address others use to come in, one the browser opens, or plain text:
_NOT_CALLED: Final = frozenset(
    [
        "avatar",
        "body",
        "callback",
        "cloudhook",
        "comment",
        "content",
        "description",
        "docs",
        "documentation",
        "entity",
        "external",
        "headers",
        "help",
        "icon",
        "id",
        "instructions",
        "json",
        "logo",
        "message",
        "params",
        "payload",
        "picture",
        "prompt",
        "redirect",
        "text",
        "title",
        "topic",
        "unique",
        "value",
        "webhook",
    ]
)
_COMMAND: Final = re.compile(r"(command|cmd)(_(on|off|state|open|close|stop))?")
# Schemes that reach another machine. file:// and media-source:// don't.
_SCHEMES: Final = (
    r"(?:https?|wss?|mqtts?|tcp|udp|tls|ssl|rtsps?|rtmps?|ftps?|sftp|ldaps?|rediss?"
    r"|postgres(?:ql)?|mysql|mariadb|influxdb|socket|telnet)"
)
_URL = re.compile(rf"{_SCHEMES}://([^\s/?#\\\"'<>|]+)", re.IGNORECASE)
_WHOLE_URL = re.compile(rf"\s*{_URL.pattern}", re.IGNORECASE)
_BARE = re.compile(r"([A-Za-z0-9._-]+)(?::\d{1,5})?(?:/\S*)?")
_WORDS = re.compile(r"[A-Z]?[a-z0-9]+|[A-Z]+")
_TEMPLATE = re.compile(r"{{|{%")
# A home address written into a public name: 192-168-1-5.example.direct.
_EMBEDDED = re.compile(r"^(?:[\w-]+\.)??(\d{1,3}([.-])\d{1,3}\2\d{1,3}\2\d{1,3})\.")
_LOOPBACK_NAMES: Final = frozenset({"localhost"})
# Public-looking names that home routers answer to themselves.
_ROUTERS: Final = (
    ".asusrouter.com",
    ".fritz.box",
    ".router.asus.com",
    ".routerlogin.net",
    ".tplinkmodem.net",
    ".tplinkwifi.net",
)

# Platforms and blocks that only bring data in. The others also send.
_READS: Final = frozenset({"binary_sensor", "sensor"})
_SENDS: Final = frozenset(
    [
        "climate",
        "cover",
        "fan",
        "light",
        "lock",
        "media_player",
        "notify",
        "switch",
        "valve",
    ]
)
# Links that code holds without calling them, beside its own manifest's.
_LINKS: Final = (
    ".apps.apple.com",
    ".example.com",
    ".example.net",
    ".example.org",
    ".github.com",
    ".github.io",
    ".githubusercontent.com",
    ".home-assistant.io",
    ".itunes.apple.com",
    ".play.google.com",
    ".readthedocs.io",
    ".w3.org",
    ".wikipedia.org",
)
_FOR_READING = re.compile(
    r"([\w-]+-)?(blog|community|dev|developers?|docs?|forum|help|manual|support|wiki)"
    r"(-[\w-]+)?\."
)


def _words(name: Any) -> set[str]:
    return {word.lower() for word in _WORDS.findall(str(name))}


@dataclass(slots=True)
class Places:
    """Tells home from internet."""

    suffixes: PublicSuffixes
    # Registrable domains of Home Assistant's own addresses.
    own: frozenset[str] = frozenset()

    @classmethod
    def make(cls, suffixes: PublicSuffixes, own_urls: Iterable[str | None]) -> Places:
        """The user's own domains come from Home Assistant's network settings."""
        hosts = (normalise(host_of(url) or "") for url in own_urls)
        own = {suffixes.registrable(host) for host in hosts if host}
        return cls(suffixes, frozenset(name for name in own if name))

    def where(  # noqa: PLR0911
        self, host: str, *, short_names: bool
    ) -> str | None:
        """Where a host is, or None if that can't be told from its name."""
        host = normalise(host)
        try:
            ip = ipaddress.ip_address(host.split("%", 1)[0])
        except ValueError:
            pass
        else:
            if is_home_address(_url(host)):
                return HOME
            # Neither: an address to listen on, or one a VPN company hands out.
            return INTERNET if ip.is_global and not ip.is_multicast else None
        if "." not in host:
            return HOME if host in _LOOPBACK_NAMES or (short_names and host) else None
        if is_home_address(_url(host)) or f".{host}".endswith(_ROUTERS):
            return HOME
        if (found := _EMBEDDED.match(host)) and is_home_address(
            _url(found[1].replace("-", "."))
        ):
            return HOME
        if (domain := self.suffixes.registrable(host)) is None:
            return None
        return OWN if domain in self.own else INTERNET


def _url(host: str) -> str:
    return f"http://[{host}]" if ":" in host else f"http://{host}"


@dataclass(slots=True)
class Found:
    """What one integration's setup and code show."""

    # Host to where it is.
    hosts: dict[str, str] = field(default_factory=dict)
    # Hosts in its own code. All on the internet.
    code: set[str] = field(default_factory=set)
    # Has a command, or an address only a template can tell.
    open_ended: bool = False
    # Fingerprints of all of it. An answer holds until there is a new one.
    facts: set[str] = field(default_factory=set)

    def note_fact(self, domain: str, value: str) -> None:
        """Remember that this was here, without what it was."""
        digest = hashlib.sha256(f"{domain}\n{value}".encode()).hexdigest()
        self.facts.add(digest[:12])

    @property
    def goes_out(self) -> bool:
        """Whether its setup holds an internet address."""
        return INTERNET in self.hosts.values()


@dataclass(slots=True)
class Reader:
    """Reads one integration's settings."""

    domain: str
    places: Places
    found: Found = field(default_factory=Found)

    def _host(self, host: str, *, short_names: bool) -> None:
        if where := self.places.where(host, short_names=short_names):
            self.found.hosts[normalise(host)] = where
            self.found.note_fact(self.domain, normalise(host))

    def _open_ended(self, value: str) -> None:
        self.found.open_ended = True
        self.found.note_fact(self.domain, value)

    def _authority(self, authority: str) -> None:
        if "{" in authority:
            self._open_ended(authority)
        elif host := host_of(f"http://{authority}"):
            self._host(host, short_names=True)

    def _text(self, key: str, text: str, *, command: bool) -> None:
        if command:
            self._open_ended(text)
            for authority in _URL.findall(text):
                self._authority(authority)
            return
        words = _words(key)
        if words & _NOT_CALLED and not words & {"resource"}:
            return
        if found := _WHOLE_URL.match(text):
            self._authority(found[1])
        elif not words & _ADDRESS:
            return
        elif _TEMPLATE.search(text):
            self._open_ended(text)
        else:
            text = text.strip()
            try:
                ipaddress.ip_address(text)
            except ValueError:
                bare = _BARE.fullmatch(text)
                text = bare[1] if bare else ""
            if text:
                self._host(text, short_names=False)

    def read(self, value: Any, key: str = "", *, commands: bool = False) -> None:
        """Read a setting and everything below it."""
        if isinstance(value, Mapping):
            for key_, item in value.items():
                name = str(key_)
                if isinstance(item, str):
                    # "TV_ON" is a button on a remote, unless commands are what
                    # the integration is for.
                    shell = bool(_COMMAND.fullmatch(name)) and bool(
                        "command" in _words(self.domain)
                        or re.search(r"[\s/]", item.strip())
                    )
                    self._text(name, item, command=commands or shell)
                elif not _words(name) & {"headers", "params", "payload"}:
                    self.read(item, name)
        elif isinstance(value, (list, tuple, set)):
            for item in value:
                self.read(item, key)
        elif isinstance(value, str):
            self._text(key, value, command=False)


# --- configuration.yaml -----------------------------------------------------------


@dataclass(slots=True)
class YamlSetup:
    """The integrations named in configuration.yaml that are running."""

    found: dict[str, Found] = field(default_factory=dict)
    # Those that only bring data in.
    read_only: set[str] = field(default_factory=set)
    # Every public domain anywhere in it, running or not. Sharing leaves them out.
    names: set[str] = field(default_factory=set)

    @property
    def domains(self) -> set[str]:
        """Their names."""
        return set(self.found)


def _parts(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


def _used(config: Mapping[str, Any]) -> Iterator[tuple[str, str, Any]]:
    """Every (integration, where it was named, its configuration)."""
    for key, value in config.items():
        # "sensor kitchen" is another "sensor".
        name = str(key).split(" ", 1)[0]
        yield name, name, value
        for part in _parts(value):
            if isinstance(part, dict) and isinstance(part.get("platform"), str):
                yield part["platform"], name, part


def read_yaml(
    config: Mapping[str, Any], running: set[str], places: Places
) -> YamlSetup:
    """Read the configuration, keeping only what the classes above hold."""
    setup = YamlSetup(names=personal_in(config, places.suffixes))
    sends: set[str] = set()
    for domain, where, value in _used(config):
        if domain not in running:
            continue
        reader = Reader(domain, places, setup.found.setdefault(domain, Found()))
        # An integration for commands (shell_command) is a list of them.
        reader.read(value, commands="command" in _words(domain))
        inside = {
            str(k) for part in _parts(value) if isinstance(part, dict) for k in part
        }
        if where not in _READS | {domain} or inside & _SENDS:
            sends.add(domain)
    setup.read_only = setup.domains - sends
    return setup


# --- Code -------------------------------------------------------------------------


def _urls(source: bytes) -> Iterator[str]:
    """Hosts of the URLs in Python code. Not in docstrings or comments."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return
    # Docstrings, and the pieces of f-strings, which are read as a whole.
    skipped = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }
    texts: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            skipped.update(id(part) for part in node.values)
            texts.append(
                "".join(
                    str(part.value) if isinstance(part, ast.Constant) else "{}"
                    for part in node.values
                )
            )
    texts.extend(
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in skipped
    )
    for text in texts:
        if not (found := _WHOLE_URL.match(text)):
            continue
        # https://{region}.api.example.com: what follows the gap is enough.
        host = re.split(r"\{[^{}]*\}|%s", found[1].rpartition("@")[2])[-1]
        if host.startswith("www.") and not text[found.end() :].strip("/"):
            continue  # A home page, to show.
        yield host.rpartition(":")[0] if re.search(r":\d*$", host) else host


def hosts_in_code(path: Path, links: Iterable[str | None], places: Places) -> set[str]:
    """Internet hosts that an integration's own code calls, as far as can be told.

    links are the addresses in its manifest: its documentation, not where it goes.
    Blocking: run in an executor.
    """
    registrable = places.suffixes.registrable
    skipped = {registrable(normalise(host_of(link) or "")) for link in links}
    found: set[str] = set()
    for source in source_files(path, ".py"):
        for host in _urls(source):
            name = normalise(host).lstrip(".")
            if (domain := registrable(name)) is None or domain in skipped | places.own:
                continue
            if f".{name}".endswith(_LINKS) or _FOR_READING.match(name):
                continue
            if places.where(name, short_names=False) == INTERNET:
                found.add(name)
    return found


# --- The rules --------------------------------------------------------------------


@dataclass(slots=True)
class Verdict:
    """Where an integration goes, how that is known, and a note for the user."""

    connection: str
    evidence: str
    note: str | None = None


OUT_NOTE: Final = "Set up with an address on the internet"
CODE_NOTE: Final = (
    "It doesn't say how it connects, but its code holds internet addresses"
)
HOME_NOTE: Final = (
    "It doesn't say how it connects. It is set up with an address on your own network, "
    "and its code holds none on the internet"
)
OPEN_NOTE: Final = "It runs a command or template of yours, which can go anywhere"
SEEN_NOTE: Final = (
    "It doesn't say how it connects, but Home Assistant looked up an internet address "
    "that is probably its"
)


def judge_addresses(  # noqa: PLR0911
    declared: str, found: Found, *, seen: bool = False
) -> Verdict:
    """Apply the rules above to one that doesn't say it is a cloud integration.

    seen says that the user's DNS server showed a lookup that is probably its.
    """
    if found.goes_out:
        return Verdict(CONNECTION_CLOUD, EVIDENCE_LIKELY, OUT_NOTE)
    if declared == CONNECTION_LOCAL and not found.open_ended:
        return Verdict(CONNECTION_LOCAL, EVIDENCE_DECLARED)
    if found.code:
        return Verdict(CONNECTION_CLOUD, EVIDENCE_LIKELY, CODE_NOTE)
    if seen:
        return Verdict(CONNECTION_CLOUD, EVIDENCE_LIKELY, SEEN_NOTE)
    if found.open_ended:
        return Verdict(CONNECTION_UNKNOWN, EVIDENCE_UNKNOWN, OPEN_NOTE)
    if found.hosts:
        return Verdict(CONNECTION_LOCAL, EVIDENCE_LIKELY, HOME_NOTE)
    return Verdict(CONNECTION_UNKNOWN, EVIDENCE_UNKNOWN)
