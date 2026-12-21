"""Keeps a household's data up to date."""

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, override

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import LekkerAuthError, LekkerClient, LekkerError
from .const import DAYS_AHEAD, DOMAIN, LOGGER, UPDATE_INTERVAL

type LekkerConfigEntry = ConfigEntry[LekkerCoordinator]

# The kinds of change that alter something shown here.
TOPICS = {"plan", "stock", "shopping", "recipes"}

RETRY_FIRST = 5
RETRY_MAX = 300


@dataclass
class LekkerData:
    """What Lekker knows, as of the last refresh."""

    today: date
    meals: list[dict[str, Any]]
    stock: list[dict[str, Any]]
    lists: dict[int, dict[str, Any]]

    def meals_on(self, day: date, slot: str | None = None) -> list[dict[str, Any]]:
        """Return a day's meals, or only those in one slot."""
        return [
            m
            for m in self.meals
            if m["date"] == day.isoformat() and slot in (None, m["slot"])
        ]


class LekkerCoordinator(DataUpdateCoordinator[LekkerData]):
    """Fetches a household's data, and again whenever Lekker says it changed."""

    config_entry: LekkerConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: LekkerConfigEntry,
        client: LekkerClient,
    ) -> None:
        """Set up the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
            # The first change shows at once, and a burst of them becomes one more refresh.
            request_refresh_debouncer=Debouncer(
                hass, LOGGER, cooldown=1, immediate=True
            ),
        )
        self.client = client
        self.household: dict[str, Any] = {}
        self.units: dict[str, dict[str, Any]] = {}

    @override
    async def _async_setup(self) -> None:
        """Fetch what doesn't change while running."""
        self.household = await self._ask(self.client.household())
        self.units = {u["code"]: u for u in await self._ask(self.client.units())}

    @override
    async def _async_update_data(self) -> LekkerData:
        """Fetch everything the entities show."""
        return await self._ask(self._fetch())

    async def _fetch(self) -> LekkerData:
        today = dt_util.now().date()
        meals, stock, summaries = await asyncio.gather(
            self.client.meals(today, today + timedelta(days=DAYS_AHEAD)),
            self.client.stock(),
            self.client.shopping_lists(),
        )
        lists = await asyncio.gather(
            *(self.client.shopping_list(s["id"]) for s in summaries)
        )
        return LekkerData(today, meals, stock, {lst["id"]: lst for lst in lists})

    async def _ask[T](self, request: Any) -> T:
        """Await a request, turning its errors into the ones Home Assistant expects."""
        try:
            return await request
        except LekkerAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="bad_key"
            ) from err
        except LekkerError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(err)},
            ) from err

    @callback
    def async_start(self) -> None:
        """Start listening for changes, and move on a day at midnight."""
        self.config_entry.async_create_background_task(
            self.hass, self._listen(), f"{DOMAIN} changes"
        )

        async def new_day(_now: datetime) -> None:
            await self.async_request_refresh()

        self.config_entry.async_on_unload(
            async_track_time_change(self.hass, new_day, hour=0, minute=0, second=1)
        )

    async def _listen(self) -> None:
        """Refresh whenever something changes in Lekker, reconnecting when the feed drops."""
        wait = RETRY_FIRST
        while True:
            try:
                async for topic in self.client.changes():
                    # On connecting, catch up on whatever changed while not listening.
                    if topic is None or topic in TOPICS:
                        await self.async_request_refresh()
                    wait = RETRY_FIRST
            except LekkerAuthError:
                # The refresh finds the same, and asks for a new key.
                await self.async_request_refresh()
            except LekkerError as err:
                LOGGER.debug("Lost Lekker's changes, retrying in %s s: %s", wait, err)
            await asyncio.sleep(wait)
            wait = min(wait * 2, RETRY_MAX)
