"""Core alarm engine v0.4.3: split cover roles, per-room x hazard overrides, media_player restore."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity_registry import EVENT_ENTITY_REGISTRY_UPDATED
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store

from .const import (
    CONF_GAS_GLOBAL_CUTOFF,
    CONF_GLOBAL_LOCK_ENABLED,
    CONF_GLOBAL_ROBOT_ENABLED,
    CONF_SIREN_ENABLED,
    CONF_TELEGRAM_ENABLED,
    CONF_TELEGRAM_TARGET,
    CONF_WATER_VALVE_ENABLED,
    COVER_ROLES,
    DEFAULT_GAS_GLOBAL_CUTOFF,
    DEFAULT_GLOBAL_LOCK_ENABLED,
    DEFAULT_GLOBAL_ROBOT_ENABLED,
    DEFAULT_MESSAGE_TEMPLATES,
    DEFAULT_PROFILES,
    DEFAULT_SIREN_ENABLED,
    DEFAULT_TELEGRAM_ENABLED,
    DEFAULT_TELEGRAM_TARGET,
    DEFAULT_WATER_VALVE_ENABLED,
    EVENT_PANEL_UPDATED,
    GLOBAL_ROLES,
    HAZARD_LABELS,
    HEARTBEAT_INTERVAL_SECONDS,
    MAX_EVENT_LOG,
    SERVICE_CALL_TIMEOUT,
    SIGNAL_HEARTBEAT_UPDATED,
    SIGNAL_STATE_UPDATED,
    STARTUP_RECOVERY_DELAY,
    STORAGE_KEY,
    STORAGE_VERSION,
    VERSION,
)
from .discovery import discover_areas, discover_notify_services

_LOGGER = logging.getLogger(__name__)
ALLOWED_OVERRIDE_KEYS = (*COVER_ROLES, "switch_cutoff", "fan_vent", "lock_unlock", "climate")


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class SecureAlarmPanelEngine:
    """Manages auto-discovery, manual assignments, blocklist, profiles, room overrides & snapshots."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._unsub_state = None
        self._unsub_ent_reg = None
        self._unsub_rediscover_debounce = None
        self._unsub_started = None
        self._unsub_recovery_delay = None
        self._unsub_heartbeat = None
        self._recovery_in_progress: bool = False
        self.last_heartbeat: str = _now_iso()
        self._tts_announced_in_cycle: bool = False

        self.discovery: dict[str, Any] = {
            "areas": [],
            "areas_by_id": {},
            "triggers": {},
            "entities": {},
            "global_actuators": {role: [] for role in GLOBAL_ROLES},
            "all_cutoff_switches": [],
            "unassigned": [],
        }
        self.active_alarms: dict[str, dict[str, Any]] = {}
        self.snapshot: dict[str, dict[str, Any]] = {}
        self.snapshot_taken_at: str | None = None
        self.snapshot_trigger: str | None = None
        self.profiles: dict[str, dict[str, Any]] = copy.deepcopy(DEFAULT_PROFILES)
        self.area_overrides: dict[str, dict[str, dict[str, Any]]] = {}
        self.global_settings_overrides: dict[str, bool] = {}
        self.manual_area_assignments: dict[str, str] = {}
        self.excluded_switches: set[str] = set()
        self.excluded_lights: set[str] = set()
        self.message_templates: dict[str, str] = dict(DEFAULT_MESSAGE_TEMPLATES)
        self.enabled_notify_services: dict[str, bool] = {}
        self.critical_notify_services: dict[str, bool] = {}
        self.last_notify_test_at: str | None = None
        self.last_notify_test_ok: bool = False
        self.last_notify_test_fingerprint: str | None = None
        self.last_rediscover_at: str | None = None
        self.disabled_media_players: set[str] = set()
        self.tts_default_volume: int = 70
        self.tts_engine: str | None = None
        self.tts_volumes: dict[str, int] = {}
        self.disabled_notification_hazards: set[str] = set()
        self.tts_only_when_home: bool = False
        self.tts_lock_check_entity: str | None = None
        self.tts_vacation_entity: str | None = None
        self.tts_person_entities: list[str] = []
        self.tts_away_hazards: list[str] = []
        self.tts_away_rules: dict[str, dict[str, Any]] = {
            hz: {
                "enabled": False,
                "always_muted": False,
                "vacation_entity": None,
                "person_entities": [],
                "lock_entity": None,
            }
            for hz in DEFAULT_PROFILES
        }
        self.event_log: list[dict[str, Any]] = []
        self.last_telegram: dict[str, Any] | None = None

    @property
    def telegram_enabled(self) -> bool:
        return bool(
            self.entry.options.get(
                CONF_TELEGRAM_ENABLED,
                self.entry.data.get(CONF_TELEGRAM_ENABLED, DEFAULT_TELEGRAM_ENABLED),
            )
        )

    @property
    def telegram_target(self) -> str:
        return str(
            self.entry.options.get(
                CONF_TELEGRAM_TARGET,
                self.entry.data.get(CONF_TELEGRAM_TARGET, DEFAULT_TELEGRAM_TARGET),
            )
            or ""
        ).strip()

    @property
    def siren_enabled(self) -> bool:
        if CONF_SIREN_ENABLED in self.global_settings_overrides:
            return bool(self.global_settings_overrides[CONF_SIREN_ENABLED])
        return bool(
            self.entry.options.get(
                CONF_SIREN_ENABLED,
                self.entry.data.get(CONF_SIREN_ENABLED, DEFAULT_SIREN_ENABLED),
            )
        )

    @property
    def global_lock_enabled(self) -> bool:
        if CONF_GLOBAL_LOCK_ENABLED in self.global_settings_overrides:
            return bool(self.global_settings_overrides[CONF_GLOBAL_LOCK_ENABLED])
        return bool(
            self.entry.options.get(
                CONF_GLOBAL_LOCK_ENABLED,
                self.entry.data.get(CONF_GLOBAL_LOCK_ENABLED, DEFAULT_GLOBAL_LOCK_ENABLED),
            )
        )

    @property
    def global_robot_enabled(self) -> bool:
        if CONF_GLOBAL_ROBOT_ENABLED in self.global_settings_overrides:
            return bool(self.global_settings_overrides[CONF_GLOBAL_ROBOT_ENABLED])
        return bool(
            self.entry.options.get(
                CONF_GLOBAL_ROBOT_ENABLED,
                self.entry.data.get(CONF_GLOBAL_ROBOT_ENABLED, DEFAULT_GLOBAL_ROBOT_ENABLED),
            )
        )

    @property
    def gas_global_cutoff(self) -> bool:
        if CONF_GAS_GLOBAL_CUTOFF in self.global_settings_overrides:
            return bool(self.global_settings_overrides[CONF_GAS_GLOBAL_CUTOFF])
        return bool(
            self.entry.options.get(
                CONF_GAS_GLOBAL_CUTOFF,
                self.entry.data.get(CONF_GAS_GLOBAL_CUTOFF, DEFAULT_GAS_GLOBAL_CUTOFF),
            )
        )


    @property
    def water_valve_enabled(self) -> bool:
        if CONF_WATER_VALVE_ENABLED in self.global_settings_overrides:
            return bool(self.global_settings_overrides[CONF_WATER_VALVE_ENABLED])
        return bool(
            self.entry.options.get(
                CONF_WATER_VALVE_ENABLED,
                self.entry.data.get(CONF_WATER_VALVE_ENABLED, DEFAULT_WATER_VALVE_ENABLED),
            )
        )

    @property
    def status(self) -> str:
        return "alarm" if self.active_alarms else "idle"

    def _log_event(self, kind: str, message: str, details: dict[str, Any] | None = None) -> None:
        entry = {
            "timestamp": _now_iso(),
            "kind": kind,
            "message": message,
            "details": details or {},
        }
        self.event_log.insert(0, entry)
        if len(self.event_log) > MAX_EVENT_LOG:
            self.event_log = self.event_log[:MAX_EVENT_LOG]
        _LOGGER.info("[Secure Alarm Panel][%s] %s %s", kind, message, details or "")

    async def async_load_and_start(self) -> None:
        stored = await self._store.async_load()
        if isinstance(stored, dict):
            self.snapshot = stored.get("snapshot", {}) or {}
            self.snapshot_taken_at = stored.get("snapshot_taken_at")
            self.snapshot_trigger = stored.get("snapshot_trigger")
            self.active_alarms = stored.get("active_alarms", {}) or {}
            raw_ov = stored.get("area_overrides", {}) or {}
            # Keep only valid override keys (drop legacy "cover")
            cleaned_ov: dict[str, dict[str, dict[str, Any]]] = {}
            for aid, hz_map in raw_ov.items():
                if not isinstance(hz_map, dict):
                    continue
                for hz, kv in hz_map.items():
                    if hz not in DEFAULT_PROFILES or not isinstance(kv, dict):
                        continue
                    filtered = {k: v for k, v in kv.items() if k in ALLOWED_OVERRIDE_KEYS and v is not None}
                    if filtered:
                        cleaned_ov.setdefault(aid, {})[hz] = filtered
            self.area_overrides = cleaned_ov

            self.global_settings_overrides = stored.get("global_settings_overrides", {}) or {}
            self._tts_announced_in_cycle = bool(
                stored.get("tts_announced_in_cycle", bool(self.active_alarms))
            )
            self.manual_area_assignments = dict(stored.get("manual_area_assignments", {}) or {})
            self.excluded_switches = set(stored.get("excluded_switches", []) or [])
            self.excluded_lights = set(stored.get("excluded_lights", []) or [])
            self.enabled_notify_services = dict(stored.get("enabled_notify_services", {}) or {})
            self.critical_notify_services = dict(stored.get("critical_notify_services", {}) or {})
            self.last_notify_test_at = stored.get("last_notify_test_at") or None
            self.last_notify_test_ok = bool(stored.get("last_notify_test_ok", False))
            self.last_notify_test_fingerprint = stored.get("last_notify_test_fingerprint") or None
            self.disabled_media_players = set(stored.get("disabled_media_players", []) or [])
            raw_eng = stored.get("tts_engine")
            self.tts_engine = raw_eng if (isinstance(raw_eng, str) and raw_eng.startswith("tts.")) else None
            def_v = stored.get("tts_default_volume", 70)
            try:
                self.tts_default_volume = max(10, min(100, int(def_v)))
            except (TypeError, ValueError):
                self.tts_default_volume = 70
            saved_vols = stored.get("tts_volumes", {}) or {}
            for k, v in saved_vols.items():
                if isinstance(k, str) and k.startswith("media_player."):
                    try:
                        self.tts_volumes[k] = max(10, min(100, int(v)))
                    except (TypeError, ValueError):
                        pass
            self.disabled_notification_hazards = set(
                h for h in (stored.get("disabled_notification_hazards", []) or []) if h in DEFAULT_PROFILES
            )
            self.tts_only_when_home = bool(stored.get("tts_only_when_home", False))
            self.tts_lock_check_entity = stored.get("tts_lock_check_entity") or None
            self.tts_vacation_entity = stored.get("tts_vacation_entity") or None
            saved_persons = stored.get("tts_person_entities")
            if isinstance(saved_persons, list):
                self.tts_person_entities = [p for p in saved_persons if isinstance(p, str) and p.startswith("person.")]
            saved_rules = stored.get("tts_away_rules")
            if isinstance(saved_rules, dict):
                for hz, rv in saved_rules.items():
                    if hz in self.tts_away_rules and isinstance(rv, dict):
                        self.tts_away_rules[hz] = {
                            "enabled": bool(rv.get("enabled", False)),
                            "always_muted": bool(rv.get("always_muted", False)),
                            "vacation_entity": rv.get("vacation_entity") or None,
                            "person_entities": [
                                p for p in (rv.get("person_entities") or []) if isinstance(p, str) and p.startswith("person.")
                            ],
                            "lock_entity": rv.get("lock_entity") or None,
                        }
            elif isinstance(stored.get("tts_away_hazards"), list):
                # Migrate legacy global away fields to per-hazard structure
                legacy_hz = set(stored.get("tts_away_hazards") or [])
                for hz in self.tts_away_rules:
                    self.tts_away_rules[hz] = {
                        "enabled": hz in legacy_hz,
                        "always_muted": False,
                        "vacation_entity": self.tts_vacation_entity,
                        "person_entities": list(self.tts_person_entities),
                        "lock_entity": self.tts_lock_check_entity,
                    }
            saved_away = stored.get("tts_away_hazards")
            if isinstance(saved_away, list):
                self.tts_away_hazards = [h for h in saved_away if h in DEFAULT_PROFILES]
            saved_tpls = stored.get("message_templates", {}) or {}
            for hz, val in saved_tpls.items():
                if hz in DEFAULT_MESSAGE_TEMPLATES and isinstance(val, str) and val.strip():
                    self.message_templates[hz] = val.strip()
            self.event_log = stored.get("event_log", []) or []
            self.last_telegram = stored.get("last_telegram")
            saved_profiles = stored.get("profiles", {})
            for hazard, vals in saved_profiles.items():
                if hazard in self.profiles and isinstance(vals, dict):
                    merged = dict(vals)
                    # Drop legacy single "cover" key so split defaults apply cleanly
                    merged.pop("cover", None)
                    # Migrate legacy boolean fan_vent -> 3-state
                    if "fan_vent" in merged and isinstance(merged["fan_vent"], bool):
                        merged["fan_vent"] = (
                            "on" if merged["fan_vent"] else DEFAULT_PROFILES[hazard]["fan_vent"]
                        )
                    elif merged.get("fan_vent") not in (None, "none", "on", "off"):
                        merged["fan_vent"] = DEFAULT_PROFILES[hazard]["fan_vent"]
                    # Migrate legacy boolean lock_unlock -> 3-state (unlock | lock | none)
                    if "lock_unlock" in merged and isinstance(merged["lock_unlock"], bool):
                        merged["lock_unlock"] = "unlock" if merged["lock_unlock"] else "none"
                    elif merged.get("lock_unlock") not in ("unlock", "lock", "none"):
                        merged["lock_unlock"] = DEFAULT_PROFILES[hazard]["lock_unlock"]
                    # Migrate legacy boolean climate -> 2-state (off | none)
                    if "climate" in merged and isinstance(merged["climate"], bool):
                        merged["climate"] = (
                            "off" if merged["climate"] else DEFAULT_PROFILES[hazard]["climate"]
                        )
                    elif merged.get("climate") not in ("off", "none"):
                        merged["climate"] = DEFAULT_PROFILES[hazard]["climate"]
                    for cr in COVER_ROLES:
                        if cr in merged and merged[cr] not in ("none", "open", "close"):
                            merged[cr] = DEFAULT_PROFILES[hazard][cr]
                    if "water_valve" not in merged:
                        merged["water_valve"] = DEFAULT_PROFILES[hazard]["water_valve"]
                    self.profiles[hazard].update(merged)
                    # Keep latest UI hint texts from code defaults
                    self.profiles[hazard]["cover_hint"] = DEFAULT_PROFILES[hazard]["cover_hint"]
                    self.profiles[hazard]["cover_hint_level"] = DEFAULT_PROFILES[hazard]["cover_hint_level"]
                    self.profiles[hazard]["fan_hint"] = DEFAULT_PROFILES[hazard]["fan_hint"]
                    self.profiles[hazard]["fan_hint_level"] = DEFAULT_PROFILES[hazard]["fan_hint_level"]
                    if "media_hint" in DEFAULT_PROFILES[hazard]:
                        self.profiles[hazard]["media_hint"] = DEFAULT_PROFILES[hazard]["media_hint"]
                        self.profiles[hazard]["media_hint_level"] = DEFAULT_PROFILES[hazard]["media_hint_level"]

        await self.async_rediscover()
        self._unsub_state = self.hass.bus.async_listen(
            EVENT_STATE_CHANGED, self._handle_state_changed
        )
        self._unsub_ent_reg = self.hass.bus.async_listen(
            EVENT_ENTITY_REGISTRY_UPDATED, self._handle_entity_registry_updated
        )
        self.last_heartbeat = _now_iso()
        self._unsub_heartbeat = async_track_time_interval(
            self.hass,
            self._handle_heartbeat_tick,
            timedelta(seconds=HEARTBEAT_INTERVAL_SECONDS),
        )
        if self.hass.is_running:
            self._schedule_startup_recovery()
        else:
            self._unsub_started = self.hass.bus.async_listen_once(
                EVENT_HOMEASSISTANT_STARTED, self._handle_ha_started
            )
        global_count = sum(len(v) for v in self.discovery["global_actuators"].values())
        unassigned_count = len(self.discovery.get("unassigned", []))
        self._log_event(
            "startup",
            f"Secure Alarm Panel v{VERSION} gestartet ({len(self.discovery['areas'])} Räume, {len(self.discovery['triggers'])} Melder, {global_count} globale Aktoren, {unassigned_count} ohne Raum, {len(self.excluded_switches)} gesperrte Schalter).",
        )
        self._notify_listeners()

    async def async_stop(self) -> None:
        if self._unsub_state:
            self._unsub_state()
            self._unsub_state = None
        if self._unsub_ent_reg:
            self._unsub_ent_reg()
            self._unsub_ent_reg = None
        if self._unsub_rediscover_debounce:
            self._unsub_rediscover_debounce()
            self._unsub_rediscover_debounce = None
        if self._unsub_started:
            self._unsub_started()
            self._unsub_started = None
        if self._unsub_recovery_delay:
            self._unsub_recovery_delay()
            self._unsub_recovery_delay = None
        if self._unsub_heartbeat:
            self._unsub_heartbeat()
            self._unsub_heartbeat = None
        await self._async_save()

    @callback
    def _handle_heartbeat_tick(self, _now) -> None:
        self.last_heartbeat = _now_iso()
        async_dispatcher_send(self.hass, SIGNAL_HEARTBEAT_UPDATED)

    @callback
    def _handle_ha_started(self, _event: Event) -> None:
        self._unsub_started = None
        self._schedule_startup_recovery()

    @callback
    def _schedule_startup_recovery(self) -> None:
        if self._unsub_recovery_delay is not None:
            self._unsub_recovery_delay()
            self._unsub_recovery_delay = None

        @callback
        def _fire(_now) -> None:
            self._unsub_recovery_delay = None
            self.hass.async_create_task(self.async_startup_recovery())

        self._unsub_recovery_delay = async_call_later(
            self.hass, STARTUP_RECOVERY_DELAY, _fire
        )

    async def _async_call_with_timeout(
        self,
        domain: str,
        service: str,
        service_data: dict[str, Any],
        *,
        blocking: bool = True,
        timeout: float = SERVICE_CALL_TIMEOUT,
        label: str | None = None,
    ) -> bool:
        target = label or service_data.get("entity_id") or f"{domain}.{service}"
        try:
            await asyncio.wait_for(
                self.hass.services.async_call(
                    domain, service, service_data, blocking=blocking
                ),
                timeout=timeout,
            )
            return True
        except asyncio.TimeoutError:
            _LOGGER.warning(
                "[Secure Alarm Panel] Timeout (%.1fs) bei %s.%s (%s) – Ablauf läuft weiter.",
                timeout,
                domain,
                service,
                target,
            )
            self._log_event(
                "service_timeout",
                f"Timeout ({timeout:.1f}s) bei {domain}.{service} ({target}). Ablauf wird fortgesetzt.",
                {
                    "domain": domain,
                    "service": service,
                    "target": str(target),
                    "timeout": timeout,
                },
            )
            return False

    async def async_startup_recovery(self) -> dict[str, Any]:
        """Reconcile stored alarm/snapshot state after Home Assistant restarts."""
        if self._recovery_in_progress:
            return {"action": "skipped_in_progress"}
        if not self.active_alarms and not self.snapshot:
            return {"action": "none_idle"}

        self._recovery_in_progress = True
        try:
            await self.async_rediscover()
            still_on: list[str] = []
            check_ids = set(self.discovery["triggers"].keys()) | set(self.active_alarms.keys())
            for eid in sorted(check_ids):
                st = self.hass.states.get(eid)
                if st is not None and st.state == "on":
                    still_on.append(eid)

            if still_on:
                _LOGGER.info(
                    "Startup recovery: alarm still active -> re-asserting (%s)",
                    ", ".join(still_on),
                )
                all_executed: list[str] = []
                all_skipped: list[str] = []
                for eid in still_on:
                    trig = self.discovery["triggers"].get(eid)
                    if not trig:
                        continue
                    area_id = trig["area_id"]
                    area_name = trig["area_name"]
                    hazard = trig["role"]
                    hazard_label = HAZARD_LABELS.get(hazard, hazard)
                    sensor_name = trig["name"]
                    profile = self.get_effective_profile(area_id, hazard)
                    targets = self._collect_targets(area_id, hazard)

                    # Preserve existing snapshot entries; capture only newly active ones
                    for role, item, scope in targets:
                        teid = item["entity_id"]
                        if not self._should_execute_target(role, item, scope, hazard, profile):
                            continue
                        if teid not in self.snapshot:
                            self._capture_snapshot_entity(teid, role, scope)

                    if eid not in self.active_alarms:
                        self.active_alarms[eid] = {
                            "entity_id": eid,
                            "name": sensor_name,
                            "area_id": area_id,
                            "area_name": area_name,
                            "hazard": hazard,
                            "hazard_label": hazard_label,
                            "triggered_at": _now_iso(),
                        }
                    room_ov = self.area_overrides.get(area_id, {}).get(hazard, {})
                    executed, skipped = await self._async_execute_targets(
                        area_id, hazard, profile, targets, room_ov
                    )
                    all_executed.extend(executed)
                    all_skipped.extend(skipped)

                self._log_event(
                    "startup_recovery_active",
                    f"Startup recovery: alarm still active -> re-asserting ({len(still_on)} Melder, {len(all_executed)} Aktionen).",
                    {
                        "still_on": still_on,
                        "executed": all_executed,
                        "skipped": all_skipped,
                        "snapshot_count": len(self.snapshot),
                    },
                )
                await self._async_save()
                self._notify_listeners()
                return {
                    "action": "reassert",
                    "still_on": still_on,
                    "executed": all_executed,
                    "skipped": all_skipped,
                }

            _LOGGER.info("Startup recovery: alarms cleared -> restoring snapshot")
            self._log_event(
                "startup_recovery_reset",
                f"Startup recovery: alarms cleared -> restoring snapshot ({len(self.snapshot)} Entitäten).",
                {
                    "previous_alarms": list(self.active_alarms.keys()),
                    "snapshot_count": len(self.snapshot),
                },
            )
            reset_res = await self.async_reset_alarm()
            return {"action": "reset", "reset_result": reset_res}
        finally:
            self._recovery_in_progress = False

    async def _async_save(self) -> None:
        await self._store.async_save(
            {
                "snapshot": self.snapshot,
                "snapshot_taken_at": self.snapshot_taken_at,
                "snapshot_trigger": self.snapshot_trigger,
                "active_alarms": self.active_alarms,
                "tts_announced_in_cycle": self._tts_announced_in_cycle,
                "profiles": self.profiles,
                "area_overrides": self.area_overrides,
                "global_settings_overrides": self.global_settings_overrides,
                "manual_area_assignments": self.manual_area_assignments,
                "excluded_switches": sorted(self.excluded_switches),
                "excluded_lights": sorted(self.excluded_lights),
                "message_templates": self.message_templates,
                "enabled_notify_services": self.enabled_notify_services,
                "critical_notify_services": self.critical_notify_services,
                "last_notify_test_at": self.last_notify_test_at,
                "last_notify_test_ok": self.last_notify_test_ok,
                "last_notify_test_fingerprint": self.last_notify_test_fingerprint,
                "disabled_media_players": sorted(self.disabled_media_players),
                "tts_default_volume": self.tts_default_volume,
                "tts_volumes": self.tts_volumes,
                "tts_engine": self.tts_engine,
                "disabled_notification_hazards": sorted(self.disabled_notification_hazards),
                "tts_only_when_home": self.tts_only_when_home,
                "tts_lock_check_entity": self.tts_lock_check_entity,
                "tts_vacation_entity": self.tts_vacation_entity,
                "tts_person_entities": self.tts_person_entities,
                "tts_away_hazards": self.tts_away_hazards,
                "tts_away_rules": self.tts_away_rules,
                "event_log": self.event_log,
                "last_telegram": self.last_telegram,
            }
        )

    def _notify_listeners(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL_STATE_UPDATED)
        self.hass.bus.async_fire(EVENT_PANEL_UPDATED, {"status": self.status})

    async def async_rediscover(self) -> dict[str, Any]:
        self.discovery = discover_areas(self.hass, self.manual_area_assignments)
        self.last_rediscover_at = _now_iso()
        superseded = self.discovery.get("superseded_manual", [])
        if superseded:
            for info in superseded:
                eid = info["entity_id"]
                self.manual_area_assignments.pop(eid, None)
                self._log_event(
                    "manual_area_superseded",
                    f"Manuelle Zuordnung für {eid} entfernt (in HA jetzt: {info['new_area_name']})",
                    info,
                )
            await self._async_save()
        self._notify_listeners()
        return self.discovery

    @callback
    def _handle_entity_registry_updated(self, event: Event) -> None:
        data = event.data or {}
        action = data.get("action")
        if action in ("create", "remove"):
            relevant = True
        elif action == "update":
            changes = data.get("changes") or {}
            relevant = "area_id" in changes or "disabled_by" in changes
        else:
            relevant = False
        if not relevant:
            return
        self._schedule_debounced_rediscover()

    @callback
    def _schedule_debounced_rediscover(self) -> None:
        if self._unsub_rediscover_debounce is not None:
            self._unsub_rediscover_debounce()
            self._unsub_rediscover_debounce = None

        @callback
        def _fire(_now) -> None:
            self._unsub_rediscover_debounce = None
            self.hass.async_create_task(self.async_rediscover())

        self._unsub_rediscover_debounce = async_call_later(self.hass, 1.5, _fire)

    def get_effective_profile(self, area_id: str, hazard: str) -> dict[str, Any]:
        base = copy.deepcopy(self.profiles.get(hazard, DEFAULT_PROFILES["smoke"]))
        room_ov = self.area_overrides.get(area_id, {}).get(hazard, {})
        for k, v in room_ov.items():
            if v is not None:
                base[k] = v
        return base

    async def async_update_profile(self, hazard: str, key: str, value: Any) -> bool:
        if hazard not in self.profiles:
            return False
        if key in COVER_ROLES and value not in ("open", "close", "none"):
            return False
        if key == "fan_vent" and value not in ("none", "on", "off"):
            return False
        if key == "lock_unlock" and value not in ("unlock", "lock", "none"):
            return False
        if key == "climate":
            if isinstance(value, bool):
                value = "off" if value else "none"
            if value not in ("off", "none"):
                return False
        self.profiles[hazard][key] = value
        self._log_event(
            "profile_update",
            f"Profil '{HAZARD_LABELS.get(hazard, hazard)}': {key} = {value}",
            {"hazard": hazard, "key": key, "value": value},
        )
        await self._async_save()
        self._notify_listeners()
        return True

    async def async_set_area_override(
        self, area_id: str, hazard: str, key: str, value: Any
    ) -> bool:
        if area_id not in self.discovery["areas_by_id"]:
            return False
        if hazard not in self.profiles:
            return False
        if key not in ALLOWED_OVERRIDE_KEYS:
            return False
        if key in COVER_ROLES and value not in (None, "open", "close", "none"):
            return False
        if key == "fan_vent" and value not in (None, "none", "on", "off"):
            return False
        if key == "lock_unlock" and value not in (None, "unlock", "lock", "none"):
            return False
        if key == "climate":
            if isinstance(value, bool):
                value = "off" if value else "none"
            if value not in (None, "off", "none"):
                return False
        if key == "switch_cutoff" and value is not None and not isinstance(value, bool):
            return False

        self.area_overrides.setdefault(area_id, {}).setdefault(hazard, {})
        if value is None:
            self.area_overrides[area_id][hazard].pop(key, None)
            if not self.area_overrides[area_id][hazard]:
                self.area_overrides[area_id].pop(hazard, None)
            if not self.area_overrides[area_id]:
                self.area_overrides.pop(area_id, None)
        else:
            self.area_overrides[area_id][hazard][key] = value

        self._log_event(
            "area_override",
            f"Raum-Override {area_id} [{HAZARD_LABELS.get(hazard, hazard)}]: {key} = {value if value is not None else 'Standard'}",
            {"area_id": area_id, "hazard": hazard, "key": key, "value": value},
        )
        await self._async_save()
        self._notify_listeners()
        return True

    async def async_set_global_setting(self, key: str, value: bool) -> bool:
        if key not in (
            CONF_SIREN_ENABLED,
            CONF_GLOBAL_LOCK_ENABLED,
            CONF_GLOBAL_ROBOT_ENABLED,
            CONF_GAS_GLOBAL_CUTOFF,
        ):
            return False
        self.global_settings_overrides[key] = bool(value)
        self._log_event(
            "global_setting",
            f"Globale Einstellung: {key} = {bool(value)}",
            {"key": key, "value": bool(value)},
        )
        await self._async_save()
        self._notify_listeners()
        return True

    async def async_set_manual_area(self, entity_id: str, area_id: str | None) -> bool:
        if not entity_id or "." not in entity_id:
            return False
        if area_id is None or area_id == "":
            removed = self.manual_area_assignments.pop(entity_id, None)
            if removed is not None:
                self._log_event(
                    "manual_area_removed",
                    f"Manuelle Zuordnung entfernt: {entity_id} (war: {removed})",
                    {"entity_id": entity_id, "previous_area_id": removed},
                )
        else:
            if area_id not in self.discovery["areas_by_id"]:
                return False
            self.manual_area_assignments[entity_id] = area_id
            area_name = self.discovery["areas_by_id"][area_id]["name"]
            self._log_event(
                "manual_area_set",
                f"Manuell zugeordnet: {entity_id} → {area_name} ({area_id})",
                {"entity_id": entity_id, "area_id": area_id},
            )
        await self._async_save()
        await self.async_rediscover()
        return True


    def render_message_template(
        self,
        hazard: str,
        area_name: str,
        trigger_name: str,
        timestamp: str,
        overrides_summary: str = "",
    ) -> str:
        tpl = self.message_templates.get(hazard) or DEFAULT_MESSAGE_TEMPLATES.get(
            hazard, "Achtung! Alarm im Zimmer {area_name} ({trigger_name})."
        )
        time_short = timestamp.replace("T", " ")[11:19] if "T" in timestamp else timestamp
        return (
            tpl.replace("{area_name}", area_name)
            .replace("{trigger_name}", trigger_name)
            .replace("{time}", time_short)
            .replace("{overrides}", overrides_summary or "keine")
        )


    def is_notify_service_enabled(
        self, service: str, aliases: list[str] | None = None
    ) -> bool:
        if service in self.enabled_notify_services:
            return bool(self.enabled_notify_services[service])
        for alias in aliases or []:
            if alias in self.enabled_notify_services:
                return bool(self.enabled_notify_services[alias])
        if service == self.telegram_target:
            return bool(self.telegram_enabled)
        return False

    async def async_set_notify_service(self, service: str, enabled: bool) -> bool:
        if not service or not service.startswith("notify."):
            return False
        self.enabled_notify_services[service] = bool(enabled)
        self._log_event(
            "notify_service_update",
            f"Benachrichtigungskanal {service}: {'aktiv' if enabled else 'aus'}",
            {"service": service, "enabled": bool(enabled)},
        )
        await self._async_save()
        self._notify_listeners()
        return True

    def is_notify_service_critical(
        self, service: str, aliases: list[str] | None = None
    ) -> bool:
        if service in self.critical_notify_services:
            return bool(self.critical_notify_services[service])
        for alias in aliases or []:
            if alias in self.critical_notify_services:
                return bool(self.critical_notify_services[alias])
        return False

    async def async_set_notify_service_critical(self, service: str, critical: bool) -> bool:
        if not service or not service.startswith("notify."):
            return False
        self.critical_notify_services[service] = bool(critical)
        self._log_event(
            "notify_critical_update",
            f"Kritisch-Modus {service}: {'aktiv' if critical else 'aus'}",
            {"service": service, "critical": bool(critical)},
        )
        await self._async_save()
        self._notify_listeners()
        return True


    async def async_set_notification_hazard_enabled(self, hazard: str, enabled: bool) -> bool:
        if hazard not in DEFAULT_PROFILES:
            return False
        if enabled:
            self.disabled_notification_hazards.discard(hazard)
        else:
            self.disabled_notification_hazards.add(hazard)
        self._log_event(
            "notification_hazard_update",
            f"Benachrichtigung für '{HAZARD_LABELS.get(hazard, hazard)}': {'aktiv' if enabled else 'aus'}",
            {"hazard": hazard, "enabled": bool(enabled)},
        )
        await self._async_save()
        self._notify_listeners()
        return True


    def get_tts_volume(self, entity_id: str) -> int:
        return int(self.tts_volumes.get(entity_id, self.tts_default_volume))

    async def async_set_tts_volume(self, entity_id: str, volume: int) -> bool:
        clamped = max(10, min(100, int(volume)))
        if entity_id == "__default__":
            self.tts_default_volume = clamped
            self._log_event(
                "tts_volume_update",
                f"TTS-Standard-Lautstärke: {clamped} %",
                {"entity_id": "__default__", "volume": clamped},
            )
        elif entity_id and entity_id.startswith("media_player."):
            self.tts_volumes[entity_id] = clamped
            self._log_event(
                "tts_volume_update",
                f"TTS-Lautstärke {entity_id}: {clamped} %",
                {"entity_id": entity_id, "volume": clamped},
            )
        else:
            return False
        await self._async_save()
        self._notify_listeners()
        return True

    async def async_set_all_media_players_enabled(self, enabled: bool) -> bool:
        media_ids = [
            item["entity_id"]
            for item in self.discovery.get("entities", {}).values()
            if item.get("domain") == "media_player"
        ]
        if enabled:
            for eid in media_ids:
                self.disabled_media_players.discard(eid)
        else:
            for eid in media_ids:
                self.disabled_media_players.add(eid)
        self._log_event(
            "media_players_bulk_update",
            f"Alle Sprachassistenten: {'aktiv' if enabled else 'aus / stumm'} ({len(media_ids)} Geräte)",
            {"enabled": bool(enabled), "count": len(media_ids)},
        )
        await self._async_save()
        self._notify_listeners()
        return True

    async def async_set_media_player_enabled(self, entity_id: str, enabled: bool) -> bool:
        if not entity_id or not entity_id.startswith("media_player."):
            return False
        if enabled:
            self.disabled_media_players.discard(entity_id)
        else:
            self.disabled_media_players.add(entity_id)
        self._log_event(
            "media_player_tts_update",
            f"TTS für {entity_id}: {'aktiv' if enabled else 'aus / stumm'}",
            {"entity_id": entity_id, "enabled": bool(enabled)},
        )
        await self._async_save()
        self._notify_listeners()
        return True


    async def async_set_tts_away_rule(
        self,
        hazard: str,
        enabled: bool | None = None,
        always_muted: bool | None = None,
        vacation_entity: str | None = "__unset__",
        person_entities: list[str] | None = None,
        lock_entity: str | None = "__unset__",
    ) -> bool:
        if hazard not in self.tts_away_rules:
            return False
        rule = self.tts_away_rules[hazard]
        if always_muted is not None:
            rule["always_muted"] = bool(always_muted)
        cond_changed = False
        if vacation_entity != "__unset__":
            rule["vacation_entity"] = vacation_entity or None
            cond_changed = True
        if person_entities is not None:
            rule["person_entities"] = [
                p for p in person_entities if isinstance(p, str) and p.startswith("person.")
            ]
            cond_changed = True
        if lock_entity != "__unset__":
            rule["lock_entity"] = lock_entity or None
            cond_changed = True
        if enabled is not None:
            rule["enabled"] = bool(enabled)
        elif cond_changed:
            rule["enabled"] = bool(
                rule.get("vacation_entity")
                or rule.get("person_entities")
                or rule.get("lock_entity")
            )
        # Keep legacy list synced for reference
        self.tts_away_hazards = [
            hz
            for hz, r in self.tts_away_rules.items()
            if r.get("always_muted")
            or r.get("enabled")
            or r.get("vacation_entity")
            or r.get("person_entities")
            or r.get("lock_entity")
        ]
        self._log_event(
            "tts_away_rule_update",
            f"TTS-Abwesenheitsregel '{HAZARD_LABELS.get(hazard, hazard)}' aktualisiert.",
            {"hazard": hazard, "rule": dict(rule)},
        )
        await self._async_save()
        self._notify_listeners()
        return True

    async def async_set_tts_away_settings(
        self,
        tts_only_when_home: bool | None = None,
        tts_lock_check_entity: str | None = "__unset__",
        tts_vacation_entity: str | None = "__unset__",
        tts_person_entities: list[str] | None = None,
        tts_away_hazards: list[str] | None = None,
    ) -> bool:
        if tts_only_when_home is not None:
            self.tts_only_when_home = bool(tts_only_when_home)
        if tts_lock_check_entity != "__unset__":
            self.tts_lock_check_entity = tts_lock_check_entity or None
        if tts_vacation_entity != "__unset__":
            self.tts_vacation_entity = tts_vacation_entity or None
        if tts_person_entities is not None:
            self.tts_person_entities = [p for p in tts_person_entities if isinstance(p, str) and p.startswith("person.")]
        if tts_away_hazards is not None:
            self.tts_away_hazards = [h for h in tts_away_hazards if h in DEFAULT_PROFILES]
        self._log_event(
            "tts_away_settings",
            f"TTS-Abwesenheit: aktiv={self.tts_only_when_home}, Schloss={self.tts_lock_check_entity or 'keins'}, Gefahren={self.tts_away_hazards}",
            {
                "tts_only_when_home": self.tts_only_when_home,
                "tts_lock_check_entity": self.tts_lock_check_entity,
                "tts_away_hazards": self.tts_away_hazards,
            },
        )
        await self._async_save()
        self._notify_listeners()
        return True

    def _get_tts_engines(self) -> list[dict[str, str]]:
        items: list[dict[str, str]] = []
        for eid in sorted(self.hass.states.async_entity_ids("tts")):
            st = self.hass.states.get(eid)
            name = (st.attributes.get("friendly_name") if st else None) or eid
            items.append({"entity_id": eid, "name": name, "state": st.state if st else "unknown"})
        return items

    async def async_set_tts_engine(self, entity_id: str | None) -> bool:
        if entity_id is None or entity_id == "":
            self.tts_engine = None
            self._log_event("tts_engine_update", "TTS-Engine auf Automatisch (Fallback) gesetzt.")
        else:
            if not isinstance(entity_id, str) or not entity_id.startswith("tts."):
                return False
            self.tts_engine = entity_id
            self._log_event("tts_engine_update", f"TTS-Engine gewählt: {entity_id}", {"entity_id": entity_id})
        await self._async_save()
        self._notify_listeners()
        return True

    async def _async_dispatch_tts(
        self,
        hazard: str,
        rendered_text: str,
        area_name: str,
        sensor_name: str,
    ) -> None:
        rule = self.tts_away_rules.get(hazard, {})
        # Highest priority: permanently muted for this hazard
        if rule.get("always_muted"):
            self._log_event(
                "tts_skipped_always_muted",
                f"TTS übersprungen (dauerhaft stummgeschaltet [{hazard}]) bei {sensor_name} in {area_name}.",
                {"hazard": hazard, "area_name": area_name},
            )
            return

        has_away_condition = bool(
            rule.get("vacation_entity")
            or rule.get("person_entities")
            or rule.get("lock_entity")
        )
        if self.tts_only_when_home and has_away_condition:
            reasons = []
            vac_ent = rule.get("vacation_entity")
            if vac_ent:
                vst = self.hass.states.get(vac_ent)
                if vst and vst.state == "on":
                    reasons.append(f"{vac_ent}=on")
            p_list = rule.get("person_entities") or []
            if p_list:
                p_states = [
                    (self.hass.states.get(pid).state if self.hass.states.get(pid) else None)
                    for pid in p_list
                ]
                if p_states and all(ps == "not_home" for ps in p_states):
                    reasons.append(f"person.*=not_home ({len(p_list)})")
            lck_ent = rule.get("lock_entity")
            if lck_ent:
                lst = self.hass.states.get(lck_ent)
                if lst and lst.state == "locked":
                    reasons.append(f"{lck_ent}=locked")
            if reasons:
                reason = ", ".join(reasons)
                self._log_event(
                    "tts_skipped_away",
                    f"TTS übersprungen (Abwesenheit [{hazard}]: {reason}) bei {sensor_name} in {area_name}.",
                    {"hazard": hazard, "reasons": reasons, "area_name": area_name},
                )
                return

        media_entities = [
            item["entity_id"]
            for item in self.discovery.get("entities", {}).values()
            if item.get("domain") == "media_player"
        ]
        targets = []
        skipped_disabled = []
        for eid in sorted(media_entities):
            if eid in self.disabled_media_players:
                skipped_disabled.append(eid)
            else:
                targets.append(eid)
        if skipped_disabled:
            self._log_event(
                "tts_skipped_disabled",
                f"TTS übersprungen für deaktivierte Lautsprecher: {', '.join(skipped_disabled)}",
                {"skipped": skipped_disabled},
            )
        if targets:
            for eid in targets:
                st_mp = self.hass.states.get(eid)
                if st_mp is None or st_mp.state in ("unavailable", "unknown"):
                    continue
                if st_mp.attributes.get("volume_level") is not None:
                    if eid not in self.snapshot:
                        self._capture_snapshot_entity(eid, "media_mute_off", "tts")
                    elif "volume_level" not in self.snapshot[eid].setdefault("attributes", {}):
                        self.snapshot[eid]["attributes"]["volume_level"] = float(st_mp.attributes["volume_level"])
                    target_lvl = round(self.get_tts_volume(eid) / 100.0, 2)
                    try:
                        await self._async_call_with_timeout(
                            "media_player",
                            "volume_set",
                            {"entity_id": eid, "volume_level": target_lvl},
                            blocking=False,
                            label=eid,
                        )
                    except Exception as exc:  # noqa: BLE001
                        self._log_event("tts_volume_skip", f"Lautstärke übersprungen für {eid}: {exc}")

        if targets and self.hass.services.has_service("tts", "speak"):
            available_engines = self._get_tts_engines()
            engine_id = (
                self.tts_engine
                if (self.tts_engine and any(e["entity_id"] == self.tts_engine for e in available_engines))
                else None
            )
            fallback_used = False
            if not engine_id and available_engines:
                engine_id = available_engines[0]["entity_id"]
                fallback_used = True
            if not engine_id:
                self._log_event(
                    "tts_skipped_no_engine",
                    "TTS übersprungen: Keine tts.*-Engine in Home Assistant verfügbar.",
                    {"targets": targets, "hazard": hazard},
                )
            else:
                try:
                    ok = await self._async_call_with_timeout(
                        "tts",
                        "speak",
                        {
                            "entity_id": engine_id,
                            "media_player_entity_id": targets,
                            "message": rendered_text,
                        },
                        blocking=False,
                        label=engine_id,
                    )
                    if ok:
                        self._log_event(
                            "tts_sent",
                            f"TTS gesendet über {engine_id}{' (Fallback)' if fallback_used else ''} an {len(targets)} Lautsprecher.",
                            {"engine": engine_id, "fallback": fallback_used, "targets": targets, "hazard": hazard},
                        )
                except Exception as exc:  # noqa: BLE001
                    self._log_event("tts_error", f"TTS-Fehler: {exc}", {"engine": engine_id, "targets": targets})

    async def async_set_message_template(self, hazard: str, template: str | None) -> bool:
        if hazard not in DEFAULT_MESSAGE_TEMPLATES:
            return False
        if template is None or not str(template).strip():
            self.message_templates[hazard] = DEFAULT_MESSAGE_TEMPLATES[hazard]
            self._log_event(
                "message_template_reset",
                f"Nachrichtentext '{HAZARD_LABELS.get(hazard, hazard)}' auf Standard zurückgesetzt.",
                {"hazard": hazard},
            )
        else:
            cleaned = str(template).strip()
            self.message_templates[hazard] = cleaned
            self._log_event(
                "message_template_update",
                f"Nachrichtentext '{HAZARD_LABELS.get(hazard, hazard)}' aktualisiert.",
                {"hazard": hazard, "template": cleaned},
            )
        await self._async_save()
        self._notify_listeners()
        return True


    async def async_set_excluded_light(self, entity_id: str, excluded: bool) -> bool:
        if not entity_id or not entity_id.startswith("light."):
            return False
        if excluded:
            self.excluded_lights.add(entity_id)
            self._log_event(
                "light_excluded",
                f"Ausschlussliste: {entity_id} (nie einschalten)",
                {"entity_id": entity_id, "excluded": True},
            )
        else:
            self.excluded_lights.discard(entity_id)
            self._log_event(
                "light_included",
                f"Ausschlussliste aufgehoben: {entity_id}",
                {"entity_id": entity_id, "excluded": False},
            )
        await self._async_save()
        self._notify_listeners()
        return True

    async def async_set_switch_excluded(self, entity_id: str, excluded: bool) -> bool:
        if not entity_id or not entity_id.startswith("switch."):
            return False
        if excluded:
            self.excluded_switches.add(entity_id)
            self._log_event(
                "switch_excluded",
                f"Ausschlussliste: {entity_id} (nie abschalten)",
                {"entity_id": entity_id, "excluded": True},
            )
        else:
            self.excluded_switches.discard(entity_id)
            self._log_event(
                "switch_included",
                f"Ausschlussliste aufgehoben: {entity_id}",
                {"entity_id": entity_id, "excluded": False},
            )
        await self._async_save()
        self._notify_listeners()
        return True

    @callback
    def _handle_state_changed(self, event: Event) -> None:
        entity_id = event.data.get("entity_id")
        if not entity_id or entity_id not in self.discovery["triggers"]:
            return
        old_state = event.data.get("old_state")
        new_state = event.data.get("new_state")
        if new_state is None:
            return
        old_val = old_state.state if old_state else None
        new_val = new_state.state
        if old_val == new_val:
            return

        if new_val == "on":
            self.hass.async_create_task(self._async_handle_trigger_on(entity_id))
        elif new_val == "off" and entity_id in self.active_alarms:
            self.hass.async_create_task(self._async_handle_trigger_off(entity_id))

    def _collect_targets(self, area_id: str, hazard: str) -> list[tuple[str, dict[str, Any], str]]:
        """Return deduplicated list of (role, item, scope) for the alarmed room + global actuators."""
        result: list[tuple[str, dict[str, Any], str]] = []
        seen: set[str] = set()

        area = self.discovery["areas_by_id"].get(area_id)
        if area:
            for role, items in area["actuators"].items():
                for item in items:
                    eid = item["entity_id"]
                    if eid not in seen:
                        seen.add(eid)
                        result.append((role, item, "room"))

        # House-wide global escape & alarm actuators
        for role, items in self.discovery.get("global_actuators", {}).items():
            for item in items:
                eid = item["entity_id"]
                if eid not in seen:
                    seen.add(eid)
                    result.append((role, item, "global"))

        # Optional Gas global switch_cutoff (Opt-in, default False)
        if hazard == "gas" and self.gas_global_cutoff:
            for item in self.discovery.get("all_cutoff_switches", []):
                eid = item["entity_id"]
                if eid not in seen:
                    seen.add(eid)
                    result.append(("switch_cutoff", item, "global_gas_cutoff"))

        return result

    def _should_execute_target(
        self,
        role: str,
        item: dict[str, Any],
        scope: str,
        hazard: str,
        profile: dict[str, Any],
    ) -> bool:
        """Return True only if the active profile / room override / settings will command this entity."""
        eid = item["entity_id"]
        if role == "light":
            return bool(profile.get("light")) and eid not in self.excluded_lights
        if role == "switch_cutoff":
            if eid in self.excluded_switches:
                return False
            eff_cutoff = self.get_effective_profile(item["area_id"], hazard).get("switch_cutoff")
            return bool(
                (scope == "global_gas_cutoff" and eff_cutoff)
                or (scope == "room" and profile.get("switch_cutoff"))
            )
        if role in COVER_ROLES:
            return profile.get(role, "none") in ("open", "close")
        if role == "fan_vent":
            return profile.get("fan_vent", "none") in ("on", "off")
        if role == "climate":
            eff_climate = self.get_effective_profile(item["area_id"], hazard).get("climate", "none")
            if isinstance(eff_climate, bool):
                eff_climate = "off" if eff_climate else "none"
            return eff_climate == "off"
        if role == "lock_unlock":
            eff_lock = self.get_effective_profile(item["area_id"], hazard).get("lock_unlock", "none")
            if isinstance(eff_lock, bool):
                eff_lock = "unlock" if eff_lock else "none"
            return eff_lock in ("unlock", "lock") and self.global_lock_enabled
        if role == "siren_external":
            return bool(profile.get("siren_external")) and self.siren_enabled
        if role == "water_valve":
            return bool(profile.get("water_valve")) and self.water_valve_enabled
        if role == "robot_dock":
            return bool(profile.get("robot_dock")) and self.global_robot_enabled
        if role == "media_mute_off":
            return bool(profile.get("media_mute_off"))
        return False

    def _capture_snapshot_entity(self, entity_id: str, role: str, scope: str) -> bool:
        if entity_id in self.snapshot:
            return False
        st = self.hass.states.get(entity_id)
        if st is None or st.state in ("unavailable", "unknown"):
            self._log_event(
                "snapshot_skip",
                f"Snapshot übersprungen für {entity_id} (Status: {st.state if st else 'missing'}).",
                {"entity_id": entity_id, "role": role, "scope": scope},
            )
            return False

        record: dict[str, Any] = {
            "entity_id": entity_id,
            "domain": entity_id.split(".", 1)[0],
            "role": role,
            "scope": scope,
            "state": st.state,
            "attributes": {},
        }
        if record["domain"] == "light" and "brightness" in st.attributes:
            record["attributes"]["brightness"] = st.attributes.get("brightness")
        elif record["domain"] == "cover" and "current_position" in st.attributes:
            record["attributes"]["current_position"] = st.attributes.get("current_position")
        elif record["domain"] == "climate":
            if st.attributes.get("temperature") is not None:
                record["attributes"]["temperature"] = st.attributes.get("temperature")
            if st.attributes.get("target_temp_low") is not None:
                record["attributes"]["target_temp_low"] = st.attributes.get("target_temp_low")
            if st.attributes.get("target_temp_high") is not None:
                record["attributes"]["target_temp_high"] = st.attributes.get("target_temp_high")
        elif record["domain"] == "media_player":
            record["attributes"]["is_volume_muted"] = bool(st.attributes.get("is_volume_muted", False))
            if st.attributes.get("volume_level") is not None:
                record["attributes"]["volume_level"] = float(st.attributes.get("volume_level"))

        self.snapshot[entity_id] = record
        return True

    async def _async_execute_targets(
        self,
        area_id: str,
        hazard: str,
        profile: dict[str, Any],
        targets: list[tuple[str, dict[str, Any], str]],
        room_ov: dict[str, Any],
    ) -> tuple[list[str], list[str]]:
        """Execute alarm actions for all target entities with per-actuator timeouts and fault isolation."""
        executed: list[str] = []
        skipped: list[str] = []

        for role, item, scope in targets:
            eid = item["entity_id"]
            domain = item["domain"]
            tag = ""
            if scope == "global" and item["area_id"] != area_id:
                tag = " [global]"
            elif scope == "global_gas_cutoff":
                tag = " [gas-global]"
            elif scope == "room" and role in room_ov:
                tag = " [override]"

            st = self.hass.states.get(eid)
            if st is None or st.state in ("unavailable", "unknown"):
                skipped.append(f"{eid} (unavailable){tag}")
                continue

            try:
                if role == "light":
                    if eid in self.excluded_lights:
                        skipped.append(f"{eid} (Ausschlussliste){tag}")
                        continue
                    if not profile.get("light"):
                        continue
                    svc_data: dict[str, Any] = {"entity_id": eid}
                    color_modes = st.attributes.get("supported_color_modes") or []
                    if any(m not in ("onoff", "unknown") for m in color_modes):
                        svc_data["brightness_pct"] = 100
                    ok = await self._async_call_with_timeout("light", "turn_on", svc_data, label=eid)
                    if ok:
                        executed.append(f"{eid} -> on")
                    else:
                        skipped.append(f"{eid} (timeout){tag}")

                elif role == "switch_cutoff":
                    if eid in self.excluded_switches:
                        skipped.append(f"{eid} (Ausschlussliste){tag}")
                        continue
                    eff_cutoff = self.get_effective_profile(item["area_id"], hazard).get("switch_cutoff")
                    if (scope == "global_gas_cutoff" and eff_cutoff) or (
                        scope == "room" and profile.get("switch_cutoff")
                    ):
                        ok = await self._async_call_with_timeout(
                            "switch", "turn_off", {"entity_id": eid}, label=eid
                        )
                        if ok:
                            executed.append(f"{eid} -> off{tag}")
                        else:
                            skipped.append(f"{eid} (timeout){tag}")
                    else:
                        skipped.append(f"{eid} (switch_cutoff off){tag}")

                elif role in COVER_ROLES:
                    policy = profile.get(role, "none")
                    is_awning = item.get("cover_subtype") == "awning"
                    if policy == "open":
                        # HA convention: awnings are safe/retracted via close_cover!
                        svc = "close_cover" if is_awning else "open_cover"
                        inv = " [awning-invert]" if is_awning else ""
                        ok = await self._async_call_with_timeout(
                            "cover", svc, {"entity_id": eid}, label=eid
                        )
                        if ok:
                            executed.append(f"{eid} -> {svc}{inv}{tag}")
                        else:
                            skipped.append(f"{eid} (timeout){tag}")
                    elif policy == "close":
                        svc = "open_cover" if is_awning else "close_cover"
                        inv = " [awning-invert]" if is_awning else ""
                        ok = await self._async_call_with_timeout(
                            "cover", svc, {"entity_id": eid}, label=eid
                        )
                        if ok:
                            executed.append(f"{eid} -> {svc}{inv}{tag}")
                        else:
                            skipped.append(f"{eid} (timeout){tag}")
                    else:
                        skipped.append(f"{eid} ({role} policy=none){tag}")

                elif role == "fan_vent":
                    fan_policy = profile.get("fan_vent", "none")
                    if fan_policy == "on":
                        ok = await self._async_call_with_timeout(
                            "fan", "turn_on", {"entity_id": eid}, label=eid
                        )
                        if ok:
                            executed.append(f"{eid} -> on{tag}")
                        else:
                            skipped.append(f"{eid} (timeout){tag}")
                    elif fan_policy == "off":
                        ok = await self._async_call_with_timeout(
                            "fan", "turn_off", {"entity_id": eid}, label=eid
                        )
                        if ok:
                            executed.append(f"{eid} -> off{tag}")
                        else:
                            skipped.append(f"{eid} (timeout){tag}")
                    else:
                        skipped.append(f"{eid} (fan_vent policy=none){tag}")

                elif role == "climate":
                    eff_climate = self.get_effective_profile(item["area_id"], hazard).get("climate", "none")
                    if isinstance(eff_climate, bool):
                        eff_climate = "off" if eff_climate else "none"
                    if eff_climate == "off":
                        hvac_modes = st.attributes.get("hvac_modes") or []
                        if "off" in hvac_modes or not hvac_modes:
                            ok = await self._async_call_with_timeout(
                                "climate",
                                "set_hvac_mode",
                                {"entity_id": eid, "hvac_mode": "off"},
                                label=eid,
                            )
                        else:
                            ok = await self._async_call_with_timeout(
                                "climate",
                                "turn_off",
                                {"entity_id": eid},
                                label=eid,
                            )
                        if ok:
                            executed.append(f"{eid} -> off{tag}")
                        else:
                            skipped.append(f"{eid} (timeout){tag}")
                    else:
                        skipped.append(f"{eid} (climate policy=none){tag}")

                elif role == "lock_unlock":
                    eff_lock = self.get_effective_profile(item["area_id"], hazard).get("lock_unlock", "none")
                    if isinstance(eff_lock, bool):
                        eff_lock = "unlock" if eff_lock else "none"
                    lock_tag = (
                        " [override]"
                        if "lock_unlock" in self.area_overrides.get(item["area_id"], {}).get(hazard, {})
                        else tag
                    )
                    if eff_lock in ("unlock", "lock") and self.global_lock_enabled:
                        ok = await self._async_call_with_timeout(
                            "lock", eff_lock, {"entity_id": eid}, label=eid
                        )
                        if ok:
                            executed.append(f"{eid} -> {eff_lock}{lock_tag}")
                        else:
                            skipped.append(f"{eid} (timeout){lock_tag}")
                    else:
                        skipped.append(f"{eid} (lock policy={eff_lock}){lock_tag}")

                elif role == "siren_external" and profile.get("siren_external") and self.siren_enabled:
                    if domain in ("switch", "siren"):
                        ok = await self._async_call_with_timeout(
                            domain, "turn_on", {"entity_id": eid}, label=eid
                        )
                        if ok:
                            executed.append(f"{eid} -> alarm on{tag}")
                        else:
                            skipped.append(f"{eid} (timeout){tag}")

                elif role == "water_valve" and profile.get("water_valve") and self.water_valve_enabled:
                    if domain == "valve":
                        ok = await self._async_call_with_timeout(
                            "valve", "close_valve", {"entity_id": eid}, label=eid
                        )
                    else:
                        ok = await self._async_call_with_timeout(
                            "switch", "turn_off", {"entity_id": eid}, label=eid
                        )
                    if ok:
                        executed.append(f"{eid} -> close{tag}")
                    else:
                        skipped.append(f"{eid} (timeout){tag}")

                elif role == "robot_dock" and profile.get("robot_dock") and self.global_robot_enabled:
                    if domain == "vacuum":
                        ok = await self._async_call_with_timeout(
                            "vacuum", "return_to_base", {"entity_id": eid}, label=eid
                        )
                        if ok:
                            executed.append(f"{eid} -> return_to_base{tag}")
                        else:
                            skipped.append(f"{eid} (timeout){tag}")
                    elif domain == "switch":
                        ok = await self._async_call_with_timeout(
                            "switch", "turn_off", {"entity_id": eid}, label=eid
                        )
                        if ok:
                            executed.append(f"{eid} -> off (dock){tag}")
                        else:
                            skipped.append(f"{eid} (timeout){tag}")

                elif role == "media_mute_off" and profile.get("media_mute_off"):
                    ok = await self._async_call_with_timeout(
                        "media_player",
                        "volume_mute",
                        {"entity_id": eid, "is_volume_muted": True},
                        label=eid,
                    )
                    if ok:
                        executed.append(f"{eid} -> mute")
                    else:
                        skipped.append(f"{eid} (timeout){tag}")
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning(
                    "[Secure Alarm Panel] Fehler bei Alarm-Aktion für %s (%s): %s",
                    eid,
                    role,
                    exc,
                )
                skipped.append(f"{eid} (error: {exc}){tag}")

        return executed, skipped

    async def _async_handle_trigger_on(self, entity_id: str) -> None:
        trig = self.discovery["triggers"].get(entity_id)
        if not trig:
            return

        area_id = trig["area_id"]
        area_name = trig["area_name"]
        hazard = trig["role"]
        hazard_label = HAZARD_LABELS.get(hazard, hazard)
        sensor_name = trig["name"]
        profile = self.get_effective_profile(area_id, hazard)

        is_first_alarm = not bool(self.snapshot)
        targets = self._collect_targets(area_id, hazard)

        # 1. SNAPSHOT PROTECTION & SHARPENING
        captured_now: list[str] = []
        preserved_existing: list[str] = []
        for role, item, scope in targets:
            eid = item["entity_id"]
            if not self._should_execute_target(role, item, scope, hazard, profile):
                continue
            if eid in self.snapshot:
                preserved_existing.append(eid)
            elif self._capture_snapshot_entity(eid, role, scope):
                captured_now.append(eid)

        if is_first_alarm and captured_now:
            self.snapshot_taken_at = _now_iso()
            self.snapshot_trigger = entity_id
            self._log_event(
                "snapshot_created",
                f"Snapshot gesichert durch {sensor_name} ({len(captured_now)} Entitäten).",
                {"trigger": entity_id, "entities": captured_now, "area_id": area_id},
            )
        elif not is_first_alarm:
            self._log_event(
                "snapshot_preserved",
                f"Snapshot NICHT überschrieben bei {sensor_name} (bereits gesichert durch {self.snapshot_trigger}).",
                {
                    "second_trigger": entity_id,
                    "original_trigger": self.snapshot_trigger,
                    "preserved": preserved_existing,
                    "newly_added": captured_now,
                },
            )

        self.active_alarms[entity_id] = {
            "entity_id": entity_id,
            "name": sensor_name,
            "area_id": area_id,
            "area_name": area_name,
            "hazard": hazard,
            "hazard_label": hazard_label,
            "triggered_at": _now_iso(),
        }

        room_ov = self.area_overrides.get(area_id, {}).get(hazard, {})
        executed, skipped = await self._async_execute_targets(
            area_id, hazard, profile, targets, room_ov
        )

        self._log_event(
            "alarm_triggered",
            f"ALARM [{hazard_label}] in {area_name}: {sensor_name}",
            {
                "area_id": area_id,
                "hazard": hazard,
                "cover_shutter_policy": profile.get("cover_shutter", "none"),
                "cover_window_policy": profile.get("cover_window", "none"),
                "cover_garage_policy": profile.get("cover_garage", "none"),
                "fan_vent_policy": profile.get("fan_vent", "none"),
                "climate_policy": profile.get("climate", "none"),
                "executed": executed,
                "skipped": skipped,
            },
        )

        now_ts = _now_iso()
        ov_summary = ", ".join(f"{k}={v}" for k, v in room_ov.items()) if room_ov else "keine"
        rendered_text = self.render_message_template(
            hazard, area_name, sensor_name, now_ts, ov_summary
        )
        tg_msg = (
            f"{rendered_text}\n\n"
            f"ALARM · {hazard_label} · {area_name} ({sensor_name})\n"
            f"Overrides: {ov_summary}\n"
            f"Snapshot: {'neu gesichert' if is_first_alarm else 'unverändert (geschützt)'}\n"
            f"Aktionen: {len(executed)} ausgeführt, {len(skipped)} übersprungen\n"
            f"Zeit: {now_ts}"
        )
        if hazard in self.disabled_notification_hazards:
            self._log_event(
                "notification_skipped_hazard",
                f"Benachrichtigung übersprungen (Gefahrenart '{hazard_label}' deaktiviert).",
                {"hazard": hazard, "area_name": area_name, "sensor": sensor_name},
            )
        else:
            await self._async_dispatch_notifications(tg_msg, "alarm", hazard_label, area_name, sensor_name)
        if self._tts_announced_in_cycle:
            self._log_event(
                "tts_skipped_duplicate_alarm",
                f"TTS übersprungen (Doppelalarm im laufenden Zyklus) bei {sensor_name} in {area_name}.",
                {"hazard": hazard, "area_name": area_name, "sensor": sensor_name},
            )
        else:
            await self._async_dispatch_tts(hazard, rendered_text, area_name, sensor_name)
            self._tts_announced_in_cycle = True

        await self._async_save()
        self._notify_listeners()

    async def _async_handle_trigger_off(self, entity_id: str) -> None:
        info = self.active_alarms.get(entity_id)
        if not info:
            return
        self._log_event(
            "trigger_cleared",
            f"Melder wieder frei: {info['name']} ({info['area_name']}). Entwarnung/Reset erforderlich für Wiederherstellung.",
            {"entity_id": entity_id},
        )
        await self._async_save()
        self._notify_listeners()

    async def async_reset_alarm(self) -> dict[str, Any]:
        still_on = [
            eid
            for eid in self.discovery["triggers"]
            if (st := self.hass.states.get(eid)) is not None and st.state == "on"
        ]

        restored: list[str] = []
        restore_skipped: list[str] = []

        for eid, rec in list(self.snapshot.items()):
            domain = rec.get("domain")
            saved_state = rec.get("state")
            attrs = rec.get("attributes", {})
            cur = self.hass.states.get(eid)
            if cur is None or cur.state in ("unavailable", "unknown"):
                restore_skipped.append(f"{eid} (unavailable)")
                continue

            try:
                if domain == "light":
                    if saved_state == "on":
                        data: dict[str, Any] = {"entity_id": eid}
                        if attrs.get("brightness") is not None:
                            data["brightness"] = attrs["brightness"]
                        ok = await self._async_call_with_timeout("light", "turn_on", data, label=eid)
                    else:
                        ok = await self._async_call_with_timeout(
                            "light", "turn_off", {"entity_id": eid}, label=eid
                        )
                    restored.append(f"{eid} -> {saved_state}") if ok else restore_skipped.append(f"{eid} (timeout)")

                elif domain == "switch":
                    svc = "turn_on" if saved_state == "on" else "turn_off"
                    ok = await self._async_call_with_timeout(
                        "switch", svc, {"entity_id": eid}, label=eid
                    )
                    restored.append(f"{eid} -> {saved_state}") if ok else restore_skipped.append(f"{eid} (timeout)")

                elif domain == "cover":
                    pos = attrs.get("current_position")
                    if pos is not None:
                        ok = await self._async_call_with_timeout(
                            "cover",
                            "set_cover_position",
                            {"entity_id": eid, "position": int(pos)},
                            label=eid,
                        )
                        restored.append(f"{eid} -> position {int(pos)}%") if ok else restore_skipped.append(f"{eid} (timeout)")
                    elif saved_state == "open":
                        ok = await self._async_call_with_timeout(
                            "cover", "open_cover", {"entity_id": eid}, label=eid
                        )
                        restored.append(f"{eid} -> open") if ok else restore_skipped.append(f"{eid} (timeout)")
                    else:
                        ok = await self._async_call_with_timeout(
                            "cover", "close_cover", {"entity_id": eid}, label=eid
                        )
                        restored.append(f"{eid} -> closed") if ok else restore_skipped.append(f"{eid} (timeout)")

                elif domain == "fan":
                    svc = "turn_on" if saved_state == "on" else "turn_off"
                    ok = await self._async_call_with_timeout(
                        "fan", svc, {"entity_id": eid}, label=eid
                    )
                    restored.append(f"{eid} -> {saved_state}") if ok else restore_skipped.append(f"{eid} (timeout)")

                elif domain == "lock":
                    svc = "lock" if saved_state == "locked" else "unlock"
                    ok = await self._async_call_with_timeout(
                        "lock", svc, {"entity_id": eid}, label=eid
                    )
                    restored.append(f"{eid} -> {saved_state}") if ok else restore_skipped.append(f"{eid} (timeout)")

                elif domain == "climate":
                    temp_txt = ""
                    ok = True
                    if saved_state:
                        ok = await self._async_call_with_timeout(
                            "climate",
                            "set_hvac_mode",
                            {"entity_id": eid, "hvac_mode": saved_state},
                            label=eid,
                        )
                    if ok and saved_state != "off":
                        temp_payload: dict[str, Any] = {"entity_id": eid}
                        if attrs.get("temperature") is not None:
                            temp_payload["temperature"] = attrs["temperature"]
                            temp_txt = f" ({attrs['temperature']}°C)"
                        if attrs.get("target_temp_low") is not None:
                            temp_payload["target_temp_low"] = attrs["target_temp_low"]
                        if attrs.get("target_temp_high") is not None:
                            temp_payload["target_temp_high"] = attrs["target_temp_high"]
                        if len(temp_payload) > 1:
                            ok = await self._async_call_with_timeout(
                                "climate",
                                "set_temperature",
                                temp_payload,
                                label=eid,
                            )
                    restored.append(f"{eid} -> {saved_state}{temp_txt}") if ok else restore_skipped.append(f"{eid} (timeout)")

                elif domain == "vacuum":
                    if saved_state == "cleaning":
                        ok = await self._async_call_with_timeout(
                            "vacuum", "start", {"entity_id": eid}, label=eid
                        )
                        restored.append(f"{eid} -> start") if ok else restore_skipped.append(f"{eid} (timeout)")
                    else:
                        ok = await self._async_call_with_timeout(
                            "vacuum", "return_to_base", {"entity_id": eid}, label=eid
                        )
                        restored.append(f"{eid} -> {saved_state} (dock)") if ok else restore_skipped.append(f"{eid} (timeout)")

                elif domain == "valve":
                    svc = "open_valve" if saved_state == "open" else "close_valve"
                    ok = await self._async_call_with_timeout("valve", svc, {"entity_id": eid}, label=eid)
                    restored.append(f"{eid} -> {saved_state}") if ok else restore_skipped.append(f"{eid} (timeout)")

                elif domain == "media_player":
                    muted = bool(attrs.get("is_volume_muted", False))
                    ok = await self._async_call_with_timeout(
                        "media_player",
                        "volume_mute",
                        {"entity_id": eid, "is_volume_muted": muted},
                        label=eid,
                    )
                    vol_txt = ""
                    if ok and attrs.get("volume_level") is not None:
                        try:
                            vok = await self._async_call_with_timeout(
                                "media_player",
                                "volume_set",
                                {"entity_id": eid, "volume_level": float(attrs["volume_level"])},
                                label=eid,
                            )
                            if vok:
                                vol_txt = f", vol={round(float(attrs['volume_level']) * 100)}%"
                        except Exception:  # noqa: BLE001
                            pass
                    restored.append(f"{eid} -> muted={muted}{vol_txt}") if ok else restore_skipped.append(f"{eid} (timeout)")

                else:
                    restore_skipped.append(f"{eid} (domain={domain})")
            except Exception as exc:  # noqa: BLE001
                restore_skipped.append(f"{eid} (error: {exc})")

        prev_alarms = list(self.active_alarms.values())
        areas_summary = sorted({a["area_name"] for a in prev_alarms}) or ["System"]
        hazards_summary = sorted({a["hazard_label"] for a in prev_alarms}) or ["—"]
        trigger_summary = ", ".join(a["name"] for a in prev_alarms) or "Manueller Reset"

        self.snapshot = {}
        self.snapshot_taken_at = None
        self.snapshot_trigger = None
        self.active_alarms = {}
        self._tts_announced_in_cycle = False

        msg = f"Entwarnung & Wiederherstellung abgeschlossen ({len(restored)} wiederhergestellt)."
        if still_on:
            msg += f" WARNUNG: Noch aktiv: {', '.join(still_on)}"

        self._log_event(
            "reset_entwarnung",
            msg,
            {
                "restored": restored,
                "skipped": restore_skipped,
                "still_on_triggers": still_on,
            },
        )

        tg_msg = (
            f"ENTWARNUNG\n"
            f"Bereich: {', '.join(areas_summary)}\n"
            f"Gefahrenart: {', '.join(hazards_summary)}\n"
            f"Melder: {trigger_summary}\n"
            f"Wiederhergestellt: {len(restored)} Entitäten\n"
            f"Zeit: {_now_iso()}"
        )
        if still_on:
            tg_msg += f"\nWARNUNG: Noch aktiv: {', '.join(still_on)}"

        await self._async_dispatch_notifications(
            tg_msg,
            "entwarnung",
            ", ".join(hazards_summary),
            ", ".join(areas_summary),
            trigger_summary,
        )

        await self._async_save()
        self._notify_listeners()
        return {
            "restored": restored,
            "skipped": restore_skipped,
            "still_on_triggers": still_on,
        }

    def _compute_notify_fingerprint(
        self, discovered: list[dict[str, Any]] | None = None
    ) -> str:
        items = discovered if discovered is not None else discover_notify_services(self.hass)
        payload = {
            "telegram_enabled": bool(self.telegram_enabled),
            "channels": [
                {
                    "service": ns["service"],
                    "enabled": self.is_notify_service_enabled(ns["service"], ns.get("aliases")),
                    "critical": self.is_notify_service_critical(ns["service"], ns.get("aliases")),
                }
                for ns in sorted(items, key=lambda x: x["service"])
            ],
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:16]

    def _is_notify_test_valid(self, discovered: list[dict[str, Any]] | None = None) -> bool:
        if not self.last_notify_test_ok or not self.last_notify_test_fingerprint:
            return False
        return self.last_notify_test_fingerprint == self._compute_notify_fingerprint(discovered)

    async def async_test_notifications(self) -> dict[str, Any]:
        """Send a test notification to all enabled Block-A channels without triggering an alarm."""
        title = "Secure Alarm Panel – Test"
        message = "Testbenachrichtigung deines Secure Alarm Panels – alles funktioniert!"
        discovered = discover_notify_services(self.hass)
        fp = self._compute_notify_fingerprint(discovered)
        active = [
            ns
            for ns in discovered
            if self.is_notify_service_enabled(ns["service"], ns.get("aliases"))
        ]
        sent_targets: list[str] = []
        failed_targets: list[dict[str, str]] = []
        skipped_targets: list[str] = []
        dispatched_tg: set[str] = set()

        for ns in active:
            svc = ns["service"]
            ch_label = ns.get("channel_label", "Benachrichtigung")
            source = ns.get("source", "service")
            is_crit = bool(ns.get("supports_critical")) and self.is_notify_service_critical(svc, ns.get("aliases"))

            if ch_label == "Telegram":
                if not self.telegram_enabled:
                    skipped_targets.append(f"{svc} (telegram_enabled=false)")
                    continue
                if svc in dispatched_tg:
                    continue
                dispatched_tg.add(svc)
                if not self.hass.services.has_service("telegram_bot", "send_message"):
                    failed_targets.append({"target": svc, "error": "telegram_bot.send_message fehlt"})
                    continue
                tg_text = f"🚨 [KRITISCH] {title}\n{message}" if is_crit else f"{title}\n{message}"
                tg_data: dict[str, Any] = {
                    "entity_id": [svc],
                    "message": tg_text,
                    "parse_mode": "plain_text",
                }
                if is_crit:
                    tg_data["disable_notification"] = False
                try:
                    await asyncio.wait_for(
                        self.hass.services.async_call(
                            "telegram_bot",
                            "send_message",
                            tg_data,
                            blocking=True,
                        ),
                        timeout=SERVICE_CALL_TIMEOUT,
                    )
                    sent_targets.append(svc)
                except asyncio.TimeoutError:
                    _LOGGER.warning("[Secure Alarm Panel] Timeout bei Telegram-Test (%s).", svc)
                    failed_targets.append({"target": svc, "error": f"Timeout ({SERVICE_CALL_TIMEOUT:.1f}s)"})
                except Exception as exc:  # noqa: BLE001
                    failed_targets.append({"target": svc, "error": str(exc)})
                continue

            call_title = f"[KRITISCH] {title}" if (is_crit and ch_label == "E-Mail") else title
            call_payload: dict[str, Any] = {"title": call_title, "message": message}
            if is_crit and ch_label == "Companion App":
                call_payload["data"] = {
                    "push": {"sound": {"name": "default", "critical": 1, "volume": 1.0}},
                    "ttl": 0,
                    "priority": "high",
                }
            try:
                if source == "service":
                    svc_name = svc.split(".", 1)[-1]
                    await asyncio.wait_for(
                        self.hass.services.async_call(
                            "notify",
                            svc_name,
                            call_payload,
                            blocking=True,
                        ),
                        timeout=SERVICE_CALL_TIMEOUT,
                    )
                else:
                    call_payload["entity_id"] = svc
                    await asyncio.wait_for(
                        self.hass.services.async_call(
                            "notify",
                            "send_message",
                            call_payload,
                            blocking=True,
                        ),
                        timeout=SERVICE_CALL_TIMEOUT,
                    )
                sent_targets.append(svc)
            except asyncio.TimeoutError:
                _LOGGER.warning("[Secure Alarm Panel] Timeout bei Notify-Test (%s).", svc)
                failed_targets.append({"target": svc, "error": f"Timeout ({SERVICE_CALL_TIMEOUT:.1f}s)"})
            except Exception as exc:  # noqa: BLE001
                failed_targets.append({"target": svc, "error": str(exc)})

        total = len(sent_targets) + len(failed_targets)
        ok = len(sent_targets) > 0 and len(failed_targets) == 0
        self.last_notify_test_at = _now_iso()
        self.last_notify_test_ok = ok
        self.last_notify_test_fingerprint = fp

        self._log_event(
            "notify_test",
            f"Testbenachrichtigung: {len(sent_targets)}/{total} gesendet"
            + (f", {len(failed_targets)} Fehler" if failed_targets else "")
            + (f", {len(skipped_targets)} pausiert" if skipped_targets else "")
            + ".",
            {
                "ok": ok,
                "sent_targets": sent_targets,
                "failed_targets": failed_targets,
                "skipped_targets": skipped_targets,
                "fingerprint": fp,
            },
        )
        await self._async_save()
        self._notify_listeners()
        return {
            "ok": ok,
            "sent": len(sent_targets),
            "failed": len(failed_targets),
            "total": total,
            "sent_targets": sent_targets,
            "failed_targets": failed_targets,
            "skipped_targets": skipped_targets,
            "last_notify_test_at": self.last_notify_test_at,
            "last_notify_test_ok": self.last_notify_test_ok,
            "last_notify_test_fingerprint": self.last_notify_test_fingerprint,
            "notify_test_valid": ok,
            "state": self.get_panel_state(),
        }

    async def _async_dispatch_notifications(
        self,
        message: str,
        kind: str,
        hazard_label: str,
        area_name: str,
        sensor_name: str,
    ) -> None:
        """Dispatch alarm/entwarnung to all enabled Block-A notify.* channels."""
        title = f"{'ALARM' if kind == 'alarm' else 'ENTWARNUNG'}: {hazard_label} · {area_name}"
        discovered = discover_notify_services(self.hass)
        active = [
            ns
            for ns in discovered
            if self.is_notify_service_enabled(ns["service"], ns.get("aliases"))
        ]
        dispatched_tg: set[str] = set()
        any_dispatched = False

        for ns in active:
            svc = ns["service"]
            ch_label = ns.get("channel_label", "Benachrichtigung")
            source = ns.get("source", "service")
            is_crit = bool(ns.get("supports_critical")) and self.is_notify_service_critical(svc, ns.get("aliases"))
            any_dispatched = True

            if ch_label == "Telegram":
                if not self.telegram_enabled:
                    self._log_event(
                        "telegram_skipped",
                        f"Telegram pausiert (telegram_enabled=false): {svc}.",
                        {"target": svc, "kind": kind, "status": "disabled"},
                    )
                    continue
                if svc in dispatched_tg:
                    continue
                dispatched_tg.add(svc)
                await self._async_send_telegram(
                    message,
                    kind,
                    hazard_label,
                    area_name,
                    sensor_name,
                    target_override=svc,
                    critical=is_crit,
                )
                continue

            # Non-Telegram channels: Companion App (notify.mobile_app_*), E-Mail, generic notify.*
            call_title = f"[KRITISCH] {title}" if (is_crit and ch_label == "E-Mail") else title
            call_payload: dict[str, Any] = {"title": call_title, "message": message}
            if is_crit and ch_label == "Companion App":
                call_payload["data"] = {
                    "push": {"sound": {"name": "default", "critical": 1, "volume": 1.0}},
                    "ttl": 0,
                    "priority": "high",
                }
            record: dict[str, Any] = {
                "timestamp": _now_iso(),
                "kind": kind,
                "channel": ch_label,
                "target": svc,
                "critical": is_crit,
                "hazard": hazard_label,
                "area": area_name,
                "sensor": sensor_name,
                "status": "pending",
            }
            try:
                if source == "service":
                    svc_name = svc.split(".", 1)[-1]
                    await asyncio.wait_for(
                        self.hass.services.async_call(
                            "notify",
                            svc_name,
                            call_payload,
                            blocking=True,
                        ),
                        timeout=SERVICE_CALL_TIMEOUT,
                    )
                else:
                    call_payload["entity_id"] = svc
                    await asyncio.wait_for(
                        self.hass.services.async_call(
                            "notify",
                            "send_message",
                            call_payload,
                            blocking=True,
                        ),
                        timeout=SERVICE_CALL_TIMEOUT,
                    )
                record["status"] = "sent"
                self._log_event(
                    "notify_sent",
                    f"{ch_label} ({kind}) gesendet an {svc}.",
                    record,
                )
            except asyncio.TimeoutError:
                record["status"] = "timeout"
                record["error"] = f"Timeout ({SERVICE_CALL_TIMEOUT:.1f}s)"
                _LOGGER.warning("[Secure Alarm Panel] Timeout bei %s (%s).", ch_label, svc)
                self._log_event(
                    "notify_timeout",
                    f"{ch_label}-Timeout ({SERVICE_CALL_TIMEOUT:.1f}s) bei {svc}.",
                    record,
                )
            except Exception as exc:  # noqa: BLE001
                record["status"] = "error"
                record["error"] = str(exc)
                self._log_event(
                    "notify_error",
                    f"{ch_label}-Fehler ({svc}): {exc}",
                    record,
                )

        # Fallback only if configured telegram_target was not listed in discovered channels
        # and not explicitly disabled in Block A (prevents duplicate Telegram sends)
        discovered_svcs = {ns["service"] for ns in discovered}
        if (
            self.telegram_enabled
            and self.telegram_target
            and self.telegram_target not in discovered_svcs
            and self.telegram_target not in dispatched_tg
            and self.enabled_notify_services.get(self.telegram_target, True) is not False
        ):
            dispatched_tg.add(self.telegram_target)
            any_dispatched = True
            await self._async_send_telegram(
                message,
                kind,
                hazard_label,
                area_name,
                sensor_name,
                target_override=self.telegram_target,
            )

        if not any_dispatched and not self.telegram_enabled:
            self._log_event(
                "telegram_skipped",
                "Benachrichtigungen pausiert / keine aktiven Kanäle.",
                {"kind": kind, "status": "disabled"},
            )

    async def _async_send_telegram(
        self,
        message: str,
        kind: str,
        hazard_label: str,
        area_name: str,
        sensor_name: str,
        target_override: str | None = None,
        critical: bool = False,
    ) -> None:
        record: dict[str, Any] = {
            "timestamp": _now_iso(),
            "kind": kind,
            "hazard": hazard_label,
            "area": area_name,
            "sensor": sensor_name,
            "target": (target_override if target_override is not None else self.telegram_target) or "(default)",
            "message": message,
            "status": "pending",
        }
        if not self.telegram_enabled:
            record["status"] = "disabled"
            self.last_telegram = record
            self._log_event("telegram_skipped", "Telegram deaktiviert.", record)
            return

        if not self.hass.services.has_service("telegram_bot", "send_message"):
            record["status"] = "service_missing"
            self.last_telegram = record
            self._log_event("telegram_error", "Dienst telegram_bot.send_message fehlt.", record)
            return

        tg_msg = f"🚨 [KRITISCH] {message}" if critical else message
        svc_data: dict[str, Any] = {
            "message": tg_msg,
            "parse_mode": "plain_text",
        }
        if critical:
            svc_data["disable_notification"] = False
        target = target_override if target_override is not None else self.telegram_target
        if target:
            svc_data["entity_id"] = [target]

        try:
            await asyncio.wait_for(
                self.hass.services.async_call(
                    "telegram_bot", "send_message", svc_data, blocking=True
                ),
                timeout=SERVICE_CALL_TIMEOUT,
            )
            record["status"] = "sent"
            self._log_event("telegram_sent", f"Telegram ({kind}) gesendet an {record['target']}.", record)
        except asyncio.TimeoutError:
            record["status"] = "timeout"
            record["error"] = f"Timeout ({SERVICE_CALL_TIMEOUT:.1f}s)"
            _LOGGER.warning("[Secure Alarm Panel] Timeout bei Telegram (%s).", record["target"])
            self._log_event("telegram_timeout", f"Telegram-Timeout ({SERVICE_CALL_TIMEOUT:.1f}s) bei {record['target']}.", record)
        except Exception as exc:  # noqa: BLE001
            record["status"] = "error"
            record["error"] = str(exc)
            self._log_event("telegram_error", f"Telegram-Fehler: {exc}", record)

        self.last_telegram = record

    def get_panel_state(self) -> dict[str, Any]:
        live_areas = copy.deepcopy(self.discovery["areas"])
        for area in live_areas:
            for t in area["triggers"]:
                st = self.hass.states.get(t["entity_id"])
                t["state"] = st.state if st else "unknown"
            for role, items in area["actuators"].items():
                for item in items:
                    st = self.hass.states.get(item["entity_id"])
                    item["state"] = st.state if st else "unknown"
                    if role == "switch_cutoff":
                        item["excluded"] = item["entity_id"] in self.excluded_switches
                    elif role == "light":
                        item["excluded"] = item["entity_id"] in self.excluded_lights

        live_globals = copy.deepcopy(self.discovery.get("global_actuators", {}))
        for items in live_globals.values():
            for item in items:
                st = self.hass.states.get(item["entity_id"])
                item["state"] = st.state if st else "unknown"

        live_cutoffs = copy.deepcopy(self.discovery.get("all_cutoff_switches", []))
        for item in live_cutoffs:
            st = self.hass.states.get(item["entity_id"])
            item["state"] = st.state if st else "unknown"
            item["excluded"] = item["entity_id"] in self.excluded_switches

        live_unassigned = copy.deepcopy(self.discovery.get("unassigned", []))
        for item in live_unassigned:
            st = self.hass.states.get(item["entity_id"])
            item["state"] = st.state if st else "unknown"

        discovered_notify = discover_notify_services(self.hass)
        notify_test_valid = self._is_notify_test_valid(discovered_notify)
        notify_services = []
        for ns in discovered_notify:
            notify_services.append(
                {
                    **ns,
                    "enabled": self.is_notify_service_enabled(ns["service"], ns.get("aliases")),
                    "critical": self.is_notify_service_critical(ns["service"], ns.get("aliases")),
                }
            )

        media_players = []
        for item in self.discovery.get("entities", {}).values():
            if item.get("domain") == "media_player":
                st = self.hass.states.get(item["entity_id"])
                media_players.append(
                    {
                        "entity_id": item["entity_id"],
                        "name": item["name"],
                        "area_id": item.get("area_id"),
                        "area_name": item.get("area_name"),
                        "state": st.state if st else "unknown",
                        "enabled": item["entity_id"] not in self.disabled_media_players,
                        "volume": self.get_tts_volume(item["entity_id"]),
                        "is_custom_volume": item["entity_id"] in self.tts_volumes,
                    }
                )
        media_players.sort(key=lambda x: ((x.get("area_name") or "zzz"), x["entity_id"]))

        lock_entities = []
        for item in self.discovery.get("entities", {}).values():
            if item.get("domain") == "lock":
                st = self.hass.states.get(item["entity_id"])
                lock_entities.append(
                    {
                        "entity_id": item["entity_id"],
                        "name": item["name"],
                        "area_name": item.get("area_name"),
                        "state": st.state if st else "unknown",
                    }
                )
        lock_entities.sort(key=lambda x: x["entity_id"])

        vacation_entities = []
        for eid in sorted(self.hass.states.async_entity_ids("input_boolean")):
            obj = eid.split(".", 1)[-1]
            if obj.startswith(("dummy_", "sim_")):
                continue
            st = self.hass.states.get(eid)
            vacation_entities.append(
                {
                    "entity_id": eid,
                    "name": (st.attributes.get("friendly_name") if st else None) or eid,
                    "state": st.state if st else "unknown",
                }
            )

        person_entities = []
        for eid in sorted(self.hass.states.async_entity_ids("person")):
            st = self.hass.states.get(eid)
            person_entities.append(
                {
                    "entity_id": eid,
                    "name": (st.attributes.get("friendly_name") if st else None) or eid,
                    "state": st.state if st else "unknown",
                }
            )

        all_lights = []
        for item in self.discovery.get("entities", {}).values():
            if item.get("domain") == "light":
                st = self.hass.states.get(item["entity_id"])
                all_lights.append(
                    {
                        **item,
                        "state": st.state if st else "unknown",
                        "excluded": item["entity_id"] in self.excluded_lights,
                    }
                )
        all_lights.sort(key=lambda x: ((x.get("area_name") or "zzz"), x["entity_id"]))

        return {
            "version": VERSION,
            "status": self.status,
            "last_heartbeat": self.last_heartbeat,
            "active_alarms": list(self.active_alarms.values()),
            "snapshot": {
                "active": bool(self.snapshot),
                "taken_at": self.snapshot_taken_at,
                "trigger": self.snapshot_trigger,
                "count": len(self.snapshot),
                "entities": self.snapshot,
            },
            "tts_announced_in_cycle": self._tts_announced_in_cycle,
            "tts_engines": self._get_tts_engines(),
            "profiles": self.profiles,
            "area_overrides": self.area_overrides,
            "areas": live_areas,
            "last_rediscover_at": self.last_rediscover_at,
            "unassigned": live_unassigned,
            "manual_area_assignments": dict(self.manual_area_assignments),
            "excluded_switches": sorted(self.excluded_switches),
            "excluded_lights": sorted(self.excluded_lights),
            "all_lights": all_lights,
            "message_templates": dict(self.message_templates),
            "default_message_templates": dict(DEFAULT_MESSAGE_TEMPLATES),
            "notify_services": notify_services,
            "enabled_notify_services": dict(self.enabled_notify_services),
            "critical_notify_services": dict(self.critical_notify_services),
            "notify_test_valid": notify_test_valid,
            "last_notify_test_at": self.last_notify_test_at,
            "last_notify_test_ok": self.last_notify_test_ok,
            "last_notify_test_fingerprint": self.last_notify_test_fingerprint,
            "media_players": media_players,
            "disabled_media_players": sorted(self.disabled_media_players),
            "lock_entities": lock_entities,
            "vacation_entities": vacation_entities,
            "person_entities": person_entities,
            "global_actuators": live_globals,
            "all_cutoff_switches": live_cutoffs,
            "event_log": self.event_log[:40],
            "last_telegram": self.last_telegram,
            "settings": {
                "telegram_enabled": self.telegram_enabled,
                "telegram_target": self.telegram_target,
                "siren_enabled": self.siren_enabled,
                "global_lock_enabled": self.global_lock_enabled,
                "global_robot_enabled": self.global_robot_enabled,
                "gas_global_cutoff": self.gas_global_cutoff,
                "water_valve_enabled": self.water_valve_enabled,
                "tts_only_when_home": self.tts_only_when_home,
                "tts_lock_check_entity": self.tts_lock_check_entity,
                "tts_vacation_entity": self.tts_vacation_entity,
                "tts_person_entities": list(self.tts_person_entities),
                "tts_away_hazards": list(self.tts_away_hazards),
                "disabled_notification_hazards": sorted(self.disabled_notification_hazards),
                "tts_away_rules": copy.deepcopy(self.tts_away_rules),
                "tts_default_volume": self.tts_default_volume,
                "tts_volumes": dict(self.tts_volumes),
                "tts_engine": self.tts_engine,
            },
        }
