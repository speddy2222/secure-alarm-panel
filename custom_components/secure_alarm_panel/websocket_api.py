"""WebSocket API for the Secure Alarm Panel custom frontend panel."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN
from .engine import SecureAlarmPanelEngine


def _get_engine(hass: HomeAssistant) -> SecureAlarmPanelEngine | None:
    entries = hass.data.get(DOMAIN, {})
    return next(iter(entries.values()), None)


def async_register_ws_commands(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_get_state)
    websocket_api.async_register_command(hass, ws_set_profile_action)
    websocket_api.async_register_command(hass, ws_set_area_override)
    websocket_api.async_register_command(hass, ws_set_global_setting)
    websocket_api.async_register_command(hass, ws_set_manual_area)
    websocket_api.async_register_command(hass, ws_set_switch_excluded)
    websocket_api.async_register_command(hass, ws_set_excluded_light)
    websocket_api.async_register_command(hass, ws_set_message_template)
    websocket_api.async_register_command(hass, ws_set_notify_service)
    websocket_api.async_register_command(hass, ws_set_notify_service_critical)
    websocket_api.async_register_command(hass, ws_set_media_player_enabled)
    websocket_api.async_register_command(hass, ws_set_all_media_players_enabled)
    websocket_api.async_register_command(hass, ws_set_tts_away_settings)
    websocket_api.async_register_command(hass, ws_set_notification_hazard_enabled)
    websocket_api.async_register_command(hass, ws_set_tts_away_rule)
    websocket_api.async_register_command(hass, ws_set_tts_volume)
    websocket_api.async_register_command(hass, ws_set_tts_engine)
    websocket_api.async_register_command(hass, ws_test_notify)
    websocket_api.async_register_command(hass, ws_reset)
    websocket_api.async_register_command(hass, ws_rediscover)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/get_state"})
@callback
def ws_get_state(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_profile_action",
        vol.Required("hazard"): str,
        vol.Required("key"): str,
        vol.Required("value"): vol.Any(bool, str),
    }
)
@websocket_api.async_response
async def ws_set_profile_action(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    ok = await engine.async_update_profile(msg["hazard"], msg["key"], msg["value"])
    if not ok:
        connection.send_error(msg["id"], "invalid_update", "Invalid profile key or value")
        return
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_area_override",
        vol.Required("area_id"): str,
        vol.Required("hazard"): str,
        vol.Required("key"): str,
        vol.Required("value"): vol.Any(None, bool, str),
    }
)
@websocket_api.async_response
async def ws_set_area_override(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    ok = await engine.async_set_area_override(
        msg["area_id"], msg["hazard"], msg["key"], msg["value"]
    )
    if not ok:
        connection.send_error(msg["id"], "invalid_override", "Invalid area override")
        return
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_global_setting",
        vol.Required("key"): str,
        vol.Required("value"): bool,
    }
)
@websocket_api.async_response
async def ws_set_global_setting(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    ok = await engine.async_set_global_setting(msg["key"], msg["value"])
    if not ok:
        connection.send_error(msg["id"], "invalid_setting", "Invalid global setting")
        return
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_manual_area",
        vol.Required("entity_id"): str,
        vol.Required("area_id"): vol.Any(None, str),
    }
)
@websocket_api.async_response
async def ws_set_manual_area(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    ok = await engine.async_set_manual_area(msg["entity_id"], msg["area_id"])
    if not ok:
        connection.send_error(msg["id"], "invalid_assignment", "Invalid entity_id or area_id")
        return
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_switch_excluded",
        vol.Required("entity_id"): str,
        vol.Required("excluded"): bool,
    }
)
@websocket_api.async_response
async def ws_set_switch_excluded(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    ok = await engine.async_set_switch_excluded(msg["entity_id"], msg["excluded"])
    if not ok:
        connection.send_error(msg["id"], "invalid_switch", "Only switch.* entities can be excluded")
        return
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/reset"})
@websocket_api.async_response
async def ws_reset(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    res = await engine.async_reset_alarm()
    connection.send_result(msg["id"], {"reset_result": res, "state": engine.get_panel_state()})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/rediscover"})
@websocket_api.async_response
async def ws_rediscover(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    await engine.async_rediscover()
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_message_template",
        vol.Required("hazard"): str,
        vol.Required("template"): vol.Any(None, str),
    }
)
@websocket_api.async_response
async def ws_set_message_template(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    ok = await engine.async_set_message_template(msg["hazard"], msg["template"])
    if not ok:
        connection.send_error(msg["id"], "invalid_template", "Invalid hazard key")
        return
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_notify_service",
        vol.Required("service"): str,
        vol.Required("enabled"): bool,
    }
)
@websocket_api.async_response
async def ws_set_notify_service(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    ok = await engine.async_set_notify_service(msg["service"], msg["enabled"])
    if not ok:
        connection.send_error(msg["id"], "invalid_service", "Invalid notify.* service")
        return
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_media_player_enabled",
        vol.Required("entity_id"): str,
        vol.Required("enabled"): bool,
    }
)
@websocket_api.async_response
async def ws_set_media_player_enabled(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    ok = await engine.async_set_media_player_enabled(msg["entity_id"], msg["enabled"])
    if not ok:
        connection.send_error(msg["id"], "invalid_media_player", "Invalid media_player.* entity_id")
        return
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_tts_away_settings",
        vol.Optional("tts_only_when_home"): bool,
        vol.Optional("tts_lock_check_entity"): vol.Any(None, str),
        vol.Optional("tts_vacation_entity"): vol.Any(None, str),
        vol.Optional("tts_person_entities"): [str],
        vol.Optional("tts_away_hazards"): [str],
    }
)
@websocket_api.async_response
async def ws_set_tts_away_settings(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    kwargs = {}
    if "tts_only_when_home" in msg:
        kwargs["tts_only_when_home"] = msg["tts_only_when_home"]
    if "tts_lock_check_entity" in msg:
        kwargs["tts_lock_check_entity"] = msg["tts_lock_check_entity"]
    if "tts_vacation_entity" in msg:
        kwargs["tts_vacation_entity"] = msg["tts_vacation_entity"]
    if "tts_person_entities" in msg:
        kwargs["tts_person_entities"] = msg["tts_person_entities"]
    if "tts_away_hazards" in msg:
        kwargs["tts_away_hazards"] = msg["tts_away_hazards"]
    await engine.async_set_tts_away_settings(**kwargs)
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_notification_hazard_enabled",
        vol.Required("hazard"): str,
        vol.Required("enabled"): bool,
    }
)
@websocket_api.async_response
async def ws_set_notification_hazard_enabled(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    ok = await engine.async_set_notification_hazard_enabled(msg["hazard"], msg["enabled"])
    if not ok:
        connection.send_error(msg["id"], "invalid_hazard", "Invalid hazard key")
        return
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_tts_away_rule",
        vol.Required("hazard"): str,
        vol.Optional("enabled"): bool,
        vol.Optional("always_muted"): bool,
        vol.Optional("vacation_entity"): vol.Any(None, str),
        vol.Optional("person_entities"): [str],
        vol.Optional("lock_entity"): vol.Any(None, str),
    }
)
@websocket_api.async_response
async def ws_set_tts_away_rule(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    kwargs = {}
    for k in ("enabled", "always_muted", "vacation_entity", "person_entities", "lock_entity"):
        if k in msg:
            kwargs[k] = msg[k]
    ok = await engine.async_set_tts_away_rule(msg["hazard"], **kwargs)
    if not ok:
        connection.send_error(msg["id"], "invalid_rule", "Invalid hazard key")
        return
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_tts_volume",
        vol.Required("entity_id"): str,
        vol.Required("volume"): vol.Coerce(int),
    }
)
@websocket_api.async_response
async def ws_set_tts_volume(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    ok = await engine.async_set_tts_volume(msg["entity_id"], msg["volume"])
    if not ok:
        connection.send_error(msg["id"], "invalid_volume", "Invalid entity_id for TTS volume")
        return
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_excluded_light",
        vol.Required("entity_id"): str,
        vol.Required("excluded"): bool,
    }
)
@websocket_api.async_response
async def ws_set_excluded_light(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    ok = await engine.async_set_excluded_light(msg["entity_id"], msg["excluded"])
    if not ok:
        connection.send_error(msg["id"], "invalid_light", "Only light.* entities can be excluded")
        return
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_tts_engine",
        vol.Required("entity_id"): vol.Any(None, str),
    }
)
@websocket_api.async_response
async def ws_set_tts_engine(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    ok = await engine.async_set_tts_engine(msg["entity_id"])
    if not ok:
        connection.send_error(msg["id"], "invalid_tts_engine", "Invalid tts.* entity_id")
        return
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/test_notify"})
@websocket_api.async_response
async def ws_test_notify(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    res = await engine.async_test_notifications()
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_notify_service_critical",
        vol.Required("service"): str,
        vol.Required("critical"): bool,
    }
)
@websocket_api.async_response
async def ws_set_notify_service_critical(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    ok = await engine.async_set_notify_service_critical(msg["service"], msg["critical"])
    if not ok:
        connection.send_error(msg["id"], "invalid_service", "Invalid notify.* service")
        return
    connection.send_result(msg["id"], engine.get_panel_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_all_media_players_enabled",
        vol.Required("enabled"): bool,
    }
)
@websocket_api.async_response
async def ws_set_all_media_players_enabled(hass: HomeAssistant, connection, msg) -> None:
    engine = _get_engine(hass)
    if not engine:
        connection.send_error(msg["id"], "not_loaded", "Secure Alarm Panel not loaded")
        return
    await engine.async_set_all_media_players_enabled(msg["enabled"])
    connection.send_result(msg["id"], engine.get_panel_state())
