"""Look for a hostname in the code of the integrations installed here.

Runs locally and only reads files: each integration's own folder and the Python
libraries its manifest names. Comments, docstrings, tests and translations are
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


@dataclass(frozen=True, slots=True)
class CodeLocation:
    """Where one integration's code lives."""

    path: Path
    requirements: tuple[str, ...]


def _library_files(requirement: str) -> Iterator[Path]:
    match = _NAME_RE.match(requirement)
    if not match:
        return
    try:
        files = metadata.distribution(match.group(1)).files or []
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
    # A library shared by several integrations is read once.
    libraries: dict[str, set[str]] = {}
    for domain, location in code.items():
        for file in sorted(location.path.rglob("*")):
            _search_file(file, {domain}, quick, pattern, found)
        for requirement in location.requirements:
            libraries.setdefault(requirement, set()).add(domain)
    for requirement, domains in libraries.items():
        for file in _library_files(requirement):
            _search_file(file, domains, quick, pattern, found)
    return found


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
