"""Rules that map entities to categories of personal data.

Pure functions only: no Home Assistant state is read or stored here, which
keeps the rules easy to test and to review.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import re
from typing import Final

WEIGHT: Final = "weight"
_SEPARATORS: Final = re.compile(r"[^a-z0-9]+")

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

# A weight is only health data when it is a body's. Filament, parcels, pet food
# and gas bottles are weighed too, in the same units. So something else has to
# point to a body: the sensor's own name, or another sensor on its device that
# measures one. "Sleep" and "steps" aren't here: machines have those too.
_BODY_WEIGHT_TOKENS: Final = frozenset({"body", "health"})
_BODY_TOKENS: Final = frozenset(
    {"bmi", "glucose", "heartrate", "hrv", "impedance", "spo2"}
)
_BODY_PHRASES: Final = (
    *_HEALTH_PHRASES,
    ("basal", "metabolic"),
    ("basal", "metabolism"),
    ("body", "mass"),
    ("body", "water"),
    ("bone", "mass"),
    ("fat", "mass"),
    ("fat", "ratio"),
    ("heart", "pulse"),
    ("lean", "mass"),
    ("muscle", "mass"),
    ("visceral", "fat"),
)


@dataclass(frozen=True, slots=True)
class EntityFacts:
    """The minimum needed to categorise one entity."""

    entity_id: str
    device_class: str | None = None
    # Its names that don't depend on the user's language.
    keys: tuple[str, ...] = ()
    # Another sensor on the same device measures a body.
    beside_body: bool = False


def categorise(facts: EntityFacts) -> str | None:
    """Return the personal-data category for an entity, or None."""
    domain, _, object_id = facts.entity_id.partition(".")
    device_class = facts.device_class

    if domain in _DOMAIN_RULES:
        return _DOMAIN_RULES[domain]

    if domain == "binary_sensor" and device_class in _BINARY_SENSOR_OCCUPANCY:
        return OCCUPANCY

    if domain == "sensor":
        if _looks_like_health(object_id):
            return HEALTH
        if device_class == WEIGHT and _is_body_weight(facts, object_id):
            return HEALTH
        if device_class in _SENSOR_ENERGY:
            return ENERGY

    return None


def measures_body(names: Iterable[str]) -> bool:
    """Say whether any of a sensor's names is a measurement of a body."""
    return any(_names_any(name, _BODY_TOKENS, _BODY_PHRASES) for name in names)


def _is_body_weight(facts: EntityFacts, object_id: str) -> bool:
    names = (object_id, *facts.keys)
    return (
        facts.beside_body
        or measures_body(names)
        or any(_names_any(name, _BODY_WEIGHT_TOKENS, ()) for name in names)
    )


def _looks_like_health(object_id: str) -> bool:
    return _names_any(object_id, _HEALTH_TOKENS, _HEALTH_PHRASES)


def _names_any(
    name: str, words: frozenset[str], phrases: tuple[tuple[str, ...], ...]
) -> bool:
    """Look for whole words, or words in a row, in a name or key."""
    tokens = [token for token in _SEPARATORS.split(name.lower()) if token]
    if words.intersection(tokens):
        return True
    return any(
        tuple(tokens[i : i + len(phrase)]) == phrase
        for phrase in phrases
        for i in range(len(tokens))
    )


def sort_categories(categories: set[str]) -> list[str]:
    """Return categories in display order."""
    order = list(CATEGORY_LABELS)
    return sorted(categories, key=order.index)
