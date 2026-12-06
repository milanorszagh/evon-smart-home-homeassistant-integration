# MCP server audit (src/, tests-mcp/, root .mjs scripts)

Branch `review/full-audit`, 2026-11-15. Read-only audit. Commands I ran: `npm run lint` (clean), `npm run build` (clean), `npm run test:mcp` (30/30 pass), `npm audit` (1 moderate: hono <=4.13.15, pulled in by `@modelcontextprotocol/sdk@1.32.2` → `@hono/node-server`; only the SDK's HTTP transports use it, the stdio server does not), `npm outdated` (ws 8.22.1→8.23.0, dotenv 18.0.9→18.0.10, eslint 10.14→10.15, typescript-eslint 8.72.1→8.72.2; typescript 7 and @types/node 26 are held on purpose).

I verified one claim empirically with a local loopback server (scratchpad `redir.mjs`, no controller involved): Node `fetch()` follows a `302 → /login` on a POST, turns it into a `GET /login`, and returns `200` with HTML (`r.redirected === true`).

## 1. Findings

| ID | file:line | Sev | Category | Evidence | Proposed fix | Conf. |
|---|---|---|---|---|---|---|
| MCP-1 | src/api-client.ts:50-88 (+ src/auth.ts:27) | **High** | Correctness / auth | The re-login branch `if (response.status === 302 \|\| 401)` cannot see a 302. `fetch` runs with the default `redirect: "follow"`, so an expired token (`302 → /login`, which AGENTS.md says was verified 2026-11-02) is followed: the POST becomes `GET /login`, the reply is `200` HTML, and line 96 throws `Invalid JSON response`. `currentToken` is not cleared on that path, and `TOKEN_VALIDITY_DAYS` = 27 (constants.ts:108), so **every later call fails until the MCP process restarts**. The only test (api-client.test.js:46) mocks a 401, never a 302. | Pass `redirect: "manual"` on both fetches, and treat `opaqueredirect`/3xx as auth expiry. Also clear `currentToken` on a non-JSON or HTML reply. Consider a shorter TTL (HA uses 1 h). | High (reproduced the fetch behaviour locally) |
| MCP-2 | src/index.ts:43 + src/config.ts:38-45 | Medium | Config validation | `EVON_PASSWORD` is the *encoded* value. With `EVON_PASSWORD` unset, `encodePassword(user, "")` still returns an 88-char hash, so `!EVON_PASSWORD` never fires. A missing password shows up later as an opaque `Login failed: 401`. | Check `process.env.EVON_PASSWORD` (raw) in `main()`, or export a `hasPassword` flag. | High |
| MCP-3 | src/tools/radiators.ts:33-59 | Medium | Correctness / duplication with Python | The comment says "The Evon API only exposes a Switch (toggle) method". That is false: `SwitchOneTime` is an explicit, idempotent ON (custom_components/evon/api.py:956-961, ws_control.py:204-210, and ws-client.ts:604 itself). The tool reads `Output` and then toggles with `Switch`, so "on" has a needless TOCTOU race and can turn the radiator **off**. | Use `SwitchOneTime` for "on". Keep the read-then-`Switch` only for "off". Add `SwitchOneTime` to the call_method allow-list. | High |
| MCP-4 | src/helpers.ts:140-156 (used by blind/climate `_all`, light fallback) | Medium | Robustness | `controlAllDevices` fires every request at once with `Promise.all`. AGENTS.md Note #6 says the controller executes a session's commands serially, and light fades take 0.1–1.3 s each. With 10 s per request (`API_TIMEOUT_MS`), the tail of a large batch reports "failed (timeout)" even though it runs. HA bounds this with a semaphore of 2. | Run the batch with a small concurrency limit (2–4), or sequentially. | Medium (inferred from the documented controller behaviour, not measured over HTTP) |
| MCP-5 | src/tools/lights.ts:77-98 | Low | Correctness | The fallback catches *any* error, including a timeout after `SwitchAllOff` was already queued. It then re-sends a per-light SwitchOff to every light. That is idempotent for on/off, but it doubles the load in exactly the overload case. | Fall back only on 404 (no `Base.ehLight` group object), not on timeout. | Medium |
| MCP-6 | src/api-client.ts:107-113 | Low | Type safety | A bare JSON array passes the shape check. Every caller reads `.data` (e.g. helpers.ts:94 `instancesCache = result.data`), so an array, or an object with `statusCode` but no `data`, gives `undefined` and then a `TypeError` in `.find`/`.filter`. `json as ApiResponse<T>` is an unchecked cast. | Require `"data" in json`, or normalise arrays to `{data: json}`. | High |
| MCP-7 | src/tools/generic.ts:16-30 | Low | Allow-list quality | `GetValue`, `SetColor`, `SetBrightness`, `SetMode` and `SetTemperature` (the last exists only as a property) appear nowhere in docs/WEBSOCKET_API.md or the Python code. Documented methods are missing: `BrightnessSetScaled`, `SetAngle`, `WriteDayMode/NightMode/FreezeMode`, `WriteCurrentSetTemperature`, `SwitchOneTime`. `Switch` on lights is allowed although AGENTS.md TRAP #2 says it may toggle. This is not a security bypass, because `requireDevice` still limits the device kind. | Replace the list with per-kind documented methods (e.g. a map from kind to allowed methods). | High |
| MCP-8 | src/tools/generic.ts:107 | Low | Input schema | `params: z.array(z.unknown())` forwards arbitrary JSON (any size or depth) to the controller. | Use `z.array(z.union([z.number(), z.string(), z.boolean()])).max(4)`. | High |
| MCP-9 | src/tools/lights.ts:31; blinds.ts:30-31,58-59; climate.ts:30 | Low | Input schema | `z.number()` accepts fractions (e.g. brightness 37.5, position 12.3). HA always sends integers (api.py:794 `brightness: int`). | Add `.int()` to brightness, position and angle. | Medium (I did not verify that the controller rejects fractions) |
| MCP-10 | src/helpers.ts:118-127 vs custom_components/evon/coordinator/processors/climate.py:34 | Low | Duplication / drift | MCP matches the class exactly or by `.endsWith(".ClimateControlUniversal")` (also helpers.ts:57). Python uses a substring (`in class_name`), which is intentional per AGENTS.md "Architecture Decisions" #11. A class like `Heating.ClimateControlUniversal.V2` is a climate device in HA but refused by MCP. | Use `includes(...)` in both places. | High |
| MCP-11 | src/resources/summary.ts:22-36 | Low | Duplication / consistency | Re-implements the five `fetch*WithState` helpers, and builds `/instances/${l.ID}` **without** `sanitizeId`, unlike helpers.ts:167 and the other fetchers. The IDs come from the controller, so this is low risk. | Build the summary from `fetch*WithState()`, which also gives one place for any concurrency limit. | High |
| MCP-12 | src/helpers.ts:256-263 | Low | Misleading code | The comment and variable name say `NextSwitchPoint` is "hours-and-fraction" (`hoursRemaining`). DEVELOPMENT.md:763 and switch.py:269-275 treat it as minutes. The formula gives the same `M:SS` string as HA, so only the comment and name are wrong, but `timeRemaining` reads as `H:MM`. | Rename to `minutesRemaining` and fix the comment. | High |
| MCP-13 | src/config.ts:35 | Low | Config | `EVON_HOST` is not normalised. A trailing slash produces `//api/...` and `//login`, and a missing scheme gives an invalid URL. HA validates the host in its config flow. | Strip trailing `/` and require an `http(s)://` scheme in `requireEvonHost()`. | High |
| MCP-14 | src/ws-client.ts:251-255, 210-244, 194 | Low (module is unused by the server) | WS race | Socket listeners are not bound to their socket. A replaced socket's `close`/`message` handlers still touch `this.connected`, `rejectAllPending()` and `pendingRequests`. Example: after a connect timeout (line 202 `close()` starts a closing handshake that can take up to 30 s), a retried connect creates a new socket, and the old one's late `close` sets `connected=false` and rejects the **new** socket's pending calls. Because `sequenceId` resets to 1 (line 627), a late `Callback` from the old socket can resolve a new request that has the same id. `performConnect` also never closes or detaches an existing `this.ws`. | Capture `const ws = this.ws` and ignore events when `this.ws !== ws`. Call `removeAllListeners()` and `terminate()` on the old socket before creating a new one. | Medium |
| MCP-15 | src/ws-client.ts:220-243 | Low | WS correctness | The connect promise resolves on the **first message of any type**, but the comment says "Resolve on first Connected message". A close before any message does not reject; it waits out the 10 s timeout. | Resolve only on `type === "Connected"`, and reject in the connection-phase `close` handler. | High |
| MCP-16 | src/ws-client.ts:880-901 | Low | Doc/code mismatch | The `wsControlBlind` docstring says the missing value "defaults to the current cached value". There is no cache: `angle ?? 0` / `position ?? 0`, so a position-only call resets the tilt to 0 (or the reverse). The argument order of `MoveToPosition([angle, position])` (line 544) is **correct**. | Read the current Position/Angle first, or require both values. | High |
| MCP-17 | src/ws-client.ts (whole file, ~1000 lines); src/index.ts:32 | Info | Dead code | No tool or resource imports ws-client. DEVELOPMENT.md:289 documents it as a standalone script library. `index.ts:32` calls `getWsClient().disconnect()`, which only constructs a client in order to close it. Its convenience functions (`wsGetLights` with `"Base.bLight"`, etc.) are untested. | Either drop the shutdown hook (nothing opens a socket), or move ws-client into a separate entry point. | High |
| MCP-18 | src/ws-client.ts:4-6 | Info | Doc | The header says "Using console.warn instead of console.warn … console.warn writes to stderr and would corrupt the MCP protocol stream". That is garbled and backwards: the MCP stdio transport uses **stdout**, and stderr is safe. | Fix the comment. | High |
| MCP-19 | ws-switch-listener.mjs:7-15 | Low | Stale findings | The header says "FINDINGS (Negative): Physical switches … do NOT expose press events … WORKAROUND: monitor the devices that buttons control". This contradicts AGENTS.md "Physical Buttons (SmartCOM.Switch)": buttons fire `ValuesChanged IsOn` and are HA event entities. The script only queries `Base.bSwitchUniversal` (line 88), never `SmartCOM.Switch`. DEVELOPMENT.md:1127 still advertises it as the switch/button event test. | Update the header: the negative result applies to `Base.bSwitchUniversal` only, and `SmartCOM.Switch` does fire `IsOn`. Or delete the script. | High |
| MCP-20 | ws-security-door.mjs:38-43, 61-75; ws-switch-listener.mjs:32 | Low | Script hygiene | ws-security-door always re-encodes `EVON_PASSWORD`, unlike `isPasswordEncoded()` in config.ts:29. With the pre-encoded password that the MCP server accepts in `.env`, the hash is double-encoded and login fails. It does not check `response.ok`, and it hard-codes reference-system IDs (`Door7586`, `Intercom2N1000`). Both scripts fall back to `http://192.168.1.100`. `eslint.config.js:26` ignores `*.js`, and `npm run lint` covers only `src/`, so neither script is linted. Its header finding "DoorSwitch IsOn (doorbell button pressed)" matches AGENTS.md Architecture Decision #3 and is not a contradiction. | Reuse the auto-detect, check `response.ok`, take IDs from argv, and lint `*.mjs`. | High |
| MCP-21 | package-lock / @modelcontextprotocol/sdk → hono 4.13.13 | Low | Dependency | A known moderate advisory (5 GHSA). Not reachable over the stdio transport. CI `npm audit --audit-level=high` passes. | Run `npm audit fix`, or wait for an SDK bump through Renovate. | High |
| MCP-22 | src/tools/home-state.ts:38-39 | Info | Feature parity | Only the four fixed IDs from `HOME_STATE_IDS` work. HA also maps custom states (`home_state_option_for_id`). There is also no season-mode tool (`Base.ehThermostat.IsCool`). | Optional: resolve states from `filterHomeStates()`. | High |

Checked and found correct:
- No `MoveUp`/`MoveDown` anywhere. Blinds use `Open`/`Close`/`Stop`/`SetPosition`→`AmznSetPercentage` with Evon's 0=open convention, so no inversion is needed in MCP.
- Lights use `SwitchOn`/`SwitchOff`/`BrightnessSetScaled`, translated to `Amzn*` over HTTP only. `AmznTurnOn` is never sent over WS.
- WS `MoveToPosition` sends the angle first. WS brightness is clamped to 0–100 and has `transition = 0`.
- `sanitizeId` rejects `..`, empty segments and URL metacharacters. Every model-supplied ID passes through it: get_instance, get_property (property too), and requireDevice, which every control tool and call_method use.
- No token or password is logged. Login errors contain only status and statusText.

## 2. Test-quality findings

| ID | Test | Problem |
|---|---|---|
| TQ-MCP-1 | index.test.js:11-23 | Only asserts that `typeof setupGracefulShutdown === "function"`, so it fails only if the export is renamed. Importing it starts a real stdio MCP server inside the test runner process, which a `process.exit(0)` timer then kills. Shutdown behaviour (`disconnect`, exit) is never exercised. |
| TQ-MCP-2 | registry.test.js:58-80 | Checks registration names only, and `size >= expected` hides extra or unexpected tools. No handler is ever invoked, so all 19 tool handlers and 6 resource handlers have **zero behavioural coverage**: method names, HTTP translation, position semantics, radiator logic, allow-list and the `_all` fallback. |
| TQ-MCP-3 | api-client.test.js:46-80 | Tests re-login only on a mocked 401. The real expiry signal (a 302 that fetch follows, MCP-1) is untested. A mocked 302 would only test the mock, because real fetch never returns one. |
| TQ-MCP-4 | ws-client.test.js:11-19 (T-H2) | Sets a private field and calls a one-line reset. It cannot catch a real reconnect bug: nothing checks that `performConnect` calls the reset. |
| TQ-MCP-5 | ws-client.test.js:21-48, 145-171, 179-203 | Replaces private `call`, `connect` and `callMethod` with stubs. The wire format (`CallWithReturn` envelope, `instance.Method` concatenation), `handleMessage`, `callWithReturn`, pending timeouts, and reject-on-close are never exercised. The heartbeat tests (T-L1..L6) are good. |
| TQ-MCP-6 | api-client.test.js:145-174 | Checks only the error wrapping. It never asserts the URL, i.e. that `SwitchOn` becomes `/instances/X/AmznTurnOn` with body `[]`. Translation via `CANONICAL_TO_HTTP_METHOD` is untested in TS, and no TS↔Python parity test exists for `WS_TO_HTTP_METHOD` (ws_control.py:258). |
| TQ-MCP-7 | helpers.test.js:28-38 | `deviceKindOf` is not checked for `SmartCOM.Clima.ClimateControl`, the bare `ClimateControlUniversal`, `SmartCOM.Light.DynamicRGBWLight`, `LightGroup` or `SmartCOM.Blind.Blind`. Some of these switch branches are unasserted. |
| TQ-MCP-8 | api-client.test.js (all) | Depends on module-cache order: `api-client.js?v=` is fresh, but its `./config.js` is the shared cached instance, evaluated once from whatever env the first importing test set. EVON_PASSWORD_ENCODED from a developer `.env` would also apply. This is harmless today but fragile. |

## 3. Coverage map

Legend: **U** = unit, **I** = integration (spawned process or real module chain with mocked fetch), **—** = not tested.

### Tools (src/tools)
| Tool | Coverage |
|---|---|
| list_apps, list_instances, get_instance, get_property, call_method | registration only (registry.test) — handler — |
| list_lights, light_control, light_control_all | registration only — handler — |
| list_blinds, blind_control, blind_control_all | registration only — handler — |
| list_climate, climate_control, climate_control_all | registration only — handler — |
| list_home_states, set_home_state | registration only — handler — |
| list_bathroom_radiators, bathroom_radiator_control | registration only — handler — |
| list_sensors | registration only — handler — |

### Resources (src/resources)
| Resource | Coverage |
|---|---|
| evon://lights, evon://blinds, evon://climate, evon://home_state, evon://bathroom_radiators, evon://summary | registration only (registry.test) — handler — |

### Exported functions
| Function | Coverage |
|---|---|
| config.encodePassword, isPasswordEncoded | U ("encodePassword produces base64 hash…"); only the positive case, no negative case for isPasswordEncoded |
| config.requireEvonHost | — |
| config EVON_PASSWORD selection (forceEncoded/forceRaw/auto) | — |
| auth.performLogin | I (indirectly via login tests; timeout, non-ok and missing-token branches —) |
| api-client.login | U ("login caches token until expiry", "login deduplicates concurrent calls") |
| api-client.apiRequest | U ("retries once after auth failure" [401 only], "throws on invalid JSON"); timeout, shape check, non-ok — |
| api-client.callMethod | U ("callMethod wraps error…"); translation — |
| helpers.sanitizeId | U (2 tests) |
| helpers.deviceKindOf | U (partial) |
| helpers.requireDevice | U ("requireDevice refuses intercom sub-instances…") |
| helpers.getInstances | I (through requireDevice); cache TTL — |
| helpers.filterByClass / filterLightDevices / filterClimateDevices / filterHomeStates | — |
| helpers.controlAllDevices | — |
| helpers.fetchLights/Blinds/Climate/HomeStates/RadiatorsWithState | — |
| index.setupGracefulShutdown | export existence only (index.test); behaviour — ; startup I (stdio.test "stdout stays clean") |
| ws-client.getWsClient + 14 `ws*` convenience functions | — |

### EvonWsClient public methods
| Method | Coverage |
|---|---|
| connect | U (T-H4 "disconnect during connect", "flag resets on next connect"); real handshake — |
| disconnect | U (T-H4, T-L4) |
| isConnected | U (T-L2, T-L3) |
| getUserData | — |
| getInstances | — |
| registerValuesChanged / unregisterValuesChanged | — |
| setValue | — (stubbed in T-L7 to throw) |
| callMethod | — (stubbed) |
| getPropertyValues | — |
| setLightOn | U (T-L7) |
| setLightBrightness | U (T-L8) |
| moveBlindToPosition | — |
| openBlind / closeBlind / stopBlind | — |
| setClimateTemperature / setClimateMode | — |
| activateHomeState | — |
| setBathroomRadiatorOn / toggleBathroomRadiator | — |
| private: startHeartbeat / onHeartbeatTimeout | U (T-L1..T-L6) |
| private: resubscribeAll | U (T-H3 ×2) |
| private: handleMessage / handleValuesChanged / callWithReturn / rejectAllPending | — |

## 4. Ranked test gaps (with intended behaviour)

1. **apiRequest re-auth on an expired token (after the MCP-1 fix).** Use a local `http.createServer` that returns `302 Location: /login` once. Expected: the token is cleared, there is one re-login, the retry succeeds, and the error does not stick across calls.
2. **Control-tool handler tests** (FakeServer from registry.test + mocked fetch that records URL and body):
   - `light_control on` → `POST /api/instances/<id>/AmznTurnOn` with body `[]`.
   - `brightness 40` → `AmznSetBrightness [40]`.
   - `toggle` reads `IsOn` and then sends the opposite.
   - `blind_control position 30` → `AmznSetPercentage [30]` (no inversion); `up` → `Open`. `MoveUp` is never used.
   - `climate_control eco` → `WriteNightMode []`; `set_temperature` without a temperature is rejected.
   - `set_home_state night` → `HomeStateNight/Activate`.
3. **call_method guard.** A disallowed method is refused before any fetch. `Intercom2N1000.DoorSwitch`, `Security.*` and `System.HomeState` are refused even with an allowed method. An allowed method on a light is translated (`SwitchOn`→`AmznTurnOn`).
4. **bathroom_radiator_control.** "on" when already on sends nothing (or `SwitchOneTime` after MCP-3). "off" when on sends `Switch` once. "off" when off sends nothing.
5. **light_control_all.** It sends `Base.ehLight/SwitchAllOff`. Only when that returns 404 does it fall back to per-light `AmznTurnOff`, and the result lists each light.
6. **Missing-credential startup** (MCP-2). Spawn with EVON_PASSWORD unset. Expected: exit code 1 and an env-var error on stderr.
7. **WS wire format.** With a fake socket: `callMethod("X.Y","Open")` sends `{"methodName":"CallWithReturn","request":{"args":["X.Y.Open",[]],"methodName":"CallMethod",...}}`. A `Callback` with a matching `sequenceId` resolves the call. `close` rejects all pending calls. A timeout removes the pending entry. A stale socket's events are ignored (MCP-14).
8. **summary resource.** Counts lights on, blinds with position < 50, average temperature to 1 decimal, the active home state, and radiators on. A failing detail GET counts as unknown without throwing.
9. **fetchRadiatorsWithState formatting.** `NextSwitchPoint` 29.5 → `"29:30"`, and ≤ 0 → `null`.
10. **controlAllDevices.** A partial failure gives per-device `failed (...)` lines and does not reject. After MCP-4 is fixed, assert the concurrency stays bounded.
