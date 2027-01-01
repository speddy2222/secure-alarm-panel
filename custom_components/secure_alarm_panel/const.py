"""Constants for the Secure Alarm Panel custom integration."""

from __future__ import annotations

DOMAIN = "secure_alarm_panel"
VERSION = "0.6.3"
PLATFORMS = ["sensor", "button"]

PANEL_URL = f"/secure_alarm_panel_static/secure-alarm-panel.js?v={VERSION}"
PANEL_STATIC_PATH = "/secure_alarm_panel_static/secure-alarm-panel.js"
PANEL_FRONTEND_PATH = "secure-alarm-panel"
PANEL_TITLE = "Secure Alarm Panel"
PANEL_ICON = "mdi:shield-alert"

CONF_TELEGRAM_ENABLED = "telegram_enabled"
CONF_TELEGRAM_TARGET = "telegram_target"
CONF_SIREN_ENABLED = "siren_enabled"
CONF_GLOBAL_LOCK_ENABLED = "global_lock_enabled"
CONF_GLOBAL_ROBOT_ENABLED = "global_robot_enabled"
CONF_WATER_VALVE_ENABLED = "water_valve_enabled"
CONF_GAS_GLOBAL_CUTOFF = "gas_global_cutoff"

DEFAULT_TELEGRAM_ENABLED = False
DEFAULT_TELEGRAM_TARGET = ""
DEFAULT_SIREN_ENABLED = True
DEFAULT_GLOBAL_LOCK_ENABLED = True
DEFAULT_GLOBAL_ROBOT_ENABLED = True
DEFAULT_WATER_VALVE_ENABLED = True
DEFAULT_GAS_GLOBAL_CUTOFF = False  # Opt-in: switch_cutoff house-wide on Gas alarm

IGNORED_DOMAINS = {"input_boolean", "input_number", "input_select", "input_text", "input_datetime"}
IGNORED_ENTITY_PREFIXES = ("sensor.secure_alarm_panel_", "button.secure_alarm_panel_")
IGNORED_SYSTEM_PLATFORMS = {
    DOMAIN,
    "ha_mcp_tools",
    "telegram_bot",
    "hassio",
    "supervisor",
    "backup",
    "homeassistant",
    "system_health",
    "cloud",
    "sun",
    "analytics",
    "persistent_notification",
    "group",
}

TRIGGER_DEVICE_CLASSES = ("smoke", "heat", "carbon_monoxide", "gas", "moisture")
COVER_ROLES = ("cover_shutter", "cover_window", "cover_garage")

HAZARD_LABELS = {
    "smoke": "Rauch",
    "heat": "Hitze",
    "carbon_monoxide": "CO",
    "gas": "Gas",
    "moisture": "Wasser",
}

ROLE_LABELS = {
    "smoke": "Rauchmelder",
    "heat": "Hitzemelder",
    "carbon_monoxide": "CO-Melder",
    "gas": "Gasmelder",
    "moisture": "Wassermelder",
    "light": "Warn-/Fluchtlicht",
    "cover_shutter": "Rollläden, Markisen und Jalousien",
    "cover_window": "Dachfenster / Fenster",
    "cover_garage": "Garagentor",
    "switch_cutoff": "Abschalten (Wallbox / Plug)",
    "fan_vent": "Lüften / Abluft",
    "climate": "Klima / Lüftung",
    "lock_unlock": "Schloss / Fluchtweg",
    "siren_external": "Externe Sirene",
    "water_valve": "Hauptwasserventil (global)",
    "media_mute_off": "Medien / Sprachassistent",
    "robot_dock": "Roboter zur Basis",
}

ACTUATOR_ROLES = (
    "light",
    "cover_shutter",
    "cover_window",
    "cover_garage",
    "switch_cutoff",
    "fan_vent",
    "climate",
    "lock_unlock",
    "siren_external",
    "water_valve",
    "media_mute_off",
    "robot_dock",
)

GLOBAL_ROLES = ("lock_unlock", "siren_external", "robot_dock", "water_valve")

DEFAULT_PROFILES = {
    "smoke": {
        "label": "Rauch",
        "light": True,
        "switch_cutoff": True,
        "cover_shutter": "open",
        "cover_window": "close",
        "cover_garage": "none",
        "fan_vent": "off",
        "climate": "off",
        "lock_unlock": "unlock",
        "siren_external": True,
        "water_valve": False,
        "media_mute_off": True,
        "robot_dock": True,
        "cover_hint": "Rollläden öffnen (Fluchtweg). Dachfenster: Schließen (Kamineffekt verhindern).",
        "cover_hint_level": "info",
        "fan_hint": "Empfehlung: Bei Rauch abschalten (Kamineffekt / Rauchverschleppung vermeiden).",
        "fan_hint_level": "recommendation",
    },
    "heat": {
        "label": "Hitze",
        "light": True,
        "switch_cutoff": True,
        "cover_shutter": "open",
        "cover_window": "close",
        "cover_garage": "none",
        "fan_vent": "off",
        "climate": "off",
        "lock_unlock": "unlock",
        "siren_external": True,
        "water_valve": False,
        "media_mute_off": True,
        "robot_dock": True,
        "cover_hint": "Rollläden öffnen (Fluchtweg). Dachfenster: Schließen (Kamineffekt verhindern).",
        "cover_hint_level": "info",
        "fan_hint": "Empfehlung: Bei Hitze abschalten (Kamineffekt vermeiden).",
        "fan_hint_level": "recommendation",
    },
    "carbon_monoxide": {
        "label": "CO",
        "light": True,
        "switch_cutoff": False,
        "cover_shutter": "open",
        "cover_window": "open",
        "cover_garage": "none",
        "fan_vent": "on",
        "climate": "off",
        "lock_unlock": "unlock",
        "siren_external": True,
        "water_valve": False,
        "media_mute_off": False,
        "robot_dock": False,
        "cover_hint": "Empfehlung: Rollläden & Dachfenster öffnen, um schnell zu belüften. Garagentor optional per Override.",
        "cover_hint_level": "recommendation",
        "fan_hint": "Empfehlung: Bei CO einschalten, um schnell zu belüften.",
        "fan_hint_level": "recommendation",
    },
    "gas": {
        "label": "Gas",
        "light": False,
        "switch_cutoff": True,
        "cover_shutter": "none",
        "cover_window": "none",
        "cover_garage": "none",
        "fan_vent": "none",
        "climate": "off",
        "lock_unlock": "unlock",
        "siren_external": True,
        "water_valve": False,
        "media_mute_off": True,
        "robot_dock": False,
        "cover_hint": "Bei Gas kann ein elektrischer Antrieb (Rollladen, Fenster, Garagentor) eine Zündquelle sein.",
        "cover_hint_level": "warning",
        "fan_hint": "Bei Gas keinen Lüfter automatisch starten (mögliche Zündquelle).",
        "fan_hint_level": "warning",
        "media_hint": "Bei Gas-Alarm Soundanlagen/Soundbar stummschalten (keine Zündquelle).",
        "media_hint_level": "warning",
    },
    "moisture": {
        "label": "Wasser",
        "light": False,
        "switch_cutoff": True,
        "cover_shutter": "none",
        "cover_window": "none",
        "cover_garage": "none",
        "fan_vent": "none",
        "climate": "none",
        "lock_unlock": "none",
        "siren_external": False,
        "water_valve": True,
        "media_mute_off": False,
        "robot_dock": False,
        "cover_hint": "Bei Wasseralarm keine automatische Rollladen-, Fenster- oder Torbewegung nötig.",
        "cover_hint_level": "info",
        "fan_hint": "Bei Wasser keine automatische Lüftersteuerung nötig.",
        "fan_hint_level": "info",
    },
}


DEFAULT_MESSAGE_TEMPLATES = {
    "smoke": "Achtung, Achtung! Es wurde im Zimmer {area_name} Rauch erkannt. Bitte gehe sofort raus.",
    "heat": "Achtung, Achtung! Im Zimmer {area_name} wurde extreme Hitze erkannt. Bitte verlasse den Bereich sofort.",
    "carbon_monoxide": "Achtung, Achtung! Im Zimmer {area_name} wurde Kohlenmonoxid erkannt. Bitte sofort ins Freie gehen.",
    "gas": "Achtung, Achtung! Im Zimmer {area_name} wurde Gas erkannt. Keine Schalter betätigen und sofort rausgehen.",
    "moisture": "Achtung! Im Zimmer {area_name} wurde Wasser erkannt. Bitte den Bereich prüfen.",
}

MESSAGE_TEMPLATE_PLACEHOLDERS = ("{area_name}", "{trigger_name}", "{time}", "{overrides}")

STORAGE_KEY = f"{DOMAIN}.state"
STORAGE_VERSION = 1
MAX_EVENT_LOG = 80
SERVICE_CALL_TIMEOUT = 5.0
STARTUP_RECOVERY_DELAY = 8.0
HEARTBEAT_INTERVAL_SECONDS = 30

SIGNAL_STATE_UPDATED = f"{DOMAIN}_state_updated"
SIGNAL_HEARTBEAT_UPDATED = f"{DOMAIN}_heartbeat_updated"
EVENT_PANEL_UPDATED = f"{DOMAIN}_updated"
