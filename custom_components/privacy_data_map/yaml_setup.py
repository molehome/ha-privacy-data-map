"""What configuration.yaml says about where YAML-only integrations go.

REST sensors and commands go to whatever address the user gave them, so their manifests
can't say. The addresses can. Only the host of each is kept, and only in memory: a path
or query may hold a postcode or a key. Nothing is looked up and no template is run.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
import hashlib
import re
from typing import Any, Final

from .self_hosted import host_of, is_home_address

# Integrations whose addresses can be read.
_WITH_ADDRESSES: Final = frozenset({"rest", "rest_command"})
# Their manifests say local, but the address or command is the user's.
ANYWHERE: Final = _WITH_ADDRESSES | {"command_line", "shell_command"}

# Up to the first slash. What follows doesn't change where it goes.
_AUTHORITY = re.compile(r"\s*(https?://[^/?#\\\s]+)", re.IGNORECASE)
# Platforms that only read. The others (notify, switch) also send.
_READ_ONLY: Final = frozenset({"binary_sensor", "sensor"})


@dataclass(slots=True)
class YamlSetup:
    """The integrations named in configuration.yaml that are running."""

    domains: set[str]
    # Integration to its hosts and whether each is on the user's own network.
    hosts: dict[str, dict[str, bool]] = field(default_factory=dict)
    # Those with an address only a template can tell.
    templated: set[str] = field(default_factory=set)
    # Those that only bring data in.
    read_only: set[str] = field(default_factory=set)
    # A fingerprint of each one's configuration, so that an answer lapses with a change.
    basis: dict[str, str] = field(default_factory=dict)

    def goes_out(self, domain: str) -> bool | None:
        """Whether it leaves the home, or None if its addresses don't settle that."""
        hosts = self.hosts.get(domain, {})
        if not all(hosts.values()):
            return True
        return None if domain in self.templated or not hosts else False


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


def _addresses(domain: str, where: str, value: Any) -> Iterator[Any]:
    if domain == "rest_command":
        for command in value.values() if isinstance(value, dict) else ():
            if isinstance(command, dict):
                yield command.get("url")
        return
    for part in _parts(value):
        if isinstance(part, dict):
            yield part.get("resource") or part.get("resource_template")
            if where == "switch" and part.get("state_resource"):
                yield part["state_resource"]


def read_setup(config: Mapping[str, Any], running: set[str]) -> YamlSetup:
    """Read the configuration, keeping only what the class above holds."""
    setup = YamlSetup(domains=set())
    raw: dict[str, list[str]] = {}
    sends: set[str] = set()
    for domain, where, value in _used(config):
        if domain not in running:
            continue
        setup.domains.add(domain)
        if domain not in ANYWHERE:
            continue
        raw.setdefault(domain, []).append(f"{where}:{value!r}")
        for part in _parts(value) if where == domain else ():
            if isinstance(part, dict) and set(part) & {"notify", "switch", "cover"}:
                sends.add(domain)
        if where != domain and where not in _READ_ONLY:
            sends.add(domain)
        if domain not in _WITH_ADDRESSES:
            continue
        for address in _addresses(domain, where, value):
            found = _AUTHORITY.match(address) if isinstance(address, str) else None
            host = host_of(found[1]) if found and "{" not in found[1] else None
            if host:
                setup.hosts.setdefault(domain, {})[host] = is_home_address(
                    host_url(host)
                )
            else:
                setup.templated.add(domain)
    setup.read_only = (raw.keys() & {"command_line", "rest"}) - sends
    setup.basis = {
        domain: hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]
        for domain, parts in raw.items()
    }
    return setup


def host_url(host: str) -> str:
    """A host as a URL; an IPv6 address needs its brackets back."""
    return f"http://[{host}]" if ":" in host else f"http://{host}"
