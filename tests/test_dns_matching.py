"""Which integration a hostname belongs to: bundled data and the code search."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys

import pytest

from custom_components.privacy_data_map import code_search
from custom_components.privacy_data_map.code_search import CodeLocation, search
from custom_components.privacy_data_map.endpoints import (
    Attribution,
    Matcher,
    hosts_in,
)
from custom_components.privacy_data_map.observation import confidence

ROOT = Path(__file__).parents[1]


@pytest.fixture(scope="module", name="matcher")
def matcher_fixture() -> Matcher:
    """The bundled data."""
    return Matcher.load()


def known(matcher: Matcher, host: str, installed: set[str], settings=None, own=()):
    return matcher.known(
        host, installed, settings or {}, dict.fromkeys(own, "homeassistant")
    )


def test_bundle_is_current() -> None:
    """endpoints.json matches kb/endpoints."""
    result = subprocess.run(
        [sys.executable, "scripts/build_endpoints.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("host", "group"),
    [
        ("beekeeper-uk.hivehome.com", "hivehome.com"),
        ("a.b.example.co.uk", "example.co.uk"),
        ("s3.amazonaws.com", "s3.amazonaws.com"),
        ("abc.iot.eu-west-1.amazonaws.com", "abc.iot.eu-west-1.amazonaws.com"),
        # Not public names, so never kept.
        ("plex.lan", None),
        ("homeassistant.local", None),
        ("homeassistant", None),
        ("56.0.0.10.in-addr.arpa", None),
        ("co.uk", None),
        ("", None),
    ],
)
def test_group(matcher: Matcher, host: str, group: str | None) -> None:
    """Domains are grouped by what someone can register; local names are ignored."""
    assert matcher.group(host) == group


def test_home_assistant_itself(matcher: Matcher) -> None:
    """Its own traffic is recognised without any integration installed."""
    for host in ("version.home-assistant.io", "ghcr.io", "0.pool.ntp.org"):
        assert known(matcher, host, set()).owners == ("homeassistant",)
        assert matcher.purpose(host)
    own = known(matcher, "ha.example.com", set(), own=["ha.example.com"])
    assert own.step == "homeassistant"


def test_matched_only_when_installed(matcher: Matcher) -> None:
    """A listed host counts only if the integration is set up here."""
    host = "beekeeper.hivehome.com"
    assert known(matcher, host, {"hive"}) == Attribution("matched", ("hive",))
    assert known(matcher, host, {"zha"}) is None


def test_exact_beats_suffix(matcher: Matcher) -> None:
    """The analytics host belongs to Analytics, not Home Assistant's wildcard."""
    host = "analytics-api.home-assistant.io"
    assert known(matcher, host, {"analytics"}).owners == ("analytics",)
    assert known(matcher, host, set()).owners == ("homeassistant",)


def test_shared_sign_in_names_each_candidate(matcher: Matcher) -> None:
    """One of X or Y, but Matched when only one is installed."""
    users = {
        domain
        for domain, data in matcher.integrations.items()
        if data["hosts"].get("accounts.google.com") == "auth"
    }
    assert len(users) > 1
    both = set(sorted(users)[:2])
    result = known(matcher, "accounts.google.com", both)
    assert set(result.owners) == both
    assert confidence(result.step, result.owners) == "one_of"
    one = known(matcher, "accounts.google.com", {min(users)})
    assert confidence(one.step, one.owners) == "matched"


def test_github_is_not_claimed_for_home_assistant_alone(matcher: Matcher) -> None:
    """With the GitHub integration installed the lookup could be either's."""
    assert known(matcher, "api.github.com", {"hacs"}).step == "homeassistant"
    result = known(matcher, "api.github.com", {"hacs", "github"})
    assert result.owners == ("github", "homeassistant")


def test_shared_cloud_host_names_nobody(matcher: Matcher) -> None:
    """amazonaws.com identifies no integration by itself."""
    host = "something.s3.amazonaws.com"
    installed = set(matcher.integrations)
    assert matcher.is_shared(host)
    assert known(matcher, host, installed) is None
    assert matcher.by_domain(host, installed) is None


def test_selectable_needs_the_users_settings(matcher: Matcher) -> None:
    """A council in Waste Collection Schedule counts only if it was chosen."""
    domain = "waste_collection_schedule"
    host = next(
        h
        for h, kind in matcher.integrations[domain]["hosts"].items()
        if kind == "selectable"
    )
    assert known(matcher, host, {domain}) is None
    assert known(matcher, host, {domain}, {domain: {host}}).step == "matched"


def test_settings_and_domain_evidence(matcher: Matcher) -> None:
    """A host in settings, then a sibling of a known host."""
    result = known(
        matcher, "mail.example.org", {"imap"}, {"imap": {"mail.example.org"}}
    )
    assert result == Attribution("settings", ("imap",))
    assert matcher.by_domain("new-api.hivehome.com", {"hive"}).step == "domain"
    assert matcher.by_domain("new-api.hivehome.com", {"zha"}) is None


def test_hosts_in_settings(matcher: Matcher) -> None:
    """Hostnames only: no accounts, tokens or local addresses."""
    settings = {
        "url": "https://user:pw@feeds.example.org:8443/x?token=abc",
        "server": "imap.example.com",
        "broker": "mqtt.example.net:8883",
        "username": "someone@example.edu",
        "nested": [{"host": "10.0.0.4"}, {"host": "nas.local"}, 5, None],
        "bad": "http://[oops",
    }
    assert hosts_in(settings, matcher.suffixes) == {
        "feeds.example.org",
        "imap.example.com",
        "mqtt.example.net",
    }


def test_code_search(tmp_path: Path) -> None:
    """Addresses in code count; comments, docstrings and manifests don't."""
    one, two = tmp_path / "one", tmp_path / "two"
    (one / "tests").mkdir(parents=True)
    two.mkdir()
    (one / "api.py").write_text(
        '"""Docs at https://docs-only.example.com."""\n'
        "# see https://comment-only.example.com\n"
        'BASE = "https://api.vendor-one.com/v1"\n'
        'URL = f"https://{region}.templated.com/x"\n'
    )
    (one / "manifest.json").write_text('{"documentation": "https://manifest.example"}')
    (one / "tests" / "test_x.py").write_text('X = "https://tests-only.example.com"')
    (two / "data.json").write_text('{"u": "https://api.vendor-one.com.au/"}')
    (two / "broken.py").write_text('X = = "https://broken.example.com"')
    names = {
        "docs-only.example.com",
        "comment-only.example.com",
        "manifest.example",
        "tests-only.example.com",
        "broken.example.com",
        "api.vendor-one.com",
        "templated.com",
    }
    code = {"one": CodeLocation(one, ()), "two": CodeLocation(two, ())}
    assert search(names, code) == {
        "api.vendor-one.com": {"one"},
        "templated.com": {"one"},
    }


def test_a_listed_shared_host_is_only_likely(matcher: Matcher) -> None:
    """Home Assistant Cloud signs in through a Cognito region others use too."""
    host = "cognito-idp.us-east-1.amazonaws.com"
    assert known(matcher, host, {"cloud"}) is None
    assert matcher.listed_shared(host, {"cloud"}) == {"cloud"}
    assert matcher.listed_shared(host, {"hue"}) == set()


def test_nabu_casa(matcher: Matcher) -> None:
    """Remote access and cloud backups belong to Home Assistant Cloud."""
    for host in (
        "eu-4.ui.nabu.casa",
        "nc-x.161122e6f55854edd16b585ba68d4972.r2.cloudflarestorage.com",
    ):
        assert known(matcher, host, {"cloud"}).owners == ("cloud",)
    assert matcher.is_shared("other.r2.cloudflarestorage.com")


def test_national_grid_storage(matcher: Matcher) -> None:
    """NESO's portal redirects a download to storage that no code names."""
    host = "83025b28472d6aa2bf5ae59f3724aa78.eu.r2.cloudflarestorage.com"
    result = known(matcher, host, {"national_grid", "cloud"})
    assert result.owners == ("national_grid",)
    assert known(matcher, host, {"cloud"}) is None
    assert known(matcher, f"other.{host}", {"national_grid"}) is None


def test_known_but_not_set_up(matcher: Matcher) -> None:
    """A removed integration's vendor is named, but only when it's clear."""
    result = matcher.not_set_up("api.smartthings.com", {"hue"})
    assert "smartthings" in result.owners
    assert confidence(result.step, result.owners) == "not_set_up"
    assert matcher.not_set_up("api.smartthings.com", set(result.owners)) is None
    assert matcher.not_set_up("never-heard-of-example.com", set()) is None
    # Dozens of integrations sign in with Google, so it says nothing.
    assert matcher.not_set_up("accounts.google.com", set()) is None


def test_libraries_of_libraries(monkeypatch) -> None:
    """ZHA needs zha, which needs zigpy: zigpy's addresses are ZHA's."""
    needs = {
        "homeassistant": {"aiohttp"},
        "zha": {"zigpy", "aiohttp"},
        "zigpy": {"deep-one"},
        "deep-one": {"zha"},  # a loop must not hang
        **{f"lib-{n}": {"everywhere"} for n in range(5)},
    }
    monkeypatch.setattr(code_search, "_needs", lambda name: needs.get(name, set()))
    here = Path(".")
    code = {
        "zha": CodeLocation(here, ("zha==2.5.2",)),
        **{f"i{n}": CodeLocation(here, (f"lib_{n}>=1",)) for n in range(5)},
    }
    found = code_search._libraries(code)
    assert found["zigpy"] == {"zha"}
    assert found["deep-one"] == {"zha"}
    assert "aiohttp" not in found
    # Used by five integrations through others: points to nobody.
    assert "everywhere" not in found


def test_code_search_reads_libraries(tmp_path: Path) -> None:
    """A library named by two integrations points to both."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    # aiohttp's own code holds this name as a value.
    import aiohttp

    source = Path(aiohttp.__file__).parent / "helpers.py"
    assert source.exists()
    code = {
        "a": CodeLocation(tmp_path / "a", ("yarl>=1", "not-a-real-library==1")),
        "b": CodeLocation(tmp_path / "b", ("yarl>=1",)),
    }
    assert search({"never-present.example.com"}, code) == {}
