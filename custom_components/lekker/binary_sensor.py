"""A sensor that says when to take something out of the freezer."""

from collections.abc import Mapping
from datetime import timedelta
from typing import Any, override

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LekkerConfigEntry
from .entity import LekkerEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LekkerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensor."""
    async_add_entities([DefrostSensor(entry.runtime_data, "defrost_for_tomorrow")])


class DefrostSensor(LekkerEntity, BinarySensorEntity):
    """On when a meal planned for tomorrow is still in the freezer."""

    @property
    def _frozen(self) -> list[str]:
        data = self.coordinator.data
        freezer = {s["id"] for s in data.stock if s["locationKind"] == "freezer"}
        return [
            m["title"]
            for m in data.meals_on(data.today + timedelta(days=1))
            if m.get("stockItemId") in freezer and not m["done"]
        ]

    @property
    @override
    def is_on(self) -> bool:
        """Return whether anything needs taking out."""
        return bool(self._frozen)

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any]:
        """Return the meals to take out."""
        return {"meals": self._frozen}
