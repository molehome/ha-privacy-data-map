"""Look for a hostname in the code of the integrations installed here.

Runs locally and only reads files: each integration's own folder and the Python
libraries it needs, directly or through another library. Comments, docstrings, tests and translations are
ignored, because they hold documentation links rather than addresses in use.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from importlib import metadata
import logging
from pathlib import Path
import re

_LOGGER = logging.getLogger(__name__)

_EXTENSIONS = frozenset({".py", ".json", ".yaml", ".yml"})
_SKIP_DIRS = frozenset(
    {"tests", "test", "docs", "doc", "examples", "example", "translations"}
    | {"__pycache__", "samples", "benchmarks", "node_modules"}
)
# Metadata and text shown to users: full of links, none of them called.
_SKIP_FILES = frozenset(
    {"manifest.json", "strings.json", "icons.json", "services.yaml"}
)
_MAX_BYTES = 2_000_000
_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
# How far to follow the libraries that libraries need (ZHA needs zha, which
# needs zigpy), and when one is too widely used to point to anybody.
_MAX_DEPTH = 3
_MAX_SHARING = 3


@dataclass(frozen=True, slots=True)
class CodeLocation:
    """Where one integration's code lives."""

    path: Path
    requirements: tuple[str, ...]


def _library(requirement: str) -> str | None:
    """The normalised library name in a requirement."""
    match = _NAME_RE.match(requirement)
    return re.sub(r"[-_.]+", "-", match.group(1)).lower() if match else None


def _needs(library: str) -> set[str]:
    """Libraries another one always needs (not its optional extras)."""
    try:
        requires = metadata.distribution(library).requires or []
    except (metadata.PackageNotFoundError, ValueError, OSError):
        return set()
    return {name for r in requires if "extra ==" not in r and (name := _library(r))}


def _libraries(code: Mapping[str, CodeLocation]) -> dict[str, set[str]]:
    """Every library worth reading, with the integrations that lead to it."""
    # Home Assistant's own libraries (aiohttp and so on) are behind everything.
    common = _needs("homeassistant")
    direct: dict[str, set[str]] = {}
    indirect: dict[str, set[str]] = {}
    needs: dict[str, set[str]] = {}
    for domain, location in code.items():
        level = {n for r in location.requirements if (n := _library(r))}
        for name in level:
            direct.setdefault(name, set()).add(domain)
        seen = set(level)
        for _ in range(_MAX_DEPTH):
            following: set[str] = set()
            for name in level:
                if name not in needs:
                    needs[name] = _needs(name)
                following |= needs[name]
            level = following - seen - common
            seen |= level
            for name in level:
                indirect.setdefault(name, set()).add(domain)
    for name, domains in indirect.items():
        if name in direct:
            direct[name] |= domains
        elif len(domains) <= _MAX_SHARING:
            direct[name] = domains
    return direct


def _library_files(library: str) -> Iterator[Path]:
    try:
        files = metadata.distribution(library).files or []
    except (metadata.PackageNotFoundError, ValueError, OSError):
        return
    for file in files:
        if Path(str(file)).suffix in _EXTENSIONS and ".dist-info" not in str(file):
            yield Path(str(file.locate()))


def _wanted(path: Path) -> bool:
    return (
        path.suffix in _EXTENSIONS
        and path.name not in _SKIP_FILES
        and not _SKIP_DIRS & {part.lower() for part in path.parts[-6:-1]}
    )


def _strings(source: bytes) -> Iterator[str]:
    """String values in Python code, without docstrings (comments aren't strings)."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return
    skipped = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in skipped
        ):
            yield node.value


def _pattern(names: Iterable[str]) -> re.Pattern[str]:
    """Whole names only: "a.com" matches "x.a.com" but not "aa.com" or "a.com.au"."""
    body = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(
        rf"(?<![A-Za-z0-9-])({body})(?![A-Za-z0-9-]|\.[A-Za-z0-9])", re.IGNORECASE
    )


def search(names: set[str], code: Mapping[str, CodeLocation]) -> dict[str, set[str]]:
    """Return, for each name found, the integrations whose code holds it.

    Blocking: run in an executor.
    """
    found: dict[str, set[str]] = {}
    if not names:
        return found
    pattern = _pattern(names)
    quick = re.compile(pattern.pattern.encode(), re.IGNORECASE)
    for domain, location in code.items():
        for file in sorted(location.path.rglob("*")):
            _search_file(file, {domain}, quick, pattern, found)
    # A library shared by several integrations is read once.
    for library, domains in _libraries(code).items():
        for file in _library_files(library):
            _search_file(file, domains, quick, pattern, found)
    return found


def source_files(path: Path, suffix: str) -> Iterator[bytes]:
    """The files of one integration that could hold an address. Blocking."""
    for file in sorted(path.rglob(f"*{suffix}")):
        try:
            if _wanted(file) and file.is_file() and file.stat().st_size <= _MAX_BYTES:
                yield file.read_bytes()
        except OSError as err:
            _LOGGER.debug("Could not read %s: %s", file, err)


def _search_file(
    file: Path,
    domains: set[str],
    quick: re.Pattern[bytes],
    pattern: re.Pattern[str],
    found: dict[str, set[str]],
) -> None:
    if not _wanted(file):
        return
    try:
        if not file.is_file() or file.stat().st_size > _MAX_BYTES:
            return
        raw = file.read_bytes()
    except OSError as err:
        _LOGGER.debug("Could not read %s: %s", file, err)
        return
    if not quick.search(raw):
        return
    if file.suffix == ".py":
        texts: Iterable[str] = _strings(raw)
    else:
        texts = [raw.decode("utf-8", errors="ignore")]
    for text in texts:
        for match in pattern.finditer(text):
            found.setdefault(match.group(1).lower(), set()).update(domains)
