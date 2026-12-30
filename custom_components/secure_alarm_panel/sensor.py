"""Status and snapshot sensors grouped under the Secure Alarm Panel device."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN, SIGNAL_HEARTBEAT_UPDATED, SIGNAL_STATE_UPDATED, VERSION
from .engine import SecureAlarmPanelEngine


async def async_setup_entry(hass, entry, async_add_entities):
    engine: SecureAlarmPanelEngine = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            SecureAlarmPanelStatusSensor(engine, entry.entry_id),
            SecureAlarmPanelSnapshotSensor(engine, entry.entry_id),
            SecureAlarmPanelHeartbeatSensor(engine, entry.entry_id),
        ]
    )


class _BaseSAPSensor(SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, engine: SecureAlarmPanelEngine, entry_id: str) -> None:
        self._engine = engine
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Secure Alarm Panel",
            manufacturer="Secure Alarm Panel",
            model="Universelles Gefahrenmelder-System",
            sw_version=VERSION,
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_STATE_UPDATED, self._handle_update
            )
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()


class SecureAlarmPanelStatusSensor(_BaseSAPSensor):
    _attr_name = "Status"
    _attr_unique_id = f"{DOMAIN}_status"
    _attr_suggested_object_id = "secure_alarm_panel_status"
    _attr_icon = "mdi:shield-alert"

    @property
    def native_value(self) -> str:
        return self._engine.status

    @property
    def extra_state_attributes(self):
        return {
            "version": VERSION,
            "active_alarms": list(self._engine.active_alarms.values()),
            "active_alarm_count": len(self._engine.active_alarms),
            "discovered_area_count": len(self._engine.discovery["areas"]),
            "discovered_trigger_count": len(self._engine.discovery["triggers"]),
            "global_actuator_count": sum(
                len(v) for v in self._engine.discovery.get("global_actuators", {}).values()
            ),
            "unassigned_count": len(self._engine.discovery.get("unassigned", [])),
            "manual_area_count": len(self._engine.manual_area_assignments),
            "excluded_switch_count": len(self._engine.excluded_switches),
            "excluded_light_count": len(self._engine.excluded_lights),
            "gas_global_cutoff": self._engine.gas_global_cutoff,
            "snapshot_active": bool(self._engine.snapshot),
            "snapshot_trigger": self._engine.snapshot_trigger,
            "snapshot_taken_at": self._engine.snapshot_taken_at,
            "last_telegram": self._engine.last_telegram,
            "recent_events": self._engine.event_log[:20],
        }


class SecureAlarmPanelSnapshotSensor(_BaseSAPSensor):
    _attr_name = "Snapshot Status"
    _attr_unique_id = f"{DOMAIN}_snapshot_status"
    _attr_suggested_object_id = "secure_alarm_panel_snapshot_status"
    _attr_icon = "mdi:camera-lock"

    @property
    def native_value(self) -> str:
        return "gesichert" if self._engine.snapshot else "leer"

    @property
    def extra_state_attributes(self):
        return {
            "count": len(self._engine.snapshot),
            "taken_at": self._engine.snapshot_taken_at,
            "trigger": self._engine.snapshot_trigger,
            "entities": self._engine.snapshot,
        }


class SecureAlarmPanelHeartbeatSensor(SensorEntity):
    """Lightweight heartbeat sensor updated every 30s for external watchdogs."""

    _attr_has_entity_name = True
    _attr_name = "Heartbeat"
    _attr_unique_id = f"{DOMAIN}_heartbeat"
    _attr_suggested_object_id = "secure_alarm_panel_heartbeat"
    _attr_icon = "mdi:heart-pulse"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, engine: SecureAlarmPanelEngine, entry_id: str) -> None:
        self._engine = engine
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Secure Alarm Panel",
            manufacturer="Secure Alarm Panel",
            model="Universelles Gefahrenmelder-System",
            sw_version=VERSION,
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_HEARTBEAT_UPDATED, self._handle_heartbeat
            )
        )

    @callback
    def _handle_heartbeat(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        return self._engine.last_heartbeat

    @property
    def extra_state_attributes(self):
        return {
            "status": self._engine.status,
            "active_alarms": len(self._engine.active_alarms),
            "version": VERSION,
        }
