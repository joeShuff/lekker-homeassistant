"""Adding a household, and fixing it later."""

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.lekker.api import (
    LekkerAuthError,
    LekkerConnectionError,
    LekkerError,
)
from custom_components.lekker.const import DOMAIN

from .conftest import URL


async def test_add_a_household(hass: HomeAssistant, lekker) -> None:
    """A page's address and a key with stray spaces still work."""
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"url": f"{URL}/plan/", "api_key": " lk_new "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Home"
    assert result["data"] == {"url": URL, "api_key": "lk_new"}
    assert result["result"].unique_id == "lekker.example.com/7"


async def test_the_same_household_twice(hass: HomeAssistant, lekker, entry) -> None:
    """A second key for a household that's already here isn't a second household."""
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"url": URL, "api_key": "lk_new"}
    )
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("url", "raised", "error"),
    [
        (URL, LekkerAuthError("no"), "invalid_auth"),
        (URL, LekkerConnectionError("no"), "cannot_connect"),
        (URL, LekkerError("no"), "cannot_connect"),
        (URL, KeyError("no"), "unknown"),
        ("lekker", None, "invalid_url"),
    ],
)
async def test_mistakes(hass: HomeAssistant, lekker, url, raised, error) -> None:
    """The form says what's wrong and lets you try again."""
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    lekker.error = raised
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"url": url, "api_key": "lk_new"}
    )
    assert result["errors"] == {"base": error}
    lekker.error = None
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"url": URL, "api_key": "lk_new"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_new_key(hass: HomeAssistant, lekker, entry) -> None:
    """A key that stops working is swapped for another from the same household."""
    lekker.error = LekkerAuthError("removed")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    [flow] = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == "reauth"
    lekker.error = None
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"api_key": "lk_new"}
    )
    assert result["reason"] == "reauth_successful"
    assert entry.data == {"url": URL, "api_key": "lk_new"}


async def test_key_from_another_household(hass: HomeAssistant, lekker, entry) -> None:
    """Another household's key would quietly swap everything over, so it's refused."""
    lekker.household = {"id": 8, "name": "Cottage"}
    flow = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"api_key": "lk_new"}
    )
    assert result["reason"] == "wrong_household"
    flow = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"url": URL, "api_key": "lk_new"}
    )
    assert result["reason"] == "wrong_household"
    assert entry.data["api_key"] == "lk_old"


async def test_move_to_a_new_address(hass: HomeAssistant, lekker, entry) -> None:
    """Lekker can move without losing the household's entities."""
    flow = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"url": "http://10.0.0.5:8090", "api_key": "lk_new"}
    )
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["url"] == "http://10.0.0.5:8090"
    assert entry.unique_id == "10.0.0.5:8090/7"
