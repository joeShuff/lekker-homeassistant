"""What every Lekker entity has in common."""

from typing import Any

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import LekkerCoordinator


class LekkerEntity(CoordinatorEntity[LekkerCoordinator]):
    """An entity belonging to a household."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: LekkerCoordinator, key: str) -> None:
        """Set up the entity, named after its key."""
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name=f"Lekker {coordinator.household['name']}",
            manufacturer="Lekker",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=coordinator.client.url,
        )

    def recipe_url(self, meal: dict[str, Any]) -> str | None:
        """Return the link to a meal's recipe."""
        if (recipe_id := meal.get("recipeId")) is None:
            return None
        return f"{self.coordinator.client.url}/recipes/{recipe_id}"
