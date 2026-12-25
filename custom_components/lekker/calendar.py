"""The household's meal plan as a calendar."""

from datetime import date, datetime, timedelta
from typing import Any, override

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import LekkerError
from .const import DOMAIN
from .coordinator import LekkerConfigEntry
from .entity import LekkerEntity

PARALLEL_UPDATES = 0

# Lekker is asked for a hundred days at a time, so a longer stretch means many requests.
MAX_RANGE = timedelta(days=5 * 366)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LekkerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the calendar."""
    async_add_entities([MealCalendar(entry.runtime_data, "meal_plan")])


class MealCalendar(LekkerEntity, CalendarEntity):
    """Every planned meal, as an event on its day."""

    @property
    @override
    def event(self) -> CalendarEvent | None:
        """Return the next meal that hasn't been eaten."""
        meals = self.coordinator.data.meals
        return next((self._event(m) for m in meals if not m["done"]), None)

    @override
    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Return the meals between two times."""
        if end_date - start_date > MAX_RANGE:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="range_too_long"
            )
        # The end isn't included, so midnight belongs to the day before.
        last = (end_date - timedelta(microseconds=1)).date()
        try:
            meals = await self.coordinator.client.meals(start_date.date(), last)
        except LekkerError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="request_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        return [self._event(m) for m in meals]

    def _event(self, meal: dict[str, Any]) -> CalendarEvent:
        day = date.fromisoformat(meal["date"])
        title = meal["title"]
        # Most meals are dinners, so only the others say which meal they are.
        if meal["slot"] != "dinner":
            title = f"{meal['slot'].capitalize()}: {title}"
        details = [
            f"Serves {meal['servings']}" if meal.get("servings") else None,
            meal.get("note"),
            self.recipe_url(meal),
        ]
        return CalendarEvent(
            start=day,
            end=day + timedelta(days=1),
            summary=title,
            description="\n".join(d for d in details if d) or None,
            uid=f"{meal['id']}",
        )
