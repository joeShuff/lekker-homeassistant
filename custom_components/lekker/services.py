"""Actions for automations and scripts."""

from datetime import date
from typing import Any

import probatio
from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, Unauthorized, UnknownUser
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import service
from homeassistant.util import dt as dt_util

from .api import LekkerError
from .const import DOMAIN, SLOTS
from .coordinator import LekkerConfigEntry

ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_MEAL = "meal"
ATTR_DATE = "date"
ATTR_SLOT = "slot"
ATTR_SERVINGS = "servings"
ATTR_NOTE = "note"

SERVICE_PLAN_MEAL = "plan_meal"

PLAN_MEAL_SCHEMA = probatio.Schema(
    {
        probatio.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        probatio.Required(ATTR_MEAL): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Optional(ATTR_DATE): cv.date,
        probatio.Optional(ATTR_SLOT, default="dinner"): probatio.In(SLOTS),
        probatio.Optional(ATTR_SERVINGS): cv.positive_int,
        probatio.Optional(ATTR_NOTE): cv.string,
    }
)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_PLAN_MEAL,
        _plan_meal,
        schema=PLAN_MEAL_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )


async def _check_allowed(call: ServiceCall, entry: LekkerConfigEntry) -> None:
    """Refuse someone who isn't allowed to control the household's meal plan."""
    if call.context.user_id is None:
        return  # An automation.
    user = await call.hass.auth.async_get_user(call.context.user_id)
    if user is None:
        raise UnknownUser(context=call.context)
    calendar = er.async_get(call.hass).async_get_entity_id(
        "calendar", DOMAIN, f"{entry.entry_id}_meal_plan"
    )
    if not user.is_admin and not (
        calendar and user.permissions.check_entity(calendar, POLICY_CONTROL)
    ):
        raise Unauthorized(
            context=call.context, entity_id=calendar, permission=POLICY_CONTROL
        )


async def _plan_meal(call: ServiceCall) -> ServiceResponse:
    """Plan a recipe by name, or anything else as plain text."""
    entry: LekkerConfigEntry = service.async_get_config_entry(
        call.hass, DOMAIN, call.data.get(ATTR_CONFIG_ENTRY_ID)
    )
    await _check_allowed(call, entry)
    coordinator = entry.runtime_data
    name: str = call.data[ATTR_MEAL].strip()
    day: date = call.data.get(ATTR_DATE) or dt_util.now().date()
    meal: dict[str, Any] = {"date": day.isoformat(), "slot": call.data[ATTR_SLOT]}
    for key in (ATTR_SERVINGS, ATTR_NOTE):
        if key in call.data:
            meal[key] = call.data[key]
    try:
        recipes = await coordinator.client.recipes()
        recipe = next(
            (r for r in recipes if r["name"].casefold() == name.casefold()), None
        )
        meal |= {"recipeId": recipe["id"]} if recipe else {"title": name}
        planned = await coordinator.client.plan_meal(meal)
    except LekkerError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="request_failed",
            translation_placeholders={"error": str(err)},
        ) from err
    await coordinator.async_refresh()
    return {
        "meal_id": planned["id"],
        "title": planned["title"],
        "date": planned["date"],
        "slot": planned["slot"],
        "recipe_id": planned.get("recipeId"),
    }
