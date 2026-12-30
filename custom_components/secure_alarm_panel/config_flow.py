"""Config flow for Secure Alarm Panel."""

from __future__ import annotations

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback

from .const import (
    CONF_GAS_GLOBAL_CUTOFF,
    CONF_GLOBAL_LOCK_ENABLED,
    CONF_GLOBAL_ROBOT_ENABLED,
    CONF_SIREN_ENABLED,
    CONF_TELEGRAM_ENABLED,
    CONF_TELEGRAM_TARGET,
    DEFAULT_GAS_GLOBAL_CUTOFF,
    DEFAULT_GLOBAL_LOCK_ENABLED,
    DEFAULT_GLOBAL_ROBOT_ENABLED,
    DEFAULT_SIREN_ENABLED,
    DEFAULT_TELEGRAM_ENABLED,
    DEFAULT_TELEGRAM_TARGET,
    DOMAIN,
)


class SecureAlarmPanelConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle single-instance config flow for Secure Alarm Panel."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()

        if user_input is not None:
            return self.async_create_entry(title="Secure Alarm Panel", data=user_input)

        schema = vol.Schema(
            {
                vol.Optional(CONF_TELEGRAM_ENABLED, default=DEFAULT_TELEGRAM_ENABLED): bool,
                vol.Optional(CONF_TELEGRAM_TARGET, default=DEFAULT_TELEGRAM_TARGET): str,
                vol.Optional(CONF_SIREN_ENABLED, default=DEFAULT_SIREN_ENABLED): bool,
                vol.Optional(CONF_GLOBAL_LOCK_ENABLED, default=DEFAULT_GLOBAL_LOCK_ENABLED): bool,
                vol.Optional(CONF_GLOBAL_ROBOT_ENABLED, default=DEFAULT_GLOBAL_ROBOT_ENABLED): bool,
                vol.Optional(CONF_GAS_GLOBAL_CUTOFF, default=DEFAULT_GAS_GLOBAL_CUTOFF): bool,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return SecureAlarmPanelOptionsFlow(config_entry)


class SecureAlarmPanelOptionsFlow(config_entries.OptionsFlow):
    """Options flow for Secure Alarm Panel."""

    def __init__(self, config_entry) -> None:
        self._entry = config_entry

    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        def _val(key, default):
            return self._entry.options.get(key, self._entry.data.get(key, default))

        schema = vol.Schema(
            {
                vol.Optional(CONF_TELEGRAM_ENABLED, default=_val(CONF_TELEGRAM_ENABLED, DEFAULT_TELEGRAM_ENABLED)): bool,
                vol.Optional(CONF_TELEGRAM_TARGET, default=_val(CONF_TELEGRAM_TARGET, DEFAULT_TELEGRAM_TARGET)): str,
                vol.Optional(CONF_SIREN_ENABLED, default=_val(CONF_SIREN_ENABLED, DEFAULT_SIREN_ENABLED)): bool,
                vol.Optional(CONF_GLOBAL_LOCK_ENABLED, default=_val(CONF_GLOBAL_LOCK_ENABLED, DEFAULT_GLOBAL_LOCK_ENABLED)): bool,
                vol.Optional(CONF_GLOBAL_ROBOT_ENABLED, default=_val(CONF_GLOBAL_ROBOT_ENABLED, DEFAULT_GLOBAL_ROBOT_ENABLED)): bool,
                vol.Optional(CONF_GAS_GLOBAL_CUTOFF, default=_val(CONF_GAS_GLOBAL_CUTOFF, DEFAULT_GAS_GLOBAL_CUTOFF)): bool,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
