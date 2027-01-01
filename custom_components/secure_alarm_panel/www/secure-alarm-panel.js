class SecureAlarmPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._data = null;
    const validTabs = ["rooms", "exclusions", "profiles", "notifications", "log", "devices"];
    let savedTab = "rooms";
    try {
      const candidate = window.sessionStorage.getItem("sap_active_tab");
      if (candidate && validTabs.includes(candidate)) savedTab = candidate;
    } catch (_) {
      savedTab = "rooms";
    }
    this._activeTab = savedTab;
    this._rendered = false;
    this._unsubEvents = null;
    this._tplFeedback = {};
    this._roomOvTab = {};
    this._roomOvOpen = {};
    this._notifyTestFeedback = null;
    this._notifyTestBusy = false;
    this._refreshState = "idle";
    this._refreshTimer = null;
    this._narrow = false;
    this._onResize = () => {
      const haMenu = this.shadowRoot && this.shadowRoot.getElementById("ha-menu-btn");
      const narrowNow = Boolean(this._narrow || window.innerWidth <= 870);
      if (haMenu) {
        haMenu.narrow = narrowNow;
        haMenu.classList.toggle("menu-hidden", !narrowNow);
      }
      const fbMenu = this.shadowRoot && this.shadowRoot.getElementById("btn-toggle-menu");
      if (fbMenu) {
        fbMenu.classList.toggle("menu-visible", narrowNow);
      }
    };
  }

  connectedCallback() {
    window.addEventListener("resize", this._onResize);
  }

  set narrow(val) {
    const next = Boolean(val);
    if (this._narrow !== next) {
      this._narrow = next;
      if (this._data) this._onResize();
    }
  }

  set hass(hass) {
    this._hass = hass;
    const haMenu = this.shadowRoot && this.shadowRoot.getElementById("ha-menu-btn");
    if (haMenu) haMenu.hass = hass;
    if (!this._rendered) {
      this._rendered = true;
      this._load();
      this._subscribeLive();
    }
  }

  disconnectedCallback() {
    window.removeEventListener("resize", this._onResize);
    if (this._refreshTimer) {
      clearTimeout(this._refreshTimer);
      this._refreshTimer = null;
    }
    if (this._unsubEvents) {
      this._unsubEvents();
      this._unsubEvents = null;
    }
  }

  async _subscribeLive() {
    if (!this._hass || !this._hass.connection || this._unsubEvents) return;
    try {
      this._unsubEvents = await this._hass.connection.subscribeEvents(
        () => this._load(),
        "secure_alarm_panel_updated"
      );
    } catch (err) {
      console.warn("Secure Alarm Panel live subscription failed:", err);
    }
  }

  async _load() {
    if (!this._hass) return;
    try {
      this._data = await this._hass.callWS({ type: "secure_alarm_panel/get_state" });
      this._render();
    } catch (err) {
      this.shadowRoot.innerHTML = `<div style="padding:24px;color:var(--error-color,#db4437)">Fehler beim Laden: ${err.message || err}</div>`;
    }
  }

  async _manualRefresh() {
    if (!this._hass || this._refreshState === "loading") return;
    if (this._refreshTimer) {
      clearTimeout(this._refreshTimer);
      this._refreshTimer = null;
    }
    this._refreshState = "loading";
    this._render();
    await this._load();
    this._refreshState = "done";
    this._render();
    this._refreshTimer = setTimeout(() => {
      this._refreshState = "idle";
      this._refreshTimer = null;
      this._render();
    }, 2500);
  }

  _fmtDateTimeShort(ts) {
    if (!ts) return "—";
    const m = String(ts).match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/);
    if (!m) return String(ts).slice(0, 16);
    return `${m[3]}.${m[2]}.${m[1]} ${m[4]}:${m[5]}`;
  }

  _fmtStateDe(state) {
    const map = {
      locked: "verriegelt",
      unlocked: "entriegelt",
      off: "aus",
      on: "an",
      docked: "in Station",
      open: "offen",
      closed: "geschlossen",
      opening: "öffnet",
      closing: "schließt",
      unavailable: "nicht verfügbar",
      unknown: "unbekannt",
      idle: "bereit",
      cleaning: "reinigt",
      returning: "fährt zur Station",
    };
    return map[state] ?? state;
  }

  async _reset() {
    if (!this._hass) return;
    const res = await this._hass.callWS({ type: "secure_alarm_panel/reset" });
    this._data = res.state;
    this._render();
  }

  async _rediscover() {
    if (!this._hass) return;
    this._data = await this._hass.callWS({ type: "secure_alarm_panel/rediscover" });
    this._render();
  }

  async _setProfile(hazard, key, value) {
    if (!this._hass) return;
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_profile_action",
      hazard,
      key,
      value,
    });
    this._render();
  }

  async _setAreaOverride(areaId, hazard, key, value) {
    if (!this._hass) return;
    let parsed = value === "__default__" ? null : value;
    if (key === "switch_cutoff" && parsed !== null) {
      parsed = parsed === "true";
    }
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_area_override",
      area_id: areaId,
      hazard,
      key,
      value: parsed,
    });
    this._render();
  }

  async _setGlobal(key, value) {
    if (!this._hass) return;
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_global_setting",
      key,
      value,
    });
    this._render();
  }

  async _setManualArea(entityId, areaId) {
    if (!this._hass) return;
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_manual_area",
      entity_id: entityId,
      area_id: areaId || null,
    });
    this._render();
  }

  async _setSwitchExcluded(entityId, excluded) {
    if (!this._hass) return;
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_switch_excluded",
      entity_id: entityId,
      excluded: Boolean(excluded),
    });
    this._render();
  }

  _escHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async _setMessageTemplate(hazard, template) {
    if (!this._hass) return;
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_message_template",
      hazard,
      template,
    });
    this._tplFeedback[hazard] = template === null ? "Standard wiederhergestellt" : "Gespeichert";
    this._render();
    setTimeout(() => {
      delete this._tplFeedback[hazard];
      if (this._activeTab === "notifications") this._render();
    }, 2500);
  }

  async _setNotifyService(service, enabled) {
    if (!this._hass) return;
    this._notifyTestFeedback = null;
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_notify_service",
      service,
      enabled: Boolean(enabled),
    });
    this._render();
  }

  async _setNotifyServiceCritical(service, critical) {
    if (!this._hass) return;
    this._notifyTestFeedback = null;
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_notify_service_critical",
      service,
      critical: Boolean(critical),
    });
    this._render();
  }

  async _testNotify() {
    if (!this._hass || this._notifyTestBusy) return;
    this._notifyTestBusy = true;
    this._notifyTestFeedback = null;
    this._render();
    try {
      const res = await this._hass.callWS({ type: "secure_alarm_panel/test_notify" });
      if (res && res.state) this._data = res.state;
      if (res && res.total === 0) {
        this._notifyTestFeedback = { ok: false, text: "Keine aktiven Kanäle (Test-Pause oder alle aus)." };
      } else if (res && res.ok) {
        this._notifyTestFeedback = { ok: true, text: `Gesendet an ${res.sent}/${res.total}` };
      } else if (res) {
        this._notifyTestFeedback = { ok: false, text: `Fehler: ${res.sent}/${res.total} gesendet (${res.failed} fehlgeschlagen)` };
      }
    } catch (err) {
      this._notifyTestFeedback = { ok: false, text: `Fehler: ${err.message || err}` };
    } finally {
      this._notifyTestBusy = false;
      this._render();
    }
  }

  async _setMediaPlayerEnabled(entityId, enabled) {
    if (!this._hass) return;
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_media_player_enabled",
      entity_id: entityId,
      enabled: Boolean(enabled),
    });
    this._render();
  }

  async _setAllMediaPlayersEnabled(enabled) {
    if (!this._hass) return;
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_all_media_players_enabled",
      enabled: Boolean(enabled),
    });
    this._render();
  }

  async _setTtsAwaySettings(patch) {
    if (!this._hass) return;
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_tts_away_settings",
      ...patch,
    });
    this._render();
  }

  async _setNotificationHazardEnabled(hazard, enabled) {
    if (!this._hass) return;
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_notification_hazard_enabled",
      hazard,
      enabled: Boolean(enabled),
    });
    this._render();
  }

  async _setTtsAwayRule(hazard, patch) {
    if (!this._hass) return;
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_tts_away_rule",
      hazard,
      ...patch,
    });
    this._render();
  }

  async _setTtsVolume(entityId, volume) {
    if (!this._hass) return;
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_tts_volume",
      entity_id: entityId,
      volume: Number(volume),
    });
    this._render();
  }

  async _setTtsEngine(entityId) {
    if (!this._hass) return;
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_tts_engine",
      entity_id: entityId || null,
    });
    this._render();
  }

  _renderNotificationsHtml(d) {
    const tpls = d.message_templates || {};
    const defs = d.default_message_templates || {};
    const hazards = ["smoke", "heat", "carbon_monoxide", "gas", "moisture"];
    const labels = {
      smoke: "Rauch",
      heat: "Hitze",
      carbon_monoxide: "CO",
      gas: "Gas",
      moisture: "Wasser",
    };

    // Block A: Real notify.* services
    const notifyList = d.notify_services || [];
    const testValid = Boolean(d.notify_test_valid);
    const lastTestAt = d.last_notify_test_at || null;
    const lastTestOk = Boolean(d.last_notify_test_ok);
    const testSubText = this._notifyTestFeedback
      ? this._notifyTestFeedback.text
      : testValid
      ? `✓ Zuletzt erfolgreich getestet (${this._fmtTime(lastTestAt)})`
      : lastTestAt
      ? lastTestOk
        ? "Test ausstehend / geändert"
        : `Letzter Test fehlgeschlagen (${this._fmtTime(lastTestAt)})`
      : "Test ausstehend";
    const blockA = `
      <div class="card" style="margin-bottom:14px">
        <div class="card-head">
          <strong>Block A · Benachrichtigungskanäle (nur real eingerichtete <code>notify.*</code>)</strong>
          <span class="sub">${notifyList.filter((x) => x.enabled).length} von ${notifyList.length} aktiv</span>
        </div>
        ${!d.settings.telegram_enabled ? `<div class="hint hint-warn" style="margin-top:0;margin-bottom:10px"><strong>Test-Pause aktiv:</strong> <code>telegram_enabled=false</code> — in Home Assistant werden derzeit keine Telegram-Nachrichten versendet.</div>` : ""}
        ${
          notifyList.length
            ? `<div class="ov-list">
                ${notifyList
                  .map((n) => {
                    const chLabel = n.channel_label || "Benachrichtigung";
                    let dispName = String(n.name || n.service);
                    if (chLabel === "Companion App" && dispName.toLowerCase().startsWith("mobile app ")) {
                      dispName = dispName.slice(11).trim();
                    }
                    return `
                  <div class="toggle-row ${n.enabled ? "toggle-on" : ""}" style="cursor:default">
                    <div class="notify-info">
                      <span class="ch-label">${this._escHtml(chLabel)}</span>
                      <span class="ch-sep">|</span>
                      <div class="ch-main">
                        <strong>${this._escHtml(dispName)}</strong>
                        <span class="sub"><code>${this._escHtml(n.service)}</code> · ${n.source === "entity" ? "Entity" : "Service"}${(n.aliases || []).length ? ` · <span title="Zusammengeführter Alias: ${this._escHtml(n.aliases.join(", "))}">Alias gebündelt</span>` : ""}</span>
                      </div>
                    </div>
                    <div class="notify-toggles">
                      <label class="toggle-right" style="cursor:pointer">
                        <span class="sub">${n.enabled ? "Aktiv" : "Aus"}</span>
                        <input type="checkbox" data-notify-service="${this._escHtml(n.service)}" ${n.enabled ? "checked" : ""}/>
                      </label>
                      ${
                        n.supports_critical
                          ? `<label class="toggle-right crit-toggle ${n.critical ? "crit-on" : ""}" title="Höchste Priorität (iOS: durchbricht Stumm/Fokus; Telegram: mit Ton &amp; [KRITISCH]-Hinweis)">
                              <span class="sub">Kritisch</span>
                              <input type="checkbox" data-notify-critical="${this._escHtml(n.service)}" ${n.critical ? "checked" : ""}/>
                            </label>`
                          : ""
                      }
                    </div>
                  </div>`;
                  })
                  .join("")}
              </div>`
            : `<div class="muted">Keine registrierten notify.*-Dienste gefunden.</div>`
        }
        <div class="notify-test-divider">
          <div class="toggle-row ${testValid ? "toggle-on" : ""}" style="cursor:default">
            <div>
              <strong>Testbenachrichtigung:</strong> „Secure Alarm Panel – alles funktioniert!“
              <span class="sub" style="${testValid ? "color:#66bb6a;opacity:1;font-weight:600" : this._notifyTestFeedback && !this._notifyTestFeedback.ok ? "color:#ef5350;opacity:1;font-weight:600" : ""}">${this._escHtml(testSubText)}</span>
            </div>
            <span class="toggle-right">
              <button class="btn-sec btn-xs" id="btn-test-notify" ${this._notifyTestBusy ? "disabled" : ""}>${this._notifyTestBusy ? "⏳ Sendet…" : "🔔 Testen"}</button>
            </span>
          </div>
        </div>
      </div>`;

    // Block B: Sprachassistenten / TTS + Abwesenheits-Stummschaltung (eine gemeinsame Karte)
    const mediaList = d.media_players || [];
    const disabledCount = mediaList.filter((m) => !m.enabled).length;

    // Block C: 2-Bereiche-Konzept für TTS-Stummschaltung (dauerhaft & bei Abwesenheit)
    const ttsOnlyHome = Boolean(d.settings.tts_only_when_home);
    const rules = d.settings.tts_away_rules || {};
    const lockList = d.lock_entities || [];
    const vacationList = d.vacation_entities || [];
    const personList = d.person_entities || [];

    const totalRuleCount = hazards.length;
    let alwaysMutedCount = 0;
    let awayActiveCount = 0;
    for (const hz of hazards) {
      const r = rules[hz] || {};
      const isAlways = Boolean(r.always_muted);
      const hasCond = Boolean(
        r.vacation_entity || (r.person_entities || []).length > 0 || r.lock_entity
      );
      if (isAlways) {
        alwaysMutedCount++;
      } else if (hasCond) {
        awayActiveCount++;
      }
    }
    const hasActiveSilenceRule = alwaysMutedCount > 0 || awayActiveCount > 0;
    const isAwayExpanded = ttsOnlyHome || hasActiveSilenceRule;
    const awayHasMuted = hasActiveSilenceRule;
    let awayStatusText = "Funktion aus";
    if (alwaysMutedCount > 0 && awayActiveCount > 0) {
      awayStatusText = `${alwaysMutedCount} immer stumm · ${awayActiveCount} bei Abwesenheit`;
    } else if (alwaysMutedCount > 0) {
      awayStatusText = `${alwaysMutedCount} von ${totalRuleCount} immer stumm`;
    } else if (awayActiveCount > 0) {
      awayStatusText = `${awayActiveCount} von ${totalRuleCount} bei Abwesenheit stumm`;
    } else if (ttsOnlyHome) {
      awayStatusText = "Aktiv (keine stumm)";
    }

    const hazardGroupsHtml = hazards
      .map((hz) => {
        const rule = rules[hz] || {
          enabled: false,
          always_muted: false,
          vacation_entity: null,
          person_entities: [],
          lock_entity: null,
        };
        const isAlways = Boolean(rule.always_muted);
        const cardCls = isAlways ? "always-card always-muted" : "always-card always-on";
        const badgeText = isAlways ? "Immer stumm" : "Ansage aktiv";
        const subText = isAlways
          ? "Keine Sprachansage, nur Push/E-Mail"
          : "Lautsprecher aktiv bei Alarm";

        const vacEnt = rule.vacation_entity || "";
        const lockEnt = rule.lock_entity || "";
        const personSel = new Set(rule.person_entities || []);
        const condNames = [];
        if (vacEnt) condNames.push("Urlaubsmodus");
        if (personSel.size > 0) condNames.push(`Ortung (${personSel.size})`);
        if (lockEnt) condNames.push("Schloss");
        const hasCond = condNames.length > 0;
        const disAttr = isAlways ? "disabled" : "";
        let groupCls = "tts-hz-group tts-hz-group-on";
        let colCls = "away5-col rule-active";
        let badgeHtml = `<span class="away5-badge away5-badge-warn">Keine Bedingung gewählt (immer Ansage)</span>`;
        let headNoteHtml = "";
        if (isAlways) {
          groupCls = "tts-hz-group tts-hz-group-muted";
          colCls = "away5-col rule-disabled";
          badgeHtml = `<span class="away5-badge away5-badge-disabled">Inaktiv (dauerhaft stumm)</span>`;
          headNoteHtml = `<div class="away5-cond-note">Oben dauerhaft stummgeschaltet.</div>`;
        } else if (hasCond) {
          groupCls = "tts-hz-group tts-hz-group-away";
          colCls = "away5-col rule-muted";
          badgeHtml = `<span class="away5-badge away5-badge-muted">Bei Abwesenheit stumm</span>`;
          headNoteHtml = `<div class="away5-cond-note away5-cond-active">ODER: ${this._escHtml(condNames.join(" · "))}</div>`;
        }
        return `
          <div class="${groupCls}">
            <label class="${cardCls}">
              <div class="always-top">
                <input type="checkbox" data-rule-hz="${hz}" data-rule-always-muted="1" ${isAlways ? "checked" : ""}/>
                <strong class="tts-hz-title">${labels[hz]}</strong>
              </div>
              <span class="always-badge">${badgeText}</span>
              <span class="always-sub">${subText}</span>
            </label>
            <div class="${colCls}">
              <div class="away5-head away5-head-static">
                <strong class="away5-subtitle">Bei Abwesenheit</strong>
                ${badgeHtml}
                ${headNoteHtml}
              </div>

              <div class="away5-sec">
                <div class="away5-lbl">Urlaubsmodus <span class="badge-rec">empfohlen</span></div>
                <select class="away5-sel" data-rule-hz="${hz}" data-rule-vac="1" ${disAttr}>
                  <option value="" ${!vacEnt ? "selected" : ""}>— Keiner —</option>
                  ${vacationList
                    .map(
                      (v) =>
                        `<option value="${this._escHtml(v.entity_id)}" ${vacEnt === v.entity_id ? "selected" : ""}>${this._escHtml(v.name)} (${v.state})</option>`
                    )
                    .join("")}
                </select>
              </div>

              <div class="away5-sec">
                <div class="away5-lbl">Ortung (<code>person.*</code>)</div>
                <div class="away5-persons">
                  ${
                    personList.length
                      ? personList
                          .map(
                            (p) =>
                              `<label class="away5-pchk"><input type="checkbox" data-rule-hz="${hz}" data-rule-person="${this._escHtml(p.entity_id)}" ${personSel.has(p.entity_id) ? "checked" : ""} ${disAttr}/> <span>${this._escHtml(p.name)} (${p.state})</span></label>`
                          )
                          .join("")
                      : `<span class="muted">Keine person.*</span>`
                  }
                </div>
                <div class="away5-note">Gäste/Kinder ohne Handy oder ungenaue Ortung werden nicht erkannt.</div>
              </div>

              <div class="away5-sec">
                <div class="away5-lbl">Schloss (<code>lock.*</code>)</div>
                <select class="away5-sel" data-rule-hz="${hz}" data-rule-lock="1" ${disAttr}>
                  <option value="" ${!lockEnt ? "selected" : ""}>— Kein Schloss —</option>
                  ${lockList
                    .map(
                      (l) =>
                        `<option value="${this._escHtml(l.entity_id)}" ${lockEnt === l.entity_id ? "selected" : ""}>${this._escHtml(l.name)} (${l.state})</option>`
                    )
                    .join("")}
                </select>
                <div class="away5-note">Abgeschlossenes Schloss ≠ niemand zu Hause.</div>
              </div>
            </div>
          </div>`;
      })
      .join("");

    const collapseLockNote = hasActiveSilenceRule
      ? `<div class="crit-note" style="margin-top:0;margin-bottom:10px">Zuklappen gesperrt, solange mindestens eine Gefahr dauerhaft oder bei Abwesenheit stummgeschaltet ist.</div>`
      : "";

    const blockCDetails = isAwayExpanded
      ? `
        <div class="away-details">
          ${collapseLockNote}
          <div class="tts-sec-title">1. Sprachansage dauerhaft deaktivieren (z. B. nur Push / E-Mail) · 2. Bei Abwesenheit stummschalten (mind. 1 Bedingung wählen, ODER-Logik)</div>
          <div class="tts-combo-wrap">
            <div class="tts-combo-grid">${hazardGroupsHtml}</div>
          </div>
          <div class="crit-footer">Push-Benachrichtigungen und E-Mail werden unabhängig von der Sprachansage weiterhin gesendet.</div>
        </div>`
      : `<div class="crit-note" style="margin-top:6px">Deaktiviert — Sprachassistenten alarmieren immer, auch wenn niemand zu Hause ist. Push-Benachrichtigungen bleiben davon unberührt.</div>`;

    const defVol = Number(d.settings.tts_default_volume ?? 70);
    const activeMediaCount = mediaList.length - disabledCount;
    const allMediaOn = mediaList.length > 0 && disabledCount === 0;
    const allMediaOff = mediaList.length === 0 || activeMediaCount === 0;
    const blockB = `
      <div class="card" style="margin-bottom:14px">
        <div class="card-head">
          <strong>Block B · Sprachassistenten / TTS (<code>media_player.*</code>)</strong>
          <span class="sub">${activeMediaCount} aktiv · ${disabledCount} aus / stumm</span>
        </div>
        <div class="media-master-divider">
          <div class="toggle-row ${allMediaOn ? "toggle-on" : ""}" style="cursor:default">
            <div style="min-width:180px;flex:1 1 240px">
              <strong class="media-master-title">Gesamtlautstärke für alle Sprachassistenten:</strong>
            </div>
            <div class="vol-ctrl ${allMediaOff ? "vol-disabled" : ""}">
              <input type="range" min="10" max="100" step="5" value="${defVol}" data-tts-vol="__default__" ${allMediaOff ? "disabled" : ""}/>
              <span class="vol-pct" data-tts-vol-lbl="__default__">${defVol} %</span>
            </div>
            <label class="toggle-right media-toggle-right" style="cursor:pointer" title="Alle Sprachassistenten gleichzeitig aktivieren oder stummschalten">
              <span class="sub">${allMediaOn ? "Aktiv" : allMediaOff ? "Aus / Stumm" : "Teilweise"}</span>
              <input type="checkbox" id="chk-media-master" ${allMediaOn ? "checked" : ""}/>
            </label>
          </div>
        </div>
        ${
          mediaList.length
            ? `<div class="ov-list">
                ${mediaList
                  .map((m) => {
                    const mv = Number(m.volume ?? defVol);
                    return `
                  <div class="toggle-row ${m.enabled ? "toggle-on" : ""}" style="cursor:default">
                    <div style="min-width:180px;flex:1 1 240px">
                      <strong>${this._escHtml(m.name)}</strong>
                      <span class="sub">${this._escHtml(m.area_name || "Ohne Raum")} · <code>${this._escHtml(m.entity_id)}</code> · ${m.state}</span>
                    </div>
                    <div class="vol-ctrl ${m.enabled ? "" : "vol-disabled"}">
                      <input type="range" min="10" max="100" step="5" value="${mv}" data-tts-vol="${this._escHtml(m.entity_id)}" ${m.enabled ? "" : "disabled"}/>
                      <span class="vol-pct" data-tts-vol-lbl="${this._escHtml(m.entity_id)}">${mv} %</span>
                    </div>
                    <label class="toggle-right media-toggle-right" style="cursor:pointer">
                      <span class="sub">${m.enabled ? "Aktiv" : "Aus / Stumm"}</span>
                      <input type="checkbox" data-media-enabled="${this._escHtml(m.entity_id)}" ${m.enabled ? "checked" : ""}/>
                    </label>
                  </div>`;
                  })
                  .join("")}
              </div>`
            : `<div class="muted">Keine media_player-Entitäten erkannt.</div>`
        }

        <div class="block-divider">
          <div class="card-head away-head ${awayHasMuted ? "away-head-muted" : ""}" style="margin-bottom:${isAwayExpanded ? "10px" : "4px"}">
            <label class="away-master-toggle" title="${hasActiveSilenceRule ? "Zuklappen gesperrt, solange eine Stummschaltungs-Regel aktiv ist" : "Stummschaltungs-Bereiche ein-/ausklappen"}">
              <input type="checkbox" id="chk-tts-only-home" data-lock-open="${hasActiveSilenceRule ? "1" : "0"}" ${isAwayExpanded ? "checked" : ""} ${hasActiveSilenceRule ? "disabled" : ""}/>
              <strong>Abwesenheits-Stummschaltung für Sprachassistent</strong>
            </label>
            <span class="sub away-badge ${awayHasMuted ? "away-badge-muted" : ""}">${awayStatusText}</span>
          </div>
          ${blockCDetails}
        </div>
      </div>`;

    // Block C: Nachrichtentexte pro Ereignis (eine geschlossene Karte ohne innere Rahmen)
    const tplItems = hazards
      .map((hz) => {
        const cur = tpls[hz] ?? defs[hz] ?? "";
        const def = defs[hz] ?? "";
        const isCustom = cur !== def;
        const fb = this._tplFeedback[hz] || "";
        return `
          <div class="tpl-item">
            <div class="card-head" style="margin-bottom:6px">
              <div>
                <strong>${labels[hz]} (<code>${hz}</code>)</strong>
                ${isCustom ? `<span class="badge-manual">angepasst</span>` : `<span class="sub">Standard</span>`}
              </div>
              ${fb ? `<span class="sub" style="color:#66bb6a;font-weight:600;opacity:1">✓ ${fb}</span>` : ""}
            </div>
            <textarea class="tpl-area" rows="3" data-tpl-hz="${hz}">${this._escHtml(cur)}</textarea>
            <div class="tpl-actions">
              <button class="btn-xs" data-save-tpl="${hz}">Speichern</button>
              <button class="btn-sec btn-xs" data-reset-tpl="${hz}">Standard wiederherstellen</button>
            </div>
          </div>`;
      })
      .join("");

    const blockC = `
      <div class="card">
        <div class="card-head">
          <strong>Block C · Nachrichtentext pro Ereignis</strong>
          <span class="sub">Vorlagen für Sprachassistenten & Push-/Messenger-Kanäle</span>
        </div>
        <div class="hint hint-info" style="margin-top:0;margin-bottom:14px">
          <strong>Verfügbare Platzhalter:</strong>
          <code>{area_name}</code> (Raumname) ·
          <code>{trigger_name}</code> (Meldername) ·
          <code>{time}</code> (Uhrzeit) ·
          <code>{overrides}</code> (aktive Raum-Overrides)
        </div>
        <div class="tpl-inner-grid">${tplItems}</div>
      </div>`;

    return `${blockA}${blockB}${blockC}`;
  }

  _fmtTime(ts) {
    if (!ts) return "—";
    return ts.replace("T", " ").slice(11, 19);
  }

  _buildTimelineHtml(events) {
    const list = events || [];
    const lastAlarm = list.find((e) => e.kind === "alarm_triggered");
    const lastReset = list.find((e) => e.kind === "reset_entwarnung");
    const lastSnapCreate = list.find((e) => e.kind === "snapshot_created");
    const lastSnapPreserve = list.find((e) => e.kind === "snapshot_preserved");
    const lastTg = list.find((e) => e.kind === "telegram_sent" || e.kind === "telegram_error" || e.kind === "telegram_skipped");

    const execs = lastAlarm?.details?.executed || [];
    const skipped = lastAlarm?.details?.skipped || [];
    const globalExecs = execs.filter((x) => x.includes("[global]") || x.includes("[gas-global]"));
    const roomExecs = execs.filter((x) => !globalExecs.includes(x));

    const snapPreservedNewer =
      lastSnapPreserve && (!lastSnapCreate || lastSnapPreserve.timestamp >= lastSnapCreate.timestamp);

    const steps = [
      {
        title: "Auslöser",
        icon: "🚨",
        cls: lastAlarm ? "step-alarm" : "step-idle",
        detail: lastAlarm ? lastAlarm.message.replace("ALARM ", "") : "Kein Alarm",
        time: lastAlarm ? this._fmtTime(lastAlarm.timestamp) : "—",
      },
      {
        title: "Snapshot",
        icon: "📸",
        cls: snapPreservedNewer ? "step-warn" : lastSnapCreate ? "step-ok" : "step-idle",
        detail: snapPreservedNewer
          ? "Geschützt (nicht überschrieben)"
          : lastSnapCreate
          ? `${(lastSnapCreate.details?.entities || []).length} Entitäten gesichert`
          : "Leer",
        time: snapPreservedNewer
          ? this._fmtTime(lastSnapPreserve.timestamp)
          : lastSnapCreate
          ? this._fmtTime(lastSnapCreate.timestamp)
          : "—",
      },
      {
        title: "Raum-Aktionen",
        icon: "🏠",
        cls: roomExecs.length ? "step-ok" : lastAlarm ? "step-warn" : "step-idle",
        detail: lastAlarm ? `${roomExecs.length} ausgeführt · ${skipped.length} übersprungen` : "Bereit",
        time: lastAlarm ? this._fmtTime(lastAlarm.timestamp) : "—",
      },
      {
        title: "Globale Aktoren",
        icon: "🔓",
        cls: globalExecs.length ? "step-ok" : "step-idle",
        detail: lastAlarm ? `${globalExecs.length} global geschaltet` : "Bereit",
        time: lastAlarm ? this._fmtTime(lastAlarm.timestamp) : "—",
      },
      {
        title: "Telegram",
        icon: "📨",
        cls: lastTg?.kind === "telegram_sent" ? "step-ok" : lastTg?.kind === "telegram_error" ? "step-alarm" : lastTg?.kind === "telegram_skipped" ? "step-warn" : "step-idle",
        detail: lastTg
          ? lastTg.kind === "telegram_sent"
            ? `Gesendet (${lastTg.details?.kind || "ok"})`
            : lastTg.kind === "telegram_skipped"
            ? "Pausiert (aus)"
            : "Fehler"
          : "Wartend",
        time: lastTg ? this._fmtTime(lastTg.timestamp) : "—",
      },
      {
        title: "Entwarnung",
        icon: "✅",
        cls:
          lastReset && (!lastAlarm || lastReset.timestamp >= lastAlarm.timestamp)
            ? (lastReset.details?.still_on_triggers || []).length
              ? "step-warn"
              : "step-ok"
            : "step-idle",
        detail: lastReset
          ? (lastReset.details?.still_on_triggers || []).length
            ? `Reset mit Warnung (${lastReset.details.still_on_triggers.length} aktiv)`
            : `${(lastReset.details?.restored || []).length} wiederhergestellt`
          : "Ausstehend",
        time: lastReset ? this._fmtTime(lastReset.timestamp) : "—",
      },
    ];

    return `
      <div class="card" style="margin-bottom:14px">
        <div class="card-head">
          <strong>Ablauf-Kette (letzter Alarm)</strong>
          <span class="sub">Auslöser → Snapshot → Raum → Global → Telegram → Entwarnung</span>
        </div>
        <div class="timeline">
          ${steps
            .map(
              (s, idx) => `
            <div class="tl-step ${s.cls}">
              <div class="tl-icon">${s.icon}</div>
              <div class="tl-title">${s.title}</div>
              <div class="tl-detail">${s.detail}</div>
              <div class="tl-time">${s.time}</div>
            </div>
            ${idx < steps.length - 1 ? `<div class="tl-arrow">➜</div>` : ""}`
            )
            .join("")}
        </div>
      </div>`;
  }

  _renderUnassignedHtml(d) {
    const unassigned = d.unassigned || [];
    const areas = d.areas || [];

    if (!unassigned.length) {
      return `
        <div class="card compact-ok" style="margin-bottom:14px">
          <strong>Nicht zugeordnet / Ohne Raum</strong>
          <span class="sub" style="color:#66bb6a;opacity:1">✓ Alles zugeordnet (keine offenen Melder oder Aktoren ohne Raum)</span>
        </div>`;
    }

    const unassignedRows = unassigned
      .map(
        (u) => `
        <div class="list-row">
          <div>
            <strong>${u.name}</strong>
            <span class="chip">${u.role}</span>
            <span class="sub"><code>${u.entity_id}</code> · ${u.state}</span>
          </div>
          <select data-manual-entity="${u.entity_id}">
            <option value="">— Ohne Raum —</option>
            ${areas
              .map(
                (a) =>
                  `<option value="${a.area_id}">${a.floor_name ? `${a.floor_name} · ` : ""}${a.name}</option>`
              )
              .join("")}
          </select>
        </div>`
      )
      .join("");

    return `
      <div class="card card-warn" style="margin-bottom:14px">
        <div class="card-head">
          <strong>Nicht zugeordnet / Ohne Raum</strong>
          <span class="sub">${unassigned.length} offen (lokale Zuweisung in Secure Alarm Panel, ohne HA-Registry-Änderung)</span>
        </div>
        ${unassignedRows}
      </div>`;
  }

  async _setLightExcluded(entityId, excluded) {
    if (!this._hass) return;
    this._data = await this._hass.callWS({
      type: "secure_alarm_panel/set_excluded_light",
      entity_id: entityId,
      excluded: Boolean(excluded),
    });
    this._render();
  }

  _renderLightBlocklistHtml(d) {
    const lights = d.all_lights || [];
    const excludedSet = new Set(d.excluded_lights || []);
    const unassignedLights = (d.unassigned || [])
      .filter((u) => u.role === "light")
      .map((u) => ({ ...u, area_name: null, excluded: excludedSet.has(u.entity_id) }));
    const allItems = [...lights, ...unassignedLights];
    const excludedCount = excludedSet.size;
    const isActive = excludedCount >= 1;
    const stateCls = isActive ? "warn" : "ok";
    if (!allItems.length) {
      return `
        <div class="card bl-card bl-card-${stateCls}">
          <div class="bl-head bl-head-${stateCls}">
            <span class="bl-head-left">
              <strong class="bl-title">Ausschlussliste Leuchten: Nie einschalten</strong>
              <span class="bl-badge bl-badge-${stateCls}">${excludedCount} aktiv</span>
            </span>
            <span class="bl-head-right">
              <span class="bl-desc">Keine Lampen (light.*) erkannt.</span>
            </span>
          </div>
          <div class="bl-body"><div class="muted">Keine Lampen (light.*) erkannt.</div></div>
        </div>`;
    }

    const groups = new Map();
    for (const l of allItems) {
      const key = l.area_name || "__unassigned__";
      const label = l.area_name || "Ohne Raum";
      if (!groups.has(key)) groups.set(key, { key, label, items: [] });
      groups.get(key).items.push(l);
    }
    const sortedGroups = Array.from(groups.values()).sort((a, b) => {
      if (a.key === "__unassigned__") return 1;
      if (b.key === "__unassigned__") return -1;
      return a.label.localeCompare(b.label, "de");
    });

    const groupsHtml = sortedGroups
      .map(
        (g) => `
        <div class="bl-group">
          <div class="bl-group-title">${g.label}</div>
          <div class="bl-group-items">
            ${g.items
              .sort((a, b) => a.name.localeCompare(b.name, "de"))
              .map(
                (l) => `
              <label class="bl-item ${l.excluded ? "bl-active" : ""}">
                <input type="checkbox" data-exclude-light="${l.entity_id}" ${l.excluded ? "checked" : ""}/>
                <span class="bl-text">
                  <strong>${l.name}</strong>
                  ${l.excluded ? `<span class="badge-excl">nie einschalten</span>` : ""}
                  <span class="sub" style="margin-left:4px">${l.state}</span>
                </span>
              </label>`
              )
              .join("")}
          </div>
        </div>`
      )
      .join("");

    return `
      <div class="card bl-card bl-card-${stateCls}">
        <div class="bl-head bl-head-${stateCls}">
          <span class="bl-head-left">
            <strong class="bl-title">Ausschlussliste Leuchten: Nie einschalten</strong>
            <span class="bl-badge bl-badge-${stateCls}">${excludedCount} aktiv</span>
          </span>
          <span class="bl-head-right">
            <span class="bl-desc">${excludedCount} von ${allItems.length} Lampen ausgeschlossen (z. B. Deko, Nachtlicht, Aquarium)</span>
          </span>
        </div>
        <div class="bl-body">
          <div class="blocklist-groups">
            ${groupsHtml}
          </div>
        </div>
      </div>`;
  }

  _renderBlocklistHtml(d) {
    const cutoffs = d.all_cutoff_switches || [];
    const excludedSet = new Set(d.excluded_switches || []);
    const unassignedCutoffs = (d.unassigned || [])
      .filter((u) => u.role === "switch_cutoff")
      .map((u) => ({ ...u, area_name: null, excluded: excludedSet.has(u.entity_id) }));
    const allItems = [...cutoffs, ...unassignedCutoffs];
    const excludedCount = excludedSet.size;
    const isActive = excludedCount >= 1;
    const stateCls = isActive ? "warn" : "ok";
    if (!allItems.length) {
      return `
        <div class="card bl-card bl-card-${stateCls}">
          <div class="bl-head bl-head-${stateCls}">
            <span class="bl-head-left">
              <strong class="bl-title">Ausschlussliste Schalter: Nie abschalten</strong>
              <span class="bl-badge bl-badge-${stateCls}">${excludedCount} aktiv</span>
            </span>
            <span class="bl-head-right">
              <span class="bl-desc">Keine switch_cutoff-Schalter erkannt.</span>
            </span>
          </div>
          <div class="bl-body"><div class="muted">Keine switch_cutoff-Schalter erkannt.</div></div>
        </div>`;
    }

    const groups = new Map();
    for (const s of allItems) {
      const key = s.area_name || "__unassigned__";
      const label = s.area_name || "Ohne Raum";
      if (!groups.has(key)) groups.set(key, { key, label, items: [] });
      groups.get(key).items.push(s);
    }
    const sortedGroups = Array.from(groups.values()).sort((a, b) => {
      if (a.key === "__unassigned__") return 1;
      if (b.key === "__unassigned__") return -1;
      return a.label.localeCompare(b.label, "de");
    });

    const groupsHtml = sortedGroups
      .map(
        (g) => `
        <div class="bl-group">
          <div class="bl-group-title">${g.label}</div>
          <div class="bl-group-items">
            ${g.items
              .sort((a, b) => a.name.localeCompare(b.name, "de"))
              .map(
                (s) => `
              <label class="bl-item ${s.excluded ? "bl-active" : ""}">
                <input type="checkbox" data-exclude-switch="${s.entity_id}" ${s.excluded ? "checked" : ""}/>
                <span class="bl-text">
                  <strong>${s.name}</strong>
                  ${s.excluded ? `<span class="badge-excl">nie abschalten</span>` : ""}
                  <span class="sub" style="margin-left:4px">${s.state}</span>
                </span>
              </label>`
              )
              .join("")}
          </div>
        </div>`
      )
      .join("");

    return `
      <div class="card bl-card bl-card-${stateCls}">
        <div class="bl-head bl-head-${stateCls}">
          <span class="bl-head-left">
            <strong class="bl-title">Ausschlussliste Schalter: Nie abschalten</strong>
            <span class="bl-badge bl-badge-${stateCls}">${excludedCount} aktiv</span>
          </span>
          <span class="bl-head-right">
            <span class="bl-desc">${excludedCount} von ${allItems.length} Schaltern geschützt (z. B. Router, Kühlschrank, Server/Proxmox)</span>
          </span>
        </div>
        <div class="bl-body">
          <div class="blocklist-groups">
            ${groupsHtml}
          </div>
        </div>
      </div>`;
  }

  _renderRoomOverridesHtml(a, d, ovAll) {
    const presentRoles = [];
    if ((a.actuators.cover_shutter || []).length) presentRoles.push({ key: "cover_shutter", label: "Rollläden", type: "cover" });
    if ((a.actuators.cover_window || []).length) presentRoles.push({ key: "cover_window", label: "Dachfenster", type: "cover" });
    if ((a.actuators.cover_garage || []).length) presentRoles.push({ key: "cover_garage", label: "Garagentor", type: "cover" });
    if ((a.actuators.switch_cutoff || []).length) presentRoles.push({ key: "switch_cutoff", label: "Abschalten", type: "bool" });
    if ((a.actuators.fan_vent || []).length) presentRoles.push({ key: "fan_vent", label: "Abluft", type: "fan" });
    if ((a.actuators.climate || []).length) presentRoles.push({ key: "climate", label: "Klima", type: "climate" });
    if ((a.actuators.lock_unlock || []).length) presentRoles.push({ key: "lock_unlock", label: "Schloss", type: "lock" });
    if (!presentRoles.length) {
      return `
      <details class="ov-box">
        <summary class="section-label" style="cursor:pointer">Raum-Overrides (pro Gefahrenart)</summary>
        <div class="muted" style="padding:4px 0">Keine übersteuerbaren Raum-Aktoren (Rollladen, Dachfenster, Garagentor, Abschalten, Abluft, Klima, Schloss) in diesem Raum vorhanden.</div>
      </details>`;
    }

    const coverLbl = { none: "Keine Aktion", open: "Öffnen", close: "Schließen" };
    const fanLbl = { none: "Keine Aktion", on: "An", off: "Aus" };
    const climateLbl = { off: "Aus", none: "Keine Aktion" };
    const normClimate = (v) => (v === true ? "off" : v === false ? "none" : v || "none");
    const lockLbl = { unlock: "Aufschließen", lock: "Abschließen", none: "Keine Aktion" };
    const normLock = (v) => (v === true ? "unlock" : v === false ? "none" : v || "none");

    const hazards = ["smoke", "heat", "carbon_monoxide", "gas", "moisture"];
    const hzShort = { smoke: "Rauch", heat: "Hitze", carbon_monoxide: "CO", gas: "Gas", moisture: "Wasser" };
    const areaOv = ovAll[a.area_id] || {};
    const hasAnyOv = Object.keys(areaOv).length > 0;
    const activeHz = hazards.includes(this._roomOvTab[a.area_id]) ? this._roomOvTab[a.area_id] : "smoke";
    const isOpen = Boolean(this._roomOvOpen[a.area_id]);

    const tabBtnsHtml = hazards
      .map((hz) => {
        const hzOv = areaOv[hz] || {};
        const hasHzOv = presentRoles.some((r) => hzOv[r.key] !== undefined && hzOv[r.key] !== null);
        const stateCls = hasHzOv ? "ov-tab-custom" : "ov-tab-global";
        const selCls = hz === activeHz ? "ov-tab-selected" : "";
        return `<button type="button" class="ov-tab ${stateCls} ${selCls}" data-ov-tab-area="${a.area_id}" data-ov-tab-hz="${hz}" title="${hzShort[hz]}: ${hasHzOv ? "Eigene Raum-Überschreibung aktiv" : "Alles Global"}">${hzShort[hz]}${hasHzOv ? `<span class="ov-dot" aria-hidden="true"></span>` : ""}</button>`;
      })
      .join("");

    const prof = d.profiles[activeHz];
    const rowsHtml = presentRoles
      .map((r) => {
        const cur = areaOv[activeHz]?.[r.key];
        const isCustom = cur !== undefined && cur !== null;
        const selCls = isCustom ? "ov-select ov-select-custom" : "ov-select";
        let selectHtml = "";
        if (r.type === "cover") {
          const sv = !isCustom ? "__default__" : cur;
          const defTxt = coverLbl[prof[r.key] || "none"] || "Keine Aktion";
          selectHtml = `
            <select class="${selCls}" data-area="${a.area_id}" data-hz="${activeHz}" data-key="${r.key}">
              <option value="__default__" ${sv === "__default__" ? "selected" : ""}>Global (${defTxt})</option>
              <option value="none" ${sv === "none" ? "selected" : ""}>Keine Aktion</option>
              <option value="open" ${sv === "open" ? "selected" : ""}>Öffnen</option>
              <option value="close" ${sv === "close" ? "selected" : ""}>Schließen</option>
            </select>`;
        } else if (r.type === "fan") {
          const sv = !isCustom ? "__default__" : cur;
          const defTxt = fanLbl[prof[r.key] || "none"] || "Keine Aktion";
          selectHtml = `
            <select class="${selCls}" data-area="${a.area_id}" data-hz="${activeHz}" data-key="${r.key}">
              <option value="__default__" ${sv === "__default__" ? "selected" : ""}>Global (${defTxt})</option>
              <option value="none" ${sv === "none" ? "selected" : ""}>Keine Aktion</option>
              <option value="on" ${sv === "on" ? "selected" : ""}>An</option>
              <option value="off" ${sv === "off" ? "selected" : ""}>Aus</option>
            </select>`;
        } else if (r.type === "climate") {
          const sv = !isCustom ? "__default__" : normClimate(cur);
          const defTxt = climateLbl[normClimate(prof[r.key])] || "Keine Aktion";
          selectHtml = `
            <select class="${selCls}" data-area="${a.area_id}" data-hz="${activeHz}" data-key="${r.key}">
              <option value="__default__" ${sv === "__default__" ? "selected" : ""}>Global (${defTxt})</option>
              <option value="off" ${sv === "off" ? "selected" : ""}>Aus</option>
              <option value="none" ${sv === "none" ? "selected" : ""}>Keine Aktion</option>
            </select>`;
        } else if (r.type === "lock") {
          const sv = !isCustom ? "__default__" : normLock(cur);
          const defTxt = lockLbl[normLock(prof[r.key])] || "Keine Aktion";
          selectHtml = `
            <select class="${selCls}" data-area="${a.area_id}" data-hz="${activeHz}" data-key="${r.key}">
              <option value="__default__" ${sv === "__default__" ? "selected" : ""}>Global (${defTxt})</option>
              <option value="unlock" ${sv === "unlock" ? "selected" : ""}>Aufschließen</option>
              <option value="lock" ${sv === "lock" ? "selected" : ""}>Abschließen</option>
              <option value="none" ${sv === "none" ? "selected" : ""}>Keine Aktion</option>
            </select>`;
        } else {
          const sv = !isCustom ? "__default__" : cur ? "true" : "false";
          selectHtml = `
            <select class="${selCls}" data-area="${a.area_id}" data-hz="${activeHz}" data-key="${r.key}">
              <option value="__default__" ${sv === "__default__" ? "selected" : ""}>Global (${prof[r.key] ? "Aus" : "An"})</option>
              <option value="true" ${sv === "true" ? "selected" : ""}>Aus</option>
              <option value="false" ${sv === "false" ? "selected" : ""}>An</option>
            </select>`;
        }
        return `
          <div class="ov-row">
            <span class="ov-row-label${isCustom ? " ov-row-label-custom" : ""}">${r.label}</span>
            ${selectHtml}
          </div>`;
      })
      .join("");

    return `
      <details class="ov-box" data-ov-area="${a.area_id}" ${isOpen ? "open" : ""}>
        <summary class="section-label" style="cursor:pointer">Raum-Overrides (pro Gefahrenart)${hasAnyOv ? ` <span class="badge-manual">Geändertes Global</span>` : ""}</summary>
        <div class="ov-legend">Grün = Alles Global &nbsp;|&nbsp; Rot = Eigene Raum-Überschreibung aktiv</div>
        <div class="ov-tabs" role="tablist">${tabBtnsHtml}</div>
        <div class="ov-rows">${rowsHtml}</div>
      </details>`;
  }

  _renderRoomCard(a, d, ovAll, roleNames) {
    const isFaultState = (st) => st === "unavailable" || st === "unknown";
    const hasAlarm = a.triggers.some((t) => t.state === "on");
    const faultCount = a.triggers.filter((t) => isFaultState(t.state)).length;
    const hasFault = !hasAlarm && faultCount > 0;
    const hasOk = !hasAlarm && !hasFault && a.triggers.length > 0;
    const cardStatusCls = hasAlarm ? "card-alarm" : hasFault ? "card-warn" : hasOk ? "card-ok" : "";
    const statusBadge = hasAlarm
      ? `<span class="badge-alarm">ALARM</span>`
      : hasFault
      ? `<span class="badge-fault">${faultCount} Fehler</span>`
      : hasOk
      ? `<span class="badge-ok">OK</span>`
      : "";

    const trigHtml = a.triggers.length
      ? a.triggers
          .map(
            (t) =>
              `<span class="chip ${t.state === "on" ? "chip-alarm" : isFaultState(t.state) ? "chip-warn" : "chip-trigger"}" title="${this._escHtml(t.entity_id)} · ${this._escHtml(t.state)}">${t.role}: ${t.name} (${t.state})${t.manual_assigned ? ` <span class="badge-manual" title="Lokal in Secure Alarm Panel zugewiesen (ohne HA-Registry-Änderung)">lokal zugewiesen</span><button class="btn-unassign" data-remove-manual="${t.entity_id}" title="Lokale Raum-Zuweisung lösen">×</button>` : ""}</span>`
          )
          .join("")
      : `<span class="muted">Keine Melder</span>`;

    const actRows = Object.entries(a.actuators)
      .map(([role, items]) => {
        if (!items.length) {
          return `<div class="role-row"><span class="role-label">${roleNames[role] || role}</span><span class="muted">Nicht vorhanden</span></div>`;
        }
        const vals = items
          .map(
            (i) =>
              `<span class="chip ${i.state === "unavailable" ? "chip-warn" : i.excluded ? "chip-excl" : ""}">${i.name} (${i.state})${i.manual_assigned ? ` <span class="badge-manual" title="Lokal in Secure Alarm Panel zugewiesen (ohne HA-Registry-Änderung)">lokal zugewiesen</span><button class="btn-unassign" data-remove-manual="${i.entity_id}" title="Lokale Raum-Zuweisung lösen">×</button>` : ""}${i.excluded ? ` <span class="badge-excl">${i.domain === "light" ? "nie einschalten" : "nie abschalten"}</span>` : ""}</span>`
          )
          .join(" ");
        return `<div class="role-row"><span class="role-label">${roleNames[role] || role}</span><div class="role-vals">${vals}</div></div>`;
      })
      .join("");

    return `
      <div class="card ${cardStatusCls}">
        <div class="card-head">
          <div>
            <strong>${a.name}</strong>
            <span class="sub"><code>${a.area_id}</code></span>
          </div>
          ${statusBadge}
        </div>
        <div class="section-label">Auslöser</div>
        <div class="chip-wrap">${trigHtml}</div>
        <div class="section-label" style="margin-top:10px">Aktoren (Rollen)</div>
        ${actRows}
        ${this._renderRoomOverridesHtml(a, d, ovAll)}
      </div>`;
  }

  _renderDeviceOverviewHtml(d) {
    const shortRoles = {
      smoke: "Rauchmelder",
      heat: "Hitzemelder",
      carbon_monoxide: "CO-Melder",
      gas: "Gasmelder",
      moisture: "Wassermelder",
      light: "Warnlicht",
      cover_shutter: "Rollladen",
      cover_window: "Dachfenster",
      cover_garage: "Garagentor",
      switch_cutoff: "Abschalten",
      fan_vent: "Lüfter",
      climate: "Klima",
      lock_unlock: "Schloss",
      siren_external: "Sirene",
      water_valve: "Wasserventil",
      media_mute_off: "Medien",
      robot_dock: "Roboter",
    };

    const unassigned = d.unassigned || [];
    const unassignedCard = unassigned.length
      ? `
        <div class="card card-warn" style="margin-bottom:14px">
          <div class="card-head">
            <strong>Nicht zugeordnet / Ohne Raum</strong>
            <span class="sub">${unassigned.length} Gerät(e) — Zuweisung im Tab „Räume & Rollen“</span>
          </div>
          <div class="ov-list">
            ${unassigned
              .map(
                (u) => `
              <div class="ov-item">
                <span class="chip ${u.kind === "trigger" ? "chip-trigger" : ""}">${shortRoles[u.role] || u.role}</span>
                <div class="ov-meta">
                  <strong>${u.name}</strong>
                  <span class="ov-eid">${u.entity_id} · ${u.state}</span>
                </div>
              </div>`
              )
              .join("")}
          </div>
        </div>`
      : "";

    const preferredOrder = ["obergeschoss", "erdgeschoss", "keller", "aussen"];
    const groups = new Map();
    for (const a of d.areas || []) {
      const fid = a.floor_id || "other";
      const fname = a.floor_name || "Sonstige";
      if (!groups.has(fid)) {
        groups.set(fid, { floor_id: fid, name: fname, areas: [] });
      }
      groups.get(fid).areas.push(a);
    }
    const floorIcons = { obergeschoss: "🏠", erdgeschoss: "🚪", keller: "🧱", aussen: "🌳" };
    const sortedGroups = Array.from(groups.values()).sort((a, b) => {
      const ia = preferredOrder.indexOf(a.floor_id);
      const ib = preferredOrder.indexOf(b.floor_id);
      return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
    });

    const floorHtml = sortedGroups
      .map((g) => {
        const roomCards = g.areas
          .map((a) => {
            const items = [];
            for (const t of a.triggers || []) items.push({ ...t, isTrig: true });
            for (const list of Object.values(a.actuators || {})) {
              for (const x of list) items.push({ ...x, isTrig: false });
            }
            const body = items.length
              ? items
                  .map(
                    (i) => `
                  <div class="ov-item">
                    <span class="chip ${i.isTrig ? (i.state === "on" ? "chip-alarm" : "chip-trigger") : i.excluded ? "chip-excl" : ""}">${shortRoles[i.role] || i.role}</span>
                    <div class="ov-meta">
                      <span>${i.name}${i.manual_assigned ? ` <span class="badge-manual" title="Lokal in Secure Alarm Panel zugewiesen (ohne HA-Registry-Änderung)">lokal zugewiesen</span>` : ""}${i.excluded ? ` <span class="badge-excl">${i.domain === "light" ? "nie einschalten" : "nie abschalten"}</span>` : ""}</span>
                      <span class="ov-eid">${i.entity_id}</span>
                    </div>
                  </div>`
                  )
                  .join("")
              : `<div class="muted">Keine erkannten Geräte</div>`;
            return `
              <div class="card card-compact">
                <div class="card-head" style="margin-bottom:6px">
                  <strong>${a.name}</strong>
                  <span class="sub">${a.floor_name || "—"} · ${items.length}</span>
                </div>
                <div class="ov-list">${body}</div>
              </div>`;
          })
          .join("");
        return `
          <div class="floor-section">
            <div class="floor-header">
              <span class="floor-title">${floorIcons[g.floor_id] || "📍"} ${g.name}</span>
              <span class="floor-meta">${g.areas.length} Räume</span>
            </div>
            <div class="ov-grid">${roomCards}</div>
          </div>`;
      })
      .join("");

    return `${unassignedCard}${floorHtml}`;
  }

  _renderFloorGroupsHtml(d, ovAll, roleNames) {
    const preferredOrder = ["obergeschoss", "erdgeschoss", "keller", "aussen"];
    const groups = new Map();
    for (const a of d.areas || []) {
      const fid = a.floor_id || "other";
      const fname = a.floor_name || "Sonstige";
      if (!groups.has(fid)) {
        groups.set(fid, { floor_id: fid, name: fname, areas: [] });
      }
      groups.get(fid).areas.push(a);
    }
    const floorIcons = {
      obergeschoss: "🏠",
      erdgeschoss: "🚪",
      keller: "🧱",
      aussen: "🌳",
    };
    const sortedGroups = Array.from(groups.values()).sort((a, b) => {
      const ia = preferredOrder.indexOf(a.floor_id);
      const ib = preferredOrder.indexOf(b.floor_id);
      return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
    });

    return sortedGroups
      .map((g) => {
        const trigCount = g.areas.reduce((sum, x) => sum + x.triggers.length, 0);
        const alarmCount = g.areas.reduce(
          (sum, x) => sum + x.triggers.filter((t) => t.state === "on").length,
          0
        );
        return `
          <div class="floor-section">
            <div class="floor-header ${alarmCount ? "floor-alarm" : ""}">
              <span class="floor-title">${floorIcons[g.floor_id] || "📍"} ${g.name}</span>
              <span class="floor-meta">${g.areas.length} Räume · ${trigCount} Melder${alarmCount ? ` · <strong>${alarmCount} ALARM</strong>` : ""}</span>
            </div>
            <div class="grid">
              ${g.areas.map((a) => this._renderRoomCard(a, d, ovAll, roleNames)).join("")}
            </div>
          </div>`;
      })
      .join("");
  }

  _render() {
    const d = this._data;
    if (!d) return;
    const isAlarm = d.status === "alarm";
    const snap = d.snapshot || {};
    const ovAll = d.area_overrides || {};
    const roleNames = {
      light: "Warnlicht",
      cover_shutter: "Rollläden, Markisen und Jalousien",
      cover_window: "Dachfenster / Fenster",
      cover_garage: "Garagentor",
      switch_cutoff: "Abschalten",
      fan_vent: "Lüften / Abluft",
      climate: "Klima",
      lock_unlock: "Schloss (global)",
      siren_external: "Sirene (global)",
      water_valve: "Wasserventil (global)",
      media_mute_off: "Medien / Sprachassistent",
      robot_dock: "Roboter (global)",
    };

    const globals = d.global_actuators || {};
    const cutoffCount = (d.all_cutoff_switches || []).length;
    const globalCardHtml = `
      <div class="card" style="margin-bottom:14px">
        <div class="card-head">
          <strong>Globale Fluchtweg- & Alarm-Aktoren (raumübergreifend)</strong>
          <span class="sub live-dot">● Live-Update aktiv</span>
        </div>
        <div class="global-grid">
          <label><input type="checkbox" data-global="global_lock_enabled" ${d.settings.global_lock_enabled ? "checked" : ""}/> Fluchtweg-Schlösser:
            ${(globals.lock_unlock || []).map((i) => `<span class="chip">${i.name} (${this._fmtStateDe(i.state)})</span>`).join(" ") || '<span class="muted">keine</span>'}
          </label>
          <label><input type="checkbox" data-global="siren_enabled" ${d.settings.siren_enabled ? "checked" : ""}/> Externe Sirene:
            ${(globals.siren_external || []).map((i) => `<span class="chip">${i.name} (${this._fmtStateDe(i.state)})</span>`).join(" ") || '<span class="muted">keine</span>'}
          </label>
          <label><input type="checkbox" data-global="global_robot_enabled" ${d.settings.global_robot_enabled ? "checked" : ""}/> Roboter zur Basis:
            ${(globals.robot_dock || []).map((i) => `<span class="chip">${i.name} (${this._fmtStateDe(i.state)})</span>`).join(" ") || '<span class="muted">keine</span>'}
          </label>
          <label><input type="checkbox" data-global="water_valve_enabled" ${d.settings.water_valve_enabled !== false ? "checked" : ""}/> Hauptwasserventil (bei Wasseralarm schließen):
            ${(globals.water_valve || []).map((i) => `<span class="chip">${i.name} (${i.state === "on" || i.state === "open" ? "offen" : "zu"})</span>`).join(" ") || '<span class="muted">keins</span>'}
          </label>
          <label><input type="checkbox" data-global="gas_global_cutoff" ${d.settings.gas_global_cutoff ? "checked" : ""}/> <strong>Gas:</strong> Großverbraucher (Wallbox/Plugs) global abschalten <em>(Opt-in, Standard aus · ${cutoffCount} Schalter erkannt)</em></label>
        </div>
      </div>`;

    const profileRows = Object.entries(d.profiles || {})
      .map(([hz, p]) => {
        const hintCls =
          p.cover_hint_level === "warning"
            ? "hint-warn"
            : p.cover_hint_level === "recommendation"
            ? "hint-rec"
            : "hint-info";
        const fanHintCls =
          p.fan_hint_level === "warning"
            ? "hint-warn"
            : p.fan_hint_level === "recommendation"
            ? "hint-rec"
            : "hint-info";
        const mediaHintCls =
          p.media_hint_level === "warning"
            ? "hint-warn"
            : p.media_hint_level === "recommendation"
            ? "hint-rec"
            : "hint-info";
        const fv = p.fan_vent || "none";
        const cv = p.climate === true ? "off" : p.climate === false ? "none" : (p.climate || "none");
        const lv = p.lock_unlock === true ? "unlock" : p.lock_unlock === false ? "none" : (p.lock_unlock || "none");
        return `
          <div class="card">
            <div class="card-head"><strong>${p.label} (<code>${hz}</code>)</strong></div>
            <div class="profile-grid">
              <label class="prof-sel">Rollläden, Markisen und Jalousien:
                <select data-hz="${hz}" data-key="cover_shutter">
                  <option value="none" ${(p.cover_shutter || "none") === "none" ? "selected" : ""}>Nichts tun</option>
                  <option value="open" ${p.cover_shutter === "open" ? "selected" : ""}>Öffnen</option>
                  <option value="close" ${p.cover_shutter === "close" ? "selected" : ""}>Schließen</option>
                </select>
              </label>
              <label class="prof-sel">Dachfenster / Fenster:
                <select data-hz="${hz}" data-key="cover_window">
                  <option value="none" ${(p.cover_window || "none") === "none" ? "selected" : ""}>Nichts tun</option>
                  <option value="open" ${p.cover_window === "open" ? "selected" : ""}>Öffnen</option>
                  <option value="close" ${p.cover_window === "close" ? "selected" : ""}>${hz === "smoke" || hz === "heat" ? "Schließen (Kamineffekt verhindern)" : "Schließen"}</option>
                </select>
              </label>
              <label class="prof-sel">Garagentor:
                <select data-hz="${hz}" data-key="cover_garage">
                  <option value="none" ${(p.cover_garage || "none") === "none" ? "selected" : ""}>Nichts tun</option>
                  <option value="open" ${p.cover_garage === "open" ? "selected" : ""}>Öffnen</option>
                  <option value="close" ${p.cover_garage === "close" ? "selected" : ""}>Schließen</option>
                </select>
              </label>
              <label class="prof-sel">Lüften / Abluft:
                <select data-hz="${hz}" data-key="fan_vent">
                  <option value="none" ${fv === "none" ? "selected" : ""}>Nichts tun</option>
                  <option value="on" ${fv === "on" ? "selected" : ""}>Einschalten (lüften)</option>
                  <option value="off" ${fv === "off" ? "selected" : ""}>Ausschalten (Kamineffekt vermeiden)</option>
                </select>
              </label>
              <label class="prof-sel">Klima / Lüftung:
                <select data-hz="${hz}" data-key="climate">
                  <option value="off" ${cv === "off" ? "selected" : ""}>Ausschalten</option>
                  <option value="none" ${cv === "none" ? "selected" : ""}>Keine Aktion</option>
                </select>
              </label>
              <label class="prof-sel">Fluchtweg / Schloss (global):
                <select data-hz="${hz}" data-key="lock_unlock">
                  <option value="unlock" ${lv === "unlock" ? "selected" : ""}>Aufschließen</option>
                  <option value="lock" ${lv === "lock" ? "selected" : ""}>Abschließen</option>
                  <option value="none" ${lv === "none" ? "selected" : ""}>Keine Aktion</option>
                </select>
              </label>
              <label><input type="checkbox" data-hz="${hz}" data-key="light" ${p.light ? "checked" : ""}/> Warnlicht 100 %</label>
              <label><input type="checkbox" data-hz="${hz}" data-key="switch_cutoff" ${p.switch_cutoff ? "checked" : ""}/> Abschalten (Wallbox/Plugs)</label>
              <label><input type="checkbox" data-hz="${hz}" data-key="siren_external" ${p.siren_external ? "checked" : ""}/> Externe Sirene (global)</label>
              <label><input type="checkbox" data-hz="${hz}" data-key="water_valve" ${p.water_valve ? "checked" : ""}/> Hauptwasserventil schließen (global)</label>
              <label><input type="checkbox" data-hz="${hz}" data-key="media_mute_off" ${p.media_mute_off ? "checked" : ""}/> Medien stumm (TV, Soundanlagen)</label>
              <label><input type="checkbox" data-hz="${hz}" data-key="robot_dock" ${p.robot_dock ? "checked" : ""}/> Roboter zur Basis (global)</label>
            </div>
            <div class="hint ${hintCls}"><strong>Öffnungen:</strong> ${p.cover_hint || ""}</div>
            ${p.fan_hint ? `<div class="hint ${fanHintCls}" style="margin-top:6px"><strong>Lüfter:</strong> ${p.fan_hint}</div>` : ""}
            ${p.media_hint ? `<div class="hint ${mediaHintCls}" style="margin-top:6px"><strong>Medien:</strong> ${p.media_hint}</div>` : ""}
          </div>`;
      })
      .join("");

    const hasNativeMenu = Boolean(customElements.get("ha-menu-button"));
    const isNarrow = Boolean(this._narrow || window.innerWidth <= 870);
    const timelineHtml = this._buildTimelineHtml(d.event_log);
    const logHtml = (d.event_log || [])
      .map(
        (e) =>
          `<div class="log-row"><span class="log-time">${(e.timestamp || "").replace("T", " ").slice(0, 19)}</span><span class="log-kind">${e.kind}</span><span>${e.message}</span></div>`
      )
      .join("");

    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; min-height: 100vh; box-sizing: border-box; margin: 0; padding: 0 0 env(safe-area-inset-bottom, 0px) 0; background: var(--primary-background-color, #111); color: var(--primary-text-color, #eee); font-family: var(--paper-font-body1_-_font-family, sans-serif); }
        .app-toolbar {
          position: sticky;
          top: 0;
          z-index: 10;
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          height: 56px;
          min-height: 56px;
          margin: 0;
          box-sizing: border-box;
          padding: 0 max(12px, env(safe-area-inset-right, 0px)) 0 max(8px, env(safe-area-inset-left, 0px));
          background: var(--app-header-background-color, var(--primary-background-color, #111));
          color: var(--app-header-text-color, var(--primary-text-color, #eee));
          border-bottom: 1px solid var(--divider-color, #333);
        }
        .toolbar-left { display:flex; align-items:center; gap:6px; min-width:0; flex:1 1 auto; }
        .toolbar-title { font-size:20px; font-weight:400; color:var(--app-header-text-color, var(--primary-text-color, #eee)); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; padding-left:4px; }
        .toolbar-ver { flex:0 0 auto; font-size:11px; font-weight:600; opacity:.72; padding:2px 8px; border-radius:99px; border:1px solid var(--divider-color, #444); white-space:nowrap; }
        .wrap { max-width: 1320px; margin: 0 auto; padding: 14px max(20px, env(safe-area-inset-right, 0px)) 20px max(20px, env(safe-area-inset-left, 0px)); }
        .banner { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:12px; padding:18px 22px; border-radius:14px; margin:0 0 14px 0; background: ${isAlarm ? "linear-gradient(135deg,#b71c1c,#d32f2f)" : "var(--card-background-color,#1e1e1e)"}; border:1px solid ${isAlarm ? "#ff5252" : "var(--divider-color,#333)"}; }
        .banner-info { min-width:0; flex:1 1 260px; }
        .banner-title { display:flex; flex-wrap:wrap; align-items:baseline; gap:4px 10px; font-size:28px; font-weight:800; letter-spacing:-0.02em; line-height:1.15; }
        .banner-title .sub { margin-left:0; font-size:12px; font-weight:400; letter-spacing:0; line-height:1.35; }
        ha-menu-button { flex:0 0 auto; color:inherit; --mdc-icon-button-size:40px; }
        .menu-hidden { display:none; }
        .menu-btn { display:none; flex:0 0 auto; width:40px; height:40px; padding:0; border-radius:10px; background:transparent; color:var(--app-header-text-color, var(--primary-text-color,#eee)); font-size:22px; line-height:1; align-items:center; justify-content:center; }
        .menu-btn.menu-visible { display:inline-flex; }
        @media (max-width: 870px) {
          .menu-btn { display:inline-flex; }
          .menu-hidden { display:inline-block; }
          .wrap { padding: 12px max(12px, env(safe-area-inset-right, 0px)) 16px max(12px, env(safe-area-inset-left, 0px)); }
          .banner { padding:14px 16px; }
          .banner-title { font-size:23px; }
        }
        .title { font-size: 22px; font-weight: 700; }
        .sub { font-size: 12px; opacity: .75; margin-left: 6px; }
        .live-dot { color: #66bb6a; font-weight: 600; opacity: 1; }
        .btns { display:flex; gap:10px; flex-wrap:wrap; align-items:stretch; }
        button { cursor:pointer; border:none; border-radius:10px; padding:9px 14px; font-weight:600; background: var(--primary-color,#03a9f4); color:#fff; }
        button.btn-reset { background: ${isAlarm ? "#fff" : "#2e7d32"}; color: ${isAlarm ? "#b71c1c" : "#fff"}; }
        button.btn-sec { background: rgba(128,128,128,.25); color: var(--primary-text-color,#eee); border: 1px solid transparent; transition: background 0.15s ease; }
        button.btn-sec:hover { background: rgba(128,128,128,.35); }
        button.btn-xs { padding:4px 9px; font-size:11px; border-radius:7px; }
        button.hdr-tile {
          display:inline-flex;
          flex-direction:column;
          align-items:center;
          justify-content:center;
          gap:2px;
          min-width:162px;
          height:54px;
          padding:6px 14px;
          box-sizing:border-box;
          border-radius:12px;
          border:1.5px solid #2e7d32;
          background:#2c2c2c; color:#f1f1f1;
          color:#111827;
          font-size:13px;
          font-weight:600;
          line-height:1.2;
          transition: background .15s ease, border-color .15s ease, opacity .15s ease;
        }
        button.hdr-tile:hover:not(:disabled) { background:#343a35; border-color:#16a34a; }
        button.hdr-tile-loading { background:#242629; border-color:#9ca3af; color:#4b5563; cursor:wait; }
        button.hdr-tile-done { background:#1f3324; border-color:#16a34a; color:#166534; }
        button.hdr-tile-alarm { background:#3a1d20; border-color:#ff5252; color:#b71c1c; }
        .tile-line { display:inline-flex; align-items:center; gap:6px; white-space:nowrap; }
        .tile-sub { font-size:10.5px; font-weight:500; opacity:.78; white-space:nowrap; }
        .ad-dot { width:8px; height:8px; border-radius:50%; background:#22c55e; display:inline-block; flex:0 0 auto; }
        .banner-meta { font-size:12.5px; opacity:.82; margin-top:6px; line-height:1.45; }
        @media (max-width: 720px) {
          .btns { width:100%; display:grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap:8px; }
          button.hdr-tile { min-width:0; width:100%; padding:6px 8px; font-size:12px; }
        }
        .tabs {
          display: flex;
          flex-wrap: wrap;
          gap: 10px;
          padding: 6px;
          margin-bottom: 14px;
        }
        .tab {
          display: inline-flex;
          align-items: center;
          justify-content: center;
          gap: 8px;
          cursor: pointer;
          padding: 12px 22px;
          min-height: 46px;
          border-radius: 14px;
          border: 1px solid transparent;
          background: rgba(128,128,128,.25);
          color: var(--primary-text-color,#eee);
          font-size: 0.96rem;
          font-weight: 600;
          box-shadow: none;
          transition: transform 0.15s ease, box-shadow 0.15s ease, background 0.15s ease;
        }
        .tab-ico { font-size: 1rem; line-height: 1; opacity: .92; }
        .tab-badge { font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 99px; white-space: nowrap; line-height: 1.25; }
        .tab-badge-ok { background: #dcfce7; color: #166534; border: 1px solid #86efac; }
        .tab-badge-warn { background: #fef3c7; color: #92400e; border: 1px solid #f59e0b; }
        .tab:hover {
          background: rgba(128,128,128,.35);
          transform: translateY(-1px);
        }
        .tab.active {
          background: linear-gradient(135deg, #0095d9 0%, #006bb3 100%);
          border-color: transparent;
          color: #ffffff;
          box-shadow: 0 8px 20px rgba(0, 122, 194, 0.32);
        }
        .excl-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; align-items: start; }
        @media (max-width: 960px) {
          .excl-grid { grid-template-columns: 1fr; }
        }
        .floor-section { margin-bottom: 18px; }
        .floor-header { display:flex; justify-content:space-between; align-items:center; padding:8px 14px; border-radius:10px; margin-bottom:10px; background: rgba(128,128,128,.12); border-left: 4px solid var(--primary-color,#03a9f4); }
        .floor-header.floor-alarm { border-left-color: #ff5252; background: rgba(211,47,47,.18); }
        .floor-title { font-size: 15px; font-weight: 700; }
        .floor-meta { font-size: 12px; opacity: .8; }
        .grid { display:grid; grid-template-columns: repeat(auto-fill, minmax(385px, 1fr)); gap:12px; }
        .global-grid { display:grid; gap:8px; font-size:13px; }
        .blocklist-groups { display:grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap:10px; font-size:12.5px; }
        .bl-card { padding:0; overflow:hidden; box-sizing:border-box; }
        .bl-card-ok { border-color: rgba(22, 163, 74, .45); }
        .bl-card-warn { border-color: rgba(245, 158, 11, .55); }
        .bl-head { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px 14px; padding:14px 18px; box-sizing:border-box; }
        .bl-head-ok { border-left:5px solid #16a34a; background:#f0fdf4; color:#14532d; }
        .bl-head-warn { border-left:5px solid #f59e0b; background:#fffbeb; color:#78350f; }
        .bl-head-left { display:inline-flex; align-items:center; flex-wrap:wrap; gap:8px; min-width:0; }
        .bl-title { font-size:15px; font-weight:700; line-height:1.25; }
        .bl-badge { font-size:11.5px; font-weight:700; padding:2px 9px; border-radius:99px; white-space:nowrap; }
        .bl-badge-ok { background:#dcfce7; color:#166534; border:1px solid #86efac; }
        .bl-badge-warn { background:#fef3c7; color:#92400e; border:1px solid #f59e0b; }
        .bl-head-right { display:inline-flex; align-items:center; gap:10px; min-width:0; margin-left:auto; }
        .bl-desc { font-size:12px; opacity:.82; line-height:1.3; }
        .bl-body { padding:12px 16px 14px 16px; border-top:1px solid var(--divider-color,#333); box-sizing:border-box; }
        .bl-group { border:1px solid var(--divider-color,#333); border-radius:10px; padding:9px 10px; background:rgba(128,128,128,.05); }
        .bl-group-title { font-size:11.5px; font-weight:700; text-transform:uppercase; letter-spacing:.04em; opacity:.85; margin-bottom:7px; padding-bottom:4px; border-bottom:1px solid rgba(128,128,128,.16); }
        .bl-group-items { display:grid; gap:6px; }
        .bl-text { display:flex; align-items:center; flex-wrap:wrap; gap:4px; }
        .bl-item { display:flex; align-items:center; gap:8px; padding:6px 8px; border-radius:8px; border:1px solid var(--divider-color,#333); background:rgba(128,128,128,.08); cursor:pointer; }
        .bl-item.bl-active { border-color:#ffb300; background:rgba(255,179,0,.15); }
        .card { background: var(--card-background-color,#1e1e1e); border:1px solid var(--divider-color,#333); border-radius:12px; padding:14px; box-sizing:border-box; overflow:hidden; min-width:0; }
        .compact-ok { display:flex; justify-content:space-between; align-items:center; padding:10px 14px; flex-wrap:wrap; gap:8px; }
        .card-master { border: 2px solid #ffb300; }
        .card-ok { border: 1.5px solid rgba(76, 175, 80, .72); background: linear-gradient(180deg, rgba(76, 175, 80, .09) 0%, var(--card-background-color,#1e1e1e) 100%); }
        .card-warn { border: 2px solid #f59e0b; background: linear-gradient(180deg, rgba(245, 158, 11, .11) 0%, var(--card-background-color,#1e1e1e) 100%); }
        .card-alarm { border: 2px solid #ef4444; background: linear-gradient(180deg, rgba(239, 68, 68, .15) 0%, var(--card-background-color,#1e1e1e) 100%); }
        .card-head { display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; gap:8px; flex-wrap:wrap; }
        .badge-master { font-size:10px; font-weight:700; padding:3px 8px; border-radius:99px; background:#ffb300; color:#111; }
        .badge-ok { font-size:10px; font-weight:700; padding:3px 8px; border-radius:99px; background:#2e7d32; color:#fff; }
        .badge-fault { font-size:10px; font-weight:700; padding:3px 8px; border-radius:99px; background:#d97706; color:#fff; }
        .badge-alarm { font-size:10px; font-weight:700; padding:3px 8px; border-radius:99px; background:#d32f2f; color:#fff; }
        .badge-manual { font-size:9.5px; font-weight:600; padding:1px 6px; border-radius:99px; background:rgba(3,169,244,.18); color:var(--primary-text-color,#e0f2fe); border:1px solid rgba(3,169,244,.55); margin-left:4px; vertical-align:middle; }
        .btn-unassign { cursor:pointer; border:none; border-radius:99px; padding:0 5px; margin-left:3px; font-size:11px; line-height:1.3; font-weight:700; background:rgba(128,128,128,.25); color:var(--primary-text-color,#eee); vertical-align:middle; }
        .btn-unassign:hover { background:#d32f2f; color:#fff; }
        .badge-excl { font-size:9.5px; font-weight:700; padding:1px 6px; border-radius:99px; background:#ffb300; color:#111; margin-left:4px; vertical-align:middle; }
        .list-row { display:flex; justify-content:space-between; align-items:center; gap:10px; padding:7px 0; border-top:1px solid rgba(128,128,128,.15); font-size:12.5px; flex-wrap:wrap; }
        .section-label { font-size:11px; text-transform:uppercase; opacity:.7; margin-bottom:6px; letter-spacing:.05em; }
        .chip-wrap { display:flex; flex-wrap:wrap; gap:6px; }
        .chip { font-size:12px; padding:3px 8px; border-radius:8px; background:rgba(128,128,128,.18); }
        .chip-trigger { background:rgba(3,169,244,.18); }
        .chip-alarm { background:#d32f2f; color:#fff; font-weight:700; }
        .chip-warn { background:#fef3c7; color:#92400e; border:1px solid #f59e0b; font-weight:600; }
        .chip-excl { border:1px solid rgba(255,179,0,.7); background:rgba(255,179,0,.14); }
        .role-row { display:flex; justify-content:space-between; align-items:flex-start; gap:8px; padding:4px 0; border-top:1px solid rgba(128,128,128,.12); font-size:12.5px; }
        .role-label { opacity:.8; min-width:145px; }
        .role-vals { display:flex; flex-wrap:wrap; gap:4px; justify-content:flex-end; }
        .ov-box { margin-top:10px; padding-top:8px; border-top:1px dashed rgba(128,128,128,.25); box-sizing:border-box; min-width:0; }
        .ov-legend { font-size:10.5px; opacity:.72; margin:4px 0 8px 0; line-height:1.3; }
        .ov-tabs { display:flex; flex-wrap:wrap; gap:5px; margin-bottom:8px; }
        .ov-tab { display:inline-flex; align-items:center; justify-content:center; gap:5px; flex:1 1 0; min-width:54px; padding:5px 8px; border-radius:8px; font-size:11.5px; font-weight:600; line-height:1.2; cursor:pointer; box-sizing:border-box; transition:box-shadow .12s ease, transform .12s ease, border-color .12s ease; }
        .ov-tab-global { background:#f0fdf4; border:1px solid #86efac; color:#166534; }
        .ov-tab-custom { background:#fef2f2; border:1px solid #fca5a5; color:#991b1b; }
        .ov-tab-selected.ov-tab-global { border:2px solid #16a34a; box-shadow:0 2px 6px rgba(22,163,74,.22); }
        .ov-tab-selected.ov-tab-custom { border:2px solid #dc2626; box-shadow:0 2px 6px rgba(220,38,38,.22); }
        .ov-dot { width:6px; height:6px; border-radius:50%; background:#dc2626; display:inline-block; flex:0 0 auto; }
        .ov-rows { display:grid; gap:6px; min-width:0; }
        .ov-row { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:6px 10px; padding:4px 6px; border-radius:7px; background:rgba(128,128,128,.06); box-sizing:border-box; min-width:0; }
        .ov-row-label { font-size:12px; opacity:.9; min-width:90px; }
        .ov-row-label-custom { font-weight:700; color:#dc2626; opacity:1; }
        .ov-select { max-width:100%; min-width:155px; flex:0 1 auto; box-sizing:border-box; }
        .ov-select-custom { border:1.5px solid #ef4444; background:rgba(239,68,68,.09); }
        .ov-table { width:100%; border-collapse:collapse; margin-top:6px; font-size:11.5px; }
        .ov-table th, .ov-table td { padding:4px; text-align:left; border-top:1px solid rgba(128,128,128,.12); }
        .ov-hz { font-weight:600; opacity:.85; }
        .prof-sel { display:flex; justify-content:space-between; align-items:center; gap:8px; }
        .muted { opacity:.5; font-size:12px; font-style:italic; }
        .ov-grid { display:grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap:10px; }
        .card-compact { padding:11px 12px; }
        .ov-list { display:grid; gap:6px; }
        .ov-item { display:flex; align-items:flex-start; gap:7px; font-size:12px; }
        .ov-meta { display:flex; flex-direction:column; min-width:0; line-height:1.25; }
        .ov-eid { font-family:ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size:10.5px; opacity:.62; word-break:break-all; }
        .away-master-toggle { display:inline-flex; align-items:center; gap:8px; cursor:pointer; font-size:14px; }
        .away-head { border-radius:8px; padding:6px 10px; box-sizing:border-box; border:1px solid transparent; transition:background .15s ease, border-color .15s ease; }
        .away-head-muted { background:#fffbeb; border-color:#f59e0b; border-left:4px solid #f59e0b; color:#78350f; }
        .away-badge { font-weight:600; }
        .away-badge-muted { background:#fef3c7; color:#92400e; border:1px solid #f59e0b; padding:2px 9px; border-radius:99px; opacity:1; }
        .away-details { margin-top:6px; padding-top:10px; border-top:1px solid rgba(128,128,128,.16); }
        .away5-wrap { overflow-x:auto; padding-bottom:2px; }
        .tts-combo-wrap { width:100%; max-width:100%; box-sizing:border-box; overflow-x:auto; padding-bottom:2px; }
        .tts-combo-grid { display:grid; grid-template-columns: repeat(5, minmax(210px, 1fr)); gap:10px; align-items:stretch; width:100%; box-sizing:border-box; }
        .tts-hz-group { display:flex; flex-direction:column; gap:10px; padding:10px; border-radius:12px; border:1px solid rgba(128,128,128,.28); border-top:4px solid rgba(128,128,128,.35); background:rgba(128,128,128,.04); box-sizing:border-box; min-width:0; max-width:100%; margin:0; position:static; }
        .tts-hz-group-on { border-top-color:#16a34a; }
        .tts-hz-group-muted { border-top-color:#f59e0b; }
        .tts-hz-group-away { border-top-color:#dc2626; }
        .tts-hz-group > * { min-width:0; max-width:100%; box-sizing:border-box; margin:0; position:static; }
        .tts-hz-group .always-card { flex:0 0 auto; width:100%; height:auto; }
        .tts-hz-group .away5-col { flex:1 0 auto; width:100%; height:auto; }
        .tts-hz-title { font-size:1.25rem; font-weight:700; line-height:1.2; overflow-wrap:anywhere; word-break:break-word; }
        .away5-subtitle { font-size:0.92rem; font-weight:600; opacity:.88; line-height:1.25; overflow-wrap:anywhere; }
        @media (max-width: 768px) {
          .tts-combo-wrap { overflow-x:visible; }
          .tts-combo-grid { grid-template-columns: 1fr; gap:22px; }
          .tts-hz-group { padding:12px; gap:12px; width:100%; }
          .tts-hz-group .away5-col { flex:0 0 auto; }
        }
        .away5-grid { display:grid; grid-template-columns: repeat(5, minmax(195px, 1fr)); gap:8px; align-items:stretch; }
        .away5-col { display:flex; flex-direction:column; gap:10px; padding:10px; border-radius:10px; border:1px solid rgba(128,128,128,.22); background:rgba(128,128,128,.04); min-width:0; max-width:100%; box-sizing:border-box; position:static; transition: background .15s ease, border-color .15s ease, opacity .15s ease; }
        .away5-col.rule-active { background:#f0fdf4; border-color:#86efac; color:#0f172a; }
        .away5-col.rule-active .away5-sub { color:#166534; font-weight:600; opacity:1; }
        .away5-col.rule-muted { background:#fef2f2; border-color:#fca5a5; color:#0f172a; }
        .away5-col.rule-muted .away5-sub { color:#991b1b; font-weight:600; opacity:1; }
        .away5-col.rule-disabled { background:#f1f5f9; border-color:#cbd5e1; color:#475569; opacity:.62; pointer-events:none; }
        .away5-col.rule-active .away5-head, .away5-col.rule-muted .away5-head, .away5-col.rule-disabled .away5-head { border-bottom-color: rgba(15,23,42,.12); }
        .away5-head { display:flex; align-items:flex-start; gap:7px; cursor:pointer; padding-bottom:8px; border-bottom:1px solid rgba(128,128,128,.16); font-size:13px; line-height:1.25; min-width:0; max-width:100%; box-sizing:border-box; position:static; }
        .away5-head-static { flex-direction:column; cursor:default; gap:6px; }
        .away5-badge { display:inline-block; font-size:10.5px; font-weight:700; padding:2px 8px; border-radius:99px; line-height:1.3; max-width:100%; box-sizing:border-box; white-space:normal; overflow-wrap:anywhere; word-break:break-word; }
        .away5-badge-warn { background:#fef3c7; color:#92400e; border:1px solid #f59e0b; }
        .away5-badge-muted { background:#fee2e2; color:#991b1b; border:1px solid #fca5a5; }
        .away5-badge-disabled { background:#e2e8f0; color:#475569; border:1px solid #cbd5e1; }
        .away5-cond-note { font-size:10.5px; opacity:.82; line-height:1.3; min-width:0; overflow-wrap:anywhere; word-break:break-word; }
        .away5-cond-active { color:#991b1b; font-weight:600; opacity:1; }
        .tts-sec-title { font-size:12.5px; font-weight:700; margin:2px 0 8px 0; line-height:1.35; overflow-wrap:anywhere; }
        .always5-grid { display:grid; grid-template-columns: repeat(5, minmax(175px, 1fr)); gap:8px; align-items:stretch; }
        .always-card { display:flex; flex-direction:column; gap:6px; padding:10px 11px; border-radius:10px; border:1px solid transparent; cursor:pointer; box-sizing:border-box; min-width:0; max-width:100%; margin:0; position:static; transition:background .15s ease, border-color .15s ease; }
        .always-on { background:#f0fdf4; border-color:#86efac; color:#14532d; }
        .always-muted { background:#fffbeb; border-color:#f59e0b; color:#78350f; }
        .always-top { display:flex; align-items:center; gap:8px; font-size:13px; min-width:0; max-width:100%; }
        .always-top input[type="checkbox"] { flex:0 0 auto; width:17px; height:17px; margin:0; }
        .always-badge { display:inline-block; align-self:flex-start; font-size:10.5px; font-weight:700; padding:2px 8px; border-radius:99px; line-height:1.3; max-width:100%; box-sizing:border-box; white-space:normal; overflow-wrap:anywhere; }
        .always-on .always-badge { background:#dcfce7; color:#166534; border:1px solid #86efac; }
        .always-muted .always-badge { background:#fef3c7; color:#92400e; border:1px solid #f59e0b; }
        .always-sub { font-size:10.5px; opacity:.82; line-height:1.3; min-width:0; overflow-wrap:anywhere; word-break:break-word; }
        .away5-sub { font-size:11px; opacity:.75; font-weight:400; overflow-wrap:anywhere; }
        .away5-sec { display:flex; flex-direction:column; gap:4px; min-width:0; max-width:100%; box-sizing:border-box; }
        .away5-lbl { font-size:11.5px; font-weight:600; opacity:.9; line-height:1.3; overflow-wrap:anywhere; }
        .away5-sel { width:100%; max-width:100%; min-width:0; box-sizing:border-box; }
        .away5-persons { display:grid; gap:4px; font-size:11.5px; min-width:0; max-width:100%; }
        .away5-pchk { display:flex; align-items:flex-start; gap:6px; cursor:pointer; min-width:0; max-width:100%; line-height:1.3; }
        .away5-pchk input[type="checkbox"] { flex:0 0 auto; margin:2px 0 0 0; }
        .away5-pchk span { min-width:0; overflow-wrap:anywhere; word-break:break-word; }
        .away5-note { font-size:10.5px; opacity:.62; line-height:1.35; min-width:0; max-width:100%; overflow-wrap:anywhere; word-break:break-word; }
        .crit-note { font-size:11.5px; opacity:.65; margin-top:4px; line-height:1.35; }
        .crit-footer { font-size:11.5px; opacity:.62; margin-top:10px; padding-top:8px; border-top:1px solid rgba(128,128,128,.12); }
        .badge-rec { font-size:9px; font-weight:700; padding:1px 5px; border-radius:99px; background:#4caf50; color:#fff; margin-left:3px; vertical-align:middle; }
        .toggle-row { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; padding:8px 10px; border-radius:8px; border:1px solid var(--divider-color,#333); background:rgba(128,128,128,.07); cursor:pointer; font-size:12.5px; }
        .vol-default-bar { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; padding:6px 10px; margin-bottom:8px; border-radius:8px; background:rgba(128,128,128,.06); font-size:12px; opacity:.9; }
        .vol-ctrl { display:inline-flex; align-items:center; gap:8px; }
        .vol-ctrl input[type="range"] { width:115px; accent-color:#0095d9; cursor:pointer; }
        .vol-pct { min-width:38px; text-align:right; font-variant-numeric:tabular-nums; font-size:12px; font-weight:600; }
        .vol-disabled { opacity:.38; pointer-events:none; }
        .toggle-row.toggle-on { border-color:rgba(76,175,80,.6); background:rgba(76,175,80,.10); }
        .toggle-row.toggle-muted { border-color:rgba(255,152,0,.5); background:rgba(255,152,0,.10); }
        .toggle-right { display:flex; align-items:center; gap:8px; white-space:nowrap; }
        .media-toggle-right { min-width:98px; justify-content:flex-end; }
        .media-master-divider { margin-bottom:12px; padding-bottom:12px; border-bottom:1px dashed rgba(128,128,128,.28); }
        .media-master-title { font-size:1.08em; font-weight:700; }
        .notify-info { flex:1 1 260px; min-width:0; display:grid; grid-template-columns: 128px 14px minmax(0, 1fr); align-items:center; column-gap:4px; }
        .ch-label { font-size:11.5px; font-weight:700; opacity:.78; letter-spacing:.02em; white-space:nowrap; }
        .ch-sep { margin:0; text-align:center; opacity:.35; font-weight:400; }
        .ch-main { min-width:0; overflow-wrap:anywhere; }
        @media (max-width: 600px) {
          .notify-info { grid-template-columns: 108px 12px minmax(0, 1fr); }
        }
        .notify-toggles { display:flex; align-items:center; gap:14px; flex-wrap:nowrap; }
        .crit-toggle { cursor:pointer; padding:2px 7px; border-radius:7px; border:1px solid transparent; }
        .crit-toggle.crit-on { border-color:rgba(239,68,68,.55); background:rgba(239,68,68,.14); }
        .crit-toggle.crit-on .sub { color:#ef5350; font-weight:700; opacity:1; }
        .notify-test-divider { margin-top:10px; padding-top:10px; border-top:1px dashed rgba(128,128,128,.28); }
        .block-divider { margin-top:14px; padding-top:12px; border-top:1px solid rgba(128,128,128,.18); }
        .tpl-inner-grid { display:grid; grid-template-columns: repeat(auto-fill, minmax(430px, 1fr)); gap:14px 18px; }
        .tpl-item { padding-top:10px; border-top:1px solid rgba(128,128,128,.12); }
        .tpl-grid { display:grid; grid-template-columns: repeat(auto-fill, minmax(430px, 1fr)); gap:12px; }
        .tpl-area { width:100%; box-sizing:border-box; resize:vertical; min-height:66px; background: var(--primary-background-color,#111); color: var(--primary-text-color,#eee); border:1px solid var(--divider-color,#444); border-radius:8px; padding:8px 10px; font-family:inherit; font-size:12.5px; line-height:1.4; }
        .tpl-actions { display:flex; gap:8px; margin-top:8px; flex-wrap:wrap; }
        .profile-grid { display:grid; gap:8px; font-size:13px; }
        select { background: var(--primary-background-color,#111); color: var(--primary-text-color,#eee); border:1px solid var(--divider-color,#444); border-radius:6px; padding:4px 6px; font-size:11.5px; }
        .hint { margin-top:10px; font-size:12px; padding:8px 10px; border-radius:8px; }
        .hint-warn { background:rgba(244,67,54,.18); border:1px solid rgba(244,67,54,.5); }
        .hint-rec { background:rgba(255,193,7,.16); border:1px solid rgba(255,193,7,.45); }
        .hint-info { background:rgba(3,169,244,.12); }
        .timeline { display:flex; flex-wrap:wrap; align-items:stretch; gap:6px; }
        .tl-step { flex:1 1 135px; min-width:125px; border-radius:10px; padding:10px; border:1px solid var(--divider-color,#333); background:rgba(128,128,128,.08); text-align:center; }
        .tl-step.step-ok { border-color:#4caf50; background:rgba(76,175,80,.14); }
        .tl-step.step-warn { border-color:#ffb300; background:rgba(255,179,0,.15); }
        .tl-step.step-alarm { border-color:#ff5252; background:rgba(211,47,47,.22); }
        .tl-step.step-idle { opacity:.6; }
        .tl-icon { font-size:20px; margin-bottom:4px; }
        .tl-title { font-size:12px; font-weight:700; }
        .tl-detail { font-size:11px; margin-top:3px; opacity:.9; }
        .tl-time { font-size:10px; margin-top:4px; opacity:.6; }
        .tl-arrow { display:flex; align-items:center; opacity:.45; font-size:14px; }
        .log-row { display:grid; grid-template-columns:140px 150px 1fr; gap:8px; padding:6px 0; border-top:1px solid rgba(128,128,128,.15); font-size:12px; }
        .log-time { opacity:.65; }
        .log-kind { font-weight:600; color: var(--primary-color,#4fc3f7); }
      </style>
      <header class="app-toolbar">
        <div class="toolbar-left">
          ${
            hasNativeMenu
              ? `<ha-menu-button id="ha-menu-btn" class="${isNarrow ? "" : "menu-hidden"}"></ha-menu-button>`
              : `<button class="menu-btn ${isNarrow ? "menu-visible" : ""}" id="btn-toggle-menu" aria-label="Menü öffnen" title="Menü öffnen">☰</button>`
          }
          <span class="toolbar-title">Secure Alarm Panel</span>
        </div>
        <span class="toolbar-ver">v${d.version || "0.6.3"}</span>
      </header>
      <div class="wrap">
        <div class="banner">
          <div class="banner-info">
            <div class="banner-title" title="Snapshot: ${snap.active ? `GESICHERT (${snap.count} Entitäten)` : "leer"}"><span>${isAlarm ? "🚨 ALARM AKTIV" : "🛡️ Secure Alarm Panel"}</span><span class="sub">v${d.version || "0.6.3"}</span></div>
            ${
              isAlarm
                ? `<div style="font-size:13px;margin-top:4px">Aktive Melder: ${d.active_alarms.map((x) => `${x.name} (${x.hazard_label})`).join(" · ")}</div>`
                : `<div class="banner-meta">${d.areas.length} Räume · ${(d.unassigned || []).length} ohne Raum · ${(d.excluded_switches || []).length} Schalter gesperrt · ${(d.excluded_lights || []).length} ${(d.excluded_lights || []).length === 1 ? "Lampe" : "Lampen"} nie eingeschaltet</div>`
            }
          </div>
          <div class="btns">
            <button class="hdr-tile ${this._refreshState === "loading" ? "hdr-tile-loading" : this._refreshState === "done" ? "hdr-tile-done" : ""}" id="btn-refresh" ${this._refreshState === "loading" ? "disabled" : ""}>
              <span class="tile-line">${this._refreshState === "done" ? "✓ " : ""}Status neu laden</span>
            </button>
            <button class="hdr-tile" id="btn-rediscover" title="Auto-Discovery aktiv – klicken für sofortigen Suchlauf">
              <span class="tile-line"><span class="ad-dot"></span>Auto-Discovery</span>
              <span class="tile-sub">Zuletzt: ${this._fmtDateTimeShort(d.last_rediscover_at)}</span>
            </button>
            <button class="hdr-tile ${isAlarm ? "hdr-tile-alarm" : ""}" id="btn-reset">
              <span class="tile-line">Entwarnung & Reset</span>
            </button>
          </div>
        </div>

        ${globalCardHtml}

        <div class="tabs">
          <button class="tab ${this._activeTab === "rooms" ? "active" : ""}" data-tab="rooms"><span class="tab-ico" aria-hidden="true">🏠</span><span>Räume & Rollen</span></button>
          <button class="tab ${this._activeTab === "exclusions" ? "active" : ""}" data-tab="exclusions"><span class="tab-ico" aria-hidden="true">🚫</span><span>Ausschlüsse</span><span class="tab-badge ${(d.excluded_switches || []).length + (d.excluded_lights || []).length >= 1 ? "tab-badge-warn" : "tab-badge-ok"}">${(d.excluded_switches || []).length + (d.excluded_lights || []).length} aktiv</span></button>
          <button class="tab ${this._activeTab === "profiles" ? "active" : ""}" data-tab="profiles"><span class="tab-ico" aria-hidden="true">⚠️</span><span>Gefahren-Profile</span></button>
          <button class="tab ${this._activeTab === "notifications" ? "active" : ""}" data-tab="notifications"><span class="tab-ico" aria-hidden="true">🔔</span><span>Benachrichtigungen</span></button>
          <button class="tab ${this._activeTab === "log" ? "active" : ""}" data-tab="log"><span class="tab-ico" aria-hidden="true">📜</span><span>Log</span></button>
          <button class="tab ${this._activeTab === "devices" ? "active" : ""}" data-tab="devices"><span class="tab-ico" aria-hidden="true">📦</span><span>Geräte-Übersicht</span></button>
        </div>

        ${this._activeTab === "rooms" ? `${this._renderUnassignedHtml(d)}${this._renderFloorGroupsHtml(d, ovAll, roleNames)}` : ""}
        ${this._activeTab === "exclusions" ? `<div class="excl-grid">${this._renderBlocklistHtml(d)}${this._renderLightBlocklistHtml(d)}</div>` : ""}
        ${this._activeTab === "profiles" ? `<div class="grid">${profileRows}</div>` : ""}
        ${this._activeTab === "notifications" ? this._renderNotificationsHtml(d) : ""}
        ${this._activeTab === "log" ? `${timelineHtml}<div class="card">${logHtml || '<div class="muted">Noch keine Einträge</div>'}</div>` : ""}
        ${this._activeTab === "devices" ? this._renderDeviceOverviewHtml(d) : ""}
      </div>
    `;

    const haMenu = this.shadowRoot.getElementById("ha-menu-btn");
    if (haMenu) {
      haMenu.hass = this._hass;
      haMenu.narrow = isNarrow;
    }
    const fbMenu = this.shadowRoot.getElementById("btn-toggle-menu");
    if (fbMenu) {
      fbMenu.onclick = () => {
        this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true }));
      };
    }
    this.shadowRoot.getElementById("btn-refresh").onclick = () => this._manualRefresh();
    this.shadowRoot.getElementById("btn-rediscover").onclick = () => this._rediscover();
    this.shadowRoot.getElementById("btn-reset").onclick = () => this._reset();
    this.shadowRoot.querySelectorAll(".tab").forEach((b) => {
      b.onclick = () => {
        this._activeTab = b.dataset.tab;
        try {
          window.sessionStorage.setItem("sap_active_tab", this._activeTab);
        } catch (_) {}
        this._render();
      };
    });
    this.shadowRoot.querySelectorAll("input[data-global]").forEach((c) => {
      c.onchange = () => this._setGlobal(c.dataset.global, c.checked);
    });
    this.shadowRoot.querySelectorAll("input[data-exclude-switch]").forEach((c) => {
      c.onchange = () => this._setSwitchExcluded(c.dataset.excludeSwitch, c.checked);
    });
    this.shadowRoot.querySelectorAll("input[data-exclude-light]").forEach((c) => {
      c.onchange = () => this._setLightExcluded(c.dataset.excludeLight, c.checked);
    });
    this.shadowRoot.querySelectorAll("select[data-manual-entity]").forEach((s) => {
      s.onchange = () => this._setManualArea(s.dataset.manualEntity, s.value || null);
    });
    this.shadowRoot.querySelectorAll("button[data-remove-manual]").forEach((b) => {
      b.onclick = () => this._setManualArea(b.dataset.removeManual, null);
    });
    this.shadowRoot.querySelectorAll("details.ov-box[data-ov-area]").forEach((det) => {
      det.ontoggle = () => {
        this._roomOvOpen[det.dataset.ovArea] = det.open;
      };
    });
    this.shadowRoot.querySelectorAll("button[data-ov-tab-area]").forEach((b) => {
      b.onclick = () => {
        const aid = b.dataset.ovTabArea;
        this._roomOvTab[aid] = b.dataset.ovTabHz;
        this._roomOvOpen[aid] = true;
        this._render();
      };
    });
    this.shadowRoot.querySelectorAll("select[data-area]").forEach((s) => {
      s.onchange = () => {
        this._roomOvOpen[s.dataset.area] = true;
        this._roomOvTab[s.dataset.area] = s.dataset.hz;
        this._setAreaOverride(s.dataset.area, s.dataset.hz, s.dataset.key, s.value);
      };
    });
    this.shadowRoot.querySelectorAll("select[data-hz]:not([data-area])").forEach((s) => {
      s.onchange = () => this._setProfile(s.dataset.hz, s.dataset.key, s.value);
    });
    this.shadowRoot.querySelectorAll("input[data-notify-service]").forEach((c) => {
      c.onchange = () => this._setNotifyService(c.dataset.notifyService, c.checked);
    });
    this.shadowRoot.querySelectorAll("input[data-notify-critical]").forEach((c) => {
      c.onchange = () => this._setNotifyServiceCritical(c.dataset.notifyCritical, c.checked);
    });
    const btnTestNotify = this.shadowRoot.getElementById("btn-test-notify");
    if (btnTestNotify) {
      btnTestNotify.onclick = () => this._testNotify();
    }
    const chkMediaMaster = this.shadowRoot.getElementById("chk-media-master");
    if (chkMediaMaster) {
      const mList = d.media_players || [];
      const mDis = mList.filter((m) => !m.enabled).length;
      chkMediaMaster.indeterminate = mDis > 0 && mDis < mList.length;
      chkMediaMaster.onchange = () => this._setAllMediaPlayersEnabled(chkMediaMaster.checked);
    }
    this.shadowRoot.querySelectorAll("input[data-media-enabled]").forEach((c) => {
      c.onchange = () => this._setMediaPlayerEnabled(c.dataset.mediaEnabled, c.checked);
    });
    this.shadowRoot.querySelectorAll("input[data-tts-vol]").forEach((r) => {
      r.oninput = () => {
        const lbl = this.shadowRoot.querySelector(`span[data-tts-vol-lbl="${r.dataset.ttsVol}"]`);
        if (lbl) lbl.textContent = `${r.value} %`;
      };
      r.onchange = () => this._setTtsVolume(r.dataset.ttsVol, r.value);
    });
    const chkHome = this.shadowRoot.getElementById("chk-tts-only-home");
    if (chkHome) {
      chkHome.onchange = () => {
        if (chkHome.dataset.lockOpen === "1") {
          chkHome.checked = true;
          return;
        }
        this._setTtsAwaySettings({ tts_only_when_home: chkHome.checked });
      };
    }
    this.shadowRoot.querySelectorAll("input[data-rule-always-muted]").forEach((c) => {
      c.onchange = () => {
        const hz = c.dataset.ruleHz;
        const checked = c.checked;
        if (checked && !d.settings.tts_only_when_home) {
          this._setTtsAwaySettings({ tts_only_when_home: true }).then(() =>
            this._setTtsAwayRule(hz, { always_muted: true })
          );
        } else {
          this._setTtsAwayRule(hz, { always_muted: checked });
        }
      };
    });
    this.shadowRoot.querySelectorAll("input[data-rule-enabled]").forEach((c) => {
      c.onchange = () => this._setTtsAwayRule(c.dataset.ruleHz, { enabled: c.checked });
    });
    this.shadowRoot.querySelectorAll("select[data-rule-vac]").forEach((s) => {
      s.onchange = () => this._setTtsAwayRule(s.dataset.ruleHz, { vacation_entity: s.value || null });
    });
    this.shadowRoot.querySelectorAll("select[data-rule-lock]").forEach((s) => {
      s.onchange = () => this._setTtsAwayRule(s.dataset.ruleHz, { lock_entity: s.value || null });
    });
    this.shadowRoot.querySelectorAll("input[data-rule-person]").forEach((c) => {
      c.onchange = () => {
        const hz = c.dataset.ruleHz;
        const selected = Array.from(
          this.shadowRoot.querySelectorAll(`input[data-rule-hz="${hz}"][data-rule-person]:checked`)
        ).map((el) => el.dataset.rulePerson);
        this._setTtsAwayRule(hz, { person_entities: selected });
      };
    });
    this.shadowRoot.querySelectorAll("button[data-save-tpl]").forEach((b) => {
      b.onclick = () => {
        const hz = b.dataset.saveTpl;
        const ta = this.shadowRoot.querySelector(`textarea[data-tpl-hz="${hz}"]`);
        this._setMessageTemplate(hz, ta ? ta.value : "");
      };
    });
    this.shadowRoot.querySelectorAll("button[data-reset-tpl]").forEach((b) => {
      b.onclick = () => this._setMessageTemplate(b.dataset.resetTpl, null);
    });
    this.shadowRoot.querySelectorAll("input[type=checkbox][data-hz]").forEach((c) => {
      c.onchange = () => this._setProfile(c.dataset.hz, c.dataset.key, c.checked);
    });
  }
}

if (!customElements.get("secure-alarm-panel")) {
  customElements.define("secure-alarm-panel", SecureAlarmPanel);
}
