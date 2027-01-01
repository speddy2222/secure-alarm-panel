# Secure Alarm Panel (v0.6.3)

Lokale Home-Assistant-Custom-Integration mit eigenem Frontend-Panel für ein universelles Gefahrenmelder-System (**Rauch, Hitze, CO, Gas und Wasser**).

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=speddy2222&repository=secure-alarm-panel&category=integration)

> **Wichtiger Haftungsausschluss:** Secure Alarm Panel ist ein privates Smart-Home-Projekt zur Unterstützung und Automatisierung und **kein Ersatz für zertifizierte Brand-, Gas-, CO- oder Einbruchmeldeanlagen** sowie keine sicherheitskritische Schutzeinrichtung. Die Nutzung erfolgt auf eigene Verantwortung.

## Funktionen im Überblick

- **Auto-Discovery über `area_id`:** Erkennt Melder (`smoke`, `heat`, `carbon_monoxide`, `gas`, `moisture`) und Raum-Aktoren (Warnlicht, Rollläden/Markisen/Jalousien inkl. Markisen-Invertierung, Dachfenster, Garagentor, abschaltbare Verbraucher, Lüfter/Abluft, Klima, Schlösser, Sirene, Hauptwasserventil, Medien/Sprachassistenten, Roboter) automatisch aus der Home-Assistant-Registry.
- **Globale Gefahrenprofile & Raum-Overrides:** Konfigurierbare Aktionen je Gefahrenart (inkl. 3-Wege-Schloss, 3-Wege-Lüfter und 2-Wege-Klima) sowie farbcodierte Tab-Overrides pro Raum (`Grün` = Global, `Rot` = eigener Override aktiv).
- **Snapshot & Restore:** Sichert den Zustand betroffener Aktoren vor dem ersten Alarm (ohne Überschreiben bei Doppelalarm) und stellt ihn bei `Entwarnung & Reset` exakt wieder her.
- **Ausschlusslisten:** Schützt einzelne Schalter (*Nie abschalten*) und Lampen (*Nie einschalten*) dauerhaft vor automatischen Schaltungen.
- **Multi-Channel-Benachrichtigungen & TTS:** Unterstützt real in HA eingerichtete `notify.*`-Dienste (z. B. Telegram, Companion App, E-Mail) mit `Kritisch`-Option, Test-Button mit Fingerprint, individuellen Lautstärken, Abwesenheits-Stummschaltung und bearbeitbaren Textvorlagen.
- **Startup-Recovery, Timeouts & Heartbeat:**
  - Automatische Neustart-Wiederaufnahme nach `EVENT_HOMEASSISTANT_STARTED` (Alarm aktiv → Aktoren neu durchsetzen; Alarm beendet → Snapshot wiederherstellen).
  - Per-Aktor-Timeouts (`5.0 s`) verhindern Blockaden einzelner hängender Geräte.
  - Diagnostischer Heartbeat-Sensor (`sensor.secure_alarm_panel_heartbeat`, 30-Sekunden-Takt) für externe Watchdogs.

## Die 6 Tabs im Panel

1. **Räume & Rollen** – Etagen-gruppierte Übersicht aller Räume mit Auslöser-Status, Aktoren, lokaler Zuordnung für Geräte ohne Raum und kompakten Gefahrenart-Tab-Overrides.
2. **Ausschlüsse** – Zweispaltige, dauerhaft geöffnete Verwaltung für *Ausschlussliste: Nie abschalten* und *Ausschlussliste: Nie einschalten* mit Grün/Orange-Statuslogik und Zähler-Badge im Tab.
3. **Gefahren-Profile** – Globale Standardaktionen und Sicherheitshinweise für Rauch, Hitze, CO, Gas und Wasser.
4. **Benachrichtigungen** – Verwaltung real registrierter `notify.*`-Kanäle (Block A), Sprachassistenten/TTS inkl. Lautstärke & Abwesenheits-Stummschaltung (Block B) sowie Nachrichtentext-Vorlagen (Block C).
5. **Log** – Visuelle Ablauf-Kette des letzten Alarms und chronologisches Ereignisprotokoll.
6. **Geräte-Übersicht** – Kompakte, schreibgeschützte Bestandsliste aller erkannten Geräte inkl. `entity_id`.

## Screenshots

### Räume & Rollen
<img width="1652" height="913" alt="secure 1" src="https://github.com/user-attachments/assets/13c5a882-2457-4e7c-95ee-c3822c31a530" />

### Ausschlüsse
<img width="1646" height="909" alt="secure 2" src="https://github.com/user-attachments/assets/3b93894c-24d7-445e-86a1-7e32b2c15926" />

### Gefahren-Profile
<img width="1647" height="914" alt="secure 3" src="https://github.com/user-attachments/assets/baffe321-3443-42a1-bef9-c14181c7f0f1" />



## Installation

### Über Home Assistant Marketplace / HACS (empfohlen)
1. Öffne in Home Assistant den **Marketplace** *(in älteren Versionen: HACS)*.
2. Füge dieses Repository als benutzerdefiniertes Repository (*Custom repository*) hinzu:
   `https://github.com/speddy2222/secure-alarm-panel`
3. Wähle als Kategorie **Integration**.
4. Installiere **Secure Alarm Panel** und starte Home Assistant neu.


### Manuell

1. Den Ordner `custom_components/secure_alarm_panel/` in dein Home-Assistant-Verzeichnis `/config/custom_components/` kopieren.
2. Home Assistant neu starten.
3. Unter **Einstellungen → Geräte & Dienste → Integration hinzufügen** *Secure Alarm Panel* hinzufügen.

## Hinweise & Voraussetzungen

- **Voraussetzungen:** Home Assistant `2024.1.0` oder neuer (getestet unter `2026.12`).
- **Entitäten:** `sensor.secure_alarm_panel_status`, `sensor.secure_alarm_panel_snapshot_status`, `sensor.secure_alarm_panel_heartbeat`, `button.secure_alarm_panel_entwarnung_reset`.
- **Services:** `secure_alarm_panel.reset`, `secure_alarm_panel.rediscover`.
- **Versionen & Änderungen:** Siehe [GitHub Releases](https://github.com/speddy2222/secure-alarm-panel/releases).
## Lizenz

Veröffentlicht unter der [MIT License](LICENSE).
