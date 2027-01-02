"""Work out which integration a DNS lookup belongs to, from bundled data.

Everything here is offline. The hostname data (endpoints.json) is built from
kb/endpoints by scripts/build_endpoints.py; see docs/DNS-INTEGRATION.md for the
order in which evidence is checked.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlsplit

ENDPOINTS_FILE = Path(__file__).parent / "endpoints.json"
SUFFIX_FILE = Path(__file__).parent / "public_suffixes.txt"

# Stands for Home Assistant itself in a list of owners.
HOME_ASSISTANT = "homeassistant"
# The Marketplace is part of Home Assistant's own traffic, not a separate owner.
_PART_OF_HOME_ASSISTANT = frozenset({"hacs", "marketplace", HOME_ASSISTANT})

STEP_HOME_ASSISTANT = "homeassistant"
STEP_MATCHED = "matched"
STEP_SETTINGS = "settings"
STEP_CODE = "code"
STEP_DOMAIN = "domain"
STEP_LEARNED = "learned"
# Learned by at least ten other homes that chose to share it.
STEP_OBSERVED = "observed"
STEP_TIMING = "timing"
# Known for an integration that isn't set up here.
STEP_NOT_SET_UP = "not_set_up"
STEP_NONE = "none"

# Kinds that say an integration is expected to call the host.
_CALLED = frozenset({"vendor", "auth", "telemetry", "optional"})

# From the beginning of a word only, or a long one takes very long.
_NAME_RE = re.compile(r"(?<![a-z0-9_-])[a-z0-9_-]+(?:\.[a-z0-9_-]+)+")
_HOST_RE = re.compile(r"^(?=.{4,253}$)[a-z0-9_-]{1,63}(\.[a-z0-9_-]{1,63})+$")


@dataclass(frozen=True, slots=True)
class Attribution:
    """Who a lookup probably belongs to, and the evidence for it."""

    step: str = STEP_NONE
    owners: tuple[str, ...] = ()
    # The third-party service behind an optional feature, not the vendor.
    optional: bool = False


def normalise(name: str) -> str:
    """Lower case, no trailing dot."""
    return name.strip().rstrip(".").lower()


class PublicSuffixes:
    """The Public Suffix List, to find the registrable part of a name."""

    def __init__(self, rules: Iterable[str]) -> None:
        """Index the rules."""
        self._plain: set[str] = set()
        self._wild: set[str] = set()
        self._except: set[str] = set()
        # Names a company runs for its customers, such as s3.amazonaws.com. They
        # are looked up in their own right, unlike co.uk.
        self._private: set[str] = set()
        self._private_wild: set[str] = set()
        private = False
        for rule in rules:
            private = private or rule == "// PRIVATE"
            if rule.startswith("//") or not rule:
                continue
            name = rule.encode("idna").decode() if not rule.isascii() else rule
            if name.startswith("!"):
                self._except.add(name[1:])
            elif name.startswith("*."):
                self._wild.add(name[2:])
                if private:
                    self._private_wild.add(name[2:])
            else:
                self._plain.add(name)
                if private:
                    self._private.add(name)

    def registrable(self, host: str) -> str | None:
        """example.co.uk for a.b.example.co.uk; None for local or invalid names."""
        if not _HOST_RE.match(host) or host.endswith((".arpa", ".onion")):
            return None
        if host in self._private:
            return host
        labels = host.split(".")
        for i in range(len(labels)):
            name = ".".join(labels[i:])
            if name in self._except:
                return name
            if name in self._plain or ".".join(labels[i + 1 :]) in self._wild:
                return ".".join(labels[i - 1 :]) if i else None
        return None

    def under_private(self, domain: str) -> bool:
        """Whether customers of one company get names here, as with duckdns.org."""
        parent = domain.partition(".")[2]
        return (
            domain in self._private
            or parent in self._private
            or parent.partition(".")[2] in self._private_wild
        )


def load_suffixes() -> PublicSuffixes:
    """Read the bundled list. Blocking: run in an executor."""
    return PublicSuffixes(SUFFIX_FILE.read_text(encoding="utf-8").splitlines())


def _under(host: str, parent: str) -> bool:
    return host == parent or host.endswith("." + parent)


@dataclass(slots=True)
class Matcher:
    """Match hostnames against the bundled data."""

    suffixes: PublicSuffixes
    integrations: dict[str, dict[str, Any]]
    own: dict[str, dict[str, Any]]
    shared: tuple[str, ...]
    observed: dict[str, str] = field(default_factory=dict)
    _exact: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    _suffix: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    _domains: dict[str, set[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Index hosts by name, and vendors by registrable domain."""
        for domain, data in self.integrations.items():
            for host, spec in data["hosts"].items():
                kind, _, match = spec.partition(" ")
                index = self._suffix if match else self._exact
                index.setdefault(host, []).append((domain, kind))
                if kind == "vendor" and not self.is_shared(host):
                    self._add_domain(self.suffixes.registrable(host), domain)
            for vendor in data["vendor_domains"]:
                if not self.is_shared(vendor):
                    self._add_domain(self.suffixes.registrable(vendor), domain)
        for host, spec in self.own.items():
            index = self._suffix if spec["suffix"] else self._exact
            index.setdefault(host, []).append((HOME_ASSISTANT, "vendor"))

    def _add_domain(self, registrable: str | None, owner: str) -> None:
        if registrable:
            self._domains.setdefault(registrable, set()).add(owner)

    @classmethod
    def load(cls) -> Matcher:
        """Read the bundled files. Blocking: run in an executor."""
        raw = json.loads(ENDPOINTS_FILE.read_text(encoding="utf-8"))
        return cls(
            suffixes=load_suffixes(),
            integrations=raw["integrations"],
            own=raw["homeassistant"],
            shared=tuple(raw["shared"]),
            observed=raw["observed"],
        )

    def is_shared(self, host: str) -> bool:
        """A shared cloud or CDN host, which can't name an integration."""
        return any(_under(host, suffix) for suffix in self.shared)

    def group(self, host: str) -> str | None:
        """What a host is kept under: its registrable domain, or itself if shared.

        None means the name isn't a public one and should be ignored.
        """
        registrable = self.suffixes.registrable(host)
        if registrable is None:
            return None
        return host if self.is_shared(host) else registrable

    def purpose(self, host: str) -> str | None:
        """What Home Assistant itself uses a host for."""
        while host:
            if spec := self.own.get(host):
                return str(spec["purpose"])
            host = host.partition(".")[2]
        return None

    def known(
        self,
        host: str,
        installed: set[str],
        settings: Mapping[str, set[str]],
        own_hosts: Mapping[str, str],
    ) -> Attribution | None:
        """Home Assistant's own list, the hostname data, then users' settings.

        settings maps an integration to the hostnames in its configuration, and
        own_hosts a hostname to whoever is known to use it here.
        """
        if owner := own_hosts.get(host):
            own = owner == HOME_ASSISTANT
            return Attribution(STEP_HOME_ASSISTANT if own else STEP_MATCHED, (owner,))
        # The most specific listing wins: exact, then the longest suffix.
        if found := self._called(host, self._exact, installed, settings, host):
            return found
        name = host
        while name:
            if found := self._called(name, self._suffix, installed, settings, host):
                return found
            name = name.partition(".")[2]
        owners = tuple(sorted(d for d in installed if host in settings.get(d, ())))
        return Attribution(STEP_SETTINGS, owners) if owners else None

    def _called(
        self,
        name: str,
        index: dict[str, list[tuple[str, str]]],
        installed: set[str],
        settings: Mapping[str, set[str]],
        host: str,
    ) -> Attribution | None:
        owners: dict[str, str] = {}
        for domain, kind in index.get(name, ()):
            if domain not in installed and domain != HOME_ASSISTANT:
                continue
            # Selectable hosts depend on what the user picked, so they count only
            # if the integration's settings name them.
            if kind in _CALLED or (
                kind == "selectable" and host in settings.get(domain, ())
            ):
                owners[domain] = kind
        if HOME_ASSISTANT in owners:
            for part in _PART_OF_HOME_ASSISTANT - {HOME_ASSISTANT}:
                owners.pop(part, None)
        if not owners:
            return None
        if set(owners) == {HOME_ASSISTANT}:
            return Attribution(STEP_HOME_ASSISTANT, (HOME_ASSISTANT,))
        return Attribution(
            STEP_MATCHED,
            tuple(sorted(owners)),
            optional=all(kind == "optional" for kind in owners.values()),
        )

    def listed_shared(self, host: str, installed: set[str]) -> set[str]:
        """Integrations known to use this exact shared cloud host; others may too."""
        return {
            domain
            for domain, kind in self._exact.get(host, ())
            if kind == "shared" and domain in installed
        }

    def not_set_up(self, host: str, installed: set[str]) -> Attribution | None:
        """Integrations known to use a host, though none is set up here."""
        found: set[str] = set()
        name = host
        while name and not found:
            index = self._exact.get(name, []) if name == host else []
            found = {
                domain
                for domain, kind in index + self._suffix.get(name, [])
                if kind in ("vendor", "auth") and domain != HOME_ASSISTANT
            }
            name = name.partition(".")[2]
        if not found and not self.is_shared(host):
            found = set(self._domains.get(self.suffixes.registrable(host) or "", ()))
        found -= installed
        # More than a few candidates explains nothing.
        if not found or len(found) > 3:
            return None
        return Attribution(STEP_NOT_SET_UP, tuple(sorted(found)))

    def by_domain(self, host: str, installed: set[str]) -> Attribution | None:
        """An installed integration already linked to the same domain."""
        if self.is_shared(host):
            return None
        registrable = self.suffixes.registrable(host) or ""
        owners = self._domains.get(registrable, set()) & installed
        # A host listed only as a vendor's website is weaker evidence too.
        owners |= {
            domain
            for domain, kind in self._exact.get(host, ())
            if kind == "web" and domain in installed
        }
        return Attribution(STEP_DOMAIN, tuple(sorted(owners))) if owners else None

    def by_other_homes(self, host: str, installed: set[str]) -> Attribution | None:
        """What other homes worked out. They can be wrong, so it is weak evidence."""
        if self.is_shared(host):
            return None
        owner = self.observed.get(self.suffixes.registrable(host) or "")
        return Attribution(STEP_OBSERVED, (owner,)) if owner in installed else None


def hosts_in(value: Any, suffixes: PublicSuffixes) -> set[str]:
    """Public hostnames in an integration's settings (never the settings themselves)."""
    found: set[str] = set()
    if isinstance(value, Mapping):
        for item in value.values():
            found |= hosts_in(item, suffixes)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            found |= hosts_in(item, suffixes)
    elif isinstance(value, str) and 4 <= len(value) <= 2048:
        host: str | None = value
        if "://" in value:
            try:
                host = urlsplit(value).hostname
            except ValueError:
                host = None
        elif value.count(":") == 1 and value.rpartition(":")[2].isdigit():
            host = value.rpartition(":")[0]
        host = normalise(host or "")
        if suffixes.registrable(host):
            found.add(host)
    return found


def personal_in(value: Any, suffixes: PublicSuffixes) -> set[str]:
    """Every public domain in some settings, however it is written.

    Unlike hosts_in, this looks inside longer text and at email addresses.
    """
    found: set[str] = set()
    if isinstance(value, Mapping):
        for key, item in value.items():
            found |= personal_in(key, suffixes) | personal_in(item, suffixes)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            found |= personal_in(item, suffixes)
    elif isinstance(value, str) and "." in value:
        for name in _NAME_RE.findall(value[:100_000].lower()):
            if suffixes.registrable(host := normalise(name)):
                found.add(host)
    return found


def public_integrations() -> frozenset[str]:
    """Integrations anyone can install: built in, or seen in many homes."""
    path = Path(__file__).parent / "public_integrations.txt"
    return frozenset(path.read_text(encoding="utf-8").split())
