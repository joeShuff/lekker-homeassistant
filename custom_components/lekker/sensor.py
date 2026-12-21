"""Sensors for dinner, the freezer and urgent shopping."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, override

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LekkerConfigEntry, LekkerCoordinator, LekkerData
from .entity import LekkerEntity

PARALLEL_UPDATES = 0

MAX_STATE = 255


def _frozen(data: LekkerData) -> list[dict[str, Any]]:
    """Return the frozen batches counted in portions."""
    return [
        s
        for s in data.stock
        if s["locationKind"] == "freezer" and s.get("unit") in (None, "portion")
    ]


def _urgent(data: LekkerData) -> list[dict[str, Any]]:
    """Return the urgent items still to buy, on any list."""
    return [
        i
        for lst in data.lists.values()
        for i in lst["items"]
        if i["priority"] == "urgent"
    ]


@dataclass(frozen=True, kw_only=True)
class LekkerSensorDescription(SensorEntityDescription):
    """Describes a count and the things it counts."""

    value: Callable[[LekkerData], float]
    items: Callable[[LekkerData], list[Any]]


COUNTS = (
    LekkerSensorDescription(
        key="freezer_portions",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value=lambda data: sum(s["quantity"] for s in _frozen(data)),
        items=lambda data: [
            {"name": s["name"], "portions": s["quantity"]} for s in _frozen(data)
        ],
    ),
    LekkerSensorDescription(
        key="urgent_shopping",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda data: len(_urgent(data)),
        items=lambda data: [i["name"] for i in _urgent(data)],
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LekkerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            DinnerSensor(coordinator, "dinner_today", 0),
            DinnerSensor(coordinator, "dinner_tomorrow", 1),
            *(CountSensor(coordinator, description) for description in COUNTS),
        ]
    )


class DinnerSensor(LekkerEntity, SensorEntity):
    """What's for dinner. Unknown when nothing is planned."""

    def __init__(self, coordinator: LekkerCoordinator, key: str, days: int) -> None:
        """Set up the sensor for a number of days from today."""
        super().__init__(coordinator, key)
        self._days = days

    @property
    def _meals(self) -> list[dict[str, Any]]:
        data = self.coordinator.data
        return data.meals_on(data.today + timedelta(days=self._days), "dinner")

    @property
    @override
    def native_value(self) -> str | None:
        """Return the meal, or all of them when there's more than one."""
        return " and ".join(m["title"] for m in self._meals)[:MAX_STATE] or None

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any]:
        """Return the details of the first meal."""
        data = self.coordinator.data
        meal = next(iter(self._meals), {})
        return {
            "date": (data.today + timedelta(days=self._days)).isoformat(),
            "servings": meal.get("servings"),
            "note": meal.get("note"),
            "eaten": meal.get("done"),
            "recipe_id": meal.get("recipeId"),
            "recipe_url": self.recipe_url(meal),
        }


class CountSensor(LekkerEntity, SensorEntity):
    """A count, with what it counts listed as an attribute."""

    entity_description: LekkerSensorDescription
    _unrecorded_attributes = frozenset({"items"})

    def __init__(
        self, coordinator: LekkerCoordinator, description: LekkerSensorDescription
    ) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    @override
    def native_value(self) -> float:
        """Return the count."""
        return self.entity_description.value(self.coordinator.data)

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any]:
        """Return what's counted."""
        return {"items": self.entity_description.items(self.coordinator.data)}
