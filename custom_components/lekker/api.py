"""A small client for the parts of Lekker's API that Home Assistant uses."""

import json
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any

import aiohttp

# Lekker answers for up to 100 days at a time.
MAX_DAYS = 100
TIMEOUT = aiohttp.ClientTimeout(total=20)
# Lekker sends a ping down the feed every 25 seconds, so a minute's silence means it's gone.
FEED_TIMEOUT = aiohttp.ClientTimeout(total=None, connect=20, sock_read=60)


class LekkerError(Exception):
    """Lekker couldn't do what was asked."""


class LekkerConnectionError(LekkerError):
    """Lekker couldn't be reached."""


class LekkerAuthError(LekkerError):
    """The API key is wrong or has been removed."""


class LekkerClient:
    """Talks to one household in Lekker, using the API key made in it."""

    def __init__(self, session: aiohttp.ClientSession, url: str, api_key: str) -> None:
        """Set up the client."""
        self._session = session
        self.url = url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {api_key}"}

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Send a request and return the JSON that comes back, if any."""
        try:
            async with self._session.request(
                method,
                f"{self.url}/api/{path}",
                headers=self._headers,
                timeout=TIMEOUT,
                **kwargs,
            ) as res:
                await _check(res)
                return await res.json() if res.status != 204 else None
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise LekkerConnectionError(str(err) or type(err).__name__) from err

    async def household(self) -> dict[str, Any]:
        """Return the household the key belongs to."""
        return await self._request("GET", "household")

    async def units(self) -> list[dict[str, Any]]:
        """Return the units Lekker knows."""
        return await self._request("GET", "units")

    async def meals(self, start: date, end: date) -> list[dict[str, Any]]:
        """Return the planned meals from start to end, both included."""
        meals: list[dict[str, Any]] = []
        while start <= end:
            until = min(end, start + timedelta(days=MAX_DAYS - 1))
            meals += await self._request(
                "GET",
                "meal-plan",
                params={"from": start.isoformat(), "to": until.isoformat()},
            )
            start = until + timedelta(days=1)
        return meals

    async def plan_meal(self, meal: dict[str, Any]) -> dict[str, Any]:
        """Add a meal to the plan."""
        return await self._request("POST", "meal-plan", json=meal)

    async def recipes(self) -> list[dict[str, Any]]:
        """Return every recipe's summary."""
        return await self._request("GET", "recipes")

    async def stock(self) -> list[dict[str, Any]]:
        """Return everything in the freezer, fridge and cupboards."""
        return await self._request("GET", "stock")

    async def shopping_lists(self) -> list[dict[str, Any]]:
        """Return the shopping lists' names and counts."""
        return await self._request("GET", "shopping-lists")

    async def shopping_list(self, list_id: int) -> dict[str, Any]:
        """Return a shopping list with its items."""
        return await self._request("GET", f"shopping-lists/{list_id}")

    async def add_item(self, list_id: int, item: dict[str, Any]) -> None:
        """Add an item to a shopping list."""
        await self._request("POST", f"shopping-lists/{list_id}/items", json=item)

    async def update_item(self, item_id: int, patch: dict[str, Any]) -> None:
        """Change an item on a shopping list."""
        await self._request("PATCH", f"shopping-items/{item_id}", json=patch)

    async def check_item(self, item_id: int, checked: bool) -> None:
        """Tick an item off, or put it back on the list."""
        if checked:
            # Ticks made here aren't someone walking round a shop, so they don't teach its order.
            await self._request(
                "POST", f"shopping-items/{item_id}/check", json={"learnOrder": False}
            )
        else:
            await self._request("POST", f"shopping-items/{item_id}/uncheck")

    async def delete_item(self, item_id: int) -> None:
        """Remove an item from its shopping list."""
        await self._request("DELETE", f"shopping-items/{item_id}")

    async def parse(self, line: str) -> dict[str, Any]:
        """Split a line like "2 l milk" into amount, unit and name."""
        return (
            await self._request("POST", "parse-ingredients", json={"lines": [line]})
        )[0]

    async def photo(self, photo_id: int) -> tuple[bytes, str]:
        """Return a photo and its content type."""
        try:
            async with self._session.get(
                f"{self.url}/api/photos/{photo_id}",
                headers=self._headers,
                timeout=TIMEOUT,
            ) as res:
                await _check(res)
                return await res.read(), res.content_type
        except (aiohttp.ClientError, TimeoutError) as err:
            raise LekkerConnectionError(str(err) or type(err).__name__) from err

    async def changes(self) -> AsyncIterator[str | None]:
        """Yield None once connected, then the topic of each change as it happens."""
        try:
            async with self._session.get(
                f"{self.url}/api/events",
                headers={
                    **self._headers,
                    "Accept": "text/event-stream",
                    "Accept-Encoding": "identity",
                },
                timeout=FEED_TIMEOUT,
            ) as res:
                await _check(res)
                yield None
                async for raw in res.content:
                    line = raw.decode().strip()
                    if line.startswith("data:"):
                        yield json.loads(line.removeprefix("data:"))["topic"]
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError) as err:
            raise LekkerConnectionError(str(err) or type(err).__name__) from err


async def _check(res: aiohttp.ClientResponse) -> None:
    """Raise the right error for a failed request, with Lekker's own message when it sent one."""
    if res.ok:
        return
    try:
        message = (await res.json())["error"]
    except aiohttp.ClientError, ValueError, KeyError, TypeError:
        message = f"Lekker answered {res.status}"
    if res.status == 401:
        raise LekkerAuthError(message)
    if res.status >= 500:
        raise LekkerConnectionError(message)
    raise LekkerError(message)
