"""Knowledge base: bundle, schema rules and how the scan uses it."""

from __future__ import annotations

from datetime import date
import importlib.util
import json
from pathlib import Path

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.privacy_data_map import kb
from custom_components.privacy_data_map.categories import CATEGORY_LABELS
from custom_components.privacy_data_map.scanner import async_scan

ROOT = Path(__file__).parents[1]


def _build_module():
    spec = importlib.util.spec_from_file_location(
        "build_kb", ROOT / "scripts" / "build_kb.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _entries() -> dict[str, dict]:
    return json.loads(kb.KB_FILE.read_text())["entries"]


def test_bundle_matches_yaml() -> None:
    """kb.json is rebuilt whenever kb/*.yaml changes, and every entry passes the schema."""
    build = _build_module()
    assert kb.KB_FILE.read_text() == build.render(
        build.load_entries(), build.load_medals()
    )


def test_every_source_is_https() -> None:
    """Every statement, controller and retention line cites an https source."""

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("source", "url"):
                    assert isinstance(value, str) and value.startswith("https://"), (
                        value
                    )
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(_entries())


def test_categories_match_the_integration() -> None:
    """Entries only use categories the panel knows."""
    for entry in _entries().values():
        assert set(entry.get("categories", [])) <= set(CATEGORY_LABELS)


def test_unreviewed_entries_say_so() -> None:
    """Nothing is marked reviewed without a named human."""
    for domain, entry in _entries().items():
        if entry["status"] == "reviewed":
            assert entry.get("reviewed_by"), domain
        else:
            assert not entry.get("reviewed_by"), domain


def test_summary_marks_overdue_checks() -> None:
    """Entries checked more than a year ago are flagged."""
    entry = _entries()["hive"]
    assert not kb.summarise(entry, today=date(2027, 6, 1))["overdue"]
    assert kb.summarise(entry, today=date(2028, 1, 1))["overdue"]
    assert kb.summarise({**entry, "last_checked": "not a date"})["overdue"]


async def test_scan_attaches_vendor_statements(hass: HomeAssistant, home) -> None:
    """A cloud integration in the knowledge base carries its summary."""
    report = await async_scan(hass)
    hive = next(i for i in report.integrations if i.domain == "hive")
    assert hive.kb["vendor"] == "Hive (Centrica)"
    assert hive.kb["status"] in {"draft", "incomplete", "reviewed"}
    assert hive.kb["policy"]["url"].startswith("https://")
    zha = next(i for i in report.integrations if i.domain == "zha")
    assert zha.kb is None


async def test_overkiz_cloud_api_counts_as_cloud(hass: HomeAssistant, home) -> None:
    """Overkiz declares local_polling, but a cloud API entry sends data to Somfy."""
    MockConfigEntry(domain="overkiz", data={"api_type": "cloud"}).add_to_hass(hass)
    report = await async_scan(hass)
    overkiz = next(i for i in report.integrations if i.domain == "overkiz")
    assert overkiz.iot_class == "local_polling"
    assert overkiz.connection == "cloud"
    assert overkiz.leaves_home is True
    assert overkiz.note
    assert overkiz.evidence == "setup"
    assert report.flows.get("integration:overkiz")


async def test_overkiz_local_api_stays_local(hass: HomeAssistant, home) -> None:
    """A local API entry is left as the manifest says."""
    MockConfigEntry(domain="overkiz", data={"api_type": "local"}).add_to_hass(hass)
    report = await async_scan(hass)
    overkiz = next(i for i in report.integrations if i.domain == "overkiz")
    assert overkiz.connection == "local"
    assert overkiz.note is None
    assert overkiz.evidence == "declared"


def test_medals_from_the_bundled_snapshot(tmp_path, monkeypatch) -> None:
    """The snapshot's medals reach the panel, with links to the site."""
    data = {
        "version": 1,
        "entries": {"hive": {**_entries()["hive"]}},
        "medals": {
            "as_of": "2026-12-20",
            "entries": {"hive": {"medal": "silver"}},
        },
    }
    path = tmp_path / "kb.json"
    path.write_text(json.dumps(data))
    monkeypatch.setattr(kb, "KB_FILE", path)
    summary = kb.summarise(kb._read()["hive"])
    assert summary["medal"] == "silver"
    assert summary["medal_as_of"] == "2026-12-20"
    assert summary["review_url"] == "https://privacydatamap.org/review/hive/"
    assert summary["entry_url"] == "https://privacydatamap.org/kb/hive/"


def test_only_our_own_entry_is_marked_as_ours() -> None:
    """The panel says who wrote the policy when it is this project's."""
    own = {d for d, entry in _entries().items() if kb.summarise(entry)["own"]}
    assert own == {"privacy_data_map"}


def test_unknown_or_missing_medal() -> None:
    entry = {k: v for k, v in _entries()["hive"].items() if k != "settled"}
    assert kb.summarise(entry)["medal"] == "none"
    assert kb.summarise({**entry, "_medal": {"medal": "platinum"}})["medal"] == "none"


def test_bronze_is_in_the_entry_and_people_come_first() -> None:
    entry = {**_entries()["hive"], "settled": "2026-12-30"}
    assert kb.summarise(entry)["medal"] == "bronze"
    for medal in ("silver", "gold", "disputed"):
        assert kb.summarise({**entry, "_medal": {"medal": medal}})["medal"] == medal
    # Each region's policy is read by itself.
    region = {**_regional_entry(), "settled": "2026-12-30"}
    assert kb.summarise(region, region="GB")["medal"] == "bronze"
    assert kb.summarise(region, region="US")["medal"] == "none"


def test_no_policy_list_matches_incomplete_entries() -> None:
    """Every integration on /no-policy/ has an entry marked incomplete, with where we looked."""
    import yaml

    kb_dir = Path(__file__).parents[1] / "kb"
    listed = yaml.safe_load((kb_dir / "_no-policy.yaml").read_text()) or {}
    for domain, info in listed.items():
        entry = yaml.safe_load((kb_dir / f"{domain}.yaml").read_text())
        assert entry["status"] == "incomplete", domain
        assert info["looked_at"] and all(
            u.startswith("https://") for u in info["looked_at"]
        ), domain


def test_region_for_country() -> None:
    assert kb.region_for_country("DE") == "EU"
    assert kb.region_for_country("no") == "EU"  # EEA, any case
    assert kb.region_for_country("GB") == "GB"
    assert kb.region_for_country("US") == "US"
    assert kb.region_for_country("JP") is None
    assert kb.region_for_country(None) is None


def _regional_entry() -> dict:
    return {
        "domain": "x",
        "vendor": "X",
        "last_checked": "2026-12-21",
        "scope": ["GB"],
        "policies": [{"title": "UK", "url": "https://x.example/uk", "version": "1"}],
        "controllers": [{"name": "X UK Ltd", "country": "GB", "role": "controller"}],
        "transfers": {"statement": "UK transfers", "source": "https://x.example/uk"},
        "by_region": {
            "US": {
                "policies": [
                    {"title": "US", "url": "https://x.example/us", "version": "2"}
                ],
                "controllers": [
                    {"name": "X Inc", "country": "US", "role": "controller"}
                ],
            }
        },
    }


def test_summary_uses_the_users_region_block() -> None:
    us = kb.summarise(_regional_entry(), region="US")
    assert us["policy"]["url"] == "https://x.example/us"
    assert us["controllers"][0]["name"] == "X Inc"
    assert us["region"]["covered"] and us["region"]["shown"] == ["US"]


def test_summary_flags_a_region_the_entry_does_not_cover() -> None:
    eu = kb.summarise(_regional_entry(), region="EU")
    assert eu["policy"]["url"] == "https://x.example/uk"
    assert not eu["region"]["covered"]
    assert eu["region"]["shown"] == ["GB"]
    assert eu["region"]["available"] == ["GB", "US"]
    gb = kb.summarise(_regional_entry(), region="GB")
    assert gb["region"]["covered"]


def test_global_scope_covers_everyone() -> None:
    entry = {**_regional_entry(), "scope": ["global"], "by_region": {}}
    assert kb.summarise(entry, region=None)["region"]["covered"]
    assert kb.summarise(entry, region="AU")["region"]["covered"]


def test_every_entry_declares_its_scope() -> None:
    for domain, entry in kb._read().items():
        assert entry.get("scope"), domain


def test_regional_block_has_its_own_medal_and_review_page() -> None:
    entry = {
        **_regional_entry(),
        "_medal": {"medal": "gold", "as_of": "2026-12-01"},
        "_medal_regions": {"US": {"medal": "silver", "as_of": "2026-12-01"}},
    }
    us = kb.summarise(entry, region="US")
    assert us["medal"] == "silver"
    assert us["review_url"].endswith("/review/x/us/")
    gb = kb.summarise(entry, region="GB")
    assert gb["medal"] == "gold"
    assert gb["review_url"].endswith("/review/x/")
    live = {"as_of": "2026-12-20T00:00:00Z", "entries": {"x@us": {"medal": "gold"}}}
    assert kb.summarise(entry, region="US", live=live)["medal"] == "gold"


def test_regional_block_never_inherits_another_regions_statements() -> None:
    # Main block is the UK policy: its transfers statement must not appear for US users.
    us = kb.summarise(_regional_entry(), region="US")
    assert us["transfers"] is None


def test_regional_block_inherits_from_a_worldwide_main_block() -> None:
    entry = {**_regional_entry(), "scope": ["global"]}
    us = kb.summarise(entry, region="US")
    assert us["transfers"]["statement"] == "UK transfers"
    assert us["controllers"][0]["name"] == "X Inc"


def test_summary_says_whether_a_country_is_set() -> None:
    entry = {
        "domain": "x",
        "scope": ["US"],
        "policies": [{"url": "https://example.com/p"}],
    }
    outside = kb.summarise(entry, region=kb.region_for_country("JP"), country_set=True)
    assert outside["region"]["covered"] is False
    assert outside["region"]["country_set"] is True
    unset = kb.summarise(entry, region=None)
    assert unset["region"]["country_set"] is False
