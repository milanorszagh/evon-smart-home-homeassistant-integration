# AGENTS.md - AI Agent Guidelines for Evon Smart Home

**IMPORTANT FOR CLAUDE:** This is the primary reference document. Always check this file first when working with this codebase. The Evon MCP server is available for direct API queries - prefer using it over writing scripts.

**Commit messages:** Do not add Co-Authored-By lines to commit messages.

**Before committing:** Always run `ruff check custom_components/evon/ tests/ && ruff format --check custom_components/evon/ tests/` to catch linting/formatting issues before they fail CI. Use `--fix` and `ruff format` to auto-fix.

**GitHub Releases:** Do NOT include the version number in the release title. HACS automatically prepends the tag name (e.g., `v1.19.2 - `), so including it in the title creates duplication like `v1.19.2 - v1.19.2 — Fix ...`. Use only a descriptive title, e.g., `--title "Fix double-click detection"`.

This document provides critical information for AI agents working with this codebase.

## Project Overview

This repository contains two integrations for Evon Smart Home systems. **Branding note (October 2026):** evon Smart Home was taken over by Schrack Technik; `evon-smarthome.com` now redirects to `building.schrack.at` and the product/app is being renamed *Schrack Smart Building*. Do NOT rename the integration domain (`evon`), entity IDs, `manufacturer="Evon"`, or the repository because of this — only user-facing links/descriptions mention Schrack. The remote relay `my.evon-smarthome.com` is still live (verified 2026-10-12); every remote URL (API base, WS host, Origin, login) derives from `EVON_REMOTE_HOST` in `const.py` — a source-inspection test (`test_no_relay_url_literals_in_ws_client`) keeps it that way, so a future relay move is a one-line change.

Integrations:
- **MCP Server** (`src/index.ts`) - TypeScript-based Model Context Protocol server
- **Home Assistant Integration** (`custom_components/evon/`) - Python-based HA custom component

## Documentation Structure

**IMPORTANT**: When updating documentation, put content in the correct file based on audience:

| File | Audience | Content |
|------|----------|---------|
| **README.md** | End users | Installation, features, configuration, platform descriptions (user-friendly, no internal details), one-line version highlights |
| **CHANGELOG.md** | Everyone | The detailed version history in [Keep a Changelog](https://keepachangelog.com/) format: one section per version with Breaking / Added / Changed / Fixed / Project bullets |
| **DEVELOPMENT.md** | Developers | Architecture, API reference, device classes, methods, code patterns, testing, MCP server setup |
| **AGENTS.md** | AI agents | Critical API knowledge, debugging tips, gotchas, implementation patterns |
| **RELEASING.md** | Maintainers | The release recipe: regular release from `main`, hotfix release from a previous tag, HACS compatibility, version numbering, release checklist |
| **docs/*.md** | Developers | Deep dives: `BLIND_TILT_BEHAVIOR.md`, `ENERGY_STATISTICS.md`, `WEBSOCKET_API.md` (reverse-engineered WS protocol), `INTERCOM_AUDIO.md` (user-facing setup guide, linked from the README: optional SIP two-way-audio + doorbell-notification setup, not integration code), `CODE_ANALYSIS_BACKLOG.md` (open analysis/mypy findings); `docs/plans/` and `docs/superpowers/` are historical 2026 design plans/specs, not current guidance |

### What Goes Where

| Content Type | File |
|--------------|------|
| How to install/configure | README.md |
| What features are supported | README.md |
| API endpoints and methods | DEVELOPMENT.md |
| Internal property values (e.g., ModeSaved) | DEVELOPMENT.md, AGENTS.md |
| Password encoding details | DEVELOPMENT.md |
| Debugging tips and gotchas | AGENTS.md |
| Code patterns and examples | DEVELOPMENT.md, AGENTS.md |
| MCP tools/resources tables | DEVELOPMENT.md |
| Release steps (version bump, tagging, GitHub release, hotfix) | RELEASING.md |
| Long-form protocol/behaviour write-ups | docs/*.md |
| Version history (one line per version) | README.md |
| Version history (detailed, per version) | CHANGELOG.md |

### Guidelines

1. **README.md should be user-friendly** - No internal implementation details, no API property names, no code examples
2. **DEVELOPMENT.md is for developers** - Technical details, API reference, code patterns
3. **AGENTS.md is for AI agents** - Critical knowledge that prevents mistakes, debugging tips, gotchas
4. **Keep formatting consistent** - Use tables for structured data, code blocks for examples
5. **Update version history** - One line in README.md, the detailed section in CHANGELOG.md (never a blob of prose: bullets under Breaking / Added / Changed / Fixed / Project)
6. **Don't duplicate** - Link to other docs instead of copying content

## Remote Access API - CRITICAL

Local (`http://{local-ip}`, direct LAN, recommended) and remote (`https://my.evon-smarthome.com`, relay server) connections share the same API methods — the relay proxies to the local system — but **log in differently**. Full header/URL reference: [DEVELOPMENT.md → Remote Authentication](DEVELOPMENT.md#remote-authentication).

Agent-critical gotchas:
- **The remote login URL is `https://my.evon-smarthome.com/login` — at the ROOT, NOT `/{engine-id}/login`.** The Engine ID goes into the `x-elocs-relayid` header only.
- Remote login also requires the headers `x-elocs-sessionlogin: true` and `X-Requested-With: XMLHttpRequest` (local login needs only `x-elocs-username` / `x-elocs-password`).
- After login the Engine ID *does* appear in the path: `https://my.evon-smarthome.com/{engine-id}/api/instances/...` vs. local `http://{local-ip}/api/instances/...`.
- Engine ID: 4–12 alphanumeric characters from the Evon system settings (e.g. `123456`); validated in both the config flow and `api.py`.
- Every remote URL (API base, WS host, Origin, login) derives from `EVON_REMOTE_HOST` in `const.py` — never hardcode the relay host.

---

## Critical API Knowledge

### Brightness Control - IMPORTANT

**DO NOT use `BrightnessSetInternal`** - this sets an internal value but does not change the physical light brightness.

**USE `BrightnessSetScaled`** (canonical name) - this is the correct method that controls the actual physical brightness. The HTTP fallback translates this to `AmznSetBrightness` automatically.

Similarly, when **reading** brightness:
- `Brightness` property = internal value (incorrect)
- `ScaledBrightness` property = actual physical brightness (correct)

### Blind Control Methods - CRITICAL

**Movement methods:**
- **USE `Open`** - moves blind up (opens)
- **USE `Close`** - moves blind down (closes)
- **USE `Stop`** - stops movement
- **DO NOT use `MoveUp` or `MoveDown`** - these methods DO NOT EXIST and will return 404

**Position control:**
- **USE `SetPosition`** (canonical name) - sets blind position (0-100). The HTTP fallback translates this to `AmznSetPercentage` automatically.
- **USE `SetAngle`** - sets tilt angle (0-100)

Position convention in Evon:
- `0` = fully open (blind up)
- `100` = fully closed (blind down)

Note: Home Assistant uses the inverse (0=closed, 100=open), so conversion is needed.

### Climate Control - Three Distinct Concepts

**IMPORTANT**: Climate control involves THREE separate concepts that must not be confused:

| Concept | Name in HA | Scope | Writable | API Property |
|---------|------------|-------|----------|--------------|
| **Season Mode** | `select` entity | Whole house | Yes | `Base.ehThermostat.IsCool` |
| **Preset** | `preset_mode` | Per room | Yes | `ModeSaved` / `MainState` |
| **Climate Status** | `hvac_action` | Per room | **No** | Read-only |

---

### Season Mode (Global Heating/Cooling) - VERIFIED

The **Season Mode** controls whether the entire house is in heating (winter) or cooling (summer) mode.

> **Centrally managed buildings:** on the reference system (a high-rise with ~340 apartments) a
> write to `IsCool` is accepted but the controller switches back to the building's central
> setting. Keep the select writable anyway — on a single-house installation it is the real switch.

**API Endpoint:**
```
PUT /api/instances/Base.ehThermostat/IsCool
Content-Type: application/json
Body: {"value": false}  // HEATING (winter)
Body: {"value": true}   // COOLING (summer)
```

**Reading current state:**
```
GET /api/instances/Base.ehThermostat
→ IsCool: false = heating, true = cooling
```

**How it works:**
1. Setting `IsCool` switches ALL climate devices simultaneously
2. Each device's `CoolingMode` property reflects the global setting
3. Changes propagate immediately
4. **Preset values change** when season mode changes (see below)

---

### Preset (Per-Room Temperature Mode)

Each room can be set to one of three presets: **comfort**, **eco**, or **away**.

These preset names match Home Assistant's built-in presets for better UI icons. The actual behavior depends on the current Season Mode.

**CRITICAL**: Preset values in `ModeSaved` differ based on Season Mode!

| Preset | HEATING Mode | COOLING Mode | Description |
|--------|--------------|--------------|-------------|
| **comfort** | `4` | `7` | Normal comfortable temperature |
| **eco** | `3` | `6` | Energy saving (slightly less comfortable) |
| **away** | `2` | `5` | Protection mode (see below) |

**Temperature targets by preset:**
| Preset | Heating (Winter) | Cooling (Summer) |
|--------|------------------|------------------|
| comfort | 24°C | 25.5°C |
| eco | 22.5°C | 24.9°C |
| away | 18°C | 29°C |

**About the `away` preset:**
The `away` preset provides protection appropriate to the current season:
- **Heating mode**: Freeze protection - maintains minimum 18°C to prevent pipes from freezing
- **Cooling mode**: Heat protection - maintains maximum 29°C to prevent overheating

This is the same preset in both seasons, but Evon automatically adjusts its behavior based on what protection is needed.

**API - Setting presets** (works in both modes):
- `WriteDayMode` → sets comfort
- `WriteNightMode` → sets eco
- `WriteFreezeMode` → sets away/protection

**API - Reading preset:**
```python
# Check ModeSaved first, fall back to MainState; neither present → comfort of the season
mode_saved = details.get("ModeSaved", details.get("MainState", 7 if season_is_cooling else 4))

# Map to preset name (must account for season mode!)
if is_cooling_mode:
    preset_map = {5: "away", 6: "eco", 7: "comfort"}
else:
    preset_map = {2: "away", 3: "eco", 4: "comfort"}
```

**Device type differences:**
| Device Type | Class Name | Preset Property |
|-------------|------------|-----------------|
| ClimateControlUniversal | Contains `Heating.ClimateControlUniversal` | `ModeSaved` |
| ClimateControl/Thermostat | `SmartCOM.Clima.ClimateControl` | `MainState` |

---

### Climate Status (Per-Room Activity) - READ-ONLY

`hvac_action` reports what the room's climate system is doing. It is **read-only** and derived in `climate.py` (`hvac_action` property) from two Evon properties that the climate processor (`coordinator/processors/climate.py`) exposes as `is_on` ← `IsOn` and `is_cooling` ← `CoolingMode`:

| `IsOn` | `CoolingMode` | `hvac_action` |
|--------|---------------|---------------|
| `false` | any | `off` (`HVACAction.OFF`) |
| `true` | `false` | `heating` |
| `true` | `true` | `cooling` |

There is **no `idle`** state — the entity only distinguishes off (`IsOn` false) from heating/cooling (`IsOn` true, split by `CoolingMode`, which mirrors the global Season Mode). It returns `None` only when the entity has no coordinator data.

### Bathroom Radiators - SwitchOneTime ON, Switch (toggle) OFF

Bathroom radiators (`Heating.BathroomRadiator`) are electric heaters with timer functionality:

1. **On**: `SwitchOneTime` — idempotent, (re)starts the `EnableForMins` timer (`EvonApi.turn_on_bathroom_radiator()`; the MCP `bathroom_radiator_control` tool uses it too)
2. **Off**: `Switch` (toggle), sent **only after confirming `Output` is true** — `SwitchOff` is acknowledged but does nothing. A toggle is not idempotent: `Switch` is marked `WsControlMapping.idempotent=False` and is sent at most once (see Note #6)
3. **Off while a turn-on is unconfirmed**: `EvonBathroomRadiatorSwitch.async_turn_off()` raises `HomeAssistantError` ("turn-on not confirmed yet") instead of toggling (a lost turn-on would make the toggle switch it ON) or silently skipping (it would keep heating). The double-tap guard (`_optimistic_is_on is False`) expires with the 30 s optimistic backstop; a failed turn-off rolls back and still arms the recheck, because the toggle may have run
4. **Timer-based**: When turned on, runs for `EnableForMins` duration (default 30 minutes)
5. **State properties**:
   - `Output` - current on/off state
   - `NextSwitchPoint` - minutes remaining until auto-off
   - `EnableForMins` - configured duration

```javascript
// Turn a bathroom radiator on (idempotent)
await callMethod("BathroomRadiator1", "SwitchOneTime");
// Turn it off: toggle, ONLY when Output is true
await callMethod("BathroomRadiator1", "Switch");
```

### Home State Control - SIMPLE AND RELIABLE

The `System.HomeState` class controls home-wide modes. Key points:

1. **Finding states**: Filter by `ClassName === "System.HomeState"` and skip IDs starting with `System.`
2. **Reading active state**: Check the `Active` property on each state instance
3. **Changing state**: Call `Activate` method on the desired state instance
4. **State IDs are fixed**: `HomeStateAtHome`, `HomeStateHoliday`, `HomeStateNight`, `HomeStateWork`
5. **HA select options are lowercase keys, not the Evon IDs** (since v1.23.0): the `home_state` select exposes `at_home`, `night`, `work`, `holiday` — the keys of `HOME_STATE_MAP` in `const.py` — because hassfest requires translation keys to match `[a-z0-9-_]+`. `select.py` maps keys ↔ Evon IDs (`home_state_option_for_id()` derives a key for unknown IDs, e.g. `HomeStateMyParty` → `my_party`). The raw Evon IDs were accepted with a deprecation warning from v1.23.0 to v1.24.x; v1.25.0 removed that shim, so `select.select_option` with `HomeStateNight` now fails HA's option validation like any invalid value (`ServiceValidationError`). Do not "fix" the select back to raw IDs, and do not bring the shim back.

```javascript
// Example: Switch to night mode
await callMethod("HomeStateNight", "Activate");
```

### Physical Buttons (SmartCOM.Switch) - WebSocket Event Entities

Physical wall buttons (`SmartCOM.Switch` class) are exposed as **HA event entities** with press type detection:

1. **WebSocket events**: Buttons fire `ValuesChanged` events with `IsOn` property (`True` on press, `False` on release)
2. **Press type detection**: The standalone `ButtonPressDetector` class (`coordinator/button_press.py`) detects single press, double press, and long press based on timing
3. **WebSocket-only**: No HTTP polling fallback — buttons only work when WebSocket is connected
4. **Configurable double-click delay**: Users can adjust the detection window (0.2–1.4s, default 0.8s) via integration options

**What this means for agents:**
- Button entities are created by `EvonButtonEvent` in `event.py` with `_entity_type = ENTITY_TYPE_BUTTON_EVENTS`
- The processor (`process_button_events`) creates entities from the `/instances` list — no HTTP detail fetch needed
- `ButtonPressDetector` is a standalone class with no HA dependencies, initialized lazily via `_get_button_detector()`
- The detector uses `on_press`, `schedule_timer`, and `on_timeout` callbacks for decoupled integration
- Press detection flows: coordinator `_handle_button_press()` → detector → `_fire_button_event()` (on_press) / `_button_press_timeout()` (on_timeout)
- Bus event `evon_button_press` is fired with `device_id`, `name`, and `press_type`
- Device triggers are available for automation (single/double/long press per button)
- `SmartCOM.Light.Light` (relay outputs) are exposed as HA light entities with `ColorMode.ONOFF` (not switches)

**Verified on hardware:**
- Button instances fire WebSocket events reliably
- Single press ~190ms, double press detection within configurable delay window (default 0.8s), long press ≥1.5s (`BUTTON_LONG_PRESS_THRESHOLD`; a hold of exactly the threshold is a long press)
- The Evon controller sends 4 different WS patterns for double-press: `True,True,False` (coalesced release), `True,False,False` (coalesced press), `True,False,True,False` (standard 4-event), and `False,True,False` (swallowed first True — controller drops the first press-down). All 4 patterns are handled by the detector.

**Detector rules (do not regress):**
- Every press-down (`True`) cancels the pending single/double timer but keeps the release count; the timer is re-armed on the release. A second click held past the window is therefore still one double press, not a single press followed by another.
- A repeated release (`False` with no open press) within the double-click window after a **long press** is ignored (re-sent value) — it is not the swallowed-first-`True` pattern and must not produce a phantom single press.
- A click followed by a long hold reports the click first (`single_press`/`double_press`), then `long_press`. Both are fired inside one WS update, so `_fire_button_event` keeps the first in `prev_event_type` and `EvonButtonEvent` triggers it (with a state write of its own) when `last_event_id` advanced by 2 — otherwise the event entity only saw `long_press`. A press-down that cancels a pending decision arms a `STALE_PRESS_TIMEOUT` (10 s) fallback: if the release is lost, the pending click is reported and the open press cleared, so it cannot turn a much later press into a double press.
- **The subscription snapshot is not a press.** `RegisterValuesChanged(..., getInitialValues=True)`
  makes the controller push the current `IsOn=False` of every button **before** it answers the
  request. Fed to the detector each one is a lone release (the swallowed-first-`True` pattern) and
  fired a `single_press` on **every** button after every (re)subscribe (34 buttons × 3 reconnects
  in one night on the reference system, journal 2026-11-14/15). `EvonWsClient.receiving_initial_values`
  is True while such a request awaits its reply; `_handle_ws_values_changed()` still stores the
  value but does not feed it to `handle_event`. A released snapshot discards only an unfinished
  first press. Preserve pending clicks and a hold that is still down. A real press inside that
  ~0.5 s window is lost.
- Only check the age of an unfinished first press on a new press-down. Expiring it on a timer
  would turn a genuine hold longer than `STALE_PRESS_TIMEOUT` into a single press on release.
- The timeout path is copy-on-write like a WS update (`_button_press_timeout()` copies the entity dict, lets the detector write the event fields, swaps it in via `_replace_entity()` and stamps `_ws_update_timestamps`, so a later poll keeps the event fields).
- Device triggers (`device_trigger.py`) pass their event config through `event_trigger.TRIGGER_SCHEMA` before attaching. Without it the raw `event_type` string was iterated character by character and Evon device triggers (buttons, doorbell) **never fired** (fixed in 1.25.0).

### Method Naming Convention

The codebase uses **WS-native method names as canonical names** everywhere. The HTTP API uses "Amzn"-prefixed equivalents, but the translation is handled automatically by `get_http_method_name()` (Python) and `CANONICAL_TO_HTTP_METHOD` (TypeScript).

| Canonical (WS-native) | HTTP API Equivalent | Used For |
|---|---|---|
| `SwitchOn` | `AmznTurnOn` | Lights |
| `SwitchOff` | `AmznTurnOff` | Lights |
| `BrightnessSetScaled` | `AmznSetBrightness` | Light brightness |
| `SetPosition` | `AmznSetPercentage` | Blind position |
| `SetAngle` | `SetAngle` | Blind tilt |

Relay outputs (`SmartCOM.Light.Light`) are light entities and use the same `SwitchOn`/`SwitchOff` WS control as dimmable lights.

## WebSocket Control - CRITICAL FINDINGS

Device control goes over WebSocket first (`CallMethod`/`SetValue`), with HTTP as the fallback, for faster, more responsive operation. **There are important traps to avoid.**

### What Works via WebSocket

| Device | Method | WebSocket Call | Notes |
|--------|--------|----------------|-------|
| Light On | `SwitchOn` | `CallMethod [instanceId.SwitchOn, []]` | ✅ Explicit on - PREFERRED |
| Light Off | `SwitchOff` | `CallMethod [instanceId.SwitchOff, []]` | ✅ Explicit off - PREFERRED |
| Light Brightness | `BrightnessSetScaled` | `CallMethod [instanceId.BrightnessSetScaled, [brightness, transition]]` | ✅ transition=0 for instant |
| Blind Open/Close/Stop | `Open/Close/Stop` | `CallMethod [instanceId.Open, []]` | ✅ Verified |
| Blind Position+Tilt | `MoveToPosition` | `CallMethod [instanceId.MoveToPosition, [angle, position]]` | ✅ Angle comes FIRST! |
| Climate Temperature | `WriteCurrentSetTemperature` | `CallMethod [instanceId.WriteCurrentSetTemperature, [value]]` | ✅ Verified working |
| Climate Comfort | `WriteDayMode` | `CallMethod [instanceId.WriteDayMode, []]` | ✅ Verified working |
| Climate Eco | `WriteNightMode` | `CallMethod [instanceId.WriteNightMode, []]` | ✅ Verified working |
| Climate Away | `WriteFreezeMode` | `CallMethod [instanceId.WriteFreezeMode, []]` | ✅ Verified working |
| Season Mode | `IsCool` | `SetValue [Base.ehThermostat, "IsCool", bool]` | ✅ true=cooling, false=heating |
| All lights off / on | `SwitchAllOff` / `SwitchAllOn` | `CallMethod [Base.ehLight.SwitchAllOff, []]` | ✅ Group object is `Base.ehLight` (NOT `Base.bLight`); answered with a Callback in ~50ms, so not fire-and-forget |
| Intercom door opener | `SwitchOnFor` | `CallMethod [Intercom2N1000.SwitchOnFor, ["2"]]` | ✅ Sent via `EvonWsClient.call_method_checked()` by `EvonApi.open_intercom_door()` → `_send_once_over_ws()`, which falls back to HTTP **only** when the frame was provably not sent (no WS / unknown class / `EvonWsNotConnectedError` — also raised when `send_str` itself fails — / too-many-pending `EvonWsError`); after a WS timeout (`EvonWsTimeoutError`) or a disconnect while waiting for the reply (`EvonWsConnectionLostError`, deliberately *not* a subclass of `EvonWsNotConnectedError`) it raises `EvonApiError` instead of re-sending, because a second pulse would release the door again. Pulse seconds as a STRING (mirrors the HTTP body `["2"]`); Callback in ~35ms. `DoorOpenTriggered`/`IsDoorOpen` do NOT flip on the pulse — they follow the door contact. Pulse length = `door_open_seconds` option (default 2, 1–30). `Security.Door` has no opener of its own: its button calls the intercom named in `IntercomInstanceName` |

### What Does NOT Work via WebSocket

| Device | Trap | What Happens |
|--------|------|--------------|
| **Relay outputs** (`SmartCOM.Light.Light`) | `SetValue` on the state property or `CallMethod Switch([bool])` | Unreliable — relay outputs are lights: use `CallMethod SwitchOn`/`SwitchOff` exactly like dimmable lights (`LIGHT_MAPPINGS`; `SWITCH_MAPPINGS` in `ws_control.py` carries the same two methods) |
| **Blind Position** | `SetValue Position` | Updates UI value but hardware doesn't move, then reverts |
| **Light** | `CallMethod AmznTurnOn/Off` | Returns success but hardware doesn't respond |
| **Light** | `Switch([true/false])` | Inconsistent - may toggle instead of set state on some devices |

### TRAP #1: CallMethod Format

**WRONG format (looks correct but doesn't trigger hardware):**
```json
{"args": ["SC1_M09.Blind2", "Open", []], "methodName": "CallMethod"}
```

**CORRECT format (method appended to instance ID with dot):**
```json
{"args": ["SC1_M09.Blind2.Open", []], "methodName": "CallMethod"}
```

### TRAP #2: Light Control Methods - Use SwitchOn/SwitchOff

The Evon webapp exposes multiple light control methods, but only some work reliably:

**WRONG (inconsistent behavior, may toggle instead of setting state):**
```json
{"args": ["SC1_M01.Light3.Switch", [true]], "methodName": "CallMethod"}
```

**WRONG (doesn't trigger hardware via WebSocket):**
```json
{"args": ["SC1_M01.Light3.AmznTurnOn", []], "methodName": "CallMethod"}
```

**CORRECT (explicit on/off, no ambiguity):**
```json
{"args": ["SC1_M01.Light3.SwitchOn", []], "methodName": "CallMethod"}
{"args": ["SC1_M01.Light3.SwitchOff", []], "methodName": "CallMethod"}
{"args": ["SC1_M01.Light3.BrightnessSetScaled", [75, 0]], "methodName": "CallMethod"}
```

### TRAP #3: Blind MoveToPosition Parameters

**IMPORTANT: Angle comes FIRST, then position!**
```json
{"args": ["SC1_M09.Blind2.MoveToPosition", [angle, position]], "methodName": "CallMethod"}
```

The integration caches angle and position separately so:
- Position changes → `MoveToPosition([cached_angle, new_position])`
- Tilt changes → `MoveToPosition([new_angle, cached_position])`

### Note #4: Relay Output Control

Relay outputs (`SmartCOM.Light.Light`) are exposed as **light entities** with `ColorMode.ONOFF` (no dimming). They use `SwitchOn`/`SwitchOff` via WebSocket CallMethod, same as dimmable lights. HTTP fallback translates to `AmznTurnOn`/`AmznTurnOff`.

**Important naming distinction:** `SmartCOM.Switch` is NOT a relay — it's the Evon class for physical wall buttons (Tasters), exposed as event entities. Relay outputs use class `SmartCOM.Light.Light` and appear as on/off lights in HA.
```
// WebSocket (preferred):
CallMethod instanceId.SwitchOn([])
// HTTP fallback:
POST /api/instances/{relay_id}/AmznTurnOn
```

### TRAP #5: Non-Dimmable Lights in Light Groups

When a non-dimmable light (e.g., Evon relay controlling power for a combined light with Govee) is part of a light group:
- Brightness changes trigger `turn_on()` on all group members
- The non-dimmable light receives `turn_on()` WITHOUT brightness parameter
- The integration skips the API call if the light is already on (avoids unnecessary traffic)

This is handled automatically in `light.py` - non-dimmable lights that are already on will not receive WebSocket commands when brightness changes on the group.

### Note #6: The Controller Executes a Session's Requests Serially

Verified 2026-10-13 from HA's journal and a live experiment (docs/WEBSOCKET_API.md →
*Request Processing Is Serial*): `CallWithReturn` replies arrive strictly in sequence order,
and each real command is executed before the next one is started — a light `SwitchOff`
with a fade takes 0.1–1.3 s, a `HomeState*.Activate` ~7 s, a `SwitchOff` on a light that is
already off ~5 ms. A burst of 16 light commands after a home-state change therefore pushes
the last requests past the 10 s timer; they then "fail", fall back to HTTP (which succeeds
only because the queued WS commands are executing anyway) and their late replies are
logged as unknown sequence ids. `EvonApi` bounds WS control requests with
`asyncio.Semaphore(WS_CONTROL_MAX_IN_FLIGHT)` (2) around `_try_ws_control()`, `_send_once_over_ws()`
(the door-opener `SwitchOnFor` and every other non-idempotent command) and the
season-mode `SetValue`; subscriptions and `GetInstances` are not bounded. Raising the
limit does not speed anything up (the controller is the bottleneck); it only brings the
timeouts back. The HTTP fallback after a WS timeout re-sends the command — harmless for
idempotent commands such as `SwitchOff`, wrong for the rest. Commands whose repetition changes
the result are marked `WsControlMapping(..., idempotent=False)` in `ws_control.py`: the radiator
`Switch` (toggle), scene `Execute` and the intercom `SwitchOnFor`. `EvonApi.call_method()` (and
therefore every caller, including the generic path) sends those through `_send_once_over_ws()`:
at most once, HTTP only when the frame provably never left, otherwise `EvonApiError` (see the
door-opener row in the table above). A new toggle- or pulse-style mapping must set
`idempotent=False`. `evon.all_lights_off`
therefore sends one `Base.ehLight.SwitchAllOff` (`EvonApi.all_lights_off()`, the frame the web
app's button sends) and only falls back to the per-light loop when that call raises.

### Note #7: The Safety-Net Poll Is Cheap by Design

With the WebSocket connected the coordinator still polls every `WS_POLL_INTERVAL` (120 s since
October 2026, 60 s before). Before that that poll fetched the details of **every** instance on the controller (930 on the
reference system, up to 100 in parallel through HA's shared aiohttp session) and took 20–25 s;
during that window the controller neither delivered the camera's `image_path` WS event within
5 s nor served the snapshot GET within 10 s, so the live view froze for ~15 s of every minute
(109 of 109 image-fetch timeouts in a 26 h journal fell inside a poll window). Rules:

- `select_instances_for_detail_fetch()` (`coordinator/__init__.py`) fetches details only for
  **named** instances of classes that `ws_mappings.get_entity_type()` maps to an entity type
  (minus WS-only buttons) plus `Base.ehThermostat` — 63 entity instances + `Base.ehThermostat` = 64 instead of 930. Rooms, scenes,
  `System.Notification`, `Logic.*`, unnamed templates/channels etc. are never fetched. A new
  device class must therefore be in `CLASS_TO_TYPE` (or the substring rules in
  `get_entity_type`) **before** its processor can see any details, and every processor must
  keep skipping unnamed instances.
- Detail GETs run under `asyncio.Semaphore(POLL_DETAIL_MAX_IN_FLIGHT)` (8). Measured
  2026-10-15: the controller serves these (property-heavy) instance GETs at ~12/s whatever the
  concurrency (4 → 6/s, 8 → 12/s, 16 → 13/s; ~150 ms each when idle, 0.5–3 s under the burst),
  so a poll costs ~5 s of controller saturation and a wider semaphore buys nothing. The camera
  may still miss one 5 s `image_path` wait inside that window — hence the 120 s interval.
  Future option if that is still too much: the WS `GetInstances` call returns every property of
  all instances of a class in one reply (docs/WEBSOCKET_API.md), i.e. ~12 calls instead of 64.
- Smart meters are **field-merged** in `_merge_ws_updates_into_poll_result()`: only the keys a
  WS event updated *during the poll* come from the WS entity (per-key monotonic timestamps in
  `_ws_key_update_timestamps`, recorded for meters only); every other key — poll-only inputs
  (`feed_in`, …), poll-derived values (`energy_today_calculated`,
  `energy_this_month_calculated`) and WS keys the controller did not push (e.g. the
  `EnergyDataMonth` array shifted at midnight) — comes from the poll. Replacing the whole dict
  with the poll's snapshot regressed the `total_increasing` `energy` counter by 0.1 kWh once
  (recorder warning "not strictly increasing", 2026-10-14); taking *all* WS keys whenever any
  event landed (meters push every few seconds) would stop the poll from refreshing the rest.
- **Is the poll ever needed?** `_record_poll_corrections()` counts values the poll changed on
  WS-covered entities that had no WS event during the poll (1:1 mapped keys only — derived
  values such as the meter's summed `power` differ from HTTP by float rounding), logs them at INFO
  (`Poll corrected N value(s) the WebSocket did not deliver: …`) and exposes `poll_count`,
  `last_poll_duration_seconds`, `last_poll_instances_fetched`, `poll_corrections`,
  `last_poll_correction`, `last_poll_correction_at` as attributes of the WebSocket status sensor
  (also in the diagnostics export). Check these before changing `WS_POLL_INTERVAL`.
- **Failed detail GETs never blank an entity.** `_carry_over_failed_instances()` puts the previous
  entity dict back for every instance whose detail GET failed (the processors skip instances
  without details, so the entity went `unknown` and its WS events were dropped as "unknown
  instance"). A failed `Base.ehThermostat` GET keeps the previous `season_mode` (heating is only
  the first-poll default). If **every** detail GET fails, the poll raises
  `EvonConnectionError` — a failed poll that keeps the cached data and counts towards the
  connection-failure repair — instead of a "success" with empty lists. An `EvonAuthError` from
  a detail GET is re-raised after the gather (credential failure wins over a rate limit), so it
  reaches reauth. Exception: a **403** on an API call raises `EvonForbiddenError` (an
  `EvonAuthError` subclass) — a missing permission on that one object, which reauth cannot fix —
  and the poll treats it as a per-instance miss (warning), not as a credential failure.
- **Cached data expires after 10 minutes.** `_handle_api_error()` returns
  `_last_successful_data` for a failed poll only while `_data_fresh_at` (monotonic; set by
  every successful poll, by a failing poll while the WebSocket is connected, and at the
  moment the WebSocket disconnects) is younger than `STALE_DATA_UNAVAILABLE_AFTER` (600 s).
  After that it raises `UpdateFailed`, so every `CoordinatorEntity` turns unavailable; the
  next successful poll restores them. While the WebSocket is connected the cache never
  expires (the pushes keep it current). The connection-failure repair still appears after
  `CONNECTION_FAILURE_THRESHOLD` failures, independently. Do not go back to serving the
  cache forever — stale values looked live for as long as the controller was down.
- **Weather:** a station whose read failed in a 30 s tick keeps its previous values
  (`_async_weather_tick()` appends the last reading of known stations missing from the tick) —
  but only while its last successful read (`_weather_read_at[station_id]`, monotonic, stamped in
  `_poll_weather_stations()`) is younger than `STALE_DATA_UNAVAILABLE_AFTER` (600 s). After that
  the station drops out of the data and its sensors/binary sensors turn unavailable (via
  `EvonEntity.available`); the next good read brings it back. The device poll reuses
  `_weather_stations`, so it cannot resurrect a dropped station.
- **Services do not force a poll while the WebSocket is connected** (`_async_refresh_unless_ws()`
  in `__init__.py`): bulk light/blind/climate services and `set_home_state` rely on the WS push.
  `set_season_mode` always polls — `Base.ehThermostat.IsCool` is not pushed over the WebSocket.

### Note #8: WebSocket Reconnect and Request Bookkeeping

- **Reconnect backoff also after a server CLOSE.** When `_handle_messages()` returns because the
  server closed a session that had completed the handshake, `_run_loop()` sleeps before the next
  login (`WebSocket closed by the server after N s; reconnecting in X seconds`, WARNING). A
  connection that lasted `WS_STABLE_CONNECTION_SECONDS` (60) restarts the backoff at
  `DEFAULT_WS_RECONNECT_DELAY`; a quicker drop continues the backoff that was in force before
  the handshake (`_backoff_before_connect`). Without this the client re-logged in at network
  speed against a relay that kept dropping sessions.
- **Bounded handshake/close.** `ws_connect` runs under `asyncio.timeout(WS_CONNECT_TIMEOUT)` (15 s;
  the session default is 300 s and stalled the reconnect loop on a half-open TCP connect) with
  `ClientWSTimeout(ws_close=WS_CLOSE_TIMEOUT)` (10 s). A failed connect logs `WebSocket
  connection failed: …` at WARNING without traceback (traceback at DEBUG).
- **Stale-request cleanup** fails a pending future with `EvonWsTimeoutError` after **2× that
  request's own timeout** (`_pending_request_timeouts`; a 30 s subscribe is no longer killed
  after 20 s) — never `future.cancel()`, which reached the awaiting task as `CancelledError` and
  slipped past its `except Exception` handlers.
- **Disconnect while waiting** rejects pending futures with `EvonWsConnectionLostError` (the
  frame may have executed; see the door-opener row). A failed `send_str` raises
  `EvonWsNotConnectedError` (the frame never left; HTTP fallback is safe).
- **Robustness:** an exception in the connection-state callback is logged, not allowed to tear
  down a healthy connection; a malformed `ValuesChanged` entry is skipped without losing the
  other entries of the same table; `build_subscription_list()` skips unnamed instances
  (templates), like the poll's detail fetch.
- **`evon.reconnect_websocket` keeps `_instances_cache` and `_last_successful_data`.**
  `async_shutdown_websocket()` used to clear them, and `async_setup_websocket()` (called right
  after) subscribes the new client from `_instances_cache` — the socket came back connected
  but subscribed to nothing.
- Fire-and-forget refreshes and the statistics import run as
  `config_entry.async_create_background_task(...)`, so they are cancelled with the entry.

### Implementation Details

The codebase uses WS-native names as canonical method names everywhere. When the HTTP fallback is needed, `ws_control.get_http_method_name()` (Python) or `CANONICAL_TO_HTTP_METHOD` (TypeScript) translates them to HTTP names automatically.

See `custom_components/evon/ws_control.py` for the mapping configuration and `api.py` for the `_try_ws_control()` method that handles WebSocket-first control with HTTP fallback.

Tests documenting these findings are in `tests/test_ws_client.py` under `TestWebSocketControlFindings`.

## File Locations

### MCP Server
- Entry point: `src/index.ts`
- API client: `src/api-client.ts`
- Authentication: `src/auth.ts`
- WebSocket client: `src/ws-client.ts`
- Helpers: `src/helpers.ts`
- Configuration: `src/config.ts`, `src/constants.ts`, `src/types.ts`
- Tools: `src/tools/` (lights, blinds, climate, home-state, radiators, sensors, generic)
- Resources: `src/resources/` (lights, blinds, climate, home-state, radiators, summary)
- Compiled: `dist/`
- Build: `npm run build`

### Home Assistant Integration
- All files in: `custom_components/evon/`
- Entry point: `__init__.py`; constants: `const.py`; integration metadata: `manifest.json`
- API client: `api.py`
- Base entity: `base_entity.py`
- Data coordinator: `coordinator/` package
  - Main coordinator: `coordinator/__init__.py`
  - Button press detector: `coordinator/button_press.py` (standalone state machine, no HA dependencies)
  - Device processors: `coordinator/processors/` (lights, blinds, climate, switches, smart_meters, air_quality, valves, home_states, bathroom_radiators, scenes, security_doors, intercoms, cameras, button_events, weather)
- Platforms: `light.py`, `cover.py`, `climate.py`, `sensor.py` (temperature, energy, air quality, weather station, WS diagnostics incl. poll statistics), `switch.py`, `select.py`, `binary_sensor.py` (valves, security doors, intercoms, weather station, WS status), `button.py` (scenes, light identify, door openers for intercoms and linked security doors), `camera.py`, `image.py` (doorbell snapshots), `event.py` (physical buttons, doorbell)
- Config flow: `config_flow.py` (includes options and reconfigure flows)
- Repairs: `repairs.py` (`async_create_fix_flow` for the fixable stale-entities / relay-migrated issues — HA discovers fix flows only from this `<domain>/repairs.py` module, not from `config_flow.py`)
- WebSocket: `ws_client.py` (WebSocket client), `ws_control.py` (WebSocket control mappings), `ws_mappings.py` (WebSocket property mappings)
- Utilities: `statistics.py` (long-term energy statistics), `device_trigger.py` (device automation triggers), `diagnostics.py` (integration diagnostics), `camera_recorder.py` (snapshot→MP4 recording — a helper, not a platform), `recordings.py` (recordings folder inside HA's local media dir + one-time legacy migration, since 1.23.0), `recordings_view.py` (authenticated HTTP view serving camera recordings)
- UI strings: `strings.json` + `translations/` (10 languages: cs, de, en, es, fr, it, pl, pt, sk, sl — `tests/test_translations.py` enforces parity); `services.yaml` (service descriptions and selectors). Rules (enforced by source checks in `test_translations.py`):
  - **Entity names** come from `entity.<platform>.<translation_key>.name` — never `name="…"` in an `EntityDescription` or a `name` property. Smart-meter/air-quality sensors use `translation_key` = description key (one key per phase, `voltage_l1` …); snapshot images use `snapshot` with `translation_placeholders={"index": …}`; the snapshot device uses `DeviceInfo(translation_key="door_snapshots", translation_placeholders={"door": …})` → `device.door_snapshots.name` (the model string stays English, HA does not translate it). unique_ids never derive from the name.
  - **User-facing errors** (`HomeAssistantError` / `ServiceValidationError`) use `translation_domain=DOMAIN, translation_key=…, translation_placeholders=…` with the message in `strings.json` → `exceptions.<key>.message` (same `{placeholders}` as the raise site; raw error text goes into `{error}` untranslated). A new raise site needs a new key in all 11 files. Only internal safety checks (the recorder's path-escape errors) may keep a plain message.
  - **Failed device commands:** entities re-raise an `EvonApiError` as `raise self._command_error(err) from err` (`base_entity.py`): same exception class (so `except EvonApiError`/subclass handlers still match), translated `command_failed` with `{name}`/`{error}`. Keep `_rollback_optimistic_state()` before it.
- Frontend: `www/evon-camera-recording-card.js` (custom Lovelace card, served as a static path at `/evon/evon-camera-recording-card.js`). Besides the recording UI and the optional `door_button`, it has an optional **Talk** button (config `sip_extension`) that drives `window.sipCore` (answer incoming / hang up / dial the door) for the SIP intercom-audio stack — see `docs/INTERCOM_AUDIO.md`. That stack (Asterisk add-on + SIP Core + Tailscale HTTPS) is **not** part of the integration; the card only calls the global `sipCore` engine when `sip_extension` is set. The same file also defines `evon-live-clock`, a `picture-elements` badge that reads the camera's `image_last_updated` attribute (set in `camera.py` whenever `image_path` changes, i.e. per new frame, not per HA poll) and shows that frame's time and age; it must keep using that attribute, not the wall clock or `last_updated`, or it stops revealing a frozen feed. The attribute is in the camera's `_unrecorded_attributes`: it changes per frame, and recording it wrote a new attribute row (repeating `recent_recordings` / `saved_pictures`) for every frame of an open live view. After editing the card JS, bump the Lovelace resource URL `?v=` — the HA frontend service worker caches it even though it is served with `cache_headers=False`.

### Repository
- Docs: `README.md`, `DEVELOPMENT.md`, `AGENTS.md`, `CHANGELOG.md`, `RELEASING.md`, `docs/` (see Documentation Structure above)
- Tests: `tests/` (Python/pytest), `tests-mcp/` (Node's built-in test runner — MCP server: `api-client`, `api-relogin`, `helpers`, `index`, `registry`, `stdio`, `tools`, `ws-client` `.test.js`; Lovelace card: `card.test.js`)
- Scripts: `scripts/ha-deploy.sh`, `scripts/ha-logs.sh` (the rest of `scripts/` is gitignored for local ad-hoc probes)
- CI/automation: `.github/workflows/ci.yml`, `.github/workflows/codeql.yml`, `renovate.json`

## Testing Changes

### MCP Server
```bash
npm run build
# Restart Claude Code to reload the MCP server
```

### Home Assistant Integration
```bash
# Run unit tests — Python 3.14 required (the HA 2026.x test harness needs it)
python3.14 -m venv .venv && source .venv/bin/activate
pip install -r requirements-test.txt
pytest
```

For live testing, use the deploy scripts (see Deploy Workflow below).

## Deploy Workflow (Home Assistant Integration)

SSH access to Home Assistant enables quick deployment and log checking. Setup (copy `.env.example` → `.env`, install the "Terminal & SSH" add-on, add your public key) is described in [DEVELOPMENT.md → Deploy Workflow](DEVELOPMENT.md#deploy-workflow).

- `scripts/ha-deploy.sh` and `scripts/ha-logs.sh` read `HA_HOST` and `HA_USER` from `.env` and SSH with the private key from `HA_SSH_KEY` in `.env` — default `~/.ssh/claude_code` (a leading `~` is expanded).
- `.env` is in `.gitignore`; never hardcode IPs or credentials in scripts — `.env.example` lists the variables without values.

### Deploy Scripts

| Command | Description |
|---------|-------------|
| `./scripts/ha-deploy.sh` | Deploy integration to HA |
| `./scripts/ha-deploy.sh restart` | Deploy and restart HA |
| `./scripts/ha-logs.sh` | Fetch evon-related logs (last 100 lines) |
| `./scripts/ha-logs.sh 50` | Fetch last 50 lines |
| `./scripts/ha-logs.sh 100 error` | Fetch lines containing "error" |

**Log gotchas (HAOS):** `ha core logs` returns only its last 100 journal lines unless you pass `-n`; with `custom_components.evon: debug` enabled that is seconds of history, so always pass `-n 300000` (the script does). The journal is one stream per *host* boot, not per HA core restart, so `-b` does not separate core restarts — split by timestamp instead. Lines carry ANSI colour codes; strip them before grepping. When comparing before/after a deploy, note the exact restart time first: the previous process's shutdown noise (e.g. `Session is closed and no session factory available`, `cannot schedule new futures after shutdown`) lands right next to the new process's startup lines.

### Typical Development Session

```bash
# 1. Make code changes
# ... edit files in custom_components/evon/

# 2. Deploy to HA
./scripts/ha-deploy.sh

# 3. Restart HA: ./scripts/ha-deploy.sh restart
#    A config-entry reload (Settings → Devices & Services → Evon → ⋮ → Reload) re-runs setup
#    with the ALREADY-IMPORTED modules, so Python changes do not take effect (verified
#    2026-10-15: after a reload the old poll code kept running). Reload only for option changes.

# 4. Check logs for errors
./scripts/ha-logs.sh

# 5. Run the pre-commit check (see "Pre-Commit Checklist" below) before committing
```

## Using Evon MCP Server for Debugging

The Evon MCP server can be used to directly query the Evon API for debugging and verification. This is useful for:
- **Discovering properties**: See all available properties on a device instance
- **Verifying HA changes**: Check if changes made in Home Assistant are reflected in Evon
- **Debugging issues**: Compare what HA shows vs what Evon actually reports
- **Testing API methods**: Call methods directly to understand their behavior

### MCP Server Configuration

The Evon MCP server is configured in `~/.claude.json` under `mcpServers.evon` (env `EVON_HOST`, `EVON_USERNAME`, `EVON_PASSWORD`) — the JSON block is in "Environment Variables (MCP Server)" below; the `.env`-sourcing variant is in [DEVELOPMENT.md → Configuration](DEVELOPMENT.md#configuration).

### Useful MCP Tools for Debugging

| Tool | Purpose |
|------|---------|
| `get_instance` | Get all properties of a specific device instance |
| `get_property` | Get a specific property value |
| `call_method` | Call an allowed method on a named light, blind, climate or bathroom-radiator instance. Allow-list per kind (`ALLOWED_METHODS_BY_KIND`, `src/tools/generic.ts`): light `SwitchOn`/`SwitchOff`/`BrightnessSetScaled`; blind `Open`/`Close`/`Stop`/`SetPosition`/`SetAngle`; climate `WriteDayMode`/`WriteNightMode`/`WriteFreezeMode`/`WriteCurrentSetTemperature`; radiator `SwitchOneTime`/`Switch`. Never `SetValue`, `SwitchOnFor`, `MoveToPosition` (WS only) or `Switch` on lights (TRAP #2). Params: at most 4 scalars. Other classes (e.g. the intercom's doorbell-button input `Intercom2N1000.DoorSwitch`, security, logic) are refused; use `curl` (below) for anything else |
| `list_climate` | List all climate devices with current state |
| `list_lights` | List all lights with current state |

### Direct API Queries via Bash

If the MCP server is not available, you can query the Evon API directly:

```bash
# Generate password hash
PASS_HASH=$(node -e "
const crypto = require('crypto');
const hash = crypto.createHash('sha512').update('username' + 'password').digest('base64');
console.log(hash);
")

# Login and get token
TOKEN=$(curl -s -X POST "http://192.168.x.x/login" \
  -H "x-elocs-username: username" \
  -H "x-elocs-password: $PASS_HASH" \
  -D - 2>/dev/null | grep -i "x-elocs-token" | cut -d' ' -f2 | tr -d '\r\n')

# Query an instance (e.g., climate device)
curl -s "http://192.168.x.x/api/instances/ClimateControlUniversal1" \
  -H "Cookie: token=$TOKEN" | python3 -m json.tool
```

### Example: Debugging Climate Preset Mode

When investigating why climate preset wasn't showing correctly:

1. **Query the device** to see all properties:
   ```
   get_instance instance_id=ClimateControlUniversal1
   ```

2. **Look for relevant properties**:
   - `Mode` - Found to be 0 for all presets (heating/cooling mode, NOT preset!)
   - `ModeSaved` - Found to change: 2=away, 3=eco, 4=comfort (in heating mode)

3. **Test by changing preset in Evon** and re-querying to see which property changes

4. **Verify HA integration** correctly reads the identified property

This approach helped discover that `ModeSaved` (not `Mode`) indicates the preset mode.

## Device Class Names

When filtering devices from the API, use these class names:

| Device | Class Name | Controllable |
|--------|------------|--------------|
| Dimmable Lights | `SmartCOM.Light.LightDim` | Yes |
| Relay Outputs (On/Off Lights) | `SmartCOM.Light.Light` | Yes |
| RGBW Lights | `SmartCOM.Light.DynamicRGBWLight` | Yes |
| Light Groups | `SmartCOM.Light.LightGroup` | Yes |
| All-lights group object | `Base.ehLight` | Yes (`SwitchAllOff` / `SwitchAllOn`, used by `evon.all_lights_off`) |
| Blinds | `SmartCOM.Blind.Blind` | Yes |
| Blind Groups | `SmartCOM.Blind.BlindGroup` | Yes |
| Climate | `SmartCOM.Clima.ClimateControl` | Yes |
| Climate (universal) | Contains `Heating.ClimateControlUniversal` | Yes |
| Bathroom Radiator | `Heating.BathroomRadiator` | Yes (`SwitchOneTime` on, `Switch` toggle for off) |
| Home State | `System.HomeState` | Yes (use `Activate` method) |
| Scene | `System.SceneApp` | Yes (use `Execute` method) |
| Physical Buttons | `SmartCOM.Switch` | No (event entity, WS-only) |
| Smart Meter | Contains `Energy.SmartMeter` | No (sensor only) |
| Security Door | `Security.Door` | Yes (open-door `button`, disabled by default, pulses the intercom in `IntercomInstanceName`; stores SavedPictures) |
| Intercom (2N) | `Security.Intercom.2N.Intercom2N` | Yes (`SwitchOnFor(["2"])` door opener → `button` entity, disabled by default) |
| Camera (2N) | `Security.Intercom.2N.Intercom2NCam` | Yes (trigger image capture) |
| Air Quality | `System.Location.AirQuality` | No (sensor only, CO2=-999 means no sensor) |
| Climate Valve | `SmartCOM.Clima.Valve` | No (sensor only) |
| Weather Station | `Weather.ProxyStation` (shared controller) / `Apps.WeatherStation` (local) | No (sensor only, poll-only) |
| Home Connect proxy | `Rest.evonHomeConnect.evonHomeConnect` | No (gateway to a shared controller) |
| Room/Area | `System.Location.Room` | No (used for area sync) |

### Weather Station (local and proxy) - CRITICAL

Two station shapes exist, and both are **poll-only** (no WebSocket subscription):

| Shape | Where it lives | How it is read |
|-------|----------------|----------------|
| `Apps.WeatherStation` | In the apartment controller's own instance list (a station wired to this controller; the class template has an empty `Name`) | `GET /api/instances/<station_id>` |
| `Weather.ProxyStation` | On a **shared** controller, not in the apartment's instance list | Through the apartment's Home Connect proxy (below) |

The proxy shape is read through a named, non-template **Home Connect proxy**
instance (class `Rest.evonHomeConnect.evonHomeConnect`, e.g. `evonHomeConnect4939`)
via the proxy's `Get` method (verified on the LOCAL API, no relay):

```
POST /api/instances/<home_connect_id>/Get
Body: ["<path>", {}, false]
```

The payload is nested at `response["data"]["Data"]["data"]`. `EvonApi.get_via_home_connect(home_connect_id, path)` does this and returns that inner payload.
- Path `/instances` → the shared controller's full instance list; filter `ClassName == "Weather.ProxyStation"` with a non-empty `Name` to find stations (e.g. `WeatherStation1525`, "Wetterstation Dining").
- Path `/instances/<station_id>` → the weather dict for one station.
- No other path is accepted (`ValueError`), and `<station_id>` must pass `validate_instance_id` — it comes from the shared, building-level controller.

Flow: `_discover_weather_sources` returns one source dict per station — `{"station_id", "name", "home_connect_id", "proxied"}` — where `home_connect_id` is `None` for a local station (read with `api.get_instance()`) and set for a proxy one. Local stations are looked up in the cached instance list on every tick (`find_local_weather_stations`, no request); proxy sources are discovered by `_discover_proxy_weather_sources`, cached in `_weather_sources`, and an empty result — no station, or the proxy failed — is retried after `WEATHER_REDISCOVERY_INTERVAL` (300 s), never on every poll, because that discovery lists the shared controller's whole instance tree. Each station is then read on its own `WEATHER_POLL_INTERVAL` (30 s) timer (`async_start_weather_polling` → `_async_weather_tick` → `_poll_weather_stations`, tolerant of per-station failure; updates `data`/`_data_index` like a WS event and calls `async_update_listeners()`, so the device poll's schedule is untouched; cancelled in the coordinator's `async_shutdown`). The device poll reads the station inline only until the first result exists and otherwise reuses `_weather_stations`. `Brightness` on the reference station is a dusk sensor: 0–999 lx, jumping with `Twilight`; daylight is in `SunNorth`/`SunEast`/`SunSouth`/`SunWest` (kLx). `process_weather_stations` shapes the dict (and strips the controller's trailing space in `Name`); `sensor.py` / `binary_sensor.py` build one HA device per station (`_build_device_info("Weather Station")`, unique_id `evon_weather_<station_id>_<field>`); a coordinator listener (`_add_new_weather_stations`) adds the entities of stations that first appear after setup, so a slow proxy during the first refresh no longer needs a reload. `Connected`/`PollingActivated` are reported by the proxy shape only, so the `weather_proxy_only` binary-sensor descriptions (`connected`, `polling_activated`) are skipped for a local station instead of showing up permanently unknown. Two options (`CONF_WEATHER_HOME_CONNECT_ID` / `CONF_WEATHER_STATION_ID`) override proxy auto-discovery when both are set; they never affect local stations.

Weather dict keys (not all are available on every model): `Temperature`/`TemperatureValid`, `WindSpeed`, `Brightness` (Lux), `SunNorth`/`SunEast`/`SunSouth`/`SunWest` (kLux), `Rain`(bool), `Twilight`(bool), `WindAlarm`/`WindAlarm1`/`WindAlarm2`(bool), `Connected`/`PollingActivated`(bool), `MinTemp`/`MaxTemp`/`MinTempToday`/`MaxTempToday`(°C), `MaxWind`/`MaxWindToday`(km/h), `LastRainDateTime` ("dd.mm.YYYY, HH:MM:SS", controller-local), `LastRainInDays`. Not available: humidity, pressure, wind direction, rain amount, forecast.

### Smart Meter Energy Sensors - IMPORTANT

Evon smart meters expose two energy values:

| Sensor | Evon Property | Description | HA Energy Dashboard |
|--------|---------------|-------------|---------------------|
| **Energy Total** | `Energy` | Cumulative total, always increasing | ✅ **Use this** |
| **Energy (24h Rolling)** | `Energy24h` | Rolling 24-hour window | ❌ Don't use |

**CRITICAL**: The `Energy24h` property is a **rolling 24-hour window**, not a daily reset. It can **decrease** during the day as high-consumption hours from yesterday roll off. Using this in HA's Energy Dashboard will produce **negative values**.

Always configure HA's Energy Dashboard to use `sensor.*_energy_total` instead.

## API Authentication Flow

1. POST to `/login` with headers `x-elocs-username` and `x-elocs-password`
2. Get token from response header `x-elocs-token`
3. Use token in cookie for all subsequent requests: `Cookie: token=<token>`
4. On 302 or 401 response, re-authenticate and retry

## Security Implementation

The API client implements several security measures:

### SSL/TLS
- Inside Home Assistant the client always uses an HA-managed aiohttp session: `__init__.py` passes `get_session=lambda: async_get_clientsession(hass)` and the config flow passes `session=async_get_clientsession(self.hass)`. HA owns certificate verification and connection pooling there — no custom SSL context or connector is created.
- The explicit SSL context (`ssl.create_default_context()`, system certificate store, built in an executor so it never blocks the event loop) and the `aiohttp.TCPConnector(limit=DEFAULT_CONNECTION_POOL_SIZE, limit_per_host=DEFAULT_CONNECTION_POOL_SIZE // 2)` (10 / 5) exist only in the fallback branch of `EvonApi._get_session()` — reached when no usable session or `get_session` callback is available (e.g. `EvonApi` used from a standalone script, or a passed-in session that was closed with no callback to replace it).

### Credential Protection
- Sensitive headers redacted from debug logs (`x-elocs-token`, `x-elocs-password`, `cookie`, etc.)
- Password hashed client-side before transmission (SHA-512 of username+password, Base64 encoded)
- No credentials in error messages or exceptions
- Engine ID redacted in diagnostics export — including `entry.title` (which embeds the host or Engine ID), not just `data`/`options`
- Login redirect URLs sanitized in logs (only path shown)

### Input Validation
- Instance IDs validated against pattern `^[a-zA-Z0-9._-]+$` plus at least one alphanumeric character (prevents path traversal; dot-only IDs such as `..` are rejected)
- Method names validated against pattern `^[a-zA-Z][a-zA-Z0-9]*$`
- Engine ID validated: 4-12 alphanumeric characters (validated in both config flow and API)
- Username must be non-empty (whitespace stripped)
- Password must be non-empty
- Host port validated: 1-65535
- Host URL must not contain `user:pass@` (the netloc would otherwise carry them into the entry title and the device's configuration URL)
- Host normalisation (`normalize_host()` in `config_flow.py`): scheme and host name lower-cased, only `http`/`https`, path/trailing slash and the scheme's default port dropped, DNS labels validated. Duplicate detection also compares the canonical form of existing local entries' stored host (`_canonical_local_host()`), whose `unique_id` stays as stored — do not rewrite existing unique_ids
- Home Connect proxy paths: `get_via_home_connect()` accepts only `/instances` and `/instances/<validated id>`; station IDs from the shared controller (and the options override) are validated before use; an invalid override is ignored with one warning per value (discovery re-runs on every 30 s weather tick while it finds nothing)
- Services: `evon.set_home_state` (`state` ∈ `HOME_STATE_MAP` keys) and `evon.set_season_mode` (`mode` ∈ `heating`/`cooling`) have `vol` schemas since 1.25.0 — invalid input fails the call instead of being logged and reported as success. `evon.start_recording` / `stop_recording` have `vol` schemas — the `services.yaml` selector range (30–3600 s) only limits the UI, every HA user (not only admins) can call services directly. The camera entity clamps the duration again. An entity that is not an Evon camera raises `ServiceValidationError` (`_get_camera_entity_or_raise()`)
- **`evon.refresh` / `evon.reconnect_websocket` are admin-only** (SETUP-15, 1.25.0): registered with `async_register_admin_service` because each call forces a full poll or a WS re-login, and a non-admin calling them in a loop would keep the controller saturated (Note #7). A call from a non-admin user raises `Unauthorized`; calls without a user (automations, scripts) still run. The device services stay open to every user — they match the device control those users already have. They are removed with the others in `_async_remove_services()`
- **Services fail when nothing succeeded** (SETUP-7, 1.25.0): the bulk services, `set_home_state` and `set_season_mode` record every API call in a `_ServiceOutcome` and raise `HomeAssistantError` after the loop when **every** attempted call failed. Partial failure keeps the per-call warning and succeeds; attempting nothing (no entries/devices) succeeds. A failed `SwitchAllOff` group command is a failed call (raises unless a per-light fallback call succeeds). Do not go back to log-and-succeed — automations relied on seeing the error
- **Door opener: no access control of its own.** HA has no per-user entity permissions, so an enabled *Open door* button is usable by every HA user, token and exposed voice assistant (documented in README and `docs/INTERCOM_AUDIO.md`). Do not add services that reach the opener without thinking about this

### Token Management
- Token TTL tracking (1 hour default)
- Automatic refresh when expired
- `asyncio.Lock` prevents race conditions in concurrent token access
- Token cleared on 401/302 responses with retry — once per rejected token: of several concurrent requests rejected with the same token only the first logs in again (`self._token in (None, token)`), the others reuse its new token
- `get_instances()` / `get_instance()` raise `EvonApiError` for a non-dict payload instead of failing later on `.get()`
- Token cleared from memory on session close

### HTTP Security
- Content-Type validation - raises error if response is not JSON
- Specific error handling for 400 (bad request), 403 (forbidden), 404, 429 (rate limit), 5xx errors
- Response reason included in all error messages for debugging
- Accepts 200, 201, 204 as success codes
- Unexpected redirects rejected (not logged with full URL)
- Session creation error handling
- `fetch_image` sends `allow_redirects=False` (an expired token gets `302 → /login`, verified 2026-11-02; following it returned the login page as the "image"), requires an `image/*` content type and caps the body at `IMAGE_FETCH_MAX_BYTES` (5 MB; real snapshots are ~40 KB)
- Re-login after a 401 inside `_request()`: `EvonRateLimitError` and `EvonConnectionError` from `login()` are re-raised unchanged and the retried request runs outside that `try` — only a real credential failure becomes `EvonAuthError` (→ `ConfigEntryAuthFailed` / reauth dialog). Wrapping everything turned a network blip during re-login into a reauth prompt
- `login()` classifies outages as `EvonConnectionError`, never `EvonAuthError`: a login answered with **429 or 5xx** (relay/controller restarting or throttling) and a login **timeout** (aiohttp's bare `TimeoutError`) both raise `EvonConnectionError` and increase the login backoff. Only other non-200 replies and unexpected redirects are credential failures. The config flow shows `rate_limited` ("Too many login attempts") for an `EvonRateLimitError` instead of `invalid_auth`
- Known gap: `_request()` itself still follows redirects (aiohttp default), so its `302` branch only fires if the controller ever answers an API call with a redirect it does not follow

### Camera Recordings
- Files live in HA's local media directory, in `evon_recordings` under `hass.config.media_dirs["local"]` — `/media/evon_recordings` on HAOS and Docker, `<config>/media/evon_recordings` on venv installs — resolved by `recordings.py` (`recordings_dir()`), so the card's "All Recordings" link (`media-source://media_source/local/evon_recordings`) finds them. Versions before 1.23.0 always wrote to `<config>/media/evon_recordings`; on HAOS that is a different folder, so `prepare_recordings_dir()` (run in an executor at setup) creates the new folder and moves existing files once, skipping names that already exist at the target.
- Served through an authenticated `HomeAssistantView` (`recordings_view.py`, `requires_auth=True`) at `/evon/recordings/{filename}`, **not** a static path. Static paths registered via `async_register_static_paths` bypass HA auth (like `www/`), which would let anyone who can reach the HA HTTP port download footage — including over a Nabu Casa remote URL or reverse proxy.
- The Lovelace card plays recordings inline via `auth/sign_path` signed URLs, which the authenticated view validates; the media browser (`media_source`) is likewise auth-gated.
- The view serves **only recorder-shaped names** (`_RECORDING_NAME = [\w-]+_[0-9]{8}_[0-9]{6}\.mp4`, full match; `\w` because the recorder keeps Unicode letters of the camera name), always as `Content-Type: video/mp4` with `X-Content-Type-Options: nosniff`. Anything else in the folder (e.g. an `.html`/`.svg` uploaded via Samba) would otherwise be active content on the HA origin. The resolved path must be a regular file inside the recordings directory (a symlink pointing outside is refused); that filesystem check runs in the executor (`_resolve_recording()`).
- `recent_recordings` lists only regular files named exactly `<safe camera name>_YYYYMMDD_HHMMSS.mp4` (`_scan_recordings`). Anyone who can upload to `/media` chooses the rest of a glob match, and the names go into the card; the card additionally HTML-escapes every interpolated value (`escapeHtml()`) and looks recording URLs up by index instead of reading them back from a `data-` attribute. Keep both when touching either side.
- A recording does not start with less than `MIN_RECORDING_FREE_DISK_BYTES` (1 GiB) free in the recordings folder (`HomeAssistantError`). There is no automatic retention: old recordings are never deleted by the integration.
- A recording also does not start without PyAV/Pillow (`HomeAssistantError`; encoding happens only at the end, so the frames would be buffered and thrown away).
- `EvonCameraRecorder.async_start()` sets `RecordingState.STARTING` **before its first await**, so overlapping starts (double click, automation + user) produce one recording; a stop during `STARTING` sets `_stop_requested` and the start gives up. Do not add an `await` before that claim. Removing the camera entity stops the recorder in any non-IDLE state (also `STARTING`).
- **Recordings survive an HA restart** (MEDIA-6): the capture loop is a `hass.async_create_background_task`, which HA cancels *before* firing `EVENT_HOMEASSISTANT_STOP`; the loop swallows the cancel and the frames stay buffered (state stays `RECORDING`). The STOP listener (Common Pitfalls #5) then calls `_async_save_active_recordings()` → `EvonCameraRecorder.async_shutdown()` per non-idle recorder, time-boxed by `RECORDING_SHUTDOWN_TIMEOUT` (20 s; on timeout a warning, shutdown continues). The encode runs in its own **tracked** task (`_finalize_task`, `hass.async_create_task`, awaited via `asyncio.shield`) — not a background task, which HA would cancel before the STOP event while it is still encoding: cancelling an auto-stop mid-encode used to clear `_frames` while the executor was still encoding them. Do not turn the loop back into a bare `asyncio.create_task` or move the encode back inline.
- **No `CameraEntityFeature.ON_OFF`** (MEDIA-14): `turn_off` only flipped a flag nothing read. `camera.turn_on`/`turn_off` hit HA's base implementation (not supported) — do not re-add the feature without making it actually stop image requests.
- The time-limit auto-stop fires `evon_recording_finished` only when the recording was saved, with **that** recording's path (and `frames`). The camera refreshes `recent_recordings` after a stop and writes the state (`_async_refresh_recordings_and_write()`); a coordinator update only schedules a rescan when the cache is due, at most one at a time.
- `recording_duration` and `recording_frames` are unrecorded attributes (with `image_last_updated` and the base `websocket_connected`).
- Doorbell `event` entity: `_last_doorbell_state` is seeded from the data present at creation (and reset to `None` when the instance disappears), so a `doorbell_triggered` value already latched at setup — or when the instance reappears — does not fire `ring`; only an observed `False → True` transition does.

## Optimistic Updates

All controllable entities implement optimistic updates to prevent UI flicker when changing state. When a user triggers an action (turn on light, change preset, etc.), the UI immediately shows the expected state without waiting for the coordinator to poll Evon.

**How it works (v1.22+):**
1. User triggers action (e.g., turn on light)
2. Entity sets optimistic state, records `_optimistic_state_set_at`, calls `async_write_ha_state()`
3. API call is made to Evon (WS preferred, HTTP fallback)
4. Entity calls `self._schedule_post_command_recheck()` — arms a 5s `async_call_later` that will call `coordinator.async_request_refresh()` if no WS event arrives. Replaces the v1.21 pattern of an immediate refresh after every command.
5. WS event for this entity arrives: `_cancel_post_command_recheck_if_data_changed()` cancels the pending recheck (WS is alive — no manual poll needed). Cancellation keys off the coordinator's per-entity WS-update timestamp advancing, **not** dict identity — so a stale in-flight HTTP poll rebuilding the entity dict during the quiesce window does not defeat the recheck safety net (RV-D1). Selects override the snapshot/compare to use their coordinator state value.
6. In `_handle_coordinator_update()`: the comparison-clear logic runs ALWAYS (even during quiesce) — optimistic is cleared when actual matches expected. The `POST_COMMAND_QUIESCE_PERIOD` (5s) only gates whether `super().async_write_ha_state()` runs, suppressing attribute flicker during fade animations.
7. Backstop: `OPTIMISTIC_STATE_TIMEOUT` (30s) clears stuck optimistic state if neither a confirming WS event nor the recheck ever resolves it.

**Entities with optimistic updates:**
| Entity | Optimistic Properties |
|--------|----------------------|
| Light | `is_on`, `brightness`, `color_temp` |
| Cover | `position`, `tilt_position`, `is_moving` |
| Climate | `preset_mode`, `target_temperature`, `hvac_mode` |
| Switch | `is_on` |
| Bathroom Radiator | `is_on`, `time_remaining_mins` |
| Home State Select | `current_option` |
| Season Mode Select | `current_option` |

**Implementation pattern:** the code is in [DEVELOPMENT.md → Optimistic Updates Pattern](DEVELOPMENT.md#optimistic-updates-pattern). The rules an agent must not get wrong:
- Set the optimistic field, call `self._set_optimistic_timestamp()` and `self.async_write_ha_state()` **before** the API call; call `self._schedule_post_command_recheck()` **after** it.
- In `_handle_coordinator_update()`: first `self._cancel_post_command_recheck_if_data_changed()`, then the comparison-clear (reset the optimistic field and `_optimistic_state_set_at` when the coordinator value matches) — this part runs **always** — and only then the quiesce early-return (`time.monotonic() - self._optimistic_state_set_at < POST_COMMAND_QUIESCE_PERIOD` → `return` before `super()._handle_coordinator_update()`).
- A command whose target the device **already reported** (same brightness, off while off) produces no WS event, so its recheck always fired (~200 needless polls per day on the reference system, Oct 2026). Lights, covers and climate presets pass `_schedule_post_command_recheck(snapshot, device_reported_target=...)`, computed from `_get_data()` **before** the optimistic state is set: the command is still sent, the recheck is skipped only while `coordinator.ws_connected`. Never derive it from optimistic state or the last value sent — a lost command would then never be rechecked. Covers: never for groups or a blind not reported as stopped (`is_moving is False`); set-position/tilt also compare the cached angle/position that `MoveToPosition` sends along. Climate: preset/HVAC mode via `EVON_PRESET_HEATING`/`_COOLING` on the reported `mode_saved` + `is_cooling`; temperature, colour temperature and blind `Stop` always keep the recheck.
- On a failed command (`except EvonApiError`) call `self._rollback_optimistic_state()` and re-raise. It drops **all** optimistic fields (`_reset_optimistic_state()`), clears `_optimistic_state_set_at` and writes the device state. Clearing only the failed command's own field orphaned fields of an earlier, still-unconfirmed command: with the timestamp gone, the 30 s backstop could never clear them. Exception: a failed radiator turn-off also arms the recheck, because the toggle may have run (the API raises instead of re-sending after an unconfirmed WS send).
- Covers: an open/close whose end stop the blind already reports (`device_reported_target`) sets the optimistic position but **no** optimistic `is_moving`/direction — the blind will not move, nothing would confirm "opening", and the next close would be mistaken for a stop.
- Climate: the optimistic target temperature is rounded to 0.1 °C (what the API sends) and confirmed when the reported value is within `TEMPERATURE_CONFIRM_TOLERANCE` (±0.05 °C). `async_set_temperature()` applies a passed `hvac_mode` first. `min_temp`/`max_temp` are properties that fall back to `DEFAULT_MIN_TEMP`/`DEFAULT_MAX_TEMP` when data is missing (never `None`). `hvac_modes` lists COOL whenever `cooling_enabled` **or** `is_cooling` is set, so the reported `hvac_mode` is always one of the offered modes.
- Call `self._cleanup_post_command_recheck()` in `async_will_remove_from_hass()` before `await super().async_will_remove_from_hass()`.

**Select entity override:** `EvonHomeStateSelect` and `EvonSeasonModeSelect` read state from `coordinator.get_active_home_state()` / `get_season_mode()` rather than `_get_data()`. They override `_recheck_snapshot()` and `_recheck_data_changed()` on `EvonEntity` so the cancel-on-WS mechanism uses value equality against the right coordinator method. Selects don't apply the quiesce drop — they have no animation. Both selects pass `device_reported_target=True` when the selected option is already the device-reported one (re-selecting produces no WS event).

## Common Pitfalls

1. **Empty device names**: Skip instances where `Name` is empty - these are templates/base classes
2. **Token expiry**: Tokens expire; implement retry logic with re-authentication
3. **Brightness values**: Evon uses 0-100, Home Assistant uses 0-255 — convert with `round()` in both directions for consistency, always through `light.py`'s `_evon_to_ha_brightness()` / `_ha_to_evon_brightness()`. Minimum brightness is clamped to 1% (Evon) to prevent HA brightness=1 mapping to 0%.
4. **Position inversion**: Evon and HA have opposite conventions for cover position
5. **HA shutdown does not unload config entries**: `async_unload_entry` and the coordinator's `async_shutdown` (which HA binds to entry unload) never run at `EVENT_HOMEASSISTANT_STOP`. `async_setup_entry` therefore registers a once-listener via `_async_register_hass_stop()` that first saves active camera recordings (time-boxed, see Camera Recordings) and then calls `coordinator.async_shutdown()` and `async_shutdown_websocket()`, so the WebSocket closes while HA's shared aiohttp session is still open (HA detaches it at `EVENT_HOMEASSISTANT_CLOSE`). Without it every restart logged three `Session is closed` reconnect tracebacks and ran a full poll that delayed the shutdown by one poll cycle. `_handle_ws_connection_state` additionally skips the repair issue and refresh while `hass.is_stopping`, and `_calculate_energy_today_and_month` skips the recorder executor job while stopping (an in-flight poll would otherwise log `cannot schedule new futures after shutdown`). Do not remove any of the three.

6. **Options form sections are conditional**: `async_step_init` renders the buttons, doors, weather, recording and non-dimmable sections only when the coordinator currently reports such devices, while HA replaces `entry.options` wholesale. The submit branch therefore starts from the stored options and drops only the keys the rendered form left empty (`self._rendered_option_keys`). Optional text fields use `description={"suggested_value": ...}`, never `default=` — a default is re-inserted when the user empties the field, so the value could never be cleared.
7. **`EvonApi._request` maps `TimeoutError` to `EvonConnectionError`**: aiohttp's total timeout is a bare `TimeoutError`, not a `ClientError`; unmapped, one slow detail GET aborted the whole poll and made every entity unavailable. `login()` maps it too (since 1.25.0): a login timeout is an `EvonConnectionError`, not an auth failure.
8. **Late setup failures roll back**: everything after the first refresh runs in `_async_finish_setup()`; on an exception `_async_rollback_setup()` unloads the platforms, stops the coordinator and WebSocket, closes the API, drops the `hass.data` entry and removes the services when no entry is left. HA only runs the entry's on-unload callbacks after a failed setup, which left a live WebSocket and an entry the services iterated over.
9. **Exactly one reload per reconfigure/reauth**: the flow reads `entry.update_listeners` **before** `async_update_entry()` — the listener's reload starts eagerly inside that call and can unload the entry (removing the listener) before control returns, which made the old "no listener → reload" check schedule a second reload.
10. **Orphaned devices can be deleted** (`async_remove_config_entry_device`): only while the entry is loaded with data, never the hub, and only when none of the device's identifiers is an instance the coordinator reports and none of its entities has a live (non-`restored`) state. Stale-entity cleanup removes entities but leaves the device.
11. **Weather entities are never stale**: `_extract_instance_id_from_unique_id()` returns `None` for every `evon_weather_*` (a proxy station lives on the shared controller, not in this controller's instance list; a local `Apps.WeatherStation` is exempt by the same prefix rule, so its entities are not cleaned up automatically if the station is removed); a dotted station ID otherwise reached the air-quality fallback and the entity was removed.
12. **Missing readings are unknown, not 0**: the smart-meter processor stores `energy` / `feed_in_energy` as `None` when `Energy` / `FeedInEnergy` is missing. A `0` looked like a reset of the `total_increasing` counter to the recorder. Likewise the climate processor stores `current_temperature` / `target_temperature` as `None` without `ActualTemperature` / `SetTemperature` (was 0 °C), and the blind processor `position` as `None` without `Position` (was 0 = "fully open"). `climate.py` and `cover.py` must keep handling `None`: `current_cover_position` / `is_closed` return `None` (unknown), an unknown position confirms no optimistic position, and `update_blind_position(id, None)` empties the cached position so a tilt command falls back to HTTP instead of sending a stale position with `MoveToPosition`. The blind `angle` still defaults to 0. Without `ModeSaved`/`MainState`, `mode_saved` defaults to the comfort value of the **season** (`4` heating, `7` cooling), not always `4`.
13. **`websocket_connected` is unrecorded**: `EvonEntity._unrecorded_attributes = frozenset({"websocket_connected"})`. HA does not merge this set across subclasses — a subclass extends it with `EvonEntity._unrecorded_attributes | frozenset({...})` (the camera adds `image_last_updated`, `recording_duration`, `recording_frames`).
14. **A missing instance makes its entities unavailable**: `EvonEntity.available` also requires `_get_data()` to return data when `_entity_type` is set. Before, an entity whose instance the coordinator did not report stayed available and showed defaults — a door contact "closed", climate OFF, light off. Entities without `_entity_type` (the home-state and season selects) read no per-instance data and are unaffected; the image snapshots and the WS status sensors have their own `available`. This does not flap: failed detail GETs are carried over (`_carry_over_failed_instances()`), so an instance only goes missing when the controller really stops reporting it (or a weather station has not been read successfully for `STALE_DATA_UNAVAILABLE_AFTER`). `EntityData` still returns `None` (not its `default`) when the instance is missing — unknown is the right value, and HA does not read the state of an unavailable entity.

## Architecture Decisions (Do Not Change)

These are intentional design choices. Do NOT flag them as bugs or attempt to "fix" them during code reviews:

1. **Scenes not in `CLASS_TO_TYPE` (ws_mappings.py)**: `EVON_CLASS_SCENE` is intentionally omitted. Scenes are fire-and-forget button entities (`button.py`) with no observable state — they don't need WebSocket subscriptions.

2. **HVAC COOL and HEAT both call comfort mode (climate.py)**: Correct behavior. The heating/cooling distinction is controlled by the global Season Mode (per-system `Base.ehThermostat.IsCool`), not per-room HVAC mode. Setting any non-OFF mode restores the comfort preset.

3. **`ENTITY_TYPE_SWITCHES` entries in `SUBSCRIBE_PROPERTIES`/`PROPERTY_MAPPINGS` (ws_mappings.py)**: Retained for future switch classes but currently unreachable — no class in `CLASS_TO_TYPE` maps to this entity type. `Base.bSwitch` sub-instances (e.g. `Intercom2N1000.DoorSwitch`, the intercom's doorbell push-button input — named "Haupteingang Klingeltaste" on the reference system, verified 2026-11-03; the door itself is opened by `SwitchOnFor` on the intercom — and template objects) are silently skipped by `get_entity_type()` — they were never processed into entities even when mapped. `SmartCOM.Light.Light` relay outputs are on the light platform.

4. **Duplicate WebSocket status sensors (binary_sensor.py + sensor.py)**: Intentional — the binary sensor provides simple on/off for automations, while the text sensor provides rich diagnostics (uptime, latency, reconnect count). Both serve different use cases.

5. **`energy_today` treating missing data as 0 kWh (coordinator)**: Intentional. Changing this would alter behavior for existing users' energy dashboards. The current behavior is the safer default.

6. **`_sequence_id` growing unbounded (ws_client.py)**: Safe. Python handles arbitrary-precision integers. The counter resets to 1 on every reconnect. Only relevant for connections lasting months without a single reconnect — unrealistic.

7. **Quiesce drop not on all entity types**: The `POST_COMMAND_QUIESCE_PERIOD` early-return that suppresses `async_write_ha_state` is applied to lights, switches, climate, and covers — entities where intermediate WebSocket states cause visible UI flicker. Selects participate in the scheduled-recheck mechanism (via their `_recheck_snapshot` override) but skip the drop — they have no animation. Binary sensors and event entities don't need either because they have no optimistic state.

8. **`cover.py` uses `asyncio.sleep(COVER_STOP_DELAY)` inline**: Intentional 0.3s anti-flicker delay for toggle-style blind control. The `if self.hass is not None` guard after sleep is sufficient — the sleep is too short for CancelledError to be a practical concern.

9. **`_extract_instance_id_from_unique_id` is a long reverse parser (__init__.py)**: Intentional — changing the unique_id format would break existing installations. The function handles all known formats correctly.

10. **Login logic duplicated between `EvonApi.login()` and `EvonWsClient._login()`**: The two paths have subtle differences (WS accepts token on 302 redirect, different header handling for remote connections). Unifying them risks breaking authentication.

11. **Climate substring match `EVON_CLASS_CLIMATE_UNIVERSAL not in class_name`**: Intentionally lenient to handle potential Evon subclass variants (e.g., `Heating.ClimateControlUniversal.V2`).

12. **Source-inspection tests using `ast.parse()` (test_processors.py)**: Camera/recorder code can't be imported in the test environment due to missing HA dependencies. Source inspection is the accepted tradeoff.

## Environment Variables (MCP Server)

Configure via Claude Code's `~/.claude.json`:

```json
{
  "mcpServers": {
    "evon": {
      "command": "node",
      "args": ["/path/to/evon-ha/dist/index.js"],
      "env": {
        "EVON_HOST": "http://192.168.x.x",
        "EVON_USERNAME": "<username>",
        "EVON_PASSWORD": "<password>"
      }
    }
  }
}
```

**Required variables:**
- `EVON_HOST` - Evon system URL (your local IP)
- `EVON_USERNAME` - Your Evon username
- `EVON_PASSWORD` - Plain text OR encoded password (auto-detected)

**Security**: `.claude.json` is in `.gitignore` - never commit credentials.

## Password Encoding

`x-elocs-password` is **never plain text**: `Base64(SHA512(username + password))`. Both integrations encode automatically — the MCP server auto-detects an already-encoded value (88 base64 chars ending with `==`; `isPasswordEncoded()` in `src/config.ts`, overridable with `EVON_PASSWORD_ENCODED=true|false`), the HA integration encodes in `EvonApi` (`password_is_encoded=True` skips it). Formula and Python one-liner: [DEVELOPMENT.md → Authentication](DEVELOPMENT.md#authentication).

## Adding New Device Types

Step-by-step recipe: [DEVELOPMENT.md → Adding New Device Types](DEVELOPMENT.md#adding-new-device-types). Agent checklist: class-name constant in `const.py` → processor in `coordinator/processors/` (exported from its `__init__.py`, called from `coordinator/__init__.py` `_async_update_data()`) → entity sets `_entity_type` and reads via `_get_data()` → platform listed in `PLATFORMS` (`__init__.py`) → tests in `tests/test_<device>.py`. Add the class to `CLASS_TO_TYPE` in `ws_mappings.py` (or a substring rule in `get_entity_type()`) — **required even for poll-only devices**: the poll fetches details only for named instances of mapped classes (Note #7). For WebSocket push updates also add `SUBSCRIBE_PROPERTIES` / `PROPERTY_MAPPINGS`, and for WS control `CLASS_CONTROL_MAPPINGS` in `ws_control.py`.

## Integration Features

### Home Assistant
- **Platforms**: Light, Cover, Climate, Sensor, Switch, Select, Binary Sensor, Button, Camera, Image, Event
- **Select Entities**: Season mode (heating/cooling), Home state (At Home, Holiday, Night, Work)
- **Switch Entity**: Bathroom radiators with timer functionality
- **Climate**: Heating/cooling modes, preset modes (comfort, eco, away), season mode
- **Options Flow**: Configure poll interval (5-300 seconds), area sync, non-dimmable lights, HTTP-only mode toggle, debug logging, camera recording settings, button double-click delay, door-opener pulse length, weather-station override (Home Connect proxy ID / station ID)
- **Non-dimmable Lights**: Mark lights as on/off only (useful for LED strips with PWM controllers)
- **Reconfigure Flow**: Change host/credentials without removing integration
- **Reload Support**: Reload without HA restart
- **Stale Entity Cleanup**: Automatic removal of orphaned entities on reload
- **Repairs**: Connection failure alerts, WebSocket disconnect warnings, stale entity notifications, relay migration notices
- **Reauth Flow**: Automatic re-authentication prompt when credentials become invalid (`ConfigEntryAuthFailed`)
- **Diagnostics**: Export diagnostic data for troubleshooting
- **Entity Attributes**: Extra attributes exposed on all entities
- **Energy Sensors**: Smart meter power, energy, voltage sensors
- **Air Quality**: CO2 and humidity sensors (if available)
- **Valve Sensors**: Binary sensors for climate valve state

### MCP Server
- **Tools**: Device listing and control (lights, blinds, climate, home states, bathroom radiators)
- **Resources**: Read device state via `evon://` URIs
- **Home State**: Read and change home modes (at_home, holiday, night, work)
- **Bathroom Radiators**: List and toggle electric heaters

## MCP Resources

**MCP input checks:** `sanitizeId()` (`src/helpers.ts`) accepts dot-separated segments of `[A-Za-z0-9_-]` only — no empty, `.` or `..` segments, because `fetch()` normalises `..` and `/instances/..` would reach other controller endpoints. `requireDevice(id, kinds)` resolves the ID against the instance list and refuses unnamed templates and any class outside lights/blinds/climate/radiators; every control tool and `call_method` go through it. Further checks (1.25.0): brightness/position/angle must be integers 0–100; `call_method` takes at most 4 scalar params and only the per-kind allow-list (see "Useful MCP Tools"); `EVON_HOST` must start with `http://` or `https://` (trailing slashes are stripped); a missing `EVON_USERNAME`/`EVON_PASSWORD` is reported at startup.

**MCP control behaviour:** API calls use `redirect: "manual"` and re-login once on a 401 or a 3xx (an expired token is answered with `302 → /login`; following it returned the login page as a 200); a non-JSON reply also drops the cached token. A rejected request drops the cached token only if it is still the one it was sent with, so two requests in flight cause one re-login. Bulk commands keep at most `BULK_CONTROL_MAX_IN_FLIGHT` (2) requests in flight (same reasoning as Note #6). `light_control_all` sends one `Base.ehLight.SwitchAllOff`/`SwitchAllOn` and falls back to per-light calls **only** after an HTTP error reply (after a timeout the group command may already be executing). `bathroom_radiator_control` turns on with `SwitchOneTime` and "off" toggles with `Switch` only when the radiator reports `Output` true (likewise `wsControlBathroomRadiator`); `toggle` still sends `Switch`. `wsControlBlind` reads the omitted value (position or angle) from the blind and throws if it cannot, instead of sending 0. `list_climate` reports `actualTemperature: null` when the value is unknown.

Resources (`evon://lights`, `evon://blinds`, `evon://climate`, `evon://home_state`, `evon://bathroom_radiators`, `evon://summary`) read device state without calling tools; the tool and resource tables are in [DEVELOPMENT.md → Available Resources](DEVELOPMENT.md#available-resources). The MCP server has **no scene feature** (`grep -ri scene src/` is empty) — scenes exist only as HA button entities.

## Linting

**IMPORTANT**: CI runs both `ruff check` AND `ruff format --check` (plus eslint). Code must pass all of them. Auto-fix with `ruff check ... --fix`, `ruff format ...` and `npm run lint:fix`; the individual commands are in [DEVELOPMENT.md → Linting](DEVELOPMENT.md#linting). The one-line pre-commit check is in the "Pre-Commit Checklist" below (and at the top of this file).

## Unit Tests

Tests are in the `tests/` directory (1980 tests at the 1.25.0 release), plus 92 Node tests in `tests-mcp/` (MCP server and Lovelace card):

**Platform tests:**
- `test_light.py` - Light entity tests
- `test_cover.py` - Cover/blind entity tests
- `test_climate.py` - Climate entity tests
- `test_sensor.py` - Sensor entity tests
- `test_switch.py` - Switch entity tests
- `test_select.py` - Select entity tests (home state, season mode)
- `test_binary_sensor.py` - Binary sensor tests (valves)
- `test_button.py` - Button entity tests (scenes)
- `test_button_events.py` - Physical button event entity and press detection tests
- `test_camera.py` - Camera entity tests (including snapshot fetch, error handling)
- `test_camera_recorder.py` - Camera recording tests (lifecycle, encoding, duration)
- `test_event.py` - Event entity tests (doorbell ring detection)
- `test_image.py` - Image entity tests (including fetch errors, snapshot handling)

**Unit tests (no HA dependency):**
- `test_diagnostics_unit.py` - Diagnostics unit tests
- `test_cover_unit.py` - Cover entity unit tests
- `test_binary_sensor_unit.py` - Binary sensor unit tests
- `test_select_unit.py` - Select entity unit tests
- `test_sensor_unit.py` - Sensor entity unit tests

**Core tests:**
- `test_api.py` - API client tests (mocks homeassistant, works without HA installed)
- `test_brightness_edges.py` - Brightness edge case tests
- `test_bulk_service_failures.py` - Bulk service failure handling tests
- `test_camera_mp4.py` - Camera MP4 recording tests
- `test_concurrent_updates.py` - Concurrent WS + HTTP update tests
- `test_config_flow.py` / `test_config_flow_unit.py` - Config and options flow tests
- `test_coordinator.py` - Data coordinator tests (incl. the `EVENT_HOMEASSISTANT_STOP` hook)
- `test_coordinator_energy.py` - Energy statistics coordinator tests
- `test_coordinator_ws_cow.py` - WS copy-on-write coordinator tests
- `test_diagnostics.py` - Diagnostics export tests
- `test_base_entity.py` - Base entity class tests (`requires_ha_test_framework`)
- `test_constants.py` - Constants validation tests
- `test_energy_rollover.py` - Energy meter rollover tests
- `test_optimistic_state.py` - Optimistic state update tests
- `test_options_flow.py` - Options flow integration tests
- `test_options_flow_handler.py` - Options flow handler unit tests
- `test_weather.py` - Weather station: local `Apps.WeatherStation` discovery/poll, Home Connect proxy read, discovery and back-off, processor, sensors/binary sensors, stations added after setup
- `test_poll_prefetch.py` - Safety-net poll: detail prefetch selection, WS-updatable keys, poll-correction diagnostics (no HA needed)
- `test_reconnect_delay.py` - WebSocket reconnect delay tests
- `test_recording_services.py` - Recording service tests
- `test_recordings_paths.py` - Recordings folder helper (`media_dirs["local"]` resolution, legacy `<config>/media` migration; no HA needed)
- `test_recordings_view.py` - Authenticated recordings HTTP view (filename validation, path confinement)
- `test_repairs.py` - Repair fix flows (reachable from `repairs.py`, issue id → confirm flow)
- `test_services.py` - Service handler tests
- `test_service_invalid_params.py` - Service invalid parameter tests
- `test_stale_entities.py` - Stale entity cleanup tests
- `test_processors.py` - Data processor tests
- `test_ws_client.py` - WebSocket client tests (periodic cleanup, sequenceId validation, fire-and-forget)
- `test_ws_control.py` - WebSocket control mappings tests (method translation, HTTP fallback)
- `test_ws_mappings.py` - WebSocket property mapping tests (all device types, edge cases)
- `test_ws_reconnect.py` - WebSocket reconnect tests
- `test_device_trigger.py` - Device trigger tests
- `test_statistics.py` - Energy statistics import tests (daily, monthly, rate limiting, edge cases)
- `test_instance_id_extraction.py` - Instance ID extraction from unique_id tests
- `test_translations.py` - strings.json ↔ translations/*.json parity (keys and `{placeholder}` names per string), selector/enum-state translatability, source checks: entity names via translation keys, every translated exception key/placeholder exists, no plain-English user-facing errors (no HA needed)

**Node tests (`tests-mcp/`, 92 tests, Node's built-in test runner):** MCP server — `api-client.test.js`, `api-relogin.test.js` (re-login after a `302 → /login` / 401 against a real loopback HTTP server), `helpers.test.js` (ID validation, device-class checks), `index.test.js`, `registry.test.js`, `stdio.test.js`, `tools.test.js` (every tool and resource handler against a stubbed Evon HTTP API, incl. the `call_method` allow-list and TS/Python method-map parity), `ws-client.test.js`, which exercise the compiled `dist/`; Lovelace card — `card.test.js`, which loads `custom_components/evon/www/evon-camera-recording-card.js` into a `node:vm` context with minimal DOM stand-ins (no browser). Run with `npm run build && npm run test:mcp`.

### Test Architecture

**CI runs linting and pytest.** `tests/conftest.py` makes the suite importable with or without Home Assistant installed:

| Situation | What happens |
|-----------|--------------|
| `homeassistant` not importable | The top of `conftest.py` builds `MagicMock` stand-ins (with real string constants for the climate/light enums) and registers them in `sys.modules` **globally, before** anything imports `custom_components.evon` |
| `pytest-homeassistant` not installed | Tests that need the real HA runtime carry the `requires_ha_test_framework` marker (`conftest.py`, a `pytest.mark.skipif`) and are skipped |
| Full environment (`requirements-test.txt`, Python 3.14) | Everything runs; `hass` and the other fixtures come from the plugin |

- `test_api.py`, `test_translations.py`, `test_ws_*.py`, `test_constants.py`, … simply `from custom_components.evon... import ...` — they do **not** mock HA themselves; when HA is absent they run on the conftest stand-ins.
- The platform unit tests (`test_cover_unit.py`, `test_select_unit.py`, `test_sensor_unit.py`, `test_binary_sensor_unit.py`, `test_diagnostics_unit.py`) go one step further: an autouse fixture pops the cached `custom_components.evon*` modules, swaps its own `_HA_MODULES` list of stubs into `sys.modules` (e.g. a minimal `CoordinatorEntity`, `DeviceInfo = dict`) and re-imports the platform, so entity classes can be instantiated without HA's base classes. Several other files (`test_base_entity.py`, `test_button_events.py`, `test_camera_mp4.py`, `test_camera_recorder.py`, `test_event.py`, `test_optimistic_state.py`, `test_processors.py`) also patch `sys.modules` for the same reason.
- Integration-style tests (`test_config_flow.py`, `test_coordinator.py`, `test_light.py`, `test_climate.py`, `test_services.py`, `test_base_entity.py`, …) carry `requires_ha_test_framework`.

**Why this matters for agents:** importing `custom_components.evon.*` executes the package `__init__.py`, which imports `homeassistant`. A new no-HA test should rely on the conftest stand-ins (don't add another mock layer unless you need to instantiate an entity class) and must not assert HA behaviour the stubs cannot provide; a test that needs real HA behaviour gets the `requires_ha_test_framework` marker.

### Running Tests

```bash
# Install test dependencies (Python 3.14 required — an older interpreter fails with
# "No matching distribution found for pytest-homeassistant")
pip install -r requirements-test.txt

# Run all tests (HA-dependent tests will be skipped if HA not installed)
pytest

# Run with verbose output
pytest -v
```

### CI Checks

The CI workflow (`.github/workflows/ci.yml`) runs on pushes to `main`, on pull requests and on `v*` tags (the whole workflow, not just hassfest):
Every action is pinned by commit SHA with a `# vX.Y.Z` comment (Renovate's `helpers:pinGitHubActionDigests` keeps them current), both workflows set `permissions: contents: read` at the top (CodeQL jobs add `security-events: write`), and ruff/pip-audit come from the pinned `requirements-lint.txt`.

1. `ruff check` - Python linting (custom_components/evon/ and tests/)
2. `ruff format --check` - Python formatting
3. `mypy custom_components/evon/ --ignore-missing-imports` - **advisory only** (`continue-on-error: true`; ~120 errors remain (120 on 2026-11-15, mypy 2.4.1 / HA 2026.11.1), tracked in `docs/CODE_ANALYSIS_BACKLOG.md`) — a red mypy step never fails the build, so do not rely on CI to catch type errors
4. `npm audit --audit-level=high` - npm security audit (fails the build). Steps 4–7 run in this order in the "Lint TypeScript" job on a Node **24 + 26** matrix (24 = the `engines` floor `>=24.22.1`, 26 = current LTS) with `check-latest: true`, so each run gets the newest patch release rather than the runner's cached Node
5. `npm run lint` - TypeScript linting
6. `npm run build` - TypeScript compilation
7. `npm run test:mcp` - MCP server and Lovelace card tests (92 tests)
8. `pip-audit` - Python dependency audit (advisory-only, `continue-on-error: true`; HA hard-pins its deps, so
   findings there are usually not fixable downstream)
9. `pytest tests/ --cov=custom_components/evon --cov-fail-under=76` - Python tests (matrix: Python 3.14, Ubuntu + macOS); coverage below 76% fails the build; Codecov upload with `fail_ci_if_error: true`
10. HACS validation - Custom component structure check (`hacs/action`)
11. hassfest - Home Assistant's own integration validator (manifest keys and ordering, declared
    `dependencies`/`after_dependencies` for every imported component, translation key format
    `[a-z0-9-_]+`, services, config flow). Run it locally before pushing:
    `docker run --rm --platform linux/amd64 -v "$PWD":/github/workspace ghcr.io/home-assistant/hassfest`

Additional workflows:
- **CodeQL** (`.github/workflows/codeql.yml`) - Security scanning for Python and JavaScript/TypeScript on push, PRs, and weekly schedule. Results in the repo's Security tab.
- **Renovate** (`renovate.json`) - Active (the Mend Renovate app ran in silent mode until 2026-10-12, which is why no PRs appeared before then): schedule `every weekend` (Europe/Vienna), updates grouped into npm deps / npm devDeps / pip / GitHub Actions PRs, nothing is proposed before it is 3 days old (`minimumReleaseAge`, so a hijacked release is usually yanked first), patch updates automerge on green CI, GitHub Actions stay digest-pinned, the TypeScript major is held (typescript-eslint does not support TS 7 yet), `@types/node` is pinned `<25` (Node 24 floor), Node majors in the CI matrix are disabled (change them by hand together with `engines`) and the CI `python` version is excluded (bumped by hand with the HA floor); the Dependency Dashboard is issue #21.

### Pending Home Assistant Deprecations

Known upcoming HA changes that touch this integration but are not actionable yet (the replacement API is newer than the supported HA floor):

| HA change | Affects | Warns from | Removed in | Action |
|-----------|---------|------------|------------|--------|
| Standard button event types (`ButtonEventType`) | `event.py` (`single_press`/`double_press`/`long_press`) | — (optional) | — | Optional; custom event types stay valid |

Already handled (v1.25.0, HA floor 2026.11): climate `native_*` temperature properties (`_attr_native_temperature_unit`, `native_current_temperature`, `native_target_temperature` — `min_temp`/`max_temp` keep their names), `DeviceInfo` built with keyword arguments only (dataclass since 2026.11; never `info["key"] = …`, link devices to the hub with `**hub_link(self.coordinator)` from `base_entity.py`, which omits the key while the hub is unknown so it stays `UNDEFINED` — an explicit `via_device_id=None` would unlink the hub), entry functions return `None` and unload failures raise `ConfigEntryError` (`async_unload_platforms_or_raise`; HA then marks the entry FAILED_UNLOAD until a restart — the rollback only keeps WS/services alive meanwhile; an entry *newer* than `EvonConfigFlow.VERSION` is refused by HA before `async_migrate_entry` runs, so do not add a "newer version" branch there), repair issues pass `config_entry_id=`. Already handled (v1.23.0): `via_device` → `via_device_id`, `DeviceEntry.config_entries` → `DeviceEntry.config_entry_id`, `CONCENTRATION_PARTS_PER_MILLION` → `UnitOfRatio.PARTS_PER_MILLION`, `async_update_reload_and_abort` with an update listener → `async_update_entry` + listener-driven reload. The autouse fixture `fail_on_ha_deprecation_report` (tests/conftest.py) turns any new HA deprecation report into a test failure, so new ones surface as soon as the harness moves to the HA release that introduces them.

**Test package (November 2026):** the HA-backed tests run on `pytest-homeassistant`, Home Assistant core's own test package. `pytest-homeassistant-custom-component` stopped at HA 2026.10.4 and is officially broken (its README, 2026-11-03) — do not go back to it, and never install both (overlapping fixtures). Each `pytest-homeassistant` release pins `homeassistant==` the same version; keep its floor in `requirements-test.txt` at the integration's minimum HA. Traps the package brings, all handled in `pytest.ini` / `tests/conftest.py` (details in DEVELOPMENT.md → Unit Tests): `-p no:respx` (HA's `httpx2` alias must load before `httpx`), `hass_config_dir` overridden with a fresh temp dir and `media_dirs["local"]` re-pointed into it (the package hard-codes the shared `tests/testing_config/media`, and the integration creates `evon_recordings` there at setup — a `tests/testing_config/` folder appearing in `git status` means this broke), and blocked sockets: an entry a test sets up needs `http_only: True` in its options (or the `no_websocket` fixture in `test_config_flow.py` for flow-created entries), else the run warns `A test tried to use socket.socket`.

**Before committing:** run the one-line check from the Pre-Commit Checklist below.

## Pre-Commit Checklist

**IMPORTANT**: Before every commit, ensure documentation is updated:

1. **Update ALL documentation files** if the changes affect them:
   - `README.md` - User-facing features, installation, configuration
   - `DEVELOPMENT.md` - Architecture, API reference, code patterns
   - `AGENTS.md` - AI agent guidelines, debugging tips, gotchas
   - `docs/*.md` - Detailed technical documentation (e.g., BLIND_TILT_BEHAVIOR.md)

2. **Run linting** before committing:
   ```bash
   ruff check custom_components/evon/ tests/ && ruff format --check custom_components/evon/ tests/ && npm run lint
   ```

3. **Check for undocumented API discoveries** - Any new properties, methods, or behaviors found during development should be documented.

---

## Release Process

**Full recipe: see [RELEASING.md](RELEASING.md)** (regular release from `main`, hotfix release from a previous tag, HACS compatibility, version numbering, checklist). The rules an agent must not get wrong:

1. **Version numbers** - update ALL FOUR files and make them match: `package.json`, `package-lock.json` (run `npm install --package-lock-only`), `pyproject.toml`, `custom_components/evon/manifest.json`. (Historic mistake: `package.json` stayed at v1.4.1 while v1.11.0 shipped.)
2. **Version history** - a `CHANGELOG.md` section (`## [X.Y.Z] - YYYY-MM-DD`, bullets under Breaking changes / Added / Changed / Fixed / Project; the date is set when tagging) plus one row in the README.md Version History table. Both must be in the tagged commit — HACS renders README from the tag.
3. **Docs** - review README.md, DEVELOPMENT.md, AGENTS.md and `docs/*.md`.
4. **Checks** - the Pre-Commit Checklist command, `npm run build`, and hassfest locally (see CI Checks).
5. **The GitHub release title must NOT contain the version** - HACS prepends the tag (see the note at the top of this file).

**Dependency updates:** Renovate (`renovate.json`) opens grouped PRs every weekend and automerges patch updates on green CI; review minor/major PRs by hand (Dependency Dashboard: issue #21).

## Version History

The detailed version history lives in **[CHANGELOG.md](CHANGELOG.md)** (Keep a Changelog
format, one section per version). README.md keeps a one-line highlights table.

**IMPORTANT**: Before adding an entry, check the latest version section in CHANGELOG.md.
Never rewrite the section of an already-released version — create the next version's
section instead (marked `Unreleased` until it is tagged, when the date is filled in).
Keep entries as short bullets under *Breaking changes / Added / Changed / Fixed /
Project*; technical detail that agents need (property names, traps, method names) belongs
in the topic sections of this file, not in the changelog.
