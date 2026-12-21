"""Lekker's shopping lists as to-do lists."""

from collections.abc import Coroutine
from typing import Any, override

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import LekkerError
from .const import DOMAIN
from .coordinator import LekkerConfigEntry, LekkerCoordinator
from .entity import LekkerEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LekkerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up a to-do list for each shopping list, now and when one is made later."""
    coordinator = entry.runtime_data
    added: set[int] = set()
    prefix = f"{entry.entry_id}_shopping_list_"

    @callback
    def update_lists() -> None:
        current = set(coordinator.data.lists)
        if new := current - added:
            async_add_entities(ShoppingList(coordinator, i) for i in sorted(new))
        added.clear()
        added.update(current)
        registry = er.async_get(hass)
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            if (
                entity.unique_id.startswith(prefix)
                and int(entity.unique_id.removeprefix(prefix)) not in current
            ):
                registry.async_remove(entity.entity_id)

    entry.async_on_unload(coordinator.async_add_listener(update_lists))
    update_lists()


class ShoppingList(LekkerEntity, TodoListEntity):
    """A shopping list.

    An item's description is its amount on the first line, then its note.
    """

    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
        | TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
    )

    def __init__(self, coordinator: LekkerCoordinator, list_id: int) -> None:
        """Set up the list."""
        super().__init__(coordinator, "shopping_list")
        self._attr_unique_id = f"{self._attr_unique_id}_{list_id}"
        self._list_id = list_id
        self._attr_name = coordinator.data.lists[list_id]["name"]

    @property
    @override
    def available(self) -> bool:
        """Return whether the list is still there."""
        return super().available and self._list_id in self.coordinator.data.lists

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        """Follow the list's name as well as its items."""
        if lst := self.coordinator.data.lists.get(self._list_id):
            self._attr_name = lst["name"]
        super()._handle_coordinator_update()

    @property
    def _items(self) -> list[dict[str, Any]]:
        """Return the items to buy, in shop order, then the ones ticked off lately."""
        lst = self.coordinator.data.lists.get(self._list_id)
        return [*lst["items"], *lst["recent"]] if lst else []

    @property
    @override
    def todo_items(self) -> list[TodoItem]:
        """Return the list's items."""
        return [
            TodoItem(
                uid=str(i["id"]),
                summary=i["name"],
                description=self._describe(i),
                status=TodoItemStatus.COMPLETED
                if i.get("checkedAt")
                else TodoItemStatus.NEEDS_ACTION,
            )
            for i in self._items
        ]

    @override
    async def async_create_todo_item(self, item: TodoItem) -> None:
        """Add an item. Lekker reads amounts out of names like "2 l milk"."""
        await self._send(self._create(item))

    async def _create(self, item: TodoItem) -> None:
        amount, note = await self._read(item.description, item.summary or "")
        await self.coordinator.client.add_item(
            self._list_id, {"text": item.summary, "note": note, **amount}
        )

    @override
    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Change an item, sending only what's different."""
        await self._send(self._update(item))

    async def _update(self, item: TodoItem) -> None:
        client = self.coordinator.client
        current = next((i for i in self._items if str(i["id"]) == item.uid), None)
        if current is None:
            raise LekkerError("That item isn't on the list any more")
        patch: dict[str, Any] = {}
        name = item.summary or current["name"]
        if name != current["name"]:
            patch["name"] = name
        described = self._describe(current)
        if (item.description or "").strip() != (described or ""):
            if (item.description or "").split("\n")[0].strip() == self._amount(current):
                note = (item.description or "").partition("\n")[2].strip()
            else:
                amount, note = await self._read(item.description, name)
                if amount:
                    # "3" in place of "2 l" means three of them, not 3 l.
                    patch |= {
                        "amount": amount["amount"],
                        "unit": amount["unit"] or "pc",
                    }
                elif current.get("amount") is not None:
                    patch["clearAmount"] = True
            patch["note"] = note or ""
        if patch:
            await client.update_item(current["id"], patch)
        checked = item.status == TodoItemStatus.COMPLETED
        if checked != bool(current.get("checkedAt")):
            await client.check_item(current["id"], checked)

    @override
    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Remove items from the list."""
        await self._send(self._delete(uids))

    async def _delete(self, uids: list[str]) -> None:
        for uid in uids:
            await self.coordinator.client.delete_item(int(uid))

    async def _send(self, change: Coroutine[Any, Any, None]) -> None:
        """Make a change, then show the result."""
        try:
            await change
        except LekkerError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="request_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        finally:
            await self.coordinator.async_refresh()

    def _amount(self, item: dict[str, Any]) -> str | None:
        """Return an item's amount as text, like "2 l" or "3"."""
        if (amount := item.get("amount")) is None:
            return None
        number = f"{amount:.2f}".rstrip("0").rstrip(".")
        unit = self.coordinator.units.get(item.get("unit") or "", {})
        return (
            f"{number} {unit.get('singular' if amount == 1 else 'plural', '')}".strip()
        )

    def _describe(self, item: dict[str, Any]) -> str | None:
        return "\n".join(p for p in (self._amount(item), item.get("note")) if p) or None

    async def _read(
        self, description: str | None, name: str
    ) -> tuple[dict[str, Any], str | None]:
        """Split a description into an amount, when its first line is one, and a note."""
        text = (description or "").strip()
        if not text:
            return {}, None
        first, _, rest = text.partition("\n")
        parsed = await self.coordinator.client.parse(f"{first.strip()} {name}")
        if (
            parsed.get("amount") is not None
            and parsed["name"].casefold() == name.casefold()
        ):
            amount = {"amount": parsed["amount"], "unit": parsed.get("unit")}
            return amount, rest.strip() or None
        return {}, text
