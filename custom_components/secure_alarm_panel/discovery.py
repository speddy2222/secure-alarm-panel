"""Area-based Auto-Discovery v0.4.8: HA registry wins over manual_area_assignments."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
)

from .const import (
    ACTUATOR_ROLES,
    GLOBAL_ROLES,
    IGNORED_DOMAINS,
    IGNORED_ENTITY_PREFIXES,
    IGNORED_SYSTEM_PLATFORMS,
    TRIGGER_DEVICE_CLASSES,
)


def _classify_entity(
    entity_id: str,
    domain: str,
    name: str,
    device_class: str | None,
) -> tuple[str | None, str | None]:
    low_id = entity_id.lower()
    low_name = (name or "").lower()

    if domain == "binary_sensor":
        if device_class in TRIGGER_DEVICE_CLASSES:
            return "trigger", device_class
        return None, None

    if domain == "light":
        return "actuator", "light"
    if domain == "cover":
        if device_class == "window":
            return "actuator", "cover_window"
        if device_class in ("garage", "gate"):
            return "actuator", "cover_garage"
        if device_class == "awning" or "markise" in low_id or "awning" in low_id or "markise" in low_name or "awning" in low_name:
            return "actuator", "cover_shutter"
        return "actuator", "cover_shutter"
    if domain == "fan":
        return "actuator", "fan_vent"
    if domain == "climate":
        return "actuator", "climate"
    if domain == "lock":
        return "actuator", "lock_unlock"
    if domain == "vacuum":
        return "actuator", "robot_dock"
    if domain == "media_player":
        return "actuator", "media_mute_off"
    if domain == "siren":
        return "actuator", "siren_external"
    if domain == "valve":
        return "actuator", "water_valve"

    if domain == "switch":
        if "sirene" in low_id or "siren" in low_id or "sirene" in low_name or "siren" in low_name:
            return "actuator", "siren_external"
        if any(k in low_id or k in low_name for k in ("wasserventil", "water_valve", "absperrventil", "hauptwasser")):
            return "actuator", "water_valve"
        if any(k in low_id or k in low_name for k in ("mahroboter", "mower", "saugroboter", "vacuum")):
            return "actuator", "robot_dock"
        return "actuator", "switch_cutoff"

    return None, None


def discover_areas(
    hass: HomeAssistant,
    manual_area_assignments: dict[str, str] | None = None,
) -> dict[str, Any]:
    manual_map = manual_area_assignments or {}
    area_reg = ar.async_get(hass)
    floor_reg = fr.async_get(hass)
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    floors = {
        f.floor_id: {"floor_id": f.floor_id, "name": f.name, "level": f.level if f.level is not None else 0}
        for f in floor_reg.async_list_floors()
    }

    areas_map: dict[str, dict[str, Any]] = {}
    for area in area_reg.async_list_areas():
        if area.id == "system":
            continue
        floor_info = floors.get(area.floor_id or "")
        areas_map[area.id] = {
            "area_id": area.id,
            "name": area.name,
            "icon": area.icon or "mdi:home",
            "floor_id": area.floor_id,
            "floor_name": floor_info["name"] if floor_info else None,
            "floor_level": floor_info["level"] if floor_info else -99,
            "triggers": [],
            "actuators": {role: [] for role in ACTUATOR_ROLES},
        }

    triggers_index: dict[str, dict[str, Any]] = {}
    entity_area_index: dict[str, dict[str, Any]] = {}
    global_actuators: dict[str, list[dict[str, Any]]] = {role: [] for role in GLOBAL_ROLES}
    all_cutoff_switches: list[dict[str, Any]] = []
    unassigned: list[dict[str, Any]] = []
    superseded_manual: list[dict[str, Any]] = []

    for ent in ent_reg.entities.values():
        if ent.disabled_by is not None:
            continue
        if ent.platform in IGNORED_SYSTEM_PLATFORMS:
            continue
        if ent.entity_category is not None:
            continue
        if ent.domain in IGNORED_DOMAINS:
            continue
        if ent.entity_id.startswith(IGNORED_ENTITY_PREFIXES):
            continue
        obj_id = ent.entity_id.split(".", 1)[-1]
        if obj_id.startswith(("dummy_", "sim_", "secure_alarm_panel_")):
            continue

        if ent.platform == "group":
            continue
        state_obj = hass.states.get(ent.entity_id)
        if state_obj and isinstance(state_obj.attributes.get("entity_id"), (list, tuple)):
            continue
        name = (
            (state_obj.attributes.get("friendly_name") if state_obj else None)
            or ent.name
            or ent.original_name
            or ent.entity_id
        )
        device_class = (
            (state_obj.attributes.get("device_class") if state_obj else None)
            or ent.device_class
            or ent.original_device_class
        )
        cur_state = state_obj.state if state_obj else "unknown"

        kind, role = _classify_entity(ent.entity_id, ent.domain, name, device_class)
        if not kind or not role:
            continue

        # 1. Home Assistant Registry ALWAYS has priority over manual fallback
        registry_area_id = ent.area_id
        if not registry_area_id and ent.device_id:
            dev = dev_reg.async_get(ent.device_id)
            if dev:
                registry_area_id = dev.area_id
        if registry_area_id == "system":
            continue

        manual_assigned = False
        if registry_area_id and registry_area_id in areas_map:
            area_id = registry_area_id
            if ent.entity_id in manual_map:
                superseded_manual.append(
                    {
                        "entity_id": ent.entity_id,
                        "previous_area_id": manual_map[ent.entity_id],
                        "new_area_id": registry_area_id,
                        "new_area_name": areas_map[registry_area_id]["name"],
                    }
                )
        elif (manual_target := manual_map.get(ent.entity_id)) and manual_target in areas_map:
            # 2. Fallback only when HA registry has no valid area_id
            area_id = manual_target
            manual_assigned = True
        else:
            area_id = None

        if not area_id or area_id not in areas_map:
            unassigned.append(
                {
                    "entity_id": ent.entity_id,
                    "name": name,
                    "domain": ent.domain,
                    "kind": kind,
                    "role": role,
                    "device_class": device_class,
                    "state": cur_state,
                    "area_id": None,
                    "area_name": None,
                    "manual_assigned": False,
                }
            )
            continue

        area_info = areas_map[area_id]
        item = {
            "entity_id": ent.entity_id,
            "name": name,
            "domain": ent.domain,
            "kind": kind,
            "role": role,
            "device_class": device_class,
            "cover_subtype": (
                "awning"
                if ent.domain == "cover" and (
                    device_class == "awning"
                    or "markise" in ent.entity_id.lower()
                    or "awning" in ent.entity_id.lower()
                    or "markise" in (name or "").lower()
                    or "awning" in (name or "").lower()
                )
                else ("blind" if ent.domain == "cover" and device_class in ("blind", "shade") else ("shutter" if ent.domain == "cover" and role == "cover_shutter" else None))
            ),
            "state": cur_state,
            "area_id": area_id,
            "area_name": area_info["name"],
            "manual_assigned": manual_assigned,
        }

        entity_area_index[ent.entity_id] = item
        if kind == "trigger":
            area_info["triggers"].append(item)
            triggers_index[ent.entity_id] = item
        else:
            area_info["actuators"][role].append(item)
            if role in global_actuators:
                global_actuators[role].append(item)
            if role == "switch_cutoff":
                all_cutoff_switches.append(item)

    sorted_areas = sorted(
        areas_map.values(),
        key=lambda a: (-a["floor_level"], a["name"].lower()),
    )
    for a in sorted_areas:
        a["triggers"].sort(key=lambda x: x["entity_id"])
        for role in ACTUATOR_ROLES:
            a["actuators"][role].sort(key=lambda x: x["entity_id"])
    for role in GLOBAL_ROLES:
        global_actuators[role].sort(key=lambda x: x["entity_id"])
    all_cutoff_switches.sort(key=lambda x: x["entity_id"])
    unassigned.sort(key=lambda x: x["entity_id"])

    return {
        "areas": sorted_areas,
        "areas_by_id": areas_map,
        "triggers": triggers_index,
        "entities": entity_area_index,
        "global_actuators": global_actuators,
        "all_cutoff_switches": all_cutoff_switches,
        "unassigned": unassigned,
        "superseded_manual": superseded_manual,
    }


def _resolve_notify_channel_label(
    service: str, name: str, platform: str | None = None
) -> str:
    low_svc = (service or "").lower()
    low_name = (name or "").lower()
    low_plat = (platform or "").lower()
    if low_plat == "telegram_bot" or "telegram" in low_plat or "telegram" in low_svc:
        return "Telegram"
    if low_plat == "mobile_app" or low_svc.startswith("notify.mobile_app_"):
        return "Companion App"
    if (
        low_plat in ("smtp", "mail", "email")
        or any(k in low_svc or k in low_name for k in ("smtp", "mail", "email", "e-mail"))
    ):
        return "E-Mail"
    return "Benachrichtigung"


def discover_notify_services(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Return ONLY real registered notify.* entities and legacy services."""
    ent_reg = er.async_get(hass)
    found: dict[str, dict[str, Any]] = {}

    # 1. Modern notify.* entities (e.g. notify.telegram_alarm in HA 2026+)
    for eid in hass.states.async_entity_ids("notify"):
        st = hass.states.get(eid)
        fname = (st.attributes.get("friendly_name") if st else None) or eid
        reg_ent = ent_reg.async_get(eid)
        platform = reg_ent.platform if reg_ent else None
        ch_label = _resolve_notify_channel_label(eid, fname, platform)
        if ch_label == "Companion App" and fname.lower().startswith("mobile app "):
            fname = fname[11:].strip()
        found[eid] = {
            "service": eid,
            "name": fname,
            "source": "entity",
            "channel_label": ch_label,
            "supports_critical": ch_label in ("Companion App", "Telegram", "E-Mail"),
        }

    # 2. Legacy notify.<service> services (skip generic meta-services)
    meta = {"notify", "send_message", "persistent_notification"}
    notify_svcs = hass.services.async_services().get("notify", {}) or {}
    for svc_name in notify_svcs:
        if svc_name in meta:
            continue
        full = f"notify.{svc_name}"
        if full not in found:
            disp_name = svc_name.replace("_", " ").title()
            ch_label = _resolve_notify_channel_label(full, disp_name, None)
            if ch_label == "Companion App" and disp_name.lower().startswith("mobile app "):
                disp_name = disp_name[11:].strip()
            found[full] = {
                "service": full,
                "name": disp_name,
                "source": "service",
                "channel_label": ch_label,
                "supports_critical": ch_label in ("Companion App", "Telegram", "E-Mail"),
            }

    # Deduplicate Companion App entries per device (prefer source="service" notify.mobile_app_*)
    # and E-Mail entries per account (prefer modern source="entity" from smtp config entry)
    deduped: list[dict[str, Any]] = []
    mobile_groups: dict[str, list[dict[str, Any]]] = {}
    email_entries: list[dict[str, Any]] = []
    for entry in found.values():
        entry.setdefault("aliases", [])
        if entry["channel_label"] == "Companion App":
            raw = entry["service"].split(".", 1)[-1]
            if raw.startswith("mobile_app_"):
                raw = raw[len("mobile_app_"):]
            key = re.sub(r"[^a-z0-9]", "", raw.lower())
            mobile_groups.setdefault(key, []).append(entry)
        elif entry["channel_label"] == "E-Mail":
            email_entries.append(entry)
        else:
            deduped.append(entry)

    for items in mobile_groups.values():
        # Prefer legacy service (notify.mobile_app_*) for full title/message/data push support
        items.sort(key=lambda x: (0 if x["source"] == "service" else 1, x["service"]))
        winner = items[0]
        winner["aliases"] = [x["service"] for x in items[1:]]
        deduped.append(winner)

    # Deduplicate E-Mail: if a legacy service (e.g. notify.email_alarm) matches a modern
    # entity (e.g. notify.email_alarm_example), keep the entity and alias the service.
    email_entities = [e for e in email_entries if e["source"] == "entity"]
    email_services = [e for e in email_entries if e["source"] == "service"]
    matched_services: set[str] = set()
    for ent in email_entities:
        ent_obj = ent["service"].split(".", 1)[-1].lower()
        ent_norm = re.sub(r"[^a-z0-9]", "", ent_obj)
        aliases: list[str] = []
        for svc in email_services:
            if svc["service"] in matched_services:
                continue
            svc_obj = svc["service"].split(".", 1)[-1].lower()
            svc_norm = re.sub(r"[^a-z0-9]", "", svc_obj)
            if ent_obj == svc_obj or ent_obj.startswith(svc_obj + "_") or ent_norm == svc_norm:
                aliases.append(svc["service"])
                matched_services.add(svc["service"])
        ent["aliases"] = aliases
        deduped.append(ent)
    for svc in email_services:
        if svc["service"] not in matched_services:
            deduped.append(svc)

    return sorted(deduped, key=lambda x: (x["channel_label"], x["service"]))
