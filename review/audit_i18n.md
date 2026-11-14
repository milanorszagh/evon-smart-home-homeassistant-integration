# i18n audit — Evon Home Assistant integration (`custom_components/evon/`)

Date: 2026-11-15 · Branch `review/full-audit` · Read-only audit (no repo files changed).

Scope: `strings.json`, `translations/{cs,de,en,es,fr,it,pl,pt,sk,sl}.json`, `services.yaml`,
user-facing Python strings, `www/evon-camera-recording-card.js`; README/INTERCOM_AUDIO as terminology reference.

Line numbers: all 11 JSON files have the identical 475-line layout, so a `strings.json:N` reference
is also the line in every `translations/<lang>.json`.

## 0. Structural checks (all PASS)

| Check | Result |
|---|---|
| `pytest tests/test_translations.py` | 17 passed |
| Key parity strings.json ↔ every locale (scripted flatten diff) | identical key sets, no missing/extra keys |
| `en.json` vs `strings.json` | byte-identical (`diff` empty) |
| Placeholder parity (`{failures}`, `{error}`, `{count}`, `{entities}`, `{current_connection}`) | identical in all 10 locales |
| Markdown parity (`**` count, backtick count, `\n` count) | identical in all locales |
| Every `translation_key` / step_id / error / abort / issue / selector / event type / enum state used in Python has a key | yes (checked event.py, sensor.py, binary_sensor.py, button.py, switch.py, select.py, config_flow.py, `__init__.py`, coordinator, device_trigger.py) |
| Unused keys | none found (`selector.home_state`/`season_mode` used by services.yaml, `connection_type` by config_flow.py:220, `recording_output_format` by config_flow.py ~842) |
| Untranslated English left in non-en files | only intentional technical terms (WebSocket, API, Engine ID, MP4/JPEG) — plus real leftovers listed below (I18N-14, -27, -41) |

Note: `test_translations.py` does not check placeholder parity — a cheap regression test to add (see I18N-50).

---

## 1. Findings

Severity: **H** = wrong/missing text a user sees in normal use; **M** = noticeable error or whole UI area
not localised; **L** = style/consistency. "Objective" = exact fix proposed; "needs decision" = wording/tone call.

### A. Strings that bypass i18n (code / card)

**I18N-1 · M · hardcoded entity names** — `sensor.py:59-182`
Smart-meter and air-quality sensors use `EntityDescription(name="Power")`, `"Energy Total"`,
`"Energy (24h Rolling)"`, `"Voltage L1..L3"`, `"Current L1..L3"`, `"Frequency"`, `"Feed-in Energy Total"`,
`"CO2"`, `"Humidity"` — 13 entity names stay English in all 9 other languages, while the weather sensors
next to them use `translation_key`. Fix: replace `name=` by `translation_key="power"` etc. and add
`entity.sensor.<key>.name` in strings.json + all locales (CO2/Humidity/Voltage/Current/Frequency/Power can
alternatively drop the name and rely on HA's device-class name). Changing names does not change entity_ids
of existing installs (unique_id based), but new installs get localised entity_ids — mention in changelog.

**I18N-2 · M · hardcoded image entity + device names** — `image.py:96` `f"Snapshot {self._index + 1}"`,
`image.py:104` device name `f"{self._door_name} Snapshots"`, model `"Doorbell Snapshots"`.
Fix: `_attr_translation_key = "snapshot"` with `translation_placeholders={"index": str(i+1)}` →
`entity.image.snapshot.name = "Snapshot {index}"`; device name via `translation_key` on `DeviceInfo`
(HA supports `translation_key` + `translation_placeholders` for device names) or accept as Low.

**I18N-3 · M · English text injected into a translated sentence** — `config_flow.py:526-531`
`current_type_label = f"Local network ({host})"` / `"Remote access ({engine_id})"` fills
`{current_connection}` in `config.step.reconfigure.description` (strings.json:350). German users read
"Aktuelle Verbindung: **Local network (192.168.1.5)**". Fix: pass only the host / Engine ID as `{current_connection}` (the
local/remote type is already shown, translated, by the pre-selected `connection_type` radio below it), or add a
second placeholder whose value is chosen per type from translated text. Needs decision on exact shape; the bug is objective.

**I18N-4 · M · exceptions shown in the UI are English-only; no `exceptions` section** —
`button.py:140` "Failed to execute scene {name}: {err}", `button.py:195` "Failed to identify light …",
`button.py:241` "Failed to open door …", `switch.py:452,461` "Camera entity not found for recording switch …",
`camera_recorder.py:123` "Not enough free disk space to record (need … MB)", `:308` PyAV/Pillow missing,
`:326` "No valid frames found for recording" (`:284/:286` path-escape are internal, fine as-is).
Also every `EvonApiError` (subclass of `HomeAssistantError`, api.py:161) re-raised by light/cover/switch
(`light.py:276,317`, `cover.py:277,307,348,378`, `switch.py:151,170,308,365`) surfaces its raw English
message as the toast. Fix: add `"exceptions": {…}` to strings.json and raise
`HomeAssistantError(translation_domain=DOMAIN, translation_key="open_door_failed", translation_placeholders={"name": …, "error": str(err)})`.
Minimum set: `scene_failed`, `identify_failed`, `open_door_failed`, `camera_not_found`,
`recording_low_disk`, `recording_no_frames`, `recording_av_missing`, `command_failed` (wrap EvonApiError).

**I18N-5 · L · setup-retry reasons English** — `__init__.py:284,288,290`,
`coordinator/__init__.py:407,475`: `ConfigEntryNotReady("Failed to connect to Evon Smart Home")` etc. are
shown on the integration card ("Retrying setup: …"). HA supports `translation_key` on these exceptions too.
Low priority.

**I18N-6 · L · hardcoded device names** — `select.py:87,245` device names `"Evon Home State"`,
`"Evon Season Mode"`; `__init__.py:332` `"Evon Smart Home"`; `_build_device_info("Weather Station")` etc.
are models (fine untranslated). The two select device names could use device `translation_key`. Needs decision.

**I18N-7 · M · Lovelace card is English-only** — `www/evon-camera-recording-card.js`:
`:181-184` "Answer" / "Calling…" / "Hang up" / "Talk"; `:241` "Opening…" / "Open door";
`:290` "Entity not found"; `:304` title "Door button entity not found or unavailable"; `:341` "No recordings yet";
`:417` "Recording"; `:427` "Stop" / "Record"; `:437` "All Recordings"; `:474-475` card-picker name/description;
live clock `:530` "no frame", `:538` "`${t} · ${ageStr} ago`" with hard `s`/`m` units.
The card never reads `hass.language`/`hass.locale`. Fix: small in-file dictionary keyed by
`this._hass.locale?.language || this._hass.language` for the 10 integration languages, English fallback;
reuse the integration's wording (e.g. de "Tür öffnen", "Aufnahme", "Alle Aufnahmen"). Bump the `?v=`
resource URL after editing (AGENTS.md).

**I18N-8 · M · recording list timestamp/size are English and locale-dependent** — `camera_recorder.py:431,436`
`mtime.strftime("%-b %-d at %H:%M")` → "Nov 15 at 14:03" (English month abbreviation from the C locale and the
word "at") and `f"{x:.1f} MB"` with a decimal point; shown verbatim in the card (card `:328-329`). Fix: send an
ISO timestamp + byte count in `recent_recordings` and format in the card with
`Intl.DateTimeFormat(hass.locale.language, {month:"short", day:"numeric", hour:"2-digit", minute:"2-digit"})`
and `Intl.NumberFormat`. (Side note: `%-b`/`%-d` are glibc-only strftime flags.)

**I18N-9 · L · accessibility in the card** — recording rows (`:325`) are clickable `<div>`s: no `role="button"`,
no `tabindex="0"`, no keyboard handler, no `aria-expanded` → not reachable by keyboard/screen reader.
`<video>` (`:335`) has no `aria-label`/`title` (e.g. the recording timestamp). Disabled door button exposes its
reason only via `title` (`:304`), not announced on touch devices — add `aria-disabled` + visible hint or
`aria-describedby`. Live clock badge (`:500ff`) has no `aria-label` (fine if purely decorative — then add
`aria-hidden="true"`).

**I18N-10 · L · services.yaml hardcoded unit** — `services.yaml:89` `unit_of_measurement: seconds` is shown
verbatim in every language next to the number field. Fix: `unit_of_measurement: s`.

**I18N-11 · L · services.yaml ↔ strings.json divergence** — `services.yaml` duration description
"Maximum recording duration in seconds. Uses the configured default if not specified." vs strings.json:73
"Maximum recording duration in seconds." The translations win, so the useful second sentence is lost in all
languages. Fix: add it to strings.json/en.json and translate (de: "Ohne Angabe wird der konfigurierte
Standardwert verwendet."; cs "Pokud není zadáno, použije se nastavená výchozí hodnota."; sk "Ak nie je zadané,
použije sa nastavená predvolená hodnota."; pl "Jeśli nie podano, używana jest skonfigurowana wartość domyślna.";
sl "Če ni navedeno, se uporabi nastavljena privzeta vrednost."; fr "Si non indiquée, la valeur par défaut
configurée est utilisée."; it "Se non specificata, viene usata la durata predefinita configurata.";
es "Si no se especifica, se usa el valor predeterminado configurado."; pt "Se não for indicada, é usada a
predefinição configurada.").

### B. Cross-locale structural / pattern issues

**I18N-12 · M · plural forms for `{count}`** — strings.json:99 (`stale_entities_cleaned` confirm) and :110
(`relay_migrated_to_light` confirm). `{count}` can be 1 (stale cleanup of one entity) → en "removed 1
entities", de "1 Entitäten". Slavic languages are wrong for 1–4: cs "{count} entit" / "{count} entit switch
bylo odstraněno", sk "{count} entít", pl "{count} encji … zostało usuniętych", sl "{count} entitet … je bilo
odstranjenih". HA renders backend translations with ICU MessageFormat, so use plural syntax, e.g.
en `{count, plural, one {# entity} other {# entities}}`; cs `{count, plural, one {# entitu} few {# entity} other {# entit}}`;
pl `{count, plural, one {# encję} few {# encje} many {# encji} other {# encji}}`; sl `one/two/few/other`
(entiteto/entiteti/entitete/entitet). (`{failures}` is always ≥3 — `CONNECTION_FAILURE_THRESHOLD = 3` — and
every locale's form works for 3+; no change needed.) Alternative without ICU: rephrase to
"Removed entities ({count}): {entities}".

**I18N-13 · L · raw option keys in service descriptions** — strings.json:21
"Set the home state (at_home, night, work, holiday)." — all 10 locales show the snake_case keys.
Since the field has a translated selector, drop the parenthesis: en "Set the home state.", or list the
localised labels (de "Setzt den Zuhause-Status (Daheim, Nacht, Arbeit, Urlaub)."). Needs decision.

**I18N-14 · M · "Re-…" hyphenation / leftover English loanwords** — see per-language items; summary:
`Re-autenticar` (es/pt, strings.json:341, :388), `Ri-autenticare` (it), `Ré-authentifier` (fr) — standard
spellings are es "Reautenticar"/"Reautenticación", pt "Reautenticar"/"Reautenticação", it "Riautentica"/
"Riautenticazione", fr "Réauthentifier"/"Réauthentification" (rectified spelling; "Ré-authentifier" is
tolerated → L).

**I18N-15 · L · en Title Case vs sentence case** — en mixes Title Case ("Set Home State", "Call In Progress",
"Energy Today", "Wind Alarm", "Physical Buttons", "Camera Recording", "Debug Logging", "Local Network
Connection") with sentence case ("Open door", "Door opener", "Connection type", "Doorbell pressed"). HA's
style guide uses sentence case. pt copies the Title Case (I18N-45). Needs decision (changing en names
changes default entity_ids only for new installs).

**I18N-16 · L · en minor punctuation** — strings.json:99 "No action is required - this is …" (hyphen as dash;
use "—" or ";"); :442 "(30-3600)" vs :412/:432 "1–30"/"0.2–1.4" (en dash) — use "30–3600" in all locales;
:423 "HTTP only mode" → "HTTP-only mode"; :381 "4-12" → "4–12".

**I18N-17 · L · tautology copied into most locales** — strings.json:17 "Reconnect the WebSocket connection"
became "Połącz ponownie połączenie" (pl), "Reconnecter la connexion" (fr), "Riconnetti la connessione" (it),
"Reconectar la conexión" (es), "Reconectar a conexão" (pt). Fixes in per-language sections.

### C. German (de) — address: **Sie**, consistent (no du outliers). No person nouns needing gendering.

**I18N-18 · L · objective · compound hyphenation (Durchkopplung)** —
strings.json:204 "WebSocket Status" → "WebSocket-Status"; :212 "WebSocket Latenz" → "WebSocket-Latenz";
:90 "Evon Smart Home Verbindung fehlgeschlagen" → "Verbindung zu Evon Smart Home fehlgeschlagen";
:91/:311/:342 "Ihrem Evon Smart Home System" → "Ihrem Evon-Smart-Home-System" (or "Ihrem System Evon Smart Home");
:321 "Ihre lokalen Evon Smart Home Verbindungsdaten" → "Ihre lokalen Verbindungsdaten für Evon Smart Home";
:330 "Ihre Evon Smart Home Fernzugriffsdaten" → "Ihre Fernzugriffsdaten für Evon Smart Home";
:337 "Ihre eindeutige Evon Smart Home Systemkennung" → "Die eindeutige Kennung Ihres Evon-Smart-Home-Systems";
:395 "Evon Smart Home Einstellungen" → "Evon-Smart-Home-Einstellungen";
:402 "Home Assistant Bereichen" → "Home-Assistant-Bereichen"; :105/:109 "Light-Entitäten" vs :110
"light-Entitäten" — pick one ("Licht-Entitäten" or `light`-Entitäten).

**I18N-19 · L · objective · capitalisation** — :198 "Energie Heute" → "Energie heute"; :201 "Energie Diesen
Monat" → "Energie diesen Monat" (matches "Min. Temperatur heute").

**I18N-20 · L · objective · grammar** — :381 "Muss 4-12 alphanumerische Zeichen sein." → "Muss aus 4–12
alphanumerischen Zeichen bestehen."; :350 "zwischen lokaler und Fernzugriff-Verbindung wechseln" →
"zwischen lokaler Verbindung und Fernzugriff wechseln"; :355 "Verwenden Sie **Fernzugriff** wenn" →
"Verwenden Sie **Fernzugriff**, wenn"; :91 "Die Integration wird automatisch wiederhergestellt, wenn die
Verbindung wiederhergestellt ist." → "Die Integration arbeitet automatisch weiter, sobald die Verbindung
wiederhergestellt ist."; :412 "wenn eine Tür-öffnen-Schaltfläche gedrückt wird" → "wenn eine
„Tür öffnen“-Schaltfläche gedrückt wird".

**I18N-21 · L · needs decision · terminology** — home state `at_home` = "Daheim" (:271/:294) while the entity
is "Zuhause-Status" — "Zuhause" would match; keep "Daheim" only if it is the Evon/Schrack app wording.
Season: states "Heizen/Kühlen" (:264-265) vs service description "(Heizung oder Kühlung)" (:31) — use
"(Heizen oder Kühlen)". Lights: "Lichter" (:40-41) vs "Leuchten" (:399, :403) — pick one.
Service descriptions mix 3rd person ("Setzt den …", :21/:31) with infinitive ("… ausschalten", :41) — use
infinitive throughout ("Zuhause-Status setzen (…)").

### D. Czech (cs) — address: **vykání**, consistent.

**I18N-22 · M · objective · grammar** — :427 "Fyzické tlačítka" → "Fyzická tlačítka";
:447/:455-457 "Ladící protokolování" → "Ladicí protokolování" (4×; "ladicí" is the correct adjective);
:91 "Integrace se nepodařilo připojit" → "Integraci se nepodařilo připojit"; :91 "{failures} krát" →
"{failures}krát".

**I18N-23 · M · objective · untranslated English** — :457 "pro data coordinator" → "pro datový koordinátor";
:380 "hostname" → "název hostitele"; :117 "HTTP polling" → "HTTP dotazování" (matches :419/:422).

**I18N-24 · M · objective · wrong meaning** — :316/:355 "při připojování z vnější domácí sítě" ("from the outer
home network") → "při připojování mimo domácí síť".

**I18N-25 · L · objective · awkward phrasing** — :40 "Všechna světla zhasnout" → "Zhasnout všechna světla"
(verb first like the other services); :403 "považována za zapnuto/vypnuto pouze" → "ovládána pouze
zapnutím/vypnutím"; :442 "Zabraňuje zapomenutým nahrávání zaplnit diskový prostor." → "Zabraňuje tomu,
aby zapomenutá nahrávání zaplnila disk."; :204 "WebSocket stav" → "Stav WebSocketu"; :212 "WebSocket latence"
→ "Latence WebSocketu".

**I18N-26 · L · needs decision · terminology** — season: states "Topení" (:264) / "režimu topení" (:61) vs
service "vytápění" (:31) — pick one ("topení" matches the select). "Všechny klimatizace komfort" (:52/:56/:60):
"klimatizace" = air-conditioning; for heating/cooling room control consider "Všechny termostaty: komfort"
or "Regulace klimatu – vše na komfort". Word order "Evon systém" vs "systém Evon" mixed — prefer "systém Evon".

### E. Slovak (sk) — address: **vykanie**, consistent. (Text is a close Czech derivative; same issues.)

**I18N-27 · M · objective** — :91 "Integrácia sa nepodarilo pripojiť" → "Integrácii sa nepodarilo pripojiť";
:91 "{failures} krát" → "{failures}-krát"; :457 "data coordinator" → "dátový koordinátor"; :380 "hostname"
→ "názov hostiteľa"; :117 "HTTP polling" → "HTTP dopytovanie"; :316/:355 "z vonkajšej domácej siete" →
"mimo domácej siete"; :83 "Entita kamery, u ktorej sa má zastaviť nahrávanie" (Czechism "u") →
"Entita kamery, ktorej nahrávanie sa má zastaviť".

**I18N-28 · L · objective/style** — :40 "Všetky svetlá zhasnúť" → "Zhasnúť všetky svetlá"; :204 "WebSocket stav"
→ "Stav WebSocketu"; :91 "akonáhle" → "hneď ako"; purpose-"pre" (:396 "Pre zmenu", :455-457 "Užitočné pre
riešenie") → "Na zmenu", "Užitočné pri riešení" (normative Slovak); :403 "považované za zapnuté/vypnuté
len" → "ovládané len zapnutím/vypnutím".

**I18N-29 · L · needs decision** — season: "Kúrenie" (states, :61) vs "vykurovanie" (:31); "Všetky
klimatizácie …" same issue as cs I18N-26.

### F. Polish (pl) — address: informal 2nd-person singular (HA pl convention), consistent.

**I18N-30 · M · objective · event state equals entity name** — :127 `doorbell.ring` = "Dzwonek", identical to
the entity name (:123) → "Dzwonienie".

**I18N-31 · L · objective** — :264-265/:302-303 "Ogrzewanie (Zima)" / "Chłodzenie (Lato)" → "Ogrzewanie (zima)",
"Chłodzenie (lato)" (seasons are lowercase in Polish); :17 "Połącz ponownie połączenie WebSocket" →
"Nawiąż ponownie połączenie WebSocket z systemem Evon."; :99 "gdy urządzenia są usuwane lub zmieniane
nazwy" → "gdy urządzenia są usuwane lub zmieniane są ich nazwy"; :320 "Połączenie sieciowe lokalne" →
"Połączenie w sieci lokalnej".

**I18N-32 · L · needs decision · terminology clash** — "Logowanie debug" (:447, :455-457) uses the same word as
"dane logowania" (login credentials, :330/:396). Suggest "Rejestrowanie debugowania" / "Włącz rejestrowanie
debugowania …". Service names say "klimatyzacje" (:52-60) but descriptions say "regulatory klimatu" — align
("Wszystkie regulatory klimatu: komfort").

### G. Slovenian (sl) — address: **vikanje** in descriptions; service texts use 2nd-sg imperative (see I18N-36).

**I18N-33 · M · objective · grammar** — :4 "Pritisnjeno zvonec" → "Pritisnjen zvonec"; :44/:48 "Zapri vse
senčila" / "Odpri vse senčila" → "Zapri vsa senčila" / "Odpri vsa senčila" (descriptions already say "vsa");
:105/:109 "Relejna izhodi" → "Relejni izhodi"; :52/:56/:60 "Vsa klima udobje/eko/odsotnost" (ungrammatical)
→ "Vse klimatske naprave: udobje" / "…: eko" / "…: odsotnost".

**I18N-34 · M · objective · wrong term** — :419 "Interval opazovanja", :422/:423 "HTTP opazovanje/opazovanja"
("observation") vs "poizvedovanje" used for the same concept at :117 and :190 → "Interval poizvedovanja",
"HTTP poizvedovanje", "HTTP poizvedovanja"; :416 "HTTP API proti WebSocket" → "HTTP API ali WebSocket".

**I18N-35 · L · objective/style** — :91 "Prosimo preverite" → "Prosimo, preverite"; :380 "Prosimo vnesite" →
"Prosimo, vnesite"; :439 "Format izhodnega snemanja" → "Izhodni format posnetkov"; :316/:355 "izven vašega
domačega omrežja" → "zunaj svojega domačega omrežja"; :204 "Status WebSocket" → "Stanje WebSocketa".

**I18N-36 · L · needs decision · address mixing** — service descriptions use informal imperative ("Osveži …",
"Hkrati ugasni …", "Omogoči …" in debug descriptions :448, :455-457) while all other text uses vikanje
("Izberite", "Uporabite"); :17 mixes both in one string ("Ponovno poveži … Uporabite to"). Either
infinitive-free nominal style ("Osvežitev vseh stanj …") or consistent vikanje ("Osvežite …").
Areas: "prostore" (:398, :402) for HA areas — HA sl uses "območja"; ":402 "dodeli naprave v prostore … glede
na njihovo dodelitev prostora" is repetitive.

### H. French (fr) — address: **vous**, consistent.

**I18N-37 · L · objective** — :264-265/:302-303 "Chauffage (Hiver)" / "Refroidissement (Été)" → "Chauffage (hiver)",
"Refroidissement (été)"; :110 "les anciens IDs … les nouveaux IDs" → "les anciens ID … les nouveaux ID"
(invariable, as already at :467-468); :17 "Reconnecter la connexion WebSocket au système Evon." →
"Rétablir la connexion WebSocket avec le système Evon."; :91 "L'intégration a échoué à se connecter" →
"L'intégration n'a pas pu se connecter"; :91 "se rétablira automatiquement lorsque la connexion sera rétablie"
→ "reprendra automatiquement dès que la connexion sera rétablie"; :83 "L'entité caméra à arrêter d'enregistrer."
→ "L'entité caméra dont l'enregistrement doit être arrêté."; :99 "Aucune action n'est requise - ceci est juste
un avis informatif." → "Aucune action n'est requise : il s'agit d'une simple information."

**I18N-38 · L · needs decision** — sondage vs interrogation: :117 "sondage HTTP" vs :418-423/:190
"interrogation" — pick "interrogation". "Tout le climat en confort/éco/absent" (:52-60) is unidiomatic →
"Tous les thermostats en confort" / "Climatisation : tout en confort". "volets" (:44-49) = shutters; Evon
`Blind` with tilt = venetian blinds → "stores". :316 "**Réseau local** est recommandé" → "Le **réseau local**
est recommandé".

### I. Italian (it) — address: **tu**, consistent except I18N-40.

**I18N-39 · M · objective** — :127 `doorbell.ring` "Suoneria" (= ringtone) → "Squillo"; :83 "L'entità telecamera da
fermare la registrazione." (ungrammatical) → "L'entità telecamera di cui fermare la registrazione.";
:264-265/:302-303 "(Inverno)" / "(Estate)" → "(inverno)", "(estate)".

**I18N-40 · L · objective · address outlier** — :467-468 weather descriptions use impersonal infinitive
("Impostare solo se … Impostare entrambi gli ID; lasciarli entrambi vuoti") while everything else uses tu →
"Imposta solo se la stazione meteo non viene trovata automaticamente. … Imposta entrambi gli ID; lasciali
entrambi vuoti per il rilevamento automatico."

**I18N-41 · L · objective** — :341 "Ri-autenticare Evon Smart Home" → "Riautentica Evon Smart Home" (imperative like
"Riconfigura"); :388 "Ri-autenticazione riuscita" → "Riautenticazione riuscita"; :17 "Riconnetti la
connessione WebSocket … Usa questo se" → "Ristabilisci la connessione WebSocket con il sistema Evon. Usalo se
…"; :422 "Abilita questo solo se" → "Abilitalo solo se"; :448 "Abilita la registrazione dettagliata" clashes
with "registrazione" = camera recording → "Abilita il log dettagliato per la risoluzione dei problemi."

**I18N-42 · L · needs decision** — season: states "Raffreddamento" vs service "raffrescamento" (:31) — align to
"raffreddamento". "Tutto il clima in comfort/eco/assente" (:52-60) → "Tutti i termostati in comfort" /
"… in modalità assenza". "tapparelle" (roller shutters) vs Evon venetian blinds ("veneziane") — check against
Evon IT documentation.

### J. Spanish (es) — address: **usted**, consistent.

**I18N-43 · L · objective** — regional mix: "Ingrese" (:321, :330, :380) vs "Introduzca" (:342) — pick one
(es-ES: "Introduzca"; also "video" → "vídeo", "enrutador" → "router" for es-ES). :337 "(ej. 123456)" vs
:467-468 "(p. ej. …)" → "(p. ej., 123456)". :341 "Re-autenticar" → "Volver a autenticar Evon Smart Home";
:388 "Re-autenticación exitosa" → "Reautenticación correcta". :83 "La entidad de cámara para detener la
grabación." → "La entidad de cámara cuya grabación se detendrá."; :17 "Reconectar la conexión WebSocket" →
"Restablecer la conexión WebSocket con el sistema Evon."

**I18N-44 · L · needs decision** — "Todos los climas confort/eco/ausente" (:52-60) → "Todos los termostatos en
confort" / "… en modo ausente".

### K. Portuguese (pt) — address: formal (3rd person "Escolha", "Pode"), consistent. HA's `pt` is **European Portuguese** (pt-BR is a separate locale).

**I18N-45 · M · objective · pt-BR forms in a pt-PT file** — "câmera" (:65-83, :436) → "câmara"; "controles" (:53-61)
→ "controlos"; "confiabilidade" (:316) → "fiabilidade"; "Previne que" (:442) → "Evita que";
"conexão" throughout vs pt-PT "ligação" (needs decision — widely understood, but mixed with otherwise pt-PT
vocabulary: "ficheiro", "utilizador", "palavra-passe", "registo", "está a utilizar", "premido").

**I18N-46 · M · objective · duplicate key diverges / ambiguous** — :184 `weather_connected` "Ligado" vs :206
`websocket_status.state.connected` "Conectado" for the same English word; "Ligado" also means "switched on",
misleading on a binary sensor. → "Conectado" (or "Ligado" everywhere if pt-PT "ligação" is adopted, but then
the switch "on" ambiguity remains — prefer "Conectado").

**I18N-47 · L · objective · leftover English** — :117 "sondagem HTTP" vs :422-423 "polling HTTP" vs :419/:190
"consulta" — use "consulta" everywhere ("consulta HTTP"); :423 "como fallback" → "como alternativa";
:288/:443 "frames JPEG" → "fotogramas JPEG"; :380 "hostname" → "nome de anfitrião"; :447/:455-457
"Registo de Debug"/"registo de debug" → "Registo de depuração"; :448 "registo verboso" → "registo detalhado";
:110 "dashboards" → "painéis"; :403 "dimmers PWM" → "reguladores PWM".

**I18N-48 · L · objective · Title Case copied from en** — "Definir Estado da Casa", "Definir Modo de Estação",
"Desligar Todas as Luzes", "Fechar/Abrir Todas as Persianas", "Todos os Climas em …", "Iniciar/Parar Gravação",
"Entidade da Câmera", "Chamada em Curso", "Energia Hoje", "Energia Este Mês", "Modo de Estação",
"Estado da Casa", "Em Casa", "Conexão de Rede Local", "Conexão de Acesso Remoto", "Reconfigurar Conexão
Local/Remota", "Gravação de Câmera", "Registo de Debug", "(Inverno)/(Verão)" → sentence case
("Definir estado da casa", "Energia hoje", "Em casa", "Aquecimento (inverno)", …).

**I18N-49 · L · objective** — :341 "Re-autenticar" → "Reautenticar"; :388 "Re-autenticação bem-sucedida" →
"Reautenticação bem-sucedida"; :17 "Reconectar a conexão WebSocket ao sistema Evon. Use isto se" →
"Restabelecer a ligação WebSocket ao sistema Evon. Utilize-o se"; :83 "A entidade da câmera para parar a
gravação." → "A entidade da câmara cuja gravação deve ser parada."; :91 "Por favor verifique" →
"Verifique"; "Todos os Climas em …" → "Todos os termóstatos em conforto/eco/ausente" (needs decision).

### L. Test gap

**I18N-50 · L · regression test** — add to `tests/test_translations.py`: placeholder-set parity per key, `**`/backtick
parity, and "en value differs from locale value unless whitelisted" (catches I18N-23/-27-style leftovers).

---

## 2. Glossary (core terms per language) — deviations marked ⚠

| Term (en) | de | cs | sk | pl | sl | fr | it | es | pt |
|---|---|---|---|---|---|---|---|---|---|
| blinds | Jalousien | žaluzie | žalúzie | rolety | senčila | volets ⚠(stores?) | tapparelle ⚠(veneziane?) | persianas | persianas |
| comfort / eco / away | Komfort / Eco / Abwesend | komfort / eco / absence | komfort / eco / neprítomnosť | komfort / eco / nieobecność | udobje / eko / odsotnost | confort / éco / absent | comfort / eco / assente | confort / eco / ausente | conforto / eco / ausente |
| season mode | Jahreszeit-Modus | sezónní režim | sezónny režim | tryb sezonu | sezonski način | mode saisonnier | modalità stagionale | modo de temporada | modo de estação |
| heating / cooling | Heizen / Kühlen ⚠(Heizung/Kühlung in :31) | topení / chlazení ⚠(vytápění :31) | kúrenie / chladenie ⚠(vykurovanie :31) | ogrzewanie / chłodzenie | ogrevanje / hlajenje | chauffage / refroidissement | riscaldamento / raffreddamento ⚠(raffrescamento :31) | calefacción / refrigeración | aquecimento / arrefecimento |
| home state | Zuhause-Status | stav domácnosti | stav domácnosti | stan domu | stanje doma | état de la maison | stato casa | estado del hogar | estado da casa |
| at home / night / work / holiday | Daheim ⚠ / Nacht / Arbeit / Urlaub | Doma / Noc / Práce / Dovolená | Doma / Noc / Práca / Dovolenka | W domu / Noc / Praca / Wakacje | Doma / Noč / Delo / Dopust | À la maison / Nuit / Travail / Vacances | A casa / Notte / Lavoro / Vacanza | En casa / Noche / Trabajo / Vacaciones | Em Casa ⚠ / Noite / Trabalho / Férias |
| door opener | Türöffner | otvírač dveří | otvárač dverí | otwieracz drzwi | odpiralnik vrat | gâche / ouverture de porte | apriporta | abrepuertas | trinco / abertura da porta |
| doorbell (ring) | Türklingel (Klingeln) | zvonek (zvonění) | zvonček (zvonenie) | dzwonek (Dzwonek ⚠) | zvonec (zvonjenje) | sonnette (sonnerie) | campanello (Suoneria ⚠) | timbre (llamada) | campainha (toque) |
| recording | Aufnahme | nahrávání | nahrávanie | nagrywanie | snemanje | enregistrement | registrazione ⚠(also "log" at :448) | grabación | gravação |
| snapshot | Schnappschuss | snímek | snímka | migawka | posnetek ⚠(= recording too) | instantané | istantanea | instantánea | captura |
| weather station | Wetterstation | meteostanice | meteostanica | stacja pogodowa | vremenska postaja | station météo | stazione meteo | estación meteorológica | estação meteorológica |
| Engine ID | Engine-ID | Engine ID | Engine ID | Engine ID | Engine ID | Engine ID | Engine ID | Engine ID | Engine ID |
| remote access | Fernzugriff | vzdálený přístup | vzdialený prístup | dostęp zdalny | oddaljen dostop | accès distant | accesso remoto | acceso remoto | acesso remoto |
| polling / poll interval | Abfrage / Abfrageintervall | dotazování ⚠(HTTP polling :117) | dopytovanie ⚠(HTTP polling :117) | odpytywanie | poizvedovanje ⚠(opazovanje :419-423) | interrogation ⚠(sondage :117) | polling | sondeo | consulta ⚠(sondagem, polling) |
| non-dimmable | nicht dimmbar | nestmívatelná | nestmievateľné | bez ściemniania | brez zatemnjevanja | non graduables | non dimmerabili | no regulables | não reguláveis |
| relay outputs | Relaisausgänge | výstupy relé | výstupy relé | wyjścia przekaźników | relejni izhodi ⚠(Relejna) | sorties relais | uscite relè | salidas de relé | saídas de relé |
| connected (state) | Verbunden | Připojeno | Pripojené | Połączono | Povezano | Connecté | Connesso | Conectado | Conectado ⚠(Ligado :184) |

## 3. Address form / gendering per language

| Lang | Majority | Outliers |
|---|---|---|
| de | Sie | none; service descriptions mix 3rd person/infinitive (I18N-21). No gendered person nouns in UI. |
| cs | vykání | none |
| sk | vykanie | none |
| pl | informal 2nd sg (HA convention) | none ("Twoim" capitalised once at :99 — acceptable) |
| sl | vikanje | informal imperative in service/debug descriptions, mixed in :17 (I18N-36) |
| fr | vous | none |
| it | tu | weather descriptions :467-468 impersonal infinitive (I18N-40) |
| es | usted | none (regional vocabulary mix, I18N-43) |
| pt | formal (você/3rd person) | none (pt-PT/pt-BR vocabulary mix, I18N-45) |

## 4. Truncation

Longest translated entity/selector/service-name strings are ≤49 chars (es "Acceso remoto (a través de
my.evon-smarthome.com)", pl "Wszystkie klimatyzacje w trybie nieobecności" = 44) — no realistic truncation
risk; weather entity names combine with the station device name ("Wetterstation Dining Max. Temperatur
heute") but stay within HA's normal card width.
