"""What shows up in Home Assistant, and what it sends back."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.components.image import async_get_image
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lekker.api import (
    LekkerAuthError,
    LekkerClient,
    LekkerConnectionError,
    LekkerError,
)

TODO = "todo.lekker_home_shopping"


async def start(hass: HomeAssistant, entry) -> None:
    """Set up the household."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def items(hass: HomeAssistant) -> list[tuple[str, str | None, str]]:
    """Return the shopping list as Home Assistant sees it."""
    got = await hass.services.async_call(
        "todo",
        "get_items",
        {"entity_id": TODO, "status": ["needs_action", "completed"]},
        blocking=True,
        return_response=True,
    )
    return [
        (i["summary"], i.get("description"), i["status"]) for i in got[TODO]["items"]
    ]


async def test_dinners(hass: HomeAssistant, lekker, entry) -> None:
    """Dinner shows by name, and is unknown when nothing's planned."""
    lekker.plan(0, "Fish pie", recipeId=5, servings=4)
    lekker.plan(0, "Peas")
    lekker.plan(0, "Soup", slot="lunch")
    await start(hass, entry)
    today = hass.states.get("sensor.lekker_home_dinner_today")
    assert today.state == "Fish pie and Peas"
    assert today.attributes["recipe_url"] == "https://lekker.example.com/recipes/5"
    assert hass.states.get("sensor.lekker_home_dinner_tomorrow").state == "unknown"


async def test_midnight(hass: HomeAssistant, lekker, entry, freezer) -> None:
    """Tomorrow's dinner becomes today's at midnight."""
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-07-01 22:58:00+00:00")
    lekker.plan(1, "Fish pie")
    await start(hass, entry)
    assert hass.states.get("sensor.lekker_home_dinner_tomorrow").state == "Fish pie"
    freezer.move_to("2026-07-01 23:00:02+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.lekker_home_dinner_today").state == "Fish pie"


async def test_freezer(hass: HomeAssistant, lekker, entry) -> None:
    """Frozen portions are counted, and tomorrow's frozen meal says to defrost it."""
    lekker.stock = [
        {"id": 1, "name": "Chilli", "locationKind": "freezer", "quantity": 3.0},
        {
            "id": 2,
            "name": "Peas",
            "locationKind": "freezer",
            "quantity": 500,
            "unit": "g",
        },
        {"id": 3, "name": "Curry", "locationKind": "fridge", "quantity": 2.0},
    ]
    lekker.plan(1, "Curry", stockItemId=3)
    await start(hass, entry)
    defrost = "binary_sensor.lekker_home_defrost_for_tomorrow"
    assert hass.states.get("sensor.lekker_home_freezer_portions").state == "3.0"
    assert hass.states.get(defrost).state == "off"
    lekker.plan(1, "Chilli", stockItemId=1)
    lekker.feed.put_nowait("plan")
    await hass.async_block_till_done(wait_background_tasks=False)
    await entry.runtime_data.async_refresh()
    assert hass.states.get(defrost).state == "on"
    assert hass.states.get(defrost).attributes["meals"] == ["Chilli"]


async def test_images(hass: HomeAssistant, lekker, entry) -> None:
    """A dinner without a photo, or with one that won't load, gets the placeholder."""
    lekker.plan(0, "Fish pie", coverPhotoId=3)
    await start(hass, entry)
    today, tomorrow = (
        "image.lekker_home_dinner_today",
        "image.lekker_home_dinner_tomorrow",
    )
    with patch.object(LekkerClient, "photo", side_effect=LekkerConnectionError("no")):
        assert (await async_get_image(hass, today)).content_type == "image/png"
    with patch.object(
        LekkerClient, "photo", return_value=(b"photo", "image/webp")
    ) as get:
        for _ in range(2):
            image = await async_get_image(hass, today)
            assert (image.content, image.content_type) == (b"photo", "image/webp")
        get.assert_called_once_with(3)
    assert (await async_get_image(hass, tomorrow)).content_type == "image/png"

    before = hass.states.get(today).state
    await entry.runtime_data.async_refresh()
    assert hass.states.get(today).state == before
    lekker.meals.clear()
    await entry.runtime_data.async_refresh()
    assert hass.states.get(today).state != before
    assert (await async_get_image(hass, today)).content_type == "image/png"


async def test_only_pictures(hass: HomeAssistant, lekker, entry) -> None:
    """An SVG can carry a script, so it isn't passed on."""
    lekker.plan(0, "Fish pie", coverPhotoId=3)
    await start(hass, entry)
    with patch.object(LekkerClient, "photo", return_value=(b"<svg/>", "image/svg+xml")):
        image = await async_get_image(hass, "image.lekker_home_dinner_today")
    assert image.content_type == "image/png"


async def test_calendar_has_a_limit(hass: HomeAssistant, lekker, entry) -> None:
    """Thousands of years would be thousands of requests."""
    await start(hass, entry)
    lekker.asked.clear()
    now = dt_util.start_of_local_day()
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "calendar",
            "get_events",
            {
                "entity_id": "calendar.lekker_home_meal_plan",
                "start_date_time": now,
                "end_date_time": now + timedelta(days=100_000),
            },
            blocking=True,
            return_response=True,
        )
    assert not lekker.asked


async def test_calendar(hass: HomeAssistant, lekker, entry) -> None:
    """Meals are all-day events, and a long stretch is asked for in parts."""
    lekker.plan(0, "Soup", slot="lunch")
    lekker.plan(150, "Fish pie", recipeId=5, note="Big dish")
    await start(hass, entry)
    lekker.asked.clear()
    now = dt_util.start_of_local_day()
    calendar = "calendar.lekker_home_meal_plan"
    got = await hass.services.async_call(
        "calendar",
        "get_events",
        {
            "entity_id": calendar,
            "start_date_time": now,
            "end_date_time": now + timedelta(days=250),
        },
        blocking=True,
        return_response=True,
    )
    soup, pie = got[calendar]["events"]
    assert soup["summary"] == "Lunch: Soup"
    assert soup["end"] == (now.date() + timedelta(days=1)).isoformat()
    assert pie["description"] == "Big dish\nhttps://lekker.example.com/recipes/5"
    assert len(lekker.asked) == 3
    assert lekker.asked[-1][1] == (now.date() + timedelta(days=249)).isoformat()


async def test_reading_the_list(hass: HomeAssistant, lekker, entry) -> None:
    """Amounts and notes go in the description, and urgent things are counted."""
    lekker.item(1, "milk", amount=1.5, unit="l", note="semi-skimmed")
    lekker.item(2, "tomatoes", amount=2, unit="can", priority="urgent")
    lekker.lists[1]["recent"] = [
        {
            "id": 3,
            "name": "eggs",
            "amount": 6,
            "priority": "urgent",
            "checkedAt": "2026",
        }
    ]
    await start(hass, entry)
    assert await items(hass) == [
        ("milk", "1.5 l\nsemi-skimmed", "needs_action"),
        ("tomatoes", "2 cans", "needs_action"),
        ("eggs", "6", "completed"),
    ]
    assert hass.states.get(TODO).state == "2"
    assert hass.states.get("sensor.lekker_home_urgent_shopping").state == "1"


@pytest.mark.parametrize(
    ("change", "sent"),
    [
        ({"rename": "oat milk"}, [("PATCH shopping-items/1", {"name": "oat milk"})]),
        (
            {"status": "completed"},
            [("POST shopping-items/1/check", {"learnOrder": False})],
        ),
        (
            {"description": "2 l\nwhole"},
            [("PATCH shopping-items/1", {"note": "whole"})],
        ),
        (
            {"description": "3 l\nblue one"},
            [
                (
                    "PATCH shopping-items/1",
                    {"amount": 3.0, "unit": "l", "note": "blue one"},
                )
            ],
        ),
        (
            {"description": "3"},
            [("PATCH shopping-items/1", {"amount": 3.0, "unit": "pc", "note": ""})],
        ),
        (
            {"description": "for Sunday"},
            [("PATCH shopping-items/1", {"clearAmount": True, "note": "for Sunday"})],
        ),
        (
            {"description": ""},
            [("PATCH shopping-items/1", {"clearAmount": True, "note": ""})],
        ),
    ],
)
async def test_changing_an_item(
    hass: HomeAssistant, lekker, entry, change, sent
) -> None:
    """Only what changed is sent."""
    lekker.item(1, "milk", amount=2, unit="l", note="blue one")
    await start(hass, entry)
    await hass.services.async_call(
        "todo",
        "update_item",
        {"entity_id": TODO, "item": "milk", **change},
        blocking=True,
    )
    assert lekker.sent == sent


async def test_adding_and_removing(hass: HomeAssistant, lekker, entry) -> None:
    """New items keep their amount and note, and removed ones go."""
    lekker.item(1, "milk")
    await start(hass, entry)
    for data in (
        {"item": "2 l juice"},
        {"item": "eggs", "description": "6\nfree range"},
    ):
        await hass.services.async_call(
            "todo", "add_item", {"entity_id": TODO, **data}, blocking=True
        )
    await hass.services.async_call(
        "todo", "remove_item", {"entity_id": TODO, "item": "milk"}, blocking=True
    )
    assert lekker.sent == [
        ("POST shopping-lists/1/items", {"text": "2 l juice", "note": None}),
        (
            "POST shopping-lists/1/items",
            {"text": "eggs", "note": "free range", "amount": 6.0, "unit": None},
        ),
        ("DELETE shopping-items/1", None),
    ]


async def test_lists_come_and_go(hass: HomeAssistant, lekker, entry) -> None:
    """A list made or deleted in Lekker is added or removed here."""
    await start(hass, entry)
    lekker.lists[2] = {"id": 2, "name": "Camping", "items": [], "recent": []}
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("todo.lekker_home_camping").state == "0"
    del lekker.lists[2]
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("todo.lekker_home_camping") is None


@pytest.mark.parametrize(
    ("meal", "expected"),
    [("fish PIE", {"recipeId": 5}), ("Takeaway", {"title": "Takeaway"})],
)
async def test_plan_a_meal(hass: HomeAssistant, lekker, entry, meal, expected) -> None:
    """A recipe's name plans the recipe; anything else is plain text."""
    await start(hass, entry)
    answer = await hass.services.async_call(
        "lekker",
        "plan_meal",
        {"meal": meal, "date": "2026-12-24", "servings": 2},
        blocking=True,
        return_response=True,
    )
    assert answer["meal_id"] == 99
    assert lekker.sent == [
        (
            "POST meal-plan",
            {"date": "2026-12-24", "slot": "dinner", "servings": 2, **expected},
        )
    ]


async def test_who_can_plan(
    hass: HomeAssistant, lekker, entry, hass_read_only_user, hass_admin_user
) -> None:
    """Someone who can only look at things can't plan a meal."""
    await start(hass, entry)

    async def plan(user) -> None:
        await hass.services.async_call(
            "lekker",
            "plan_meal",
            {"meal": "Toast"},
            blocking=True,
            context=Context(user_id=user.id),
        )

    with pytest.raises(Unauthorized):
        await plan(hass_read_only_user)
    assert not lekker.sent
    await plan(hass_admin_user)
    assert lekker.sent


async def test_errors_reach_the_person(hass: HomeAssistant, lekker, entry) -> None:
    """Lekker's own message shows when it says no."""
    await start(hass, entry)
    lekker.error = LekkerError("Servings should be between 1 and 100")
    with pytest.raises(HomeAssistantError, match="between 1 and 100"):
        await hass.services.async_call(
            "lekker", "plan_meal", {"meal": "Toast"}, blocking=True
        )


async def test_changes_arrive(hass: HomeAssistant, lekker, entry) -> None:
    """A change in Lekker shows without waiting for the next poll."""
    await start(hass, entry)
    lekker.plan(0, "Fish pie")
    lekker.feed.put_nowait("plan")
    for _ in range(20):
        await hass.async_block_till_done()
    assert hass.states.get("sensor.lekker_home_dinner_today").state == "Fish pie"


async def test_lekker_goes_away(hass: HomeAssistant, lekker, entry) -> None:
    """Entities are unavailable while Lekker is, and a removed key asks for a new one."""
    await start(hass, entry)
    lekker.error = LekkerConnectionError("down")
    await entry.runtime_data.async_refresh()
    assert hass.states.get("sensor.lekker_home_dinner_today").state == "unavailable"
    lekker.error = LekkerAuthError("removed")
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert [
        f["context"]["source"] for f in hass.config_entries.flow.async_progress()
    ] == ["reauth"]
    assert await hass.config_entries.async_unload(entry.entry_id)
