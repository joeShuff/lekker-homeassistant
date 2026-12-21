"""Setting up a household from the Home Assistant UI."""

from collections.abc import Mapping
from typing import Any, override

import probatio
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from yarl import URL

from .api import LekkerAuthError, LekkerClient, LekkerError
from .const import DOMAIN, LOGGER

EXAMPLE = {"example": "https://lekker.example.com"}
KEY_FIELD = TextSelector(
    TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="off")
)
USER_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_URL): TextSelector(
            TextSelectorConfig(type=TextSelectorType.URL)
        ),
        probatio.Required(probatio.Secret(CONF_API_KEY)): KEY_FIELD,
    }
)
REAUTH_SCHEMA = probatio.Schema(
    {probatio.Required(probatio.Secret(CONF_API_KEY)): KEY_FIELD}
)


class LekkerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Asks for Lekker's address and an API key, which belongs to one household."""

    VERSION = 1

    async def _check(self, data: dict[str, Any]) -> tuple[str | None, str | None]:
        """Try the address and key. Returns the household's name, or what went wrong."""
        try:
            url = URL(data[CONF_URL].strip()).origin()
        except ValueError:
            return None, "invalid_url"
        data[CONF_URL] = str(url)
        data[CONF_API_KEY] = data[CONF_API_KEY].strip()
        client = LekkerClient(
            async_get_clientsession(self.hass), data[CONF_URL], data[CONF_API_KEY]
        )
        try:
            household = await client.household()
            await self.async_set_unique_id(
                f"{url.host_port_subcomponent}/{household['id']}"
            )
            return household["name"], None
        except LekkerAuthError:
            return None, "invalid_auth"
        except LekkerError:
            return None, "cannot_connect"
        except Exception:  # noqa: BLE001
            LOGGER.exception("Unexpected answer from %s", url)
            return None, "unknown"

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a household."""
        errors: dict[str, str] = {}
        if user_input is not None:
            name, error = await self._check(user_input)
            if name is not None:
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=name, data=user_input)
            errors["base"] = error or "unknown"
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            description_placeholders=EXAMPLE,
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Ask for a new key when the old one stops working."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Check the new key is for the same household."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, **user_input}
            name, error = await self._check(data)
            if name is not None:
                self._abort_if_unique_id_mismatch(reason="wrong_household")
                return self.async_update_reload_and_abort(entry, data=data)
            errors["base"] = error or "unknown"
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_SCHEMA,
            description_placeholders={"household": entry.title},
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address or key of a household."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            name, error = await self._check(user_input)
            if name is not None:
                # The address may change, but the household has to stay the same one.
                new_id, old_id = self.unique_id or "", entry.unique_id or ""
                if new_id.rpartition("/")[2] != old_id.rpartition("/")[2]:
                    return self.async_abort(reason="wrong_household")
                if new_id != old_id:
                    self._abort_if_unique_id_configured()
                return self.async_update_reload_and_abort(
                    entry, unique_id=new_id, data=user_input
                )
            errors["base"] = error or "unknown"
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                USER_SCHEMA, user_input or {CONF_URL: entry.data[CONF_URL]}
            ),
            description_placeholders=EXAMPLE,
            errors=errors,
        )
