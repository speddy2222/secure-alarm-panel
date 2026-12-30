"""Entwarnung / Reset button grouped under the Secure Alarm Panel device."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN, VERSION
from .engine import SecureAlarmPanelEngine


async def async_setup_entry(hass, entry, async_add_entities):
    engine: SecureAlarmPanelEngine = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([SecureAlarmPanelResetButton(engine, entry.entry_id)])


class SecureAlarmPanelResetButton(ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Entwarnung / Reset"
    _attr_unique_id = f"{DOMAIN}_entwarnung_reset"
    _attr_suggested_object_id = "secure_alarm_panel_entwarnung_reset"
    _attr_icon = "mdi:shield-check"

    def __init__(self, engine: SecureAlarmPanelEngine, entry_id: str) -> None:
        self._engine = engine
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Secure Alarm Panel",
            manufacturer="Secure Alarm Panel",
            model="Universelles Gefahrenmelder-System",
            sw_version=VERSION,
        )

    async def async_press(self) -> None:
        await self._engine.async_reset_alarm()
