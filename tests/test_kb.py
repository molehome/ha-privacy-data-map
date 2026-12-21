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
    assert hive.kb["status"] == "draft"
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


def test_unknown_or_missing_medal_is_needs_review() -> None:
    entry = _entries()["hive"]
    assert kb.summarise(entry)["medal"] == "none"
    assert kb.summarise({**entry, "_medal": {"medal": "platinum"}})["medal"] == "none"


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
