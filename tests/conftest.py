"""A pretend Lekker to test against."""

import asyncio
from datetime import date, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lekker.api import LekkerClient, LekkerError
from custom_components.lekker.const import DOMAIN

URL = "https://lekker.example.com"


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load the integration."""


class FakeLekker:
    """Answers like Lekker's API does, from plain lists."""

    def __init__(self) -> None:
        """Start with one household and a bit of everything."""
        self.error: LekkerError | None = None
        self.household = {"id": 7, "name": "Home"}
        self.meals: list[dict[str, Any]] = []
        self.stock: list[dict[str, Any]] = []
        self.recipes = [{"id": 5, "name": "Fish pie"}]
        self.lists = {1: {"id": 1, "name": "Shopping", "items": [], "recent": []}}
        self.sent: list[tuple[str, dict[str, Any] | None]] = []
        self.feed: asyncio.Queue[str | LekkerError | None] = asyncio.Queue()
        self.asked: list[tuple[str, str]] = []

    def plan(self, days: int, title: str, **extra: Any) -> None:
        """Plan a meal some days from today."""
        day = (dt_util.now().date() + timedelta(days=days)).isoformat()
        self.meals.append(
            {
                "id": len(self.meals) + 1,
                "date": day,
                "slot": "dinner",
                "title": title,
                "done": False,
                **extra,
            }
        )

    def item(self, item_id: int, name: str, **extra: Any) -> None:
        """Put something on the shopping list."""
        self.lists[1]["items"].append(
            {"id": item_id, "name": name, "priority": "normal", **extra}
        )

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Stand in for LekkerClient._request."""
        if self.error:
            raise self.error
        if method == "GET":
            if path == "meal-plan":
                start, end = kwargs["params"]["from"], kwargs["params"]["to"]
                assert date.fromisoformat(end) - date.fromisoformat(start) <= timedelta(
                    100
                )
                self.asked.append((start, end))
                return [m for m in self.meals if start <= m["date"] <= end]
            if path.startswith("shopping-lists/"):
                return self.lists[int(path.split("/")[1])]
            return {
                "household": self.household,
                "units": [
                    {"code": "l", "singular": "l", "plural": "l"},
                    {"code": "can", "singular": "can", "plural": "cans"},
                    {"code": "pc", "singular": "", "plural": ""},
                ],
                "stock": self.stock,
                "recipes": self.recipes,
                "shopping-lists": [{"id": i} for i in self.lists],
            }[path]
        if path == "parse-ingredients":
            words = kwargs["json"]["lines"][0].split()
            if not words[0].isdigit():
                return [{"name": " ".join(words)}]
            unit = words[1] if words[1] == "l" else None
            name = " ".join(words[2 if unit else 1 :])
            return [{"amount": float(words[0]), "unit": unit, "name": name}]
        self.sent.append((f"{method} {path}", kwargs.get("json")))
        if path == "meal-plan":
            return {"id": 99, "title": "Fish pie", **kwargs["json"]}
        return None

    async def changes(self) -> Any:
        """Stand in for LekkerClient.changes."""
        while True:
            change = await self.feed.get()
            if isinstance(change, LekkerError):
                raise change
            yield change


@pytest.fixture
def lekker() -> Any:
    """Replace the network with a pretend Lekker."""
    fake = FakeLekker()
    with (
        patch.object(LekkerClient, "_request", side_effect=fake.request),
        patch.object(LekkerClient, "changes", side_effect=fake.changes),
    ):
        yield fake


@pytest.fixture
def entry(hass: Any) -> MockConfigEntry:
    """Return a household that's been added but not set up."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Home",
        unique_id="lekker.example.com/7",
        data={"url": URL, "api_key": "lk_old"},
    )
    entry.add_to_hass(hass)
    return entry
