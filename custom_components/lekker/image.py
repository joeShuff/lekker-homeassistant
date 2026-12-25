"""Pictures of today's and tomorrow's dinner."""

from datetime import timedelta
from pathlib import Path
from typing import override

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import LekkerError
from .const import LOGGER
from .coordinator import LekkerConfigEntry, LekkerCoordinator
from .entity import LekkerEntity

PARALLEL_UPDATES = 0

# Only plain pictures: an SVG can carry a script, which would run as Home Assistant's own.
PHOTO_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/avif",
    "image/heic",
    "image/heif",
}

PLACEHOLDER = Path(__file__).parent / "placeholder.png"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LekkerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the images."""
    coordinator = entry.runtime_data
    placeholder = await hass.async_add_executor_job(PLACEHOLDER.read_bytes)
    async_add_entities(
        [
            DinnerImage(hass, coordinator, "dinner_today", 0, placeholder),
            DinnerImage(hass, coordinator, "dinner_tomorrow", 1, placeholder),
        ]
    )


class DinnerImage(LekkerEntity, ImageEntity):
    """The photo of a dinner's recipe, or a placeholder when there isn't one."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: LekkerCoordinator,
        key: str,
        days: int,
        placeholder: bytes,
    ) -> None:
        """Set up the image for a number of days from today."""
        LekkerEntity.__init__(self, coordinator, key)
        ImageEntity.__init__(self, hass)
        self._attr_unique_id = f"{self._attr_unique_id}_image"
        self._days = days
        self._placeholder = placeholder
        self._photo: bytes | None = None
        self._photo_id = self._find_photo()
        self._attr_content_type = "image/png"
        self._attr_image_last_updated = dt_util.utcnow()

    def _find_photo(self) -> int | None:
        """Return the first photo among the day's dinners."""
        data = self.coordinator.data
        dinners = data.meals_on(data.today + timedelta(days=self._days), "dinner")
        return next((p for m in dinners if (p := m.get("coverPhotoId"))), None)

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        """Mark the image as new when the photo is a different one."""
        photo_id = self._find_photo()
        if photo_id != self._photo_id:
            self._photo_id = photo_id
            self._photo = None
            self._attr_image_last_updated = dt_util.utcnow()
        super()._handle_coordinator_update()

    @override
    async def async_image(self) -> bytes | None:
        """Return the photo, fetching it the first time it's asked for."""
        photo_id = self._photo_id
        if photo_id is not None and self._photo is None:
            try:
                photo, content_type = await self.coordinator.client.photo(photo_id)
            except LekkerError as err:
                # Not kept, so the photo is tried again next time.
                LOGGER.debug("Couldn't load photo %s: %s", photo_id, err)
            else:
                if photo_id == self._photo_id and content_type in PHOTO_TYPES:
                    self._photo = photo
                    self._attr_content_type = content_type
        if self._photo is None:
            self._attr_content_type = "image/png"
            return self._placeholder
        return self._photo
