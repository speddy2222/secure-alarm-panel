"""The Secure Alarm Panel custom integration."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components.frontend import async_register_built_in_panel, async_remove_panel
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall

from .const import (
    DOMAIN,
    PANEL_FRONTEND_PATH,
    PANEL_ICON,
    PANEL_STATIC_PATH,
    PANEL_TITLE,
    PANEL_URL,
    PLATFORMS,
)
from .engine import SecureAlarmPanelEngine
from .websocket_api import async_register_ws_commands

_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    hass.data.setdefault(DOMAIN, {})
    async_register_ws_commands(hass)

    js_path = str(Path(__file__).parent / "www" / "secure-alarm-panel.js")
    await hass.http.async_register_static_paths(
        [StaticPathConfig(PANEL_STATIC_PATH, js_path, cache_headers=False)]
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.setdefault(DOMAIN, {})
    engine = SecureAlarmPanelEngine(hass, entry)
    hass.data[DOMAIN][entry.entry_id] = engine
    await engine.async_load_and_start()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async_register_built_in_panel(
        hass,
        component_name="custom",
        sidebar_title=PANEL_TITLE,
        sidebar_icon=PANEL_ICON,
        frontend_url_path=PANEL_FRONTEND_PATH,
        config={
            "_panel_custom": {
                "name": "secure-alarm-panel",
                "embed_iframe": False,
                "trust_external": False,
                "module_url": PANEL_URL,
            }
        },
        require_admin=False,
    )

    async def _svc_reset(call: ServiceCall) -> None:
        await engine.async_reset_alarm()

    async def _svc_rediscover(call: ServiceCall) -> None:
        await engine.async_rediscover()

    hass.services.async_register(DOMAIN, "reset", _svc_reset)
    hass.services.async_register(DOMAIN, "rediscover", _svc_rediscover)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    engine: SecureAlarmPanelEngine = hass.data[DOMAIN].pop(entry.entry_id)
    await engine.async_stop()
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not hass.data[DOMAIN]:
        async_remove_panel(hass, PANEL_FRONTEND_PATH)
        hass.services.async_remove(DOMAIN, "reset")
        hass.services.async_remove(DOMAIN, "rediscover")
    return unload_ok
