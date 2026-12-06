# Documentation audit — evon-ha (branch review/full-audit, 2026-11-15)

Scope: README, DEVELOPMENT, AGENTS, CHANGELOG (Unreleased + structure), RELEASING, SECURITY,
docs/{BLIND_TILT_BEHAVIOR,ENERGY_STATISTICS,WEBSOCKET_API,INTERCOM_AUDIO,CODE_ANALYSIS_BACKLOG}.md,
.env.example, services.yaml, root .mjs headers, code comments/docstrings with factual claims.
Read-only; no repo file was modified (git status unchanged: only the pre-existing `?? REVIEW.md`).

## Verified OK (no finding)

- Versions: package.json / package-lock.json / pyproject.toml / manifest.json all 1.24.0. RELEASING.md
  (steps 1 + checklist) bumps all four at release time -> not a finding. hacs.json `homeassistant: 2026.11.0`
  = README requirement/badge = `pytest-homeassistant>=2026.11.0` floor; installed pytest-homeassistant
  2026.11.1 -> homeassistant 2026.11.1 (matches DEVELOPMENT.md:1139).
- Test counts: 1532 Python (collected and **passed**, 0 skipped — matches DEVELOPMENT.md:1162), 30 Node.
- AGENTS.md "Unit Tests" list and DEVELOPMENT.md test list = exactly the 54 files in tests/ (both directions).
- Constants quoted in docs all match const.py: WS_POLL_INTERVAL 120, WS_CONTROL_MAX_IN_FLIGHT 2,
  POLL_DETAIL_MAX_IN_FLIGHT 8, WEATHER_POLL_INTERVAL 30, WEATHER_REDISCOVERY_INTERVAL 300,
  WS_HEARTBEAT_INTERVAL 30, WS timeouts 10/30, reconnect 5->300 + 0.25 jitter, resubscribe 3/2.0,
  quiesce 5.0, optimistic timeout 30, tolerance 2, cover stop 0.3, camera 5.0/10, image cap 5 MB,
  poll 5–300 default 30, double-click 0.2–1.4 default 0.8, long press 1.5, door 1–30 default 2,
  recording 30–3600 default 300, 1 GiB free-space floor, connection-failure threshold 3, token TTL 3600,
  pool 10/5, stale-cleanup 15 s. MCP heartbeat 30000/10000/1000 ms.
- Services: 12 services in services.yaml = const.py = README Actions table; start/stop_recording vol schemas
  (__init__.py:86-94) match README/AGENTS.
- Options-flow sections, conditions and ranges (config_flow.py:740-870) match README.
- WS property-mapping table (DEVELOPMENT.md:405-419) matches ws_mappings.py SUBSCRIBE_PROPERTIES/PROPERTY_MAPPINGS.
- MCP tools (19) and resources (6) tables match src/tools + src/constants.ts RESOURCE_URIS; ws-client method
  and convenience-function tables match src/ws-client.ts.
- PLATFORMS list, processors list, event names/payloads (evon_doorbell, evon_button_press,
  evon_recording_finished incl. `frames` only on auto-stop), log messages quoted in README troubleshooting,
  WS status sensor states/attributes, statistic IDs, recorder/after_dependency claims, fetch_image
  no-redirect/re-login, open_intercom_door no-resend logic, semaphore placement (api.py:642/836/994).
- CI table/list vs .github/workflows/ci.yml + codeql.yml (triggers, permissions, matrix, coverage 76,
  Codecov fail_ci_if_error) and renovate.json rules — consistent (see DOC-9 for one ordering nit).
- All relative links and #anchors in the 11 docs resolve (scripted check). No identifier quoted in backticks
  is missing from the code (scripted check; only Evon API property/method names and HA/third-party names
  are absent, as expected).

## Findings

| ID | Doc file:line | Sev | Claim (quote) | Reality (evidence) | Proposed exact fix |
|----|---------------|-----|---------------|--------------------|--------------------|
| DOC-1 | README.md:160 | Medium | `\| **Config migration failed** \| Error if configuration was created with a newer incompatible version. \|` | No such repair issue exists. strings.json `issues` = connection_failed, stale_entities_cleaned, relay_migrated_to_light, websocket_disconnected; `async_migrate_entry` (__init__.py:988-993) says HA itself refuses newer entries; CHANGELOG.md:101-103 (Unreleased/Project) says the issue was removed. | Delete the row. |
| DOC-2 | DEVELOPMENT.md:1087 | Medium | `\| Config migration \| Incompatible version \| Error \| No \|` | Same as DOC-1. | Delete the row. |
| DOC-3 | AGENTS.md:840 | Low | "Repairs: … relay migration notices, config migration warnings" | Same as DOC-1. | Drop ", config migration warnings". |
| DOC-4 | README.md:254 | Medium | "Activity display: Shows when system is actively Heating, Cooling, or Idle" | `hvac_action` returns only OFF / HEATING / COOLING, never IDLE (climate.py:152-168; AGENTS.md "There is **no `idle`** state"). | "Activity display: shows whether the room is currently Heating, Cooling or Off". |
| DOC-5 | AGENTS.md:206-213, 612 | Medium | "### Bathroom Radiators - TOGGLE CONTROL … 1. **Control method**: Use `Switch` method to toggle on/off 2. **No separate on/off methods**: Only toggle is available"; table: "Yes (use `Switch` method to toggle)" | HA turns radiators **on** with `SwitchOneTime` (api.py:955-961, ws_control.py:203-211 "SwitchOneTime: Explicit turn ON … (WORKS)") and uses `Switch` only for off after a state check (api.py:963-976). DEVELOPMENT.md:760-761 is correct. (The MCP tool uses `Switch` for both — src/tools/radiators.ts:58.) | Heading "Bathroom Radiators - SwitchOneTime ON, Switch (toggle) OFF"; items 1–2 → "**On**: `SwitchOneTime` (idempotent, restarts the `EnableForMins` timer). **Off**: `Switch` (toggle) only after confirming `Output` is true — `SwitchOff` is acknowledged but does nothing. The MCP tool still toggles with `Switch` for both."; table cell → "Yes (`SwitchOneTime` on, `Switch` toggle for off)". |
| DOC-6 | AGENTS.md:472 | Low | "`tests-mcp/` (… MCP server: `api-client`, `index`, `registry`, `stdio`, `ws-client` `.test.js`; Lovelace card: `card.test.js`)" | tests-mcp/ also contains helpers.test.js (listed correctly at AGENTS.md "Node tests" and DEVELOPMENT.md:1229). | Insert `helpers` after `api-client`. |
| DOC-7 | AGENTS.md:940 | Low | "A few other files (`test_event.py`, `test_button_events.py`, `test_camera_mp4.py`, `test_processors.py`) also patch `sys.modules`" | Also test_base_entity.py, test_camera_recorder.py, test_optimistic_state.py (grep `sys.modules` tests/). | Add those three, or say "Several other files (e.g. …)". |
| DOC-8 | AGENTS.md:966; docs/CODE_ANALYSIS_BACKLOG.md:153, 272; ci.yml comment | Low | "~100 errors remain" | `mypy custom_components/evon/ --ignore-missing-imports` (mypy 2.4.1) → "Found 119 errors in 19 files". | "~120 errors remain (119 at 1.25.0, mypy 2.4.1 / HA 2026.11.1)"; add the 1.25.0 measurement to CODE_ANALYSIS_BACKLOG.md:272-274. |
| DOC-9 | AGENTS.md:967-970 | Low | Steps "4. npm run lint, 5. build, 6. test:mcp, 7. npm audit" | Actual job order: `npm audit --audit-level=high` → lint → build → test:mcp (ci.yml lint-typescript). Harmless but the numbering implies order. | Move `npm audit` to step 4 and renumber, or say "in this job (audit, lint, build, tests)". |
| DOC-10 | AGENTS.md:189, 611; code comment ws_mappings.py:258 | Low | "Contains `ClimateControlUniversal`"; comment "ClimateControlUniversal may have prefix (e.g., SmartCOM.Clima.ClimateControlUniversal)" | The substring matched is `EVON_CLASS_CLIMATE_UNIVERSAL = "Heating.ClimateControlUniversal"` (const.py:76; ws_mappings.py:259; processors/climate.py:34). `SmartCOM.Clima.ClimateControlUniversal` would **not** match. DEVELOPMENT.md:614 has it right. | AGENTS: "Contains `Heating.ClimateControlUniversal`"; comment: "may have a suffix/variant (e.g. Heating.ClimateControlUniversal.V2)" (matches AGENTS Architecture Decision 11). |
| DOC-11 | DEVELOPMENT.md:1124-1131 | Medium | "# Test switch/button event detection (requires EVON_TOKEN in .env) node ws-switch-listener.mjs [mode] # Modes: lights, switches, all" | The script's `switches` mode queries `Base.bSwitchUniversal` (ws-switch-listener.mjs:88), not the `SmartCOM.Switch` buttons the integration uses, and its header records the obsolete negative finding (see DOC-12). `EVON_TOKEN` is not in .env.example. The working probe is ws-security-door.mjs (uses EVON_USERNAME/PASSWORD). | Replace with: "`node ws-security-door.mjs` — monitors a security door / 2N intercom / doorbell input (instance IDs are hard-coded for the reference system; needs EVON_HOST/EVON_USERNAME/EVON_PASSWORD in .env). `ws-switch-listener.mjs` is a historical experiment (needs `EVON_TOKEN`, subscribes to `Base.bSwitchUniversal`, not `SmartCOM.Switch`)." |
| DOC-12 | ws-switch-listener.mjs:6-15 (header) | Low | "FINDINGS (Negative): Physical switches (Base.bSwitchUniversal) do NOT expose press events … No Pressed, State, Value, or similar properties exist" | Superseded: `SmartCOM.Switch` buttons fire `IsOn` ValuesChanged events (WEBSOCKET_API.md:1117-1205, AGENTS.md Physical Buttons, event.py `EvonButtonEvent`). WEBSOCKET_API.md:1397 already flags the header as stale. | Prepend: "HISTORICAL (pre-February 2026): superseded — SmartCOM.Switch buttons DO fire IsOn ValuesChanged events; see docs/WEBSOCKET_API.md → Physical Switches. The findings below are kept for reference only." |
| DOC-13 | ws-security-door.mjs:5-6, 14-15 (header) | Low | "Unlike physical wall switches (Taster), security doors and intercoms DO expose real-time state changes"; "Usage: node ws-security-door.mjs" | Taster do expose events (see DOC-12). Script subscribes to hard-coded `Door7586`, `Intercom2N1000`, `Intercom2N1000.DoorSwitch` (lines 129-145) and reads EVON_HOST/EVON_USERNAME/EVON_PASSWORD (optional EVON_TOKEN) from .env — not stated. | "Like physical wall buttons (SmartCOM.Switch), security doors and intercoms expose real-time state changes." Usage: "Needs EVON_HOST, EVON_USERNAME, EVON_PASSWORD (or EVON_TOKEN) in .env; edit the hard-coded instance IDs (Door7586, Intercom2N1000) for your system." |
| DOC-14 | .env.example (whole file) | Low | Lists HA_MCP_URL, HA_TOKEN, EVON_ENGINE_ID; omits EVON_TOKEN | No tracked code reads HA_MCP_URL, HA_TOKEN or EVON_ENGINE_ID (MCP server reads only EVON_HOST/USERNAME/PASSWORD/PASSWORD_ENCODED, src/config.ts:35-40; it has no remote/relay mode). EVON_TOKEN is required by ws-switch-listener.mjs:34-40 and optional in ws-security-door.mjs:48; EVON_PASSWORD_ENCODED (src/config.ts:39) and HA_LOG_JOURNAL_LINES (scripts/ha-logs.sh:39) are undocumented here. | Remove EVON_ENGINE_ID (or comment "not used by the MCP server, which is local-only"); mark HA_MCP_URL/HA_TOKEN "for your own Claude Code HA MCP config, not read by repo code"; add commented `# EVON_PASSWORD_ENCODED=true\|false`, `# EVON_TOKEN=` (root .mjs probes), `# HA_LOG_JOURNAL_LINES=300000`. |
| DOC-15 | CHANGELOG.md:13, 886; RELEASING.md:26-27, 39 | Low | `## [Unreleased]` with no link definition; RELEASING: "the version's section must exist; replace "Unreleased" in its heading with today's date and point its compare link at the tag"; awk `'/^## \[X.Y.Z\]/…'` | The section heading carries no version (`## [Unreleased]`), so "replace Unreleased with today's date" yields `## [today]`, and the awk extraction finds nothing until the heading is renamed to `## [1.25.0] - date`. There is no `[Unreleased]:` reference at the bottom to "point at the tag" (link refs start at `[1.24.0]:`, line 886). | CHANGELOG: add `[Unreleased]: https://github.com/milanorszagh/evon-smart-home-homeassistant-integration/compare/v1.24.0...HEAD` above line 886. RELEASING step 2: "rename `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD`, change the `[Unreleased]:` link to `[X.Y.Z]: …/compare/vPREV...vX.Y.Z` and add a fresh `[Unreleased]: …/compare/vX.Y.Z...HEAD`". |
| DOC-16 | README.md:53-66 | Low | Install steps numbered 1, 2, 3, **5** | Step 4 missing. | Renumber "5." → "4.". |
| DOC-17 | docs/ENERGY_STATISTICS.md:92-93 | Low | "record the native `sensor.*_energy` meter entity" | The meter entity is named "Energy Total" (sensor.py:66-68) → `sensor.*_energy_total`, as README.md:299 and the same doc (line 128, 229) say. | `sensor.*_energy_total`. |
| DOC-18 | src/ws-client.ts:880-884 (docstring) | Medium | "When setting only position or angle, the other value defaults to the current cached value or 0 if unknown." | There is no cache: `moveBlindToPosition(instanceId, options.angle ?? 0, options.position ?? 0)` (ws-client.ts:900). An angle-only call therefore drives the blind to position 0 (fully open). DEVELOPMENT.md:373 states it correctly. | "When only position or angle is given, the other defaults to 0 (angle 0 / position 0 = fully open) — there is no cache, so pass both." |
| DOC-19 | src/ws-client.ts:386-389 (docstring) | Low | "Subscribe to property changes and get initial values. Returns the initial values." | Always returns `{}` (line 405, comment "Return empty - values come via event"). | "Subscribe to property changes. Initial values arrive through the callback (ValuesChanged); the returned object is always empty." |
| DOC-20 | custom_components/evon/api.py:958; ws_control.py:204 (comments) | Low | "verified working January 2025"; "# Verified January 2025:" | Repository starts 2026-01-14; radiators were added in 1.7.x (2026-01-15/16). | "January 2026". |
| DOC-21 | custom_components/evon/coordinator/processors/weather.py:7-8 (docstring) | Low | "See docs/INTERCOM_AUDIO.md's sibling note and AGENTS.md "Weather station (proxy)"." | INTERCOM_AUDIO.md has nothing about weather; the AGENTS heading is "Weather Station (proxy) - CRITICAL"; DEVELOPMENT.md:595-601 has the proxy write-up. | "See AGENTS.md → "Weather Station (proxy)" and DEVELOPMENT.md → "Reading a shared controller (weather station)"." |
| DOC-22 | custom_components/evon/ws_control.py:56-63 (module docstring) | Low | "IMPORTANT: Don't trigger HTTP refresh after WS commands (causes race condition)"; "Let WebSocket push actual values (no HTTP refresh needed)" | Entities arm a 5 s fallback HTTP recheck after every command unless a WS event arrives (base_entity.py:186 `_schedule_post_command_recheck`, :278 "Post-command recheck firing"). WEBSOCKET_API.md:575 states the correct nuance. | "Don't refresh via HTTP *immediately* after a WS command; the entity arms a 5 s recheck (POST_COMMAND_QUIESCE_PERIOD) that any WS event cancels." |
| DOC-23 | docs/CODE_ANALYSIS_BACKLOG.md:11, Fixed #37, #38 | Low | "Suite size … (v1.23.0): 1337 Python tests, 23 MCP tests"; "#37 Replace password encoding heuristic with explicit configuration"; "#38 Add method allowlist and confirmation for `call_method`" | Now 1532 / 30. The heuristic is still the default (`isPasswordEncoded()` auto-detect, src/config.ts; `EVON_PASSWORD_ENCODED` only overrides — as DEVELOPMENT.md:248 says). `call_method` has an allowlist but no confirmation step (src/tools/generic.ts:101-125). | Update the size line (or note "at 1.25.0: 1532/30"); #37 → "Add explicit `EVON_PASSWORD_ENCODED` override for the encoding heuristic"; #38 → "Add method allowlist for `call_method`". |
| DOC-24 | SECURITY.md:5-6, 16-17 | Low | "Please update through HACS …"; "or as shown in HACS" | Since HA 2026.11 HACS is the built-in Marketplace (README.md:51, RELEASING.md:89-98); minimum HA is 2026.11. | "update through the Home Assistant Marketplace (formerly HACS)"; "or as shown in the Marketplace". |
| DOC-25 | DEVELOPMENT.md:13-67 (architecture tree) | Low | Tree lists every file of custom_components/evon/ | Omits `brand/` (icon.png, logo.png, dark_icon.png, dark_logo.png — tracked) and `coordinator/` is fine. Repo-root `brands/custom_integrations/evon/` also undocumented. | Add `├── brand/               # Local brand images (icon/logo, light + dark) shown by HA` (and one line on root `brands/` if it is still needed). |
| DOC-26 | DEVELOPMENT.md:651 | Low | "`SetValue ColorTemp` \| `value` (Kelvin) \| HTTP Fallback Name: **-**" | Canonical name is `SetColorTemp` (api.py:799-801 `call_method(..., "SetColorTemp", [kelvin])`, ws_control.py LIGHT_MAPPINGS → SetValue ColorTemp). `call_method` falls back to HTTP `POST /instances/{id}/SetColorTemp` (api.py:649-654) — whether that endpoint exists is unverified. | Row: "`SetColorTemp` (→ `SetValue ColorTemp`) \| `[kelvin]` \| `SetColorTemp` (HTTP fallback is attempted; not verified on hardware)". |
| DOC-27 | DEVELOPMENT.md:258; AGENTS.md "Useful MCP Tools" (`call_method` row) | Low (code/doc gap) | "`call_method` \| Call an allowed method on a light, blind, climate or bathroom-radiator instance" | The allowlist (src/tools/generic.ts:16-30) is `Switch, SwitchOn, SwitchOff, GetValue, Toggle, Open, Close, Stop, SetPosition, SetColor, SetBrightness, SetTemperature, SetMode` — it includes names the docs say don't exist/aren't used and excludes the documented working ones (`BrightnessSetScaled`, `SetAngle`, `MoveToPosition`, `WriteDayMode`/`WriteNightMode`/`WriteFreezeMode`, `WriteCurrentSetTemperature`, `SwitchOneTime`, `Activate`). The docs never list it. | Either document the allowlist in DEVELOPMENT.md's tool table, or (code) align it with the canonical methods; flag to the code-review owner. |
| DOC-28 | README.md:405-433 (card usage) | Low (missing) | Card resource instructions | AGENTS/INTERCOM_AUDIO note that the frontend service worker caches the card even with `cache_headers=False`; users updating the integration are not told to cache-bust. | Add: "After updating the integration, append `?v=<version>` to the resource URL (or hard-refresh) so the browser loads the new card." |

## Commands run

| Command | Result |
|---------|--------|
| `source .venv/bin/activate && pytest --co -q` | `1532 tests collected` |
| `source .venv/bin/activate && pytest -q -p no:cacheprovider` | `1532 passed, 5 warnings in 52.20s` (0 skipped) |
| `ruff check custom_components/evon/ tests/ && ruff format --check custom_components/evon/ tests/` | `All checks passed!`, `100 files already formatted` |
| `npm run lint` | exit 0 |
| `npx tsc --noEmit` | exit 0 |
| `npm run build` | exit 0 (writes gitignored dist/) |
| `npm run test:mcp` | `tests 30, pass 30, fail 0` |
| `mypy custom_components/evon/ --ignore-missing-imports` (cache in scratchpad) | `Found 119 errors in 19 files (checked 44 source files)`, mypy 2.4.1 |
| `.venv/bin/pip show pytest-homeassistant homeassistant` | 2026.11.1 / 2026.11.1, Python 3.14.8 |
| scripted link/anchor check over all 11 docs | all relative links and anchors resolve |
| scripted backtick-identifier check (AGENTS/DEVELOPMENT/README/RELEASING/SECURITY/docs) | no missing code identifiers (only Evon API / HA / third-party names) |
| `git status --short` before/after | unchanged (`?? REVIEW.md` only) |

Not run (per instructions): hassfest/docker, deploy scripts, anything touching the controller or HA.

## External URLs (listed, not fetched)

brands.home-assistant.io/evon/icon.png · building.schrack.at/ · building.schrack.at/evon-smarthome-partner/ ·
codecov.io/gh/milanorszagh/evon-smart-home-homeassistant-integration · contributors.home-assistant.io/marketplace/ ·
docs.renovatebot.com · github.com/…/actions/workflows/ci.yml (+ badge) · github.com/…/releases ·
github.com/…/security/advisories/new · img.shields.io badges (HA 2026.11+, MIT, Marketplace, release) ·
keepachangelog.com (+ /en/1.1.0/) · my.home-assistant.io badges + redirects (config_flow_start?domain=evon,
marketplace_repository?owner=milanorszagh&repository=evon-smart-home-homeassistant-integration&category=integration) ·
opensource.org/licenses/MIT · home-assistant.io · CHANGELOG compare links (github.com/…/compare/vA...vB) ·
INTERCOM_AUDIO: sip.evon-smarthome.at (SIP host, not a web link).
Note: brands.home-assistant.io serves custom integrations under `/_/evon/…`; whether `/evon/icon.png` resolves
was not checked.
