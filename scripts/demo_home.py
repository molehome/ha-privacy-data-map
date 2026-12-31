"""Run this checkout in a throwaway Home Assistant with an invented home.

The test suite runs on one released version. This shows what any other makes of us, a beta
included: deprecation warnings, moved internals, and how the panel looks.

    python3.14 -m venv ha && ha/bin/pip install homeassistant home-assistant-frontend
    ha/bin/python scripts/demo_home.py /tmp/demo          # prepare, twice (see below)
    ha/bin/hass -c /tmp/demo

The phone's device id exists only after the first start, so run the script again then
and restart. Look through the log for "privacy_data_map" before every release.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
COMPONENT = HERE.parent / "custom_components" / "privacy_data_map"
WHEN = "2026-01-01T00:00:00+00:00"

PHONE = {
    "app_id": "io.example",
    "app_name": "Home Assistant",
    "app_version": "1",
    "device_id": "ann",
    "device_name": "Phone Ann",
    "manufacturer": "Apple",
    "model": "x",
    "os_name": "iOS",
    "os_version": "26",
    "supports_encryption": False,
    "user_id": "u",
    "webhook_id": "hookann",
    "app_data": {"push_token": "t", "push_url": "https://push.example/x"},
}
PROMPT = {
    "data": {"prompt": "You help this home. Ann is {{ states('person.demo') }}."},
    "subentry_id": "s1",
    "subentry_type": "conversation",
    "title": "Kitchen assistant",
    "unique_id": None,
}


def entry(entry_id: str, domain: str, title: str, data: dict, subentries=()) -> dict:
    """One config entry as Home Assistant stores it."""
    return {
        "created_at": WHEN,
        "modified_at": WHEN,
        "data": data,
        "disabled_by": None,
        "discovery_keys": {},
        "domain": domain,
        "entry_id": entry_id,
        "minor_version": 1,
        "options": {},
        "pref_disable_new_entities": False,
        "pref_disable_polling": False,
        "source": "user",
        "subentries": list(subentries),
        "title": title,
        "unique_id": entry_id,
        "version": 1,
    }


def main() -> None:
    """Copy the home, and fill in what only a running one knows."""
    home = Path(sys.argv[1])
    shutil.copytree(HERE / "demo_home", home, dirs_exist_ok=True)
    # Kept under other names here, so that nothing takes it for a second integration.
    stand_in = home / "custom_components" / "anthropic"
    shutil.copytree(home / "stand_in_ai", stand_in, dirs_exist_ok=True)
    shutil.copy(stand_in / "manifest.template.json", stand_in / "manifest.json")
    link = home / "custom_components" / COMPONENT.name
    if not link.exists():
        link.symlink_to(COMPONENT)
    storage = home / ".storage"
    storage.mkdir(exist_ok=True)
    entries = storage / "core.config_entries"
    if not entries.exists():
        data = [
            entry("a1", "anthropic", "Claude", {}, [PROMPT]),
            entry("m1", "mobile_app", "Phone Ann", PHONE),
            entry("mc1", "mcp_server", "Assist", {"llm_hass_api": ["assist"]}),
            entry("p1", "privacy_data_map", "Privacy Data Map", {}),
        ]
        stored = {"version": 1, "minor_version": 5, "key": "core.config_entries"}
        entries.write_text(json.dumps({**stored, "data": {"entries": data}}))
    devices = storage / "core.device_registry"
    if devices.exists():
        found = json.loads(devices.read_text())["data"]["devices"]
        phone = next(d["id"] for d in found if d.get("name") == "Phone Ann")
        automations = home / "automations.yaml"
        automations.write_text(automations.read_text().replace("PHONE_DEVICE", phone))


if __name__ == "__main__":
    main()
