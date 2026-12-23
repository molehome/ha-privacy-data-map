"""Where file links redirect to, in scripts/scan_endpoints.py. Nothing here uses the network."""

import importlib.util
from pathlib import Path
import sys
from typing import Any
import urllib.error

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "scan_endpoints.py"
LINK = "https://api.portal-vendor.com/dataset/1/download/demand.csv"
STORE = "https://bucket.eu.r2.cloudflarestorage.com/x.csv?X-Amz-Signature=secret"


@pytest.fixture
def scan():
    spec = importlib.util.spec_from_file_location("scan_endpoints", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["scan_endpoints"] = module
    spec.loader.exec_module(module)
    return module


def hit(url: str, **changes: Any) -> dict[str, Any]:
    return {"host": "api.portal-vendor.com", "url": url, "comment": False} | changes


def answers(monkeypatch, scan, replies: dict[str, Any]) -> list[str]:
    """Stand in for the network. Returns the links asked for."""
    asked: list[str] = []

    def ask(url: str) -> str | None:
        asked.append(url)
        reply = replies.get(url)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(scan, "ask", ask)
    return asked


@pytest.mark.parametrize(
    ("url", "wanted"),
    [
        (LINK, True),
        ("https://files.vendor.com/list.json", True),
        ("https://api.vendor.com/v1/devices", False),
        ("https://api.vendor.com/{region}/list.json", False),
        ("https://api.vendor.com/%s.json", False),
        ("http://files.vendor.com/list.json", False),
    ],
)
def test_only_fixed_links_to_files(scan, url: str, wanted: bool) -> None:
    assert scan.is_file_link(url) is wanted


def test_a_redirect_is_found_without_its_signature(monkeypatch, scan) -> None:
    """Storage refuses to be asked for headers, which ends the search."""
    answers(monkeypatch, scan, {LINK: STORE, STORE: urllib.error.URLError("403")})
    (found,) = scan.follow_links([hit(LINK), hit(LINK)], [], "x")
    assert found["host"] == "bucket.eu.r2.cloudflarestorage.com"
    assert found["redirected_from"] == LINK
    assert "secret" not in str(found)


def test_comments_and_api_calls_are_not_asked(monkeypatch, scan) -> None:
    asked = answers(monkeypatch, scan, {})
    hits = [hit(LINK, comment=True), hit("https://api.vendor.com/v1"), hit(None)]
    assert scan.follow_links(hits, [], "x") == []
    assert asked == []


@pytest.mark.parametrize(
    "target", ["https://10.0.0.1/x", "https://nas.local/x", "http://plain-host.com/x"]
)
def test_never_follows_to_a_private_or_plain_address(
    monkeypatch, scan, target: str
) -> None:
    asked = answers(monkeypatch, scan, {LINK: target})
    assert scan.follow_links([hit(LINK)], [], "x") == []
    assert asked == [LINK]


def test_a_loop_ends(monkeypatch, scan) -> None:
    asked = answers(monkeypatch, scan, {LINK: LINK})
    assert scan.follow_links([hit(LINK)], [], "x") == []
    assert len(asked) == scan.MAX_REDIRECTS


def test_no_answer_keeps_what_was_found_before(monkeypatch, scan) -> None:
    answers(monkeypatch, scan, {LINK: urllib.error.URLError("down")})
    before = [hit(None, host="old-store.com", redirected_from=LINK)]
    (kept,) = scan.follow_links([hit(LINK)], before, "x")
    assert kept["host"] == "old-store.com"


def test_libraries_straight_from_github(scan) -> None:
    found = scan.GIT_RE.search(
        "git+https://github.com/twrecked/pyaarlo.git@v0.9.0-beta.11#pyaarlo==0.9.0"
    )
    assert found.groups() == ("twrecked/pyaarlo", "v0.9.0-beta.11")
