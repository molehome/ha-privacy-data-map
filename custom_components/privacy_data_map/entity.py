"""What the entities share."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN, NAME


def device_info(entry_id: str) -> DeviceInfo:
    """The one device every entity belongs to."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry_id)},
        name=NAME,
        entry_type=DeviceEntryType.SERVICE,
        manufacturer=NAME,
    )
