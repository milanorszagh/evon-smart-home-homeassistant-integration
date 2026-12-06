# Evon Smart Home WebSocket API

This document describes the WebSocket API for Evon Smart Home systems, discovered through reverse engineering the web application.

## Overview

The Evon system exposes a WebSocket API that provides:
- **Real-time property subscriptions** - Get notified when device states change
- **Device control** - Set property values to control devices
- **Device discovery** - List all instances of a device type

## Connection

### Endpoint
```
ws://<evon-host>/
```

### WebSocket Protocol
```
Sec-WebSocket-Protocol: echo-protocol
```

### Authentication
Authentication uses a JWT token obtained via HTTP login:

```javascript
// 1. Get token via HTTP
const response = await fetch('http://<evon-host>/login', {
  method: 'POST',
  headers: {
    'x-elocs-username': username,
    'x-elocs-password': encodedPassword,  // Base64(SHA512(username + password))
  },
});
const token = response.headers.get('x-elocs-token');

// 2. Connect WebSocket with token in Cookie
const ws = new WebSocket('ws://<evon-host>/', 'echo-protocol', {
  headers: {
    'Origin': 'http://<evon-host>',
    'Cookie': `token=${token}; x-elocs-isrelay=false; x-elocs-token_in_cookie_only=0`,
  }
});
```

### Remote (relay) connection

When the integration is configured for remote access, the WebSocket goes through Evon's relay instead of the local controller. The relay host is the single constant `EVON_REMOTE_HOST = "https://my.evon-smarthome.com"` (`custom_components/evon/const.py`); `ws_client.py` derives everything else from it:

| | Local | Remote (relay) |
|---|---|---|
| Login URL | `http://<evon-host>/login` | `https://my.evon-smarthome.com/login` (at the root — the Engine ID is **not** in the path) |
| Extra login headers | — | `x-elocs-relayid: <engine-id>`, `x-elocs-sessionlogin: true`, `X-Requested-With: XMLHttpRequest` |
| WebSocket URL | `ws://<evon-host>/` | `wss://my.evon-smarthome.com/` (again no Engine ID in the path) |
| `Origin` header | `http://<evon-host>` | `https://my.evon-smarthome.com` |
| `Cookie` header | `token=…; x-elocs-isrelay=false; x-elocs-token_in_cookie_only=0` | `token=…; x-elocs-isrelay=true; x-elocs-token_in_cookie_only=0` |

The sub-protocol (`echo-protocol`) and the message format are identical; the relay forwards frames to the controller identified by `x-elocs-relayid` at login. See `EvonWsClient.__init__`, `connect()` and `_login()` in `custom_components/evon/ws_client.py`.

### Connection lifecycle

**Home Assistant client (`custom_components/evon/ws_client.py`):**

- **Liveness:** the socket is opened with aiohttp's `heartbeat=WS_HEARTBEAT_INTERVAL` (30 s). That ping/pong is the *only* dead-peer detector — there is deliberately no timeout around `receive()` (one was removed in v1.22.1 because quiet-but-healthy controllers were being disconnected every few minutes). A dead peer surfaces as an `ERROR` or `CLOSED` frame.
- **Handshake:** after the socket opens, `_wait_for_connected()` waits up to 10 s for the server's `Connected` message; anything else (timeout, early close, unexpected first frame) counts as a failed handshake and is retried with backoff.
- **Close frames:** `CLOSE`, `CLOSING` and `CLOSED` frames all trigger a clean disconnect followed by a reconnect (`CLOSING` used to be ignored; fixed in v1.23.0, #11). `ERROR` frames do the same.
- **Opening:** `ws_connect` is bounded by `WS_CONNECT_TIMEOUT` (15 s; the aiohttp session default is 300 s) and closing waits at most `WS_CLOSE_TIMEOUT` (10 s) for the server's CLOSE reply. A failed connect logs `WebSocket connection failed: …` at WARNING without traceback.
- **Disconnect:** pending RPC requests are rejected with `EvonWsConnectionLostError` (the frame was sent and may still execute — callers must not re-send non-idempotent commands), the token is cleared and the connection-state callback fires. A failed `send_str` raises `EvonWsNotConnectedError` instead (the frame never left).
- **Stale requests:** a 15 s cleanup task fails requests older than 2× their own timeout with `EvonWsTimeoutError` (never `cancel()`).
- **Reconnect backoff:** exponential, starting at `DEFAULT_WS_RECONNECT_DELAY` (5 s) and doubling up to `WS_RECONNECT_MAX_DELAY` (300 s), with ±25 % jitter (`WS_RECONNECT_JITTER = 0.25`). The delay resets to 5 s only after a *confirmed* handshake. When the server closes a session after a good handshake, the client also waits before reconnecting (`WebSocket closed by the server after N s; reconnecting in X seconds`): from 5 s if the connection lasted `WS_STABLE_CONNECTION_SECONDS` (60 s), otherwise continuing the backoff that was in force before the handshake. `sequenceId` restarts at 1 on every connect.
- **Resubscribe:** after a successful reconnect the stored subscription list is re-registered by `_resubscribe()`, retried up to `WS_RESUBSCRIBE_MAX_ATTEMPTS` (3) times with `WS_RESUBSCRIBE_RETRY_DELAY` (2 s) between attempts.

**MCP server client (`src/ws-client.ts`, constants in `src/constants.ts`):**

- Sends a WebSocket ping every `WS_HEARTBEAT_INTERVAL_MS` (30 s). If no pong arrives within `WS_PONG_TIMEOUT_MS` (10 s) the socket is terminated and all pending calls are rejected (`rejectAllPending`).
- One reconnect attempt is scheduled after `WS_HEARTBEAT_RECONNECT_DELAY_MS` (1 s) — unless `disconnect()` was requested in the meantime (`disconnectRequested`). After a reconnect, `resubscribeAll()` restores the server-side subscriptions; later calls reconnect lazily via `call()`.

## Message Format

### Request Format
All requests use this structure:
```json
{
  "methodName": "CallWithReturn",
  "request": {
    "args": [...],
    "methodName": "<method>",
    "sequenceId": <number>
  }
}
```

### Response Types

#### 1. Connection Message
Received immediately after connecting:
```json
["Connected", "Connection to server on port: 80 created!", {
  "_userData": {
    "ID": "User985",
    "Name": "User",
    "ClassName": "System.User",
    "Authorization": [
      {"Selector": "#RoomWohnzimmer", "CanView": true},
      ...
    ],
    ...
  }
}]
```

#### 2. Callback (Method Response)
Response to a method call:
```json
["Callback", {
  "args": [<result>],
  "sequenceId": <matching-sequence-id>,
  "methodName": "<method>"
}]
```

#### 3. Event
Asynchronous events (property changes, etc.):
```json
["Event", {
  "methodName": "ValuesChanged",
  "args": [{
    "table": {
      "<instanceId>.<property>": {
        "key": "<instanceId>.<property>",
        "value": {
          "Value": <actual-value>,
          "Type": <type-number>,
          "SetReason": "ValueChanged",
          "SetTime": "2025-01-30T..."
        }
      }
    }
  }]
}]
```

## Available Methods

### GetInstances
List all instances of a device class.

```javascript
// Request
{
  methodName: "CallWithReturn",
  request: {
    args: ["Base.bLight"],
    methodName: "GetInstances",
    sequenceId: 1
  }
}

// Response
["Callback", {
  args: [[
    { ID: "SC1_M01.Light1", Name: "Licht Terrasse", ClassName: "SmartCOM.Light.DynamicRGBWLight", ... },
    { ID: "SC1_M01.Light2", Name: "Licht Zi1", ... },
    ...
  ]],
  sequenceId: 1,
  methodName: "GetInstances"
}]
```

### RegisterValuesChanged
Subscribe to property changes and get initial values.

```javascript
// Request
{
  methodName: "CallWithReturn",
  request: {
    args: [
      true,  // subscribe (false to unsubscribe)
      [
        { Instanceid: "SC1_M01.Light1", Properties: ["IsOn", "Brightness", "ScaledBrightness"] },
        { Instanceid: "SC1_M07.Blind1", Properties: ["Position", "Angle"] }
      ],
      true,  // include initial values
      true   // unknown
    ],
    methodName: "RegisterValuesChanged",
    sequenceId: 2
  }
}

// Initial values come via ValuesChanged event
["Event", {
  methodName: "ValuesChanged",
  args: [{
    table: {
      "SC1_M01.Light1.IsOn": { value: { Value: false, Type: 0 } },
      "SC1_M01.Light1.Brightness": { value: { Value: 82, Type: 1 } },
      ...
    }
  }]
}]
```

### SetValue
Set a property value. Reliable for plain property writes (e.g. `Base.ehThermostat.IsCool`, `Intercom2N1000.Cam.ImageRequest`). For device *control* use `CallMethod` — property writes on lights, blinds and climate are acknowledged by the server but not consistently acted on by the hardware (see the trap tables under "Device Control via WebSocket").

```javascript
// Turn light on
{
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M01.Light1.IsOn", true],
    methodName: "SetValue",
    sequenceId: 3
  }
}

// Set brightness to 50%
{
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M01.Light1.ScaledBrightness", 50],
    methodName: "SetValue",
    sequenceId: 4
  }
}

// ❌ Blind position via SetValue does NOT work: the value updates in the UI but the
// hardware does not move and the value then reverts. Use
// CallMethod MoveToPosition([angle, position]) instead — see "Blind Control" below.
// (args: ["SC1_M07.Blind1.Position", 75], methodName: "SetValue")
```

### CallMethod
Call a method on an instance. CallMethod is the primary control mechanism — see "Device Control via WebSocket" below.

```javascript
// Open a blind
{
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M07.Blind1.Open", []],
    methodName: "CallMethod",
    sequenceId: 6
  }
}

// Activate a scene
{
  methodName: "CallWithReturn",
  request: {
    args: ["Scene.MovieMode.Execute", []],
    methodName: "CallMethod",
    sequenceId: 7
  }
}
```

## Device Control via WebSocket

### Overview

The Evon WebSocket API supports two mechanisms for device control:
1. **SetValue** - Set a property value directly
2. **CallMethod** - Call a method on an instance

**Important Discovery:** The Evon webapp uses `CallMethod` for all device control. Our testing verified which methods work:

| Operation | WebSocket Method | Format | HTTP Fallback |
|-----------|------------------|--------|---------------|
| Light On | ✅ `CallMethod SwitchOn` | `[instanceId.SwitchOn, []]` | `AmznTurnOn` |
| Light Off | ✅ `CallMethod SwitchOff` | `[instanceId.SwitchOff, []]` | `AmznTurnOff` |
| Light Brightness | ✅ `CallMethod BrightnessSetScaled` | `[instanceId.BrightnessSetScaled, [brightness, transition]]` | `AmznSetBrightness` |
| Blind Open/Close/Stop | ✅ `CallMethod Open/Close/Stop` | `[instanceId.Open, []]` | `Open/Close/Stop` |
| Blind Position | ✅ `CallMethod MoveToPosition` | `[instanceId.MoveToPosition, [angle, position]]` | `AmznSetPercentage` |
| Blind Tilt | ✅ `CallMethod MoveToPosition` | `[instanceId.MoveToPosition, [angle, position]]` | `SetAngle` |
| Climate Temperature | ✅ `CallMethod WriteCurrentSetTemperature` | `[instanceId.WriteCurrentSetTemperature, [temp]]` | Same |
| Climate Presets | ✅ `CallMethod WriteDayMode/WriteNightMode/WriteFreezeMode` | `[instanceId.WriteDayMode, []]` (fire-and-forget*) | Same |
| Bathroom Radiator On | ✅ `CallMethod SwitchOneTime` | `[instanceId.SwitchOneTime, []]` | `SwitchOneTime` |
| Bathroom Radiator Off | ✅ `CallMethod Switch` | `[instanceId.Switch, []]` (toggle) | `Switch` |
| Relay output (light platform) On/Off | ✅ `CallMethod SwitchOn/SwitchOff` | `[instanceId.SwitchOn, []]` | `AmznTurnOn/Off` |
| Scene Activation | ✅ `CallMethod Execute` | `[instanceId.Execute, []]` | `Execute` |
| Home State | ✅ `CallMethod Activate` | `[instanceId.Activate, []]` | `Activate` |
| Smart Meter | ✅ `RegisterValuesChanged` | Subscribe to IL1-3, UL1N-3N, P1-3, Frequency | Read-only |
| Air Quality | ✅ `RegisterValuesChanged` | Subscribe to Humidity, ActualTemperature, CO2Value | Read-only |
| Valves | ✅ `RegisterValuesChanged` | Subscribe to ActValue | Read-only |

*CallMethod must use format `[instanceId.methodName, params]` (not `[instanceId, methodName, params]`)
*Fire-and-forget: Climate methods don't send MethodReturn response - send and assume success

**Summary:**
- **Lights**: Use `CallMethod SwitchOn/SwitchOff([])` and `BrightnessSetScaled([brightness, 0])`
- **Blinds**: Use `CallMethod Open/Close/Stop([])` and `MoveToPosition([angle, position])`
- **Climate**: Use `CallMethod WriteCurrentSetTemperature([temp])` for temperature, `WriteDayMode/WriteNightMode/WriteFreezeMode` for presets (fire-and-forget)
- **Bathroom Radiators**: Use `CallMethod SwitchOneTime([])` to turn on, `Switch([])` to toggle off
- **Smart Meters**: Subscribe via `RegisterValuesChanged` for real-time power/voltage/current updates
- **Air Quality**: Subscribe via `RegisterValuesChanged` for humidity, temperature, CO2 updates
- **Valves**: Subscribe via `RegisterValuesChanged` for open/closed state updates
- **Relay outputs (light platform, `SmartCOM.Light.Light`)**: Use `CallMethod SwitchOn/SwitchOff([])`, same as dimmable lights. HTTP fallback translates to `AmznTurnOn/AmznTurnOff`

### Light Control (Verified Working)

The Evon webapp uses `CallMethod` with `SwitchOn`, `SwitchOff`, and `BrightnessSetScaled` methods:

**Turn On/Off:**
```javascript
// Turn light ON via CallMethod SwitchOn (explicit, no toggle)
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M01.Light3.SwitchOn", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));

// Turn light OFF via CallMethod SwitchOff (explicit, no toggle)
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M01.Light3.SwitchOff", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));
```

**Note:** `SwitchOn`/`SwitchOff` are preferred over `Switch([bool])` because they are explicit and don't require state tracking. `Switch([bool])` exists but has inconsistent behavior on some devices.

**Set Brightness (0-100%):**
```javascript
// Set brightness to 75% with instant transition (0ms)
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M01.Light3.BrightnessSetScaled", [75, 0]],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));
```

**Parameters:**
- `SwitchOn([])` - turn light on (no params, explicit)
- `SwitchOff([])` - turn light off (no params, explicit)
- `BrightnessSetScaled([brightness, transition])` - brightness 0-100, transition time in ms (use 0 for instant)

**Group Commands (Verified October 2026):**

The web app's "all lights off" / "all lights on" buttons send one `CallMethod` on the group
object `Base.ehLight` (not `Base.bLight`, which only carries `CountActive`/`CountObjects`),
captured from the browser's WebSocket frames on 2026-10-13:

```javascript
{"methodName":"CallWithReturn","request":{"args":["Base.ehLight.SwitchAllOff",[]],"methodName":"CallMethod","sequenceId":41}}
{"methodName":"CallWithReturn","request":{"args":["Base.ehLight.SwitchAllOn",[]],"methodName":"CallMethod","sequenceId":43}}
```

Unlike the `Base.bBlind` group commands these are answered with a `Callback` (~50 ms
measured), so the HA integration sends them as normal `CallWithReturn` requests
(`EvonApi.all_lights_off()` / `all_lights_on()`, used by `evon.all_lights_off` with the
per-light loop as fallback). The HTTP equivalent `POST /api/instances/Base.ehLight/SwitchAllOff`
is what the MCP server's `light_control_all` tries first; it has not been verified on hardware,
the tool falls back to per-light calls only after an HTTP error reply (not after a timeout or connection error, when the group command may already be executing).

**Alternative: `SetValue IsOn` (not used):**
```javascript
// SetValue on IsOn was acknowledged in the January 2026 test below, but later
// testing found the write acknowledged WITHOUT the hardware responding (relay
// outputs; the MCP server's setLightOn/setLightBrightness helpers were switched
// to CallMethod SwitchOn/SwitchOff/BrightnessSetScaled [level, 0] in v1.23.0 for
// this reason). Neither the HA integration nor the MCP server uses SetValue for lights.
// args: ["SC1_M01.Light3.IsOn", true], methodName: "SetValue"
```

### Test Results (January 2026)

Tested on: `SC1_M01.Light3` (Licht Zi3, SmartCOM.Light.LightDim)

| Test | Result | Details |
|------|--------|---------|
| CallMethod SwitchOn([]) | ✅ PASS | Light turns on, explicit method |
| CallMethod SwitchOff([]) | ✅ PASS | Light turns off, explicit method |
| CallMethod Switch([true/false]) | ⚠️ WORKS | Inconsistent on some devices, prefer SwitchOn/Off |
| CallMethod BrightnessSetScaled([34, 0]) | ✅ PASS | Brightness changes to 34% |
| CallMethod BrightnessSetScaled([44, 0]) | ✅ PASS | Brightness changes to 44% |
| CallMethod BrightnessSetScaled([84, 0]) | ✅ PASS | Brightness changes to 84% |
| SetValue IsOn=true | ✅ PASS | Also works for on/off |
| SetValue ScaledBrightness=X | ✅ PASS | Also works for brightness |

### Request Processing Is Serial (Verified October 2026)

The controller executes a session's `CallWithReturn` requests **one at a time, in order**,
and sends each `Callback` only after that request's command has completed. Evidence from
Home Assistant's journal, 2026-10-13 08:07 (a "leaving home" automation):

| Time | Event |
|------|-------|
| 08:07:26.30–.34 | 22 `CallMethod` requests sent within 35 ms: `HomeStateWork.Activate`, 16× `Light.SwitchOff`, 6× fire-and-forget `WriteFreezeMode` |
| 08:07:33.15 | first `Callback` (seq 101, the home-state activation) — 6.8 s after sending |
| 08:07:33.23 … 36.59 | `Callback`s for seq 102, 103, … arrive strictly in sequence order, 0.1–1.3 s apart, each followed by that light's `ValuesChanged` (brightness 100 → 0) |
| 08:07:36.32 | the 10 s timer expires for seq 107–122; the client logs 16 timeouts and falls back to HTTP |
| 08:07:36.34 … | the late `Callback`s for seq 107+ keep arriving (`pending=[]`) while the HTTP fallbacks "succeed" in ~10 ms each — the lights were being switched off by the queued WS commands anyway |

A controlled experiment the same day (12 concurrent `SwitchOff` on lights that were already
off) completed in 70 ms with a median reply of 38 ms, so the cost is per executed command,
not per request: a no-op is ~5 ms, a real fade-out 0.1–1.3 s, a home-state activation ~7 s.

Consequences for clients:

- A request's timer must not start while many commands are queued ahead of it. The HA
  integration keeps at most `WS_CONTROL_MAX_IN_FLIGHT` (2) control requests in flight
  (`asyncio.Semaphore` in `EvonApi.call_method()`); more concurrency adds nothing.
- Re-sending a timed-out command (the HTTP fallback) duplicates it; fine for idempotent
  methods such as `SwitchOff`, wrong for toggles, scenes and pulses. The HA integration marks
  the radiator `Switch`, scene `Execute` and intercom `SwitchOnFor` as
  `WsControlMapping(idempotent=False)` and sends them at most once
  (`EvonApi._send_once_over_ws()`): HTTP only when the frame provably never left.
- The `MaxMethodCalls: 20` / `SaveMethodCalls` properties on `Base.bLight` belong to the
  controller's method-call history (`GetMethodCalls`), not to a concurrency limit.

### Brightness Scale

The brightness scale for lights is **0-100**:
- `0` = Off (when using BrightnessSetScaled, setting to 0 turns off the light)
- `100` = Maximum brightness

**Do NOT use the raw `Brightness` property** - it uses internal scaling that doesn't match the 0-100% range shown in the Evon UI. Always use `ScaledBrightness` or `BrightnessSetScaled`.

### HTTP API Fallback

The HTTP API (`POST /api/instances/{id}/{method}`) remains available as a fallback:
- Works for all device types
- Required when WebSocket is not connected
- Used as automatic fallback for all device types when WebSocket is unavailable

The integration automatically falls back to HTTP when:
1. WebSocket client is not connected
2. WebSocket control fails
3. Required cache values are not available (e.g., blind angle/position not yet cached)
4. No WebSocket mapping exists for the device/method combination

### Blind Control (Fully via WebSocket)

**Key Discovery:** WebSocket `CallMethod` works for ALL blind operations, including position and tilt!

**The Format:** `CallMethod` with args `[instanceId.methodName, params]`
- Note: The method name is appended to the instance ID with a dot
- This matches the Evon web app's WebSocket protocol

**Open/Close/Stop:**
```javascript
// ✅ Open blind (move up)
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M09.Blind2.Open", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));

// ✅ Close blind (move down)
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M09.Blind2.Close", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));

// ✅ Stop blind
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M09.Blind2.Stop", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));
```

**Position and Tilt Control:**
```javascript
// ✅ Move to specific position and angle
// MoveToPosition([angle, position]) - Note: ANGLE FIRST!
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M09.Blind2.MoveToPosition", [30, 50]],  // angle=30, position=50
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));
```

**Parameters:**
- `MoveToPosition([angle, position])` - angle is tilt (0-100), position is closure (0=open, 100=closed)
- To change position only: use `MoveToPosition([current_angle, new_position])`
- To change tilt only: use `MoveToPosition([new_angle, current_position])`

**Implementation Note:** The Home Assistant integration caches the current angle and position values so that position-only or tilt-only changes can be made via WebSocket using `MoveToPosition` with the cached counterpart value.

**What Does NOT Work:**
```javascript
// ❌ SetValue on Position - updates value but hardware doesn't move, then reverts
// ❌ Old CallMethod format [instanceId, method, params] - doesn't trigger hardware
```

**Test Results (January 2026):**

Tested on: `SC1_M09.Blind2` (Jal. Zi3 1, SmartCOM.Blind.Blind)

| Test | Result | Observation |
|------|--------|-------------|
| CallMethod `instanceId.Open` | ✅ PASS | Blind moves up |
| CallMethod `instanceId.Close` | ✅ PASS | Blind moves down |
| CallMethod `instanceId.Stop` | ✅ PASS | Blind stops immediately |
| CallMethod `MoveToPosition([angle, pos])` | ✅ PASS | Moves to exact position and tilt |
| CallMethod `MoveToPosition([new_angle, cached_pos])` | ✅ PASS | Changes tilt only |
| CallMethod `MoveToPosition([cached_angle, new_pos])` | ✅ PASS | Changes position only |
| SetValue Position | ❌ FAIL | Value updates but hardware doesn't move |
| Old CallMethod format | ❌ FAIL | Returns success but no hardware movement |

**Group Commands (Verified Working - February 2026):**

Blind group commands operate on `Base.bBlind` and control all blinds simultaneously:

```javascript
// ✅ Open all blinds
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["Base.bBlind.OpenAll", [null]],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));

// ✅ Close all blinds
// Base.bBlind.CloseAll([null])

// ✅ Stop all blinds
// Base.bBlind.StopAll([null])
```

**Note:** Group commands use `fire_and_forget` mode - they execute immediately but don't return a `MethodReturn` response. Position feedback comes via WebSocket subscriptions. Measured latency: ~1-2ms via WebSocket vs ~22 seconds via HTTP fallback.

### Climate Control (Verified Working - February 2026)

**Key Discovery:** Climate control requires understanding the READ vs CHANGE distinction:

- **READ (Properties):** `ModeSaved` (ClimateControlUniversal) or `MainState` (ClimateControl) - READ the current mode
- **CHANGE (Methods):** `WriteDayMode`, `WriteNightMode`, `WriteFreezeMode` - CHANGE the preset AND recall its temperature

**⚠️ CRITICAL TRAP:** Using `SetValue` on `ModeSaved` or `MainState` only updates the UI number - it does NOT actually change the preset or target temperature! Always use the CallMethod variants.

**Thermostat Types** (room assignment below is from the test installation; which rooms use which class varies per site):
- `Heating.ClimateControlUniversal` - uses `ModeSaved` property (the bathrooms on the test installation)
- `SmartCOM.Clima.ClimateControl` - uses `MainState` property (all other rooms on the test installation)

**Mode Values:**
- Heating: 2=away, 3=eco, 4=comfort
- Cooling: 5=away, 6=eco, 7=comfort

**Fire-and-Forget Behavior:**
Climate CallMethod operations (`WriteDayMode`, `WriteNightMode`, `WriteFreezeMode`, `WriteCurrentSetTemperature`) do NOT send a `MethodReturn` response. Send the command and assume success - waiting for a response will timeout. The Home Assistant integration uses fire-and-forget mode for these.

**Timing Notes:**
- WebSocket property updates arrive in **~0.8-1.5 seconds** after command
- HTTP API polling is much slower (~5-7 seconds) and can return stale data
- Always prefer WebSocket subscriptions over HTTP polling for state updates

**Home Assistant Integration Notes:**
- Use **optimistic state** for immediate UI feedback (preset changes shown instantly)
- **Do not refresh via HTTP *immediately* after a WebSocket command** - a stale HTTP poll races the push update and can overwrite the correct WebSocket state. Instead the integration arms a 5 s recheck (`POST_COMMAND_QUIESCE_PERIOD`, `_schedule_post_command_recheck()`) that any WebSocket event for that entity cancels; the HTTP recheck only fires if the push never arrives. See "Optimistic Updates Pattern" in `DEVELOPMENT.md`.
- Subscribe to both `ModeSaved` AND `MainState` properties (different thermostat types use different properties)
- Temperature recall works automatically when switching presets via WebSocket CallMethod

**Temperature Control:**
```javascript
// ✅ Set target temperature for CURRENT preset via CallMethod (fire-and-forget)
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M06.Thermostat3.WriteCurrentSetTemperature", [23.5]],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));
// Note: Don't wait for MethodReturn - it won't come

// ✅ Alternative: Increment temperature by 0.5°C
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M06.Thermostat3.IncreaseSetTemperature", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));

// ✅ Decrement temperature by 0.5°C
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M06.Thermostat3.DecreaseSetTemperature", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));
```

**Preset Control (fire-and-forget):**
```javascript
// ✅ Set comfort preset - also recalls comfort temperature
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M06.Thermostat3.WriteDayMode", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));
// Note: Don't wait for MethodReturn - it won't come

// ✅ Set eco preset - also recalls eco temperature
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M06.Thermostat3.WriteNightMode", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));

// ✅ Set away/protection preset - also recalls away temperature
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M06.Thermostat3.WriteFreezeMode", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));

// ❌ TRAP: SetValue on ModeSaved/MainState - DON'T USE FOR CONTROL
// This only updates the UI number, does NOT change preset or temperature!
// await ws.send(JSON.stringify({
//   methodName: "CallWithReturn",
//   request: {
//     args: ["ClimateControlUniversal1.ModeSaved", 3],
//     methodName: "SetValue",
//     sequenceId: seq++
//   }
// }));
```

**Temperature Recall Behavior:**
Each preset remembers its own target temperature. When switching presets:
1. `WriteDayMode` → recalls saved comfort temperature
2. `WriteNightMode` → recalls saved eco temperature
3. `WriteFreezeMode` → recalls saved away/protection temperature
4. `WriteCurrentSetTemperature([temp])` → sets temperature for the CURRENT preset only

**Global Preset Control (All Thermostats):**
```javascript
// ✅ Set ALL thermostats to comfort mode
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["Base.ehThermostat.AllDayMode", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));

// ✅ Set ALL thermostats to eco mode
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["Base.ehThermostat.AllNightMode", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));

// ✅ Set ALL thermostats to away/protection mode
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["Base.ehThermostat.AllFreezeMode", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));
```

**Season Mode Control:**
```javascript
// ✅ Set to cooling mode (summer)
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["Base.ehThermostat.IsCool", true],
    methodName: "SetValue",
    sequenceId: seq++
  }
}));

// ✅ Set to heating mode (winter)
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["Base.ehThermostat.IsCool", false],
    methodName: "SetValue",
    sequenceId: seq++
  }
}));
```

**Test Results (February 2026):**

Tested on:
- `SC1_M05.Thermostat1` (Raumklima WZ, SmartCOM.Clima.ClimateControl) - uses `MainState`
- `ClimateControlUniversal1` (Raumklima Bad 1, Heating.ClimateControlUniversal) - uses `ModeSaved`

| Test | Result | Timing | Observation |
|------|--------|--------|-------------|
| Service call (preset change) | ✅ PASS | 0.01s | Instant with optimistic state |
| WebSocket temp update | ✅ PASS | ~0.8s | Push notification from server |
| CallMethod WriteDayMode | ✅ PASS | fire-and-forget | Preset → comfort + recalls saved temp |
| CallMethod WriteNightMode | ✅ PASS | fire-and-forget | Preset → eco + recalls saved temp |
| CallMethod WriteFreezeMode | ✅ PASS | fire-and-forget | Preset → away + recalls saved temp |
| CallMethod WriteCurrentSetTemperature | ✅ PASS | fire-and-forget | Sets temp for current preset |
| Temperature recall (Living Room) | ✅ PASS | 0.62s | SmartCOM.Clima.ClimateControl |
| Temperature recall (Bathroom) | ✅ PASS | 0.79s | ClimateControlUniversal |
| Global preset (all 6 thermostats) | ✅ PASS | instant | All switch simultaneously |
| SetValue ModeSaved | ❌ TRAP | - | Only updates UI, does NOT change preset! |
| SetValue SetTemperature | ❌ TRAP | - | Only updates UI, does NOT change target! |

**Property Availability by Thermostat Type:**
| Property | SmartCOM.Clima.ClimateControl | Heating.ClimateControlUniversal |
|----------|------------------------------|--------------------------------|
| `MainState` | ✅ Present | ❌ Not present |
| `ModeSaved` | ❌ Not present | ✅ Present |
| `SetTemperature` | ✅ Present | ✅ Present |

**Temperature Range** (example values from the test installation; the integration derives the limits per thermostat from `MinSetValueHeat/Cool` and `MaxSetValueHeat/Cool`):
- On the test installation every thermostat reports min_temp=18°C (includes the freeze-protection setpoint)
- max_temp varies by room and season mode

### Bathroom Radiator Control (Verified Working)

**Key Discovery:** Bathroom radiators use `CallMethod` with `SwitchOneTime` for turn on, but `SwitchOff` does NOT work. Use `Switch` (toggle) for turn off with state check.

**Turn On (for configured duration):**
```javascript
// ✅ Turn on radiator via CallMethod SwitchOneTime
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["BathroomRadiator9506.SwitchOneTime", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));
```

**Turn Off (via toggle):**
```javascript
// ✅ Toggle radiator via CallMethod Switch (check state first!)
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["BathroomRadiator9506.Switch", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));
```

**Important Notes:**
- `SwitchOneTime` is idempotent - calling it when already on restarts the timer
- `SwitchOff` exists but does NOT work (server acknowledges but no hardware effect)
- `Switch` is a toggle - caller must check state first to avoid turning ON when off
- Timer duration is configured in the Evon system, not via API

**Test Results (January 2026):**

Tested on: `BathroomRadiator9506` (Heating.BathroomRadiator)

| Test | Result | Observation |
|------|--------|-------------|
| CallMethod SwitchOneTime([]) | ✅ PASS | Radiator turns on for configured duration |
| CallMethod Switch([]) | ✅ PASS | Toggles radiator state (on→off, off→on) |
| CallMethod SwitchOff([]) | ❌ FAIL | Server acknowledges but no hardware effect |

### Smart Meter Real-time Updates (Verified Working)

Smart meters (`Energy.SmartMeter`) support real-time monitoring via WebSocket subscriptions. This provides instant updates for power consumption without polling.

**Subscribe to Smart Meter:**
```javascript
// Subscribe to real-time power measurements
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: [true, [
      {
        Instanceid: "SmartMeter3006939",
        Properties: [
          "IL1", "IL2", "IL3",        // Current per phase (A)
          "UL1N", "UL2N", "UL3N",     // Voltage per phase (V)
          "Frequency",                 // Grid frequency (Hz)
          "P1", "P2", "P3"            // Active power per phase (W)
        ]
      }
    ], true, true],
    methodName: "RegisterValuesChanged",
    sequenceId: seq++
  }
}));
```

**Available Properties:**
| Property | Type | Description |
|----------|------|-------------|
| `IL1`, `IL2`, `IL3` | number | Current per phase (Amperes) |
| `UL1N`, `UL2N`, `UL3N` | number | Phase-to-neutral voltage (Volts) |
| `UL1L2`, `UL2L3`, `UL3L1` | number | Line-to-line voltage (Volts) |
| `Frequency` | number | Grid frequency (Hz) |
| `P1`, `P2`, `P3` | number | Active power per phase (Watts) |
| `Q1`, `Q2`, `Q3` | number | Reactive power per phase (VAR) |
| `S1`, `S2`, `S3`, `Sges` | number | Apparent power (VA) |

**Total Power Calculation:**
The total power is computed as `P1 + P2 + P3`. The Home Assistant integration automatically calculates this from the per-phase values received via WebSocket.

**Note:** Smart meters are read-only sensors - there are no control methods available via WebSocket.

### Relay Outputs (SmartCOM.Light.Light)

Relay outputs are exposed as `SmartCOM.Light.Light` on the **light** platform (on/off only, no dimming). They use `SwitchOn`/`SwitchOff` via WebSocket CallMethod — the same mechanism as dimmable lights:

```javascript
// ✅ WebSocket CallMethod SwitchOn/SwitchOff - works for relay outputs
// ❌ WebSocket SetValue on IsOn - does NOT work
// ✅ HTTP fallback: POST /api/instances/Relay1/AmznTurnOn
```

**Legacy note:** `Base.bSwitch` was previously referenced for relay outputs but is no longer used by the Home Assistant integration. The integration maps all relay outputs exclusively through `SmartCOM.Light.Light`.

**Note on Evon naming:** `SmartCOM.Switch` is **not** a relay — it's the class for physical wall buttons (Tasters), which are event-only entities and have no control methods.

## Device Classes

### Lights
| Class | Description |
|-------|-------------|
| `Base.bLight` | Base light class (returns all lights) |
| `SmartCOM.Light.Light` | Relay outputs (on/off only, no dimming) |
| `SmartCOM.Light.LightDim` | Dimmable lights |
| `SmartCOM.Light.DynamicRGBWLight` | RGBW lights |
| `SmartCOM.Light.LightGroup` | Light groups |

**Properties:**
| Property | Type | Description |
|----------|------|-------------|
| `ID` | string | Instance identifier |
| `Name` | string | Display name |
| `Group` | string | Room ID |
| `IsOn` | boolean | Light on/off state |
| `Brightness` | number | Raw brightness (internal value, avoid using) |
| `ScaledBrightness` | number | **Recommended** - Brightness as percentage (0-100) |
| `DirectOn` | boolean | Directly switched on (not via dimming) |
| `ColorTemp` | number | Color temperature |
| `MinColorTemperature` | number | Minimum color temp |
| `MaxColorTemperature` | number | Maximum color temp |
| `IsWarmWhite` | boolean | Warm white mode |
| `Lock` | boolean | Locked state |
| `Error` | boolean | Error state |
| `Address` | number | Hardware address |
| `Channel` | number | Hardware channel |
| `Line` | number | Hardware line |

**Important:** Always use `ScaledBrightness` instead of `Brightness` for reading and setting brightness values. The raw `Brightness` property uses internal scaling that doesn't match the 0-100% range shown in the UI. Using `Brightness` instead of `ScaledBrightness` will cause mismatched values between your application and the Evon interface.

### Blinds
| Class | Description |
|-------|-------------|
| `Base.bBlind` | Base blind class |
| `SmartCOM.Blind.Blind` | Standard blinds |
| `SmartCOM.Blind.BlindGroup` | Blind groups |

**Properties:**
| Property | Type | Description |
|----------|------|-------------|
| `ID` | string | Instance identifier |
| `Name` | string | Display name |
| `Position` | number | Position (0=open/up, 100=closed/down) |
| `Angle` | number | Slat angle (0-100) |
| `Lock` | boolean | Locked state |
| `Error` | boolean | Error state |
| `Address` | number | Hardware address |
| `Channel` | number | Hardware channel |

### Climate
| Class | Description |
|-------|-------------|
| `SmartCOM.Clima.ClimateControl` | Standard thermostats (uses `MainState` for mode) |
| `Heating.ClimateControlUniversal` | Bathroom thermostats (uses `ModeSaved` for mode) |

**Properties:**
| Property | Type | Description |
|----------|------|-------------|
| `ID` | string | Instance identifier |
| `Name` | string | Display name |
| `SetTemperature` | number | Target temperature (READ ONLY - use WriteCurrentSetTemperature to change) |
| `ActualTemperature` | number | Current temperature |
| `ModeSaved` | number | Current mode for ClimateControlUniversal (READ ONLY) |
| `MainState` | number | Current mode for ClimateControl (READ ONLY) |
| `Humidity` | number | Humidity (if available) |
| `Error` | boolean | Error state |
| `MinSetValueHeat` | number | Min temp for heating mode |
| `MaxSetValueHeat` | number | Max temp for heating mode |
| `MinSetValueCool` | number | Min temp for cooling mode |
| `MaxSetValueCool` | number | Max temp for cooling mode |
| `SetValueFreezeProtection` | number | Away/protection preset temperature |
| `SetValueComfortHeating` | number | Comfort preset temperature (heating) |
| `SetValueEnergySavingHeating` | number | Eco preset temperature (heating) |

**Mode Values (ModeSaved/MainState):** heating 2=away, 3=eco, 4=comfort; cooling 5=away, 6=eco, 7=comfort. The canonical table lives in `DEVELOPMENT.md` ("Climate Properties" → "ModeSaved values by Season Mode"); the constants are `EVON_PRESET_HEATING` / `EVON_PRESET_COOLING` in `const.py`.

**⚠️ Important:** `ModeSaved`, `MainState`, and `SetTemperature` are for READING state only. To CHANGE presets or temperature, use CallMethod with `WriteDayMode`, `WriteNightMode`, `WriteFreezeMode`, or `WriteCurrentSetTemperature`. See "Climate Control" section above.

#### Climate Module Architecture (SmartCOM C1144/C1244)

Evon uses SmartCOM C1144v40 (or C1244) modules for room climate control. Each module supports **4 independent thermostat zones**, but not all zones need to be active. The instance naming follows a fixed pattern:

| Instance Pattern | Zone | Description |
|-----------------|------|-------------|
| `SC1_M{nn}.Thermostat1` | Zone 1 | First thermostat on the module |
| `SC1_M{nn}.Thermostat2` | Zone 2 | Second thermostat (may be unused) |
| `SC1_M{nn}.Thermostat3` | Zone 3 | Third thermostat on the module |
| `SC1_M{nn}.Thermostat4` | Zone 4 | Fourth thermostat (may be unused) |

**Unused zones** have an empty `Name` property and report zero/default values for temperature. The integration correctly ignores these by filtering out instances with empty names during discovery. However, the Evon controller still sends WebSocket `ValuesChanged` events for unused zones — these appear as "unknown instance" in logs and are safely ignored.

Each climate module also has associated input instances:

| Instance Pattern | Class | Description |
|-----------------|-------|-------------|
| `SC1_M{nn}.Input1/3` | `SmartCOM.Clima.RoomControlUnit` | Room control panels (wall-mounted thermostat displays with temperature sensor) |
| `SC1_M{nn}.Input2/4` | `SmartCOM.Digital.DigitalInput` | Lock contacts ("Sperrkontakt") — window/door contact sensors that can disable heating when open |

### Home States
| Class | Description |
|-------|-------------|
| `System.HomeState` | Home state presets |

**Known Instances:**
- `HomeStateAtHome` - At home
- `HomeStateHoliday` - Holiday/vacation
- `HomeStateNight` - Night mode
- `HomeStateWork` - Away at work

**Properties:**
| Property | Type | Description |
|----------|------|-------------|
| `ID` | string | Instance identifier |
| `Name` | string | Display name |
| `Active` | boolean | Currently active state |

### Bathroom Radiators
| Class | Description |
|-------|-------------|
| `Heating.BathroomRadiator` | Electric bathroom radiators |

**Properties:**
| Property | Type | Description |
|----------|------|-------------|
| `ID` | string | Instance identifier |
| `Name` | string | Display name |
| `Output` | boolean | Heater on/off |
| `EnableForMins` | number | Timer duration in minutes |
| `NextSwitchPoint` | number | Next scheduled switch time |
| `PermanentlyOn` | boolean | Permanently on mode |
| `PermanentlyOff` | boolean | Permanently off mode |
| `Deactivated` | boolean | Deactivated |

### Security Doors & Intercoms

Security doors and intercoms **expose real-time state** via WebSocket.

| Class | Description |
|-------|-------------|
| `Security.Door` | Entry doors with intercom integration |
| `Security.Intercom.2N.Intercom2N` | 2N branded intercoms |
| `Base.bSwitch` (Intercom.DoorSwitch) | Doorbell button sub-instance on intercom (not the legacy Base.bSwitch relay class) |

**Security.Door Properties:**
| Property | Type | Description |
|----------|------|-------------|
| `ID` | string | Instance identifier (e.g., `Door7586`) |
| `Name` | string | Display name (e.g., "Eingangstür") |
| `IsOpen` | boolean | Door open/closed state ✅ |
| `DoorIsOpen` | boolean | Alternative door open indicator ✅ |
| `CallInProgress` | boolean | Intercom call active ✅ |
| `DoorOpenTime` | number | Time door has been open |
| `DoorBellMelodyTime` | number | Doorbell melody duration |
| `IntercomInstanceName` | string | Linked intercom instance |
| `CamInstanceName` | string | Linked camera instance |
| `SavedPictures` | array | Doorbell snapshot history |

**Intercom Properties (e.g., `Intercom2N1000`):**
| Property | Type | Description |
|----------|------|-------------|
| `DoorBellTriggered` | boolean | Doorbell ring event ✅ |
| `DoorOpenTriggered` | boolean | Door open event ✅ |
| `IsDoorOpen` | boolean | Door state from intercom ✅ |
| `ConnectionToIntercomHasBeenLost` | boolean | Connection status |
| `ErrorCode` | number | Error code (999 = OK) |
| `HasCam` | boolean | Camera available |

**Door opener (verified October 2026):** the intercom's `SwitchOnFor` method pulses the door
release. The pulse length is passed as a **string**; this is the HTTP call captured by a user
(`POST /api/instances/Intercom2N1000/SwitchOnFor`, body `["2"]`) and its WebSocket form:

```javascript
{"methodName":"CallWithReturn","request":{"args":["Intercom2N1000.SwitchOnFor",["2"]],"methodName":"CallMethod","sequenceId":2}}
```

The controller answers with a normal `Callback` (~35 ms). `DoorOpenTriggered` and `IsDoorOpen`
do not change on the pulse — they follow the physical door contact. The HA integration exposes it
as a `button` entity per intercom (`EvonIntercomDoorButton`, disabled by default) through
`EvonApi.open_intercom_door()`; the HTTP fallback is the same call and is used only when the WebSocket frame provably never left — after a timeout or a disconnect while waiting for the reply the integration raises instead of re-sending, because a second pulse would release the door again.

**Doorbell Switch Properties (e.g., `Intercom2N1000.DoorSwitch`):**
| Property | Type | Description |
|----------|------|-------------|
| `IsOn` | boolean | Button pressed state ✅ |
| `ActValue` | boolean | Actual value |
| `Error` | boolean | Error state |

**Example: Monitor Entry Door Events**
```javascript
client.registerValuesChanged([
  { Instanceid: 'Door7586', Properties: ['IsOpen', 'DoorIsOpen', 'CallInProgress'] },
  { Instanceid: 'Intercom2N1000', Properties: ['DoorBellTriggered', 'DoorOpenTriggered'] },
  { Instanceid: 'Intercom2N1000.DoorSwitch', Properties: ['IsOn'] }
], (instanceId, props) => {
  if (props.DoorBellTriggered === true) {
    console.log('🔔 Doorbell rang!');
  }
  if (props.IsOpen === true) {
    console.log('🚪 Door opened!');
  }
});
```

See `ws-security-door.mjs` for a complete test implementation.

### Physical Switches (Taster)

Physical wall buttons ("Taster" in German) use the `SmartCOM.Switch` class. These are the physical push-buttons mounted on walls for controlling lights and blinds.

| Class | Description |
|-------|-------------|
| `SmartCOM.Switch` | Physical wall buttons (light buttons, blind buttons) |
| `Base.bSwitch` | Base switch class (legacy — unused in HA integration; `get_entity_type()` in `ws_mappings.py` returns `None` and the instance is silently skipped) |
| `Base.bSwitchUniversal` | Universal switches/buttons |

#### Key Properties (from API)

| Property | Type | Description |
|----------|------|-------------|
| `ID` | string | Instance identifier (e.g., `SC1_M01.Input1`) |
| `Name` | string | Display name (e.g., "Taster Licht Zi3") |
| `ClassName` | string | Always `SmartCOM.Switch` for physical buttons |
| `IsOn` | boolean | Current pressed state |
| `ActValue` | number | Analog value (0 or 1) |
| `Address` | number | Hardware address |
| `Channel` | number | Hardware channel |
| `Line` | number | Hardware line |
| `Group` | string | Room ID |
| `Error` | boolean | Error state |
| `MinLongclick` | number | Long-press threshold in ms (default: 1500) |
| `MaxDblClick` | number | Double-click window in ms (default: 300) |

#### Instance ID Naming Conventions

- **Light buttons**: `SC1_M{nn}.Input{1-4}` — 4 buttons per module
- **Blind buttons**: `SC1_M{nn}.Switch{1-2}Up` / `SC1_M{nn}.Switch{1-2}Down` — paired up/down per blind
- On the test installation, modules M01-M04 are light modules and M07-M10 are blind modules (module numbering is per installation)

#### Button Press Types

Evon hardware supports three press types at the controller level:
- **Single press**: Standard toggle
- **Double press**: Detected within `MaxDblClick` window (default 300ms)
- **Long press**: Detected after `MinLongclick` threshold (default 1500ms)

#### Button Instance ID Patterns

Button instances follow these naming conventions:

| Type | Pattern | Example |
|------|---------|---------|
| Light buttons | `SC1_M{nn}.Input{1-4}` | `SC1_M01.Input1` |
| Blind buttons (up) | `SC1_M{nn}.Switch{1-2}Up` | `SC1_M07.Switch1Up` |
| Blind buttons (down) | `SC1_M{nn}.Switch{1-2}Down` | `SC1_M07.Switch1Down` |

Each SmartCOM module has up to 4 button inputs. Light modules use `Input{1-4}`, blind modules use paired `Switch{n}Up`/`Switch{n}Down`. The number of buttons varies by installation.

### WebSocket Behavior for Physical Switches

#### Confirmed Working (February 2026)

**Physical buttons DO fire WebSocket `ValuesChanged` events.** Subscribing to `IsOn` and `ActValue` properties on button instances reliably detects all button presses.

**How it works:**
- `IsOn = True` when the button is **pressed down**
- `IsOn = False` when the button is **released**
- `ActValue` mirrors `IsOn` (redundant — only `IsOn` is needed)
- Button events arrive **~2 seconds before** the controlled device (light/blind) changes state

**Press type detection via timing:**

| Press Type | Pattern | Duration |
|-----------|---------|----------|
| **Single press** | One True→False cycle | ~190ms |
| **Double press** | See WS patterns below | ~400ms total |
| **Long press** | One True→False cycle | >1500ms (matches `MinLongclick` default) |

**Example events from a single button press:**
```
[17:28:31.680] SC1_M01.Input3.IsOn = True    ← button pressed
[17:28:31.878] SC1_M01.Input3.IsOn = False   ← button released (198ms later)
```

**Double-press WS patterns (Evon controller behavior):**

The Evon controller does **not** always send a clean True→False→True→False sequence for double-press. Testing reveals **4 different patterns**, all of which must be handled:

| Pattern | WS Events | Frequency |
|---------|-----------|-----------|
| **Coalesced release** | True, True, False | ~35% |
| **Coalesced press** | True, False, False | ~35% |
| **Standard 4-event** | True, False, True, False | ~15% |
| **Swallowed first True** | False, True, False | ~15% |

**Pattern 1: True, True, False** (second True without intervening False):
```
[17:28:37.691] SC1_M01.Input3.IsOn = True    ← press 1
[17:28:37.888] SC1_M01.Input3.IsOn = True    ← press 2 (first release coalesced)
[17:28:38.093] SC1_M01.Input3.IsOn = False   ← final release
```

**Pattern 2: True, False, False** (second False without intervening True):
```
[17:30:03.617] SC1_M01.Input3.IsOn = True    ← press 1
[17:30:03.819] SC1_M01.Input3.IsOn = False   ← release 1
[17:30:04.020] SC1_M01.Input3.IsOn = False   ← release 2 (second press coalesced)
```

**Pattern 3: True, False, True, False** (standard — rare):
```
[17:29:55.989] SC1_M01.Input3.IsOn = True    ← press 1
[17:29:56.196] SC1_M01.Input3.IsOn = False   ← release 1
[17:29:56.391] SC1_M01.Input3.IsOn = True    ← press 2
[17:29:56.590] SC1_M01.Input3.IsOn = False   ← release 2
```

**Example events from a long press:**
```
[17:28:31.680] SC1_M01.Input3.IsOn = True    ← button held down
[17:28:34.080] SC1_M01.Input3.IsOn = False   ← released after ~2400ms
```

**Pattern 4: False, True, False** (swallowed first True — controller drops the first press-down):
```
[00:39:47.025] SC1_M02.Input4.IsOn = False   ← release 1 (press 1 True swallowed)
[00:39:47.229] SC1_M02.Input4.IsOn = True    ← press 2
[00:39:47.411] SC1_M02.Input4.IsOn = False   ← release 2
```

**Implementation note:** Because of the coalesced patterns, button press detection must process **every** WS event (not just state changes). A second True while already pressed implies the first release was coalesced. A second False with an active double-click timer implies the second press was coalesced. An orphaned False (no prior press, no pending timer) implies the controller swallowed the first True — count it as an implicit release.

**Subscription example:**
```javascript
client.registerValuesChanged([
  { Instanceid: 'SC1_M01.Input1', Properties: ['IsOn'] },
  { Instanceid: 'SC1_M04.Input3', Properties: ['IsOn'] },
], (instanceId, props) => {
  // Implement press type detection — handle ALL 4 WS patterns:
  // - Single: one press+release, no second event within double-click delay (default 0.8s)
  // - Double: two presses within double-click delay (watch for coalesced patterns!)
  // - Long: held >1500ms before release
});
```

**HA integration implementation:** The `ButtonPressDetector` class (`coordinator/button_press.py`) implements this press type detection as a standalone state machine. The double-click delay is user-configurable (0.2–1.4s, default 0.8s) via integration options.

#### Note on Earlier Testing
Initial testing reported 0 events from buttons, likely due to subscribing to incorrect properties (`State`, `Pressed`, `Value`) rather than `IsOn`/`ActValue`. Subscribing to `IsOn` reliably detects all button presses.

#### Alternative: Indirect Detection
You can also detect button presses indirectly by monitoring the devices they control. This is less precise (no press type detection, ~2s delay) but doesn't require subscribing to button instances:

```javascript
client.registerValuesChanged([
  { Instanceid: 'SC1_M01.Light3', Properties: ['IsOn', 'DirectOn'] }
], (instanceId, props) => {
  if (props.IsOn !== undefined) {
    console.log(`Light changed - likely button press`);
  }
});
```

### Other Input Types on Climate Modules (Not Buttons)

Climate modules also have Input instances, but these are **not** physical wall buttons:

| Class | Description |
|-------|-------------|
| `SmartCOM.Clima.RoomControlUnit` | Room control panels (wall-mounted thermostat displays) |
| `SmartCOM.Digital.DigitalInput` | Lock contacts ("Sperrkontakt") — e.g., window contact sensors |

**Note:** The doorbell switch (`Intercom2N1000.DoorSwitch`) DOES expose state - see "Security Doors & Intercoms" section above.

## Value Types
| Type | Description |
|------|-------------|
| 0 | Boolean |
| 1 | Number (integer) |
| 2 | String |
| 10 | Localized string |

## Usage Example

```javascript
import { WebSocket } from 'ws';

const ws = new WebSocket('ws://192.168.1.100/', 'echo-protocol', {
  headers: {
    'Origin': 'http://192.168.1.100',
    'Cookie': `token=${token}; x-elocs-isrelay=false; x-elocs-token_in_cookie_only=0`,
  }
});

let seq = 1;

ws.on('open', () => {
  // Subscribe to a light
  ws.send(JSON.stringify({
    methodName: "CallWithReturn",
    request: {
      args: [true, [
        { Instanceid: 'SC1_M01.Light1', Properties: ['IsOn', 'ScaledBrightness'] }
      ], true, true],
      methodName: "RegisterValuesChanged",
      sequenceId: seq++
    }
  }));
});

ws.on('message', (data) => {
  const [type, payload] = JSON.parse(data);

  if (type === 'Event' && payload?.methodName === 'ValuesChanged') {
    const table = payload.args[0].table;
    for (const [key, entry] of Object.entries(table)) {
      console.log(`${key} = ${entry.value.Value}`);
    }
  }
});

// Turn light on (CallMethod SwitchOn — not SetValue IsOn, see "Light Control")
ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["SC1_M01.Light1.SwitchOn", []],
    methodName: "CallMethod",
    sequenceId: seq++
  }
}));
```

## Camera Control (2N Intercom) - Verified Working (February 2026)

The 2N intercom cameras support live feed via WebSocket. The mechanism works by triggering image capture and fetching the result.

### Camera Properties

| Property | Type | Description |
|----------|------|-------------|
| `Image` | string | Path to current image (e.g., `/temp/Intercom2N1000.Cam_img.jpg?rng=...`) |
| `ImageRequest` | boolean | Set to `true` to trigger image capture |
| `Error` | boolean | Connection error status |
| `IPAddress` | string | Camera IP address (internal network) |
| `JPEGUrl` | string | Direct camera URL (requires camera credentials) |
| `Username` | string | Camera username |
| `Password` | string | Camera password |

### Live Feed Flow

1. **Subscribe to camera properties:**
```javascript
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: [true, [{
      Instanceid: "Intercom2N1000.Cam",
      Properties: ["Image", "ImageRequest", "Error"]
    }], false, false],
    methodName: "RegisterValuesChanged",
    sequenceId: 1
  }
}));
```

2. **Trigger image capture:**
```javascript
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: ["Intercom2N1000.Cam.ImageRequest", true],
    methodName: "SetValue",
    sequenceId: 2
  }
}));
```

3. **Wait for `Image` property update** - The `Image` path changes with a new random cache buster (`?rng=...`)

4. **Fetch the image via HTTP:**
```javascript
const imageUrl = `http://${evonHost}${imagePath}`;
const response = await fetch(imageUrl, { cookies: { token } });
const jpeg = await response.blob();
```

### Image Capture Cycle

When `ImageRequest` is set to `true`:
1. Evon fetches a frame from the 2N camera (using stored credentials)
2. Saves it to `/temp/Intercom2N1000.Cam_img.jpg`
3. Updates the `Image` property with a new `?rng=` cache buster
4. Resets `ImageRequest` to `false`

The Evon webapp creates a "live feed" by rapidly repeating this cycle.

### Saved Pictures (Door Entity)

Historical doorbell snapshots are available via the Door entity:

```javascript
// Subscribe to Door entity for saved pictures
await ws.send(JSON.stringify({
  methodName: "CallWithReturn",
  request: {
    args: [true, [{
      Instanceid: "Door7586",
      Properties: ["SavedPictures", "CamInstanceName"]
    }], false, false],
    methodName: "RegisterValuesChanged",
    sequenceId: 1
  }
}));
```

**SavedPictures format:**
```json
[
  {
    "datetime": 1765913625935,
    "imageUrlServer": "./Project/useruploads/snapshots/door/Door7586_xxx_img.jpg",
    "imageUrlClient": "/images/project/snapshots/door/Door7586_xxx_img.jpg"
  },
  ...
]
```

Fetch saved pictures via: `http://{evon-host}{imageUrlClient}` with token cookie.

## See Also

**Home Assistant Integration Files:**
- `custom_components/evon/ws_client.py` - WebSocket client implementation
- `custom_components/evon/ws_control.py` - WebSocket control mappings (canonical WS-native names → WS call format, plus `get_http_method_name()` for HTTP fallback translation)
- `custom_components/evon/ws_mappings.py` - Property subscriptions and data mapping
- `custom_components/evon/api.py` - API client with WebSocket-preferred control, HTTP fallback
- `custom_components/evon/climate.py` - Climate entity with optimistic state

**Test Scripts (repository root — `scripts/` is gitignored apart from the two deploy helpers):**
- `ws-security-door.mjs` - Security door / intercom / doorbell event monitor via WebSocket
- `ws-switch-listener.mjs` - Early physical-button listener experiment (pre-February 2026, marked historical in its header): it subscribes to `Base.bSwitchUniversal`, not `SmartCOM.Switch` (see "Note on Earlier Testing" above — subscribing to `IsOn` on `SmartCOM.Switch` does work)
