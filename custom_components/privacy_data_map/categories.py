"""Rules that map entities to categories of personal data.

Pure functions only: no Home Assistant state is read or stored here, which
keeps the rules easy to test and to review.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

LOCATION: Final = "location"
IMAGES: Final = "images"
AUDIO: Final = "audio"
MEDIA: Final = "media"
OCCUPANCY: Final = "occupancy"
ENERGY: Final = "energy"
SECURITY: Final = "security"
HEALTH: Final = "health"

# Display order and plain-language labels, also used by the panel.
CATEGORY_LABELS: Final[dict[str, str]] = {
    LOCATION: "Location",
    IMAGES: "Images of people",
    AUDIO: "Audio and voice",
    OCCUPANCY: "Occupancy patterns",
    ENERGY: "Energy and utility use",
    SECURITY: "Home security state",
    MEDIA: "Media and listening habits",
    HEALTH: "Health (special category)",
}

_DOMAIN_RULES: Final[dict[str, str]] = {
    "person": LOCATION,
    "device_tracker": LOCATION,
    "geo_location": LOCATION,
    "camera": IMAGES,
    "image": IMAGES,
    "assist_satellite": AUDIO,
    "stt": AUDIO,
    "wake_word": AUDIO,
    "media_player": MEDIA,
    "climate": OCCUPANCY,
    "water_heater": OCCUPANCY,
    "lock": SECURITY,
    "alarm_control_panel": SECURITY,
}

_BINARY_SENSOR_OCCUPANCY: Final = frozenset(
    {
        "door",
        "garage_door",
        "motion",
        "moving",
        "occupancy",
        "opening",
        "presence",
        "window",
    }
)

_SENSOR_ENERGY: Final = frozenset(
    {"current", "energy", "gas", "power", "volume_flow_rate", "water"}
)

_SENSOR_HEALTH: Final = frozenset({"weight"})

# Words in an entity_id that suggest health data. Matched on whole
# underscore-separated tokens so "sleep" matches "sleep_score" but
# "weight" does not match "lightweight".
_HEALTH_TOKENS: Final = frozenset(
    {
        "bmi",
        "glucose",
        "heartrate",
        "hrv",
        "sleep",
        "spo2",
        "steps",
    }
)
_HEALTH_PHRASES: Final = (
    ("heart", "rate"),
    ("blood", "pressure"),
    ("body", "fat"),
    ("oxygen", "saturation"),
)


@dataclass(frozen=True, slots=True)
class EntityFacts:
    """The minimum needed to categorise one entity."""

    entity_id: str
    device_class: str | None = None


def categorise(facts: EntityFacts) -> str | None:
    """Return the personal-data category for an entity, or None."""
    domain, _, object_id = facts.entity_id.partition(".")
    device_class = facts.device_class

    if domain in _DOMAIN_RULES:
        return _DOMAIN_RULES[domain]

    if domain == "binary_sensor" and device_class in _BINARY_SENSOR_OCCUPANCY:
        return OCCUPANCY

    if domain == "sensor":
        if device_class in _SENSOR_HEALTH or _looks_like_health(object_id):
            return HEALTH
        if device_class in _SENSOR_ENERGY:
            return ENERGY

    return None


def _looks_like_health(object_id: str) -> bool:
    tokens = object_id.lower().split("_")
    if _HEALTH_TOKENS.intersection(tokens):
        return True
    return any(
        tokens[i : i + len(phrase)] == list(phrase)
        for phrase in _HEALTH_PHRASES
        for i in range(len(tokens))
    )


def sort_categories(categories: set[str]) -> list[str]:
    """Return categories in display order."""
    order = list(CATEGORY_LABELS)
    return sorted(categories, key=order.index)
