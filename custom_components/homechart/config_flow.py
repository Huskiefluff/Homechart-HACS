"""Config flow for Homechart integration."""
from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector

from .api import HomechartApi, HomechartApiError, HomechartAuthError
from .const import CONF_API_KEY, CONF_URL, DEFAULT_NAME, DEFAULT_URL, DOMAIN

_LOGGER = logging.getLogger(__name__)

API_KEY_FIELD = {
    vol.Required(CONF_API_KEY): selector.TextSelector(
        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
    )
}
URL_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.URL)
)


class HomechartConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Homechart."""

    VERSION = 1

    async def _async_check(
        self, url: str, api_key: str, errors: dict[str, str]
    ) -> str | None:
        """Return the account ID, or fill errors."""
        api = HomechartApi(url, api_key)
        try:
            account = await self.hass.async_add_executor_job(api.get_account)
        except HomechartAuthError:
            errors["base"] = "invalid_auth"
        except HomechartApiError as err:
            _LOGGER.warning("Could not connect to Homechart: %s", err)
            errors["base"] = "cannot_connect"
        except Exception:
            _LOGGER.exception("Unexpected exception")
            errors["base"] = "unknown"
        else:
            if account.get("id"):
                return account["id"]
            errors["base"] = "invalid_auth"
        return None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            url = user_input.get(CONF_URL, DEFAULT_URL)
            if account_id := await self._async_check(
                url, user_input[CONF_API_KEY], errors
            ):
                await self.async_set_unique_id(account_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=user_input.get(CONF_NAME, DEFAULT_NAME), data=user_input
                )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    **API_KEY_FIELD,
                    vol.Optional(CONF_URL, default=DEFAULT_URL): URL_SELECTOR,
                    vol.Optional(
                        CONF_NAME, default=DEFAULT_NAME
                    ): selector.TextSelector(),
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle a session that no longer works."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new session."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()

        if user_input is not None and await self._async_check(
            entry.data.get(CONF_URL, DEFAULT_URL), user_input[CONF_API_KEY], errors
        ):
            return self.async_update_reload_and_abort(entry, data_updates=user_input)

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(API_KEY_FIELD),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle reconfiguration."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()

        if user_input is not None and await self._async_check(
            user_input.get(CONF_URL, DEFAULT_URL), user_input[CONF_API_KEY], errors
        ):
            return self.async_update_reload_and_abort(entry, data_updates=user_input)

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    **API_KEY_FIELD,
                    vol.Optional(
                        CONF_URL, default=entry.data.get(CONF_URL, DEFAULT_URL)
                    ): URL_SELECTOR,
                }
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> HomechartOptionsFlow:
        """Get the options flow for this handler."""
        return HomechartOptionsFlow()


class HomechartOptionsFlow(OptionsFlowWithReload):
    """Handle Homechart options."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        "show_completed_tasks",
                        default=options.get("show_completed_tasks", False),
                    ): selector.BooleanSelector(),
                    vol.Optional(
                        "upcoming_days", default=options.get("upcoming_days", 7)
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=1, max=30, mode=selector.NumberSelectorMode.BOX
                        )
                    ),
                }
            ),
        )
