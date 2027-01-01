# Development Guide

This document provides architecture details, API reference, and development guidelines for contributors working on the Evon Smart Home integration.

For AI agents, see [AGENTS.md](AGENTS.md) which contains critical API knowledge and debugging tips.

---

## Architecture Overview

### Home Assistant Integration

```
custom_components/evon/
├── __init__.py          # Entry point, platform setup, stale entity cleanup
├── api.py               # Evon HTTP/WebSocket API client with WS-first control
├── ws_client.py         # WebSocket client for real-time updates and control
├── ws_control.py        # WebSocket control mappings (canonical WS-native names → WS calls, HTTP translation)
├── ws_mappings.py       # Property mappings for WebSocket data
├── base_entity.py       # Base entity class with common functionality
├── brand/               # Local brand images (icon/logo, light + dark) shown by HA and the Marketplace
├── config_flow.py       # Configuration UI flows (setup, options, reconfigure, reauth)
├── repairs.py           # Repair fix flows (async_create_fix_flow) — HA discovers them only in this module
├── const.py             # Constants, device classes, repair identifiers
├── coordinator/         # Data update coordinator package
│   ├── __init__.py      # Main coordinator with connection failure tracking, WebSocket integration
│   ├── button_press.py  # ButtonPressDetector — standalone press type detection state machine
│   └── processors/      # Device-specific data processors
│       ├── __init__.py
│       ├── lights.py
│       ├── blinds.py
│       ├── climate.py
│       ├── switches.py
│       ├── smart_meters.py
│       ├── air_quality.py
│       ├── valves.py
│       ├── home_states.py
│       ├── bathroom_radiators.py
│       ├── scenes.py
│       ├── security_doors.py
│       ├── intercoms.py
│       ├── cameras.py
│       ├── button_events.py
│       └── weather.py
├── light.py             # Light platform
├── cover.py             # Cover/blind platform
├── climate.py           # Climate platform
├── sensor.py            # Sensor platform (temperature, energy, air quality, weather station, WS diagnostics incl. poll statistics)
├── switch.py            # Switch platform (bathroom radiators, camera recording toggles)
├── select.py            # Select platform (home state, season mode)
├── binary_sensor.py     # Binary sensor platform (valves, security doors, intercoms, weather station, WS status)
├── button.py            # Button platform (scenes, light identify, door openers)
├── camera.py            # Camera platform (2N intercoms)
├── camera_recorder.py   # Camera recording manager (snapshot → MP4)
├── recordings.py        # Recordings folder: HA local media dir + one-time legacy migration (new in 1.23.0)
├── recordings_view.py   # Authenticated HomeAssistantView serving recordings at /evon/recordings/{filename}
├── www/                 # Frontend assets (static path /evon/evon-camera-recording-card.js; add as a dashboard resource manually)
│   └── evon-camera-recording-card.js  # Recording card (+ optional door/Talk buttons) and the evon-live-clock picture-elements badge
├── image.py             # Image platform (doorbell snapshots)
├── event.py             # Event platform (doorbell ring, physical button press events)
├── device_trigger.py    # Device triggers (doorbell, button single/double/long press)
├── statistics.py        # External energy statistics import
├── diagnostics.py       # Diagnostics data export
├── manifest.json        # Integration manifest (domain, version, dependencies)
├── services.yaml        # Service definitions (refresh, home/season state, bulk control, recording)
├── py.typed             # PEP 561 marker — the package ships type hints
├── strings.json         # UI strings (entity/device names, exceptions, config/options flows, services)
└── translations/        # Localization files (en, de, fr, it, sl, es, pt, pl, cs, sk)
```

The repository root also has `brands/custom_integrations/evon/` (icon/logo in the layout of the `home-assistant/brands` repository, added in January 2026 for a brands PR). Home Assistant does not read it; the images it shows come from `custom_components/evon/brand/`.

### MCP Server

```
src/
├── index.ts             # MCP server entry point
├── api-client.ts        # Evon HTTP API client
├── auth.ts              # Shared authentication for HTTP and WebSocket clients
├── ws-client.ts         # Evon WebSocket client (real-time)
├── config.ts            # Environment configuration
├── constants.ts         # Shared constants (HTTP + WS device classes)
├── helpers.ts           # Utility functions
├── types.ts             # TypeScript type definitions
├── tools/               # MCP tool implementations
│   ├── index.ts         # Tool exports and registration
│   ├── lights.ts        # Light control tools
│   ├── blinds.ts        # Blind control tools
│   ├── climate.ts       # Climate control tools
│   ├── home-state.ts    # Home state tools
│   ├── radiators.ts     # Bathroom radiator tools
│   ├── sensors.ts       # Sensor listing tools
│   └── generic.ts       # Generic helper tools
└── resources/           # MCP resource implementations
    ├── index.ts         # Resource exports and registration
    ├── lights.ts        # Light resources
    ├── blinds.ts        # Blind resources
    ├── climate.ts       # Climate resources
    ├── home-state.ts    # Home state resources
    ├── radiators.ts     # Radiator resources
    └── summary.ts       # Home summary resource
```

### Architecture Diagram

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                         HOME ASSISTANT INTEGRATION                          │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  ┌──────────────┐    ┌──────────────────────────────────────────────────┐  │
│  │  Config Flow │───►│              COORDINATOR                         │  │
│  └──────────────┘    │  • Manages device data                           │  │
│                      │  • Notifies entities on updates                  │  │
│                      │  • Tracks connection health                      │  │
│                      └──────────────────────────────────────────────────┘  │
│                                      │                                      │
│                      ┌───────────────┴───────────────┐                      │
│                      ▼                               ▼                      │
│  ┌─────────────────────────────┐   ┌─────────────────────────────┐         │
│  │      WebSocket Client       │   │       HTTP API Client       │         │
│  │  (ws_client.py)             │   │  (api.py)                   │         │
│  │                             │   │                             │         │
│  │  ┌─────────────────────┐    │   │  • Initial data fetch       │         │
│  │  │ State Updates (IN)  │◄───┼───┼─── Fallback polling (120s)  │         │
│  │  │ • ValuesChanged     │    │   │                             │         │
│  │  │ • <100ms latency    │    │   │  • Fallback control         │         │
│  │  └─────────────────────┘    │   │  • Auth & token refresh     │         │
│  │                             │   └─────────────────────────────┘         │
│  │  ┌─────────────────────┐    │                                           │
│  │  │ Device Control (OUT)│    │   ws_control.py: Method mappings          │
│  │  │ • CallMethod        │    │   ws_mappings.py: Property mappings       │
│  │  │ • <50ms response    │    │                                           │
│  │  └─────────────────────┘    │                                           │
│  └─────────────────────────────┘                                           │
│                      │                                                      │
└──────────────────────┼──────────────────────────────────────────────────────┘
                       │
                       ▼ Persistent bidirectional connection
┌──────────────────────────────────────────────────────────────────────────────┐
│                            EVON SMART HOME                                   │
│  ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐    │
│  │ Lights  │ │ Blinds  │ │ Climate │ │ Sensors │ │ Doors   │ │ Groups  │    │
│  └─────────┘ └─────────┘ └─────────┘ └─────────┘ └─────────┘ └─────────┘    │
└──────────────────────────────────────────────────────────────────────────────┘
```

### Data Flow

**With WebSocket (default, recommended):**
```
STARTUP:
1. config_flow.py validates credentials with HTTP API
2. __init__.py creates API client, coordinator, and WebSocket client
3. coordinator/__init__.py fetches initial data via HTTP
4. ws_client.py connects and subscribes to all device properties
5. Platform files create entities from coordinator data

REAL-TIME UPDATES (state changes from wall switches, etc.):
6. Evon sends ValuesChanged event via WebSocket (<100ms)
7. ws_mappings.py converts WS property names to coordinator format
8. coordinator/__init__.py updates entity data and notifies listeners
9. Entity UI updates instantly

DEVICE CONTROL (user taps light in HA):
10. Entity calls api.py control method
11. api.py sends command via WebSocket (ws_control.py mapping)
12. Evon executes command (<50ms response)
13. Optimistic update shows instant UI feedback
14. WebSocket confirms actual state

FALLBACK:
• HTTP polling continues every 120s as safety net (named entity-class instances only,
  ≤ 8 concurrent detail requests; poll statistics are attributes of the WebSocket status sensor)
• If WebSocket unavailable, control falls back to HTTP automatically
```

**HTTP Only (when "Use HTTP API only" is enabled):**
```
1. User adds integration via config flow
2. config_flow.py validates credentials with API
3. __init__.py creates API client and coordinator
4. coordinator/__init__.py fetches all device data periodically (30s)
5. Platform files create entities from coordinator data
6. Entities read state from coordinator.data
7. Entities call HTTP API methods for control actions
8. Optimistic updates provide instant UI feedback
```

---

## MCP Server Setup

The MCP server allows AI assistants like Claude to control Evon devices directly.

### Installation

```bash
git clone https://github.com/milanorszagh/evon-smart-home-homeassistant-integration.git
cd evon-smart-home-homeassistant-integration
npm install
npm run build
```

### Configuration

**Option 1: Using `.env` file (recommended)**

Keep credentials in `.env` (single source of truth):

```bash
# In your .env file
EVON_HOST=http://192.168.x.x
EVON_USERNAME=your-username
EVON_PASSWORD=your-password
```

Add to `~/.claude.json` without inline credentials:

```json
{
  "mcpServers": {
    "evon": {
      "command": "/bin/bash",
      "args": ["-c", "source /path/to/evon-ha/.env && node /path/to/evon-ha/dist/index.js"]
    }
  }
}
```

**Option 2: Inline credentials**

Add credentials directly to `~/.claude.json`:

```json
{
  "mcpServers": {
    "evon": {
      "command": "node",
      "args": ["/path/to/evon-ha/dist/index.js"],
      "env": {
        "EVON_HOST": "http://192.168.x.x",
        "EVON_USERNAME": "your-username",
        "EVON_PASSWORD": "your-password"
      }
    }
  }
}
```

The server auto-detects plain text or encoded passwords: an 88-character Base64 value ending in `==` is treated as already encoded. Set `EVON_PASSWORD_ENCODED=true` or `false` to force either interpretation (`src/config.ts`).

### Available Tools

| Tool | Description |
|------|-------------|
| `list_apps` | List all available apps in the system |
| `list_instances` | List all instances (devices, sensors, logic blocks) with optional filter |
| `get_instance` | Get detailed properties of a specific instance |
| `get_property` | Get a specific property value of an instance |
| `call_method` | Call an allowed method on a named light, blind, climate or bathroom-radiator instance (other device classes are refused; use specific tools for common operations). Allowed per kind (`ALLOWED_METHODS_BY_KIND` in `src/tools/generic.ts`): light `SwitchOn`, `SwitchOff`, `BrightnessSetScaled`; blind `Open`, `Close`, `Stop`, `SetPosition`, `SetAngle`; climate `WriteDayMode`, `WriteNightMode`, `WriteFreezeMode`, `WriteCurrentSetTemperature`; radiator `SwitchOneTime`, `Switch`. Never `SetValue`, `SwitchOnFor` (door opener), `MoveToPosition` (WebSocket only) or `Switch` on lights. `params`: at most 4 numbers/strings/booleans |
| `list_lights` | List all lights with current state |
| `light_control` | Control a single light (on/off/brightness) |
| `light_control_all` | Control all lights at once (one `Base.ehLight.SwitchAllOff`/`SwitchAllOn`; per-light fallback only after an HTTP error reply) |
| `list_blinds` | List all blinds with current state |
| `blind_control` | Control a single blind (position/angle/up/down/stop) |
| `blind_control_all` | Control all blinds at once |
| `list_climate` | List all climate controls with current state (`actualTemperature` is `null` when unknown) |
| `climate_control` | Control a single climate zone (comfort/eco/away/set_temperature) |
| `climate_control_all` | Control all climate zones at once |
| `list_home_states` | List all home states with active status |
| `set_home_state` | Set the active home state |
| `list_sensors` | List temperature and other sensors |
| `list_bathroom_radiators` | List all bathroom radiators |
| `bathroom_radiator_control` | Control a bathroom radiator (on/off/toggle): on = `SwitchOneTime`, off = `Switch` only while `Output` is true, toggle = `Switch` |

Input and transport rules: brightness, position and angle must be integers (0–100); `EVON_HOST` must start with `http://` or `https://` (trailing slashes are stripped) and a missing `EVON_USERNAME` / `EVON_PASSWORD` is reported at startup; bulk tools keep at most `BULK_CONTROL_MAX_IN_FLIGHT` (2) requests in flight; API requests use `redirect: "manual"` and log in again once after a 401 or a redirect (an expired token is answered with `302 → /login`), and a non-JSON reply drops the cached token.

### Available Resources

| Resource URI | Description |
|--------------|-------------|
| `evon://lights` | All lights with current state |
| `evon://blinds` | All blinds with current state |
| `evon://climate` | All climate controls with state |
| `evon://home_state` | Current and available home states |
| `evon://bathroom_radiators` | All bathroom radiators |
| `evon://summary` | Home summary (counts, avg temp, state) |

---

## WebSocket Client

The MCP server includes a WebSocket client (`src/ws-client.ts`) for real-time communication with Evon systems. It is a standalone library (`dist/ws-client.js`) usable from scripts; the registered MCP tools and resources use the HTTP client only — `src/index.ts` is its sole importer, and only for `getWsClient().disconnect()` on shutdown.

### Architecture

```
src/
├── ws-client.ts         # WebSocket client with device helpers
└── constants.ts         # Device class constants (WS_DEVICE_CLASSES)
```

### Features

| Feature | Description |
|---------|-------------|
| **Real-time subscriptions** | Get instant notifications when device states change |
| **Lower latency** | `CallMethod` round-trips are faster than the HTTP API — benefits scripts using this module, not the MCP tools (which stay on HTTP) |
| **Batch queries** | Request multiple device properties in a single call |
| **Automatic reconnection** | Handles connection drops gracefully |
| **Liveness heartbeat** | Pings every 30 s (`WS_HEARTBEAT_INTERVAL_MS`); no pong within 10 s (`WS_PONG_TIMEOUT_MS`) terminates the half-open socket, fails pending calls fast and attempts one reconnect after 1 s (`WS_HEARTBEAT_RECONNECT_DELAY_MS`). Matches the HA integration's 30 s aiohttp heartbeat (issue #12) |
| **Connection deduplication** | Concurrent connect/login calls are coalesced into a single request |

### Usage

```typescript
import { getWsClient, wsGetLights, wsControlLight } from './dist/ws-client.js';

// Get singleton client
const client = getWsClient();
await client.connect();

// Get all lights
const lights = await wsGetLights();

// Control a light
await wsControlLight('SC1_M01.Light1', { on: true, brightness: 75 });

// Subscribe to real-time changes
client.registerValuesChanged([
  { Instanceid: 'SC1_M01.Light1', Properties: ['IsOn', 'Brightness'] }
], (instanceId, props) => {
  console.log(`${instanceId} changed:`, props);
});
```

### Available Methods

| Method | Description |
|--------|-------------|
| `connect()` | Connect to WebSocket server (auto-deduplicates concurrent calls) |
| `disconnect()` | Close connection and clean up resources |
| `isConnected()` | Check if WebSocket is connected and in OPEN state |
| `getUserData()` | Get user data from the Connected message (ID, Name, Authorization) |
| `getInstances(className)` | List all instances of a device class |
| `registerValuesChanged(subs, callback)` | Subscribe to property changes |
| `unregisterValuesChanged(instanceIds)` | Unsubscribe from property changes |
| `getPropertyValues(subscriptions)` | Get property values for multiple devices in a single call |
| `setValue(instanceId, property, value)` | Set a device property (`SetValue instanceId.property`) |
| `callMethod(instanceId, method, params?, fireAndForget?)` | Call any method (`CallMethod instanceId.method`); `fireAndForget` for methods that send no `MethodReturn` (climate) |
| `setLightOn(instanceId, on)` | Turn light on/off (`CallMethod SwitchOn`/`SwitchOff`) |
| `setLightBrightness(instanceId, brightness)` | Set brightness (`CallMethod BrightnessSetScaled [level, 0]`, clamped 0-100) |
| `moveBlindToPosition(instanceId, angle, position)` | Move blind (`CallMethod MoveToPosition [angle, position]` — angle first, both clamped 0-100) |
| `openBlind(instanceId)` / `closeBlind(instanceId)` / `stopBlind(instanceId)` | Blind movement (`CallMethod Open`/`Close`/`Stop`) |
| `setClimateTemperature(instanceId, temp)` | Set target temperature (`WriteCurrentSetTemperature`, fire-and-forget) |
| `setClimateMode(instanceId, mode)` | Set preset; `mode` is `"comfort" \| "eco" \| "away"` → `WriteDayMode`/`WriteNightMode`/`WriteFreezeMode` (fire-and-forget) |
| `activateHomeState(instanceId)` | Activate a home state (`CallMethod Activate`) |
| `setBathroomRadiatorOn(instanceId)` | Turn radiator on for the configured duration (`CallMethod SwitchOneTime`); takes no `on` argument |
| `toggleBathroomRadiator(instanceId)` | Toggle radiator (`CallMethod Switch`) — used for off, since `SwitchOff` is acknowledged but has no effect |

### Convenience Functions

| Function | Description |
|----------|-------------|
| `getWsClient()` | Get or create singleton WebSocket client instance |
| `wsGetLights()` | Get all lights with state |
| `wsGetBlinds()` | Get all blinds with state |
| `wsGetClimateZones()` | Get all climate zones |
| `wsGetHomeStates()` | Get all home states |
| `wsGetBathroomRadiators()` | Get all bathroom radiators with state |
| `wsGetLightState(id)` | Get light state (isOn, brightness, name) |
| `wsGetBlindState(id)` | Get blind state (position, angle, name) |
| `wsGetClimateState(id)` | Get climate state (temperatures, mode) |
| `wsGetHomeStateStatus(id)` | Get home state status (name, active) |
| `wsGetBathroomRadiatorState(id)` | Get radiator state (isOn, timer, flags) |
| `wsControlLight(id, opts)` | Control light: `{ on?, brightness? }` |
| `wsControlBlind(id, opts)` | Control blind: `{ position?, angle? }` → `MoveToPosition` (a missing value is read from the blind; throws if it cannot be read), or `{ action: "open" \| "close" \| "stop" }` |
| `wsControlClimate(id, opts)` | Control climate: `{ temperature?, mode?: "comfort" \| "eco" \| "away" }` |
| `wsControlBathroomRadiator(id, opts)` | Control radiator: `{ on?: boolean }` — `true` → `SwitchOneTime`, `false` → `Switch` (toggle) only while the radiator reports `Output` true; there is no timer option |
| `wsActivateHomeState(id)` | Activate a home state |

See [docs/WEBSOCKET_API.md](docs/WEBSOCKET_API.md) for detailed protocol documentation.

---

## Home Assistant WebSocket Integration

The Home Assistant integration includes a Python WebSocket client (`ws_client.py`) for real-time updates.

### Architecture

```
ws_client.py       # WebSocket client with reconnection logic
ws_mappings.py     # Property mappings (WS → coordinator format)
coordinator/       # Integrates WebSocket with data updates
```

### How It Works

1. **Connection**: HTTP login → get token → WebSocket connect with token in Cookie
2. **Subscription**: `RegisterValuesChanged` for all tracked devices
3. **Events**: `ValuesChanged` events trigger coordinator data updates
4. **Reconnection**: Exponential backoff with jitter (5s → 300s max) on disconnect — also after the server closes a session that had completed the handshake. A connection that lasted `WS_STABLE_CONNECTION_SECONDS` (60 s) resets the backoff; a quicker drop continues it. `ws_connect` is bounded by `WS_CONNECT_TIMEOUT` (15 s), closing by `WS_CLOSE_TIMEOUT` (10 s); a failed reconnect logs one WARNING line without traceback. `evon.reconnect_websocket` keeps the coordinator's instance cache, so the new client is resubscribed at once
5. **Fallback**: HTTP polling resumes at normal rate when WS disconnects
6. **Shutdown**: `async_setup_entry` listens once for `EVENT_HOMEASSISTANT_STOP` and calls `coordinator.async_shutdown()` + `async_shutdown_websocket()` — Home Assistant does not unload config entries at shutdown, so this is what closes the WebSocket cleanly before HA detaches its shared aiohttp session at `EVENT_HOMEASSISTANT_CLOSE`

### Property Mappings

| Entity Type | WebSocket Properties | Key Coordinator Mappings |
|-------------|---------------------|--------------------------|
| lights | `IsOn`, `ScaledBrightness`, `ColorTemp`, `MinColorTemperature`, `MaxColorTemperature` | `is_on`, `brightness`, `color_temp` |
| blinds | `Position`, `Angle` | `position`, `angle` |
| climates | `SetTemperature`, `ActualTemperature`, `ModeSaved`, `MainState`, `IsOn`, `Mode`, `Humidity`, `CoolingMode`, `DisableCooling`, + heating/cooling setpoints and limits | `target_temperature`, `current_temperature`, `mode_saved` (both `ModeSaved` and `MainState` map here), `humidity` |
| switches | *(no switch classes currently — relay outputs moved to lights)* | — |
| home_states | `Active` | `active` |
| bathroom_radiators | `Output`, `NextSwitchPoint` | `is_on`, `time_remaining` |
| smart_meters | `P1`, `P2`, `P3`, `IL1-3`, `UL1N-3N`, `Frequency`, `Energy`, `Energy24h`, `EnergyDataDay/Month/Year`, `FeedInEnergy`, `FeedIn24h`, `FeedInDataMonth` | `power` (computed P1+P2+P3), per-phase values, energy totals |
| air_quality | `Humidity`, `ActualTemperature`, `CO2Value` | `humidity`, `temperature`, `co2` |
| valves | `ActValue` | `is_open` |
| security_doors | `IsOpen`, `DoorIsOpen`, `CallInProgress`, `SavedPictures`, `CamInstanceName` | `is_open` (both IsOpen and DoorIsOpen map here), `call_in_progress`, `saved_pictures` |
| intercoms | `DoorBellTriggered`, `DoorOpenTriggered`, `IsDoorOpen`, `ConnectionToIntercomHasBeenLost` | `doorbell_triggered`, `is_door_open`, `connection_lost` |
| cameras | `Image`, `ImageRequest`, `Error` | `image_path` |
| button_events | `IsOn` | `is_on` |

A property missing from a poll's detail payload is stored as `None` (unknown) for measured
values — climate `current_temperature` / `target_temperature`, blind `position`, meter
`energy` / `feed_in_energy` — never as `0`. A missing `ModeSaved`/`MainState` defaults to the
season's comfort value (`4` heating, `7` cooling).

### Constants

```python
# WebSocket configuration
CONF_HTTP_ONLY = "http_only"
DEFAULT_HTTP_ONLY = False              # WebSocket enabled by default (recommended)
DEFAULT_WS_RECONNECT_DELAY = 5         # Initial reconnect delay (seconds)
WS_RECONNECT_JITTER = 0.25            # Jitter factor for reconnect delays (0.0 to 1.0)
WS_RECONNECT_MAX_DELAY = 300           # Max reconnect delay (seconds)
WS_PROTOCOL = "echo-protocol"          # WebSocket sub-protocol
WS_POLL_INTERVAL = 120                 # Safety net poll interval when WS connected
POLL_DETAIL_MAX_IN_FLIGHT = 8          # Concurrent per-instance detail GETs during a poll
WEATHER_POLL_INTERVAL = 30             # Weather-station read interval (own timer, independent of the device poll)
WEATHER_REDISCOVERY_INTERVAL = 300     # Back-off before an empty weather discovery is retried
STALE_DATA_UNAVAILABLE_AFTER = 600     # No fresh data (poll or connected WS) this long → entities unavailable
WS_HEARTBEAT_INTERVAL = 30             # WebSocket heartbeat/ping interval (seconds)
WS_DEFAULT_REQUEST_TIMEOUT = 10.0      # Default timeout for WS RPC requests (seconds)
WS_SUBSCRIBE_REQUEST_TIMEOUT = 30.0    # Timeout for subscription requests (many devices)
WS_LOG_MESSAGE_TRUNCATE = 500          # Max characters to log from WS messages
WS_MAX_PENDING_REQUESTS = 100          # Maximum pending WS requests before rejecting new ones
WS_CONTROL_MAX_IN_FLIGHT = 2           # Concurrent WS control requests; the controller executes a session's requests serially
WS_RESUBSCRIBE_MAX_ATTEMPTS = 3        # Retries for a post-reconnect resubscribe before giving up
WS_RESUBSCRIBE_RETRY_DELAY = 2.0       # Delay between resubscribe attempts (seconds)

# Button press detection
DEFAULT_BUTTON_DOUBLE_CLICK_DELAY = 0.8   # Configurable via options (0.2-1.4s)
DEFAULT_DOOR_OPEN_SECONDS = 2             # Door-opener pulse (SwitchOnFor), configurable via options (1-30s)
BUTTON_LONG_PRESS_THRESHOLD = 1.5         # Hold duration for long press (seconds)

# Optimistic state and animation timing
LIGHT_IDENTIFY_ANIMATION_DELAY = 3.0   # Light identification animation timing (seconds)
POST_COMMAND_QUIESCE_PERIOD = 5.0      # Quiesce window after a control command (see below)
OPTIMISTIC_STATE_TIMEOUT = 30.0        # Backstop: clears stale optimistic state on network recovery
OPTIMISTIC_STATE_TOLERANCE = 2         # Small rounding differences tolerance
COVER_STOP_DELAY = 0.3                 # Delay after cover stop for UI update (seconds)
CAMERA_IMAGE_UPDATE_TIMEOUT = 5.0      # Wait for WS image_path update after ImageRequest (seconds)
IMAGE_FETCH_TIMEOUT = 10               # Timeout for fetching images from Evon server (seconds)
```

**Post-command quiesce (v1.22+):** `POST_COMMAND_QUIESCE_PERIOD` (5s) is applied to entities with optimistic state (lights, switches, bathroom radiators, covers, climate) and serves two complementary roles:

1. **Drop UI writes during animations.** While `_optimistic_state_set_at` is within the window, `_handle_coordinator_update` skips `super()._handle_coordinator_update()` to prevent attribute flicker from intermediate WS frames (e.g., Evon's light fade 87→50→20→0). The comparison-clear logic still runs — so a WS event that matches optimistic clears it immediately and lifts the entity out of quiesce.

2. **Schedule a fallback HTTP recheck.** When a command is issued, `_schedule_post_command_recheck()` arms an `async_call_later(5.0, …)` that triggers `coordinator.async_request_refresh()` if no WS event arrives. Any incoming WS update for the entity cancels this timer via `_cancel_post_command_recheck_if_data_changed()`. This means a single HTTP poll per "WS missed it" event, instead of the v1.21 pattern of immediate poll on every command. Lights, covers and climate presets pass `device_reported_target=True` when the coordinator data (device-reported values only, never optimistic state or the last value sent) already showed the command's target: the command is still sent, but no recheck is armed while the WebSocket is connected — a no-op command yields no WS event, so the recheck would always fire. An earlier pending recheck is kept, and without a connected WebSocket the recheck is armed as usual.

Selects (`EvonHomeStateSelect`, `EvonSeasonModeSelect`) participate in the recheck mechanism (with custom `_recheck_snapshot`/`_recheck_data_changed` overrides since they read state from coordinator methods, not `_get_data()`) but don't apply the quiesce drop — selects have no animation and the comparison-clear is sufficient. Entities without optimistic state (binary sensors, event entities, sensors) don't need any of this.

**Note:** The setting is inverted - `http_only = False` means WebSocket is enabled. This allows users to disable WebSocket (by checking "Use HTTP API only") if they experience connection issues, while keeping WebSocket as the recommended default.

### Implementation Notes

**Subscription Timing:** The WebSocket client must schedule resubscription as a background task after `_wait_for_connected()` returns, not inside it. This is because the message loop (`_handle_messages()`) only runs after `_wait_for_connected()` completes. If you call `_resubscribe()` synchronously inside `_wait_for_connected()`, the subscription request will timeout because there's no message loop running to process the `Callback` response.

```python
# CORRECT: Schedule resubscription in _run_loop after _wait_for_connected returns
async def _run_loop(self):
    if await self.connect():
        await self._wait_for_connected()
        if self._connected and self._subscriptions:
            asyncio.create_task(self._resubscribe())  # Background task
    await self._handle_messages()  # Now running to process responses

# WRONG: Don't resubscribe inside _wait_for_connected
async def _wait_for_connected(self):
    # ... handle Connected message ...
    await self._resubscribe()  # Will timeout! No message loop running yet
```

**Stale Request Cleanup:** A periodic cleanup task runs every 15 seconds and fails pending requests older than **2× their own timeout** (stored per request, so a 30 s subscribe is not failed after 20 s) with `EvonWsTimeoutError`, independent of the message loop. It never cancels the future — a cancel reaches the awaiting task as `CancelledError`, which its `except Exception` handlers do not catch. This prevents request accumulation if the server goes silent. There is deliberately no timeout around `receive()` — pong frames never surface through it, so a healthy-but-quiet system legitimately stays silent indefinitely; dead connections are detected by the aiohttp heartbeat (`WS_HEARTBEAT_INTERVAL`) instead.

**Fire-and-Forget Error Handling:** The `_send_fire_and_forget()` method wraps `send_str()` in try/except and raises `EvonWsNotConnectedError` on failure, preventing unhandled exceptions from propagating to entity state update methods. `_send_request()` does the same for a failed `send_str()` (the frame never left).

**Sent vs. not sent:** `EvonWsNotConnectedError` (and the too-many-pending `EvonWsError`) mean the frame never left, so an HTTP fallback is safe. `EvonWsTimeoutError` and `EvonWsConnectionLostError` (pending requests rejected on disconnect) mean it was sent and may still execute. Non-idempotent commands — `WsControlMapping(..., idempotent=False)`: radiator `Switch`, scene `Execute`, intercom `SwitchOnFor` — are sent by `EvonApi._send_once_over_ws()` (from `call_method()` and `open_intercom_door()`): at most once, HTTP only when the frame provably never left, otherwise `EvonApiError`.

**Subscription Timeout:** For systems with many devices (50+), the `RegisterValuesChanged` request can take longer to process. Use a 30-second timeout instead of the default 10 seconds.

**Brightness Property:** Always subscribe to `ScaledBrightness` (0-100 percentage) instead of `Brightness` (raw internal value). Using the wrong property causes brightness mismatches between Home Assistant and the Evon UI.

### Testing

```bash
# Run WebSocket unit tests
pytest tests/test_ws_client.py -v
```

---

## Evon API Reference

### Connection Types

The Evon API supports two connection methods:

| Type | URL | Use Case |
|------|-----|----------|
| **Local** | `http://{local-ip}` | Direct LAN connection (faster, recommended) |
| **Remote** | `https://my.evon-smarthome.com` | Internet access via Evon relay server |

### Authentication

#### Local Authentication

```
POST http://{local-ip}/login
Headers:
  x-elocs-username: <username>
  x-elocs-password: <encoded-password>

Response Headers:
  x-elocs-token: <session-token>
```

#### Remote Authentication

Remote access uses a relay server that routes requests to your local Evon system.

```
POST https://my.evon-smarthome.com/login
Headers:
  x-elocs-username: <username>
  x-elocs-password: <encoded-password>
  x-elocs-relayid: <engine-id>
  x-elocs-sessionlogin: true
  X-Requested-With: XMLHttpRequest

Response Headers:
  x-elocs-token: <session-token>
```

**Key Differences from Local:**
- Login URL is at the remote host root (`/login`), NOT `/{engine-id}/login`
- Requires `x-elocs-relayid` header with your Engine ID
- Requires `x-elocs-sessionlogin: true` header for session-based auth
- Requires `X-Requested-With: XMLHttpRequest` header

**Engine ID:** Found in your Evon system settings. This identifies your installation on the relay server.
- Format: 4-12 alphanumeric characters (e.g., `123456`)
- Validated in both config flow and API client
- Used in the URL path for API requests: `https://my.evon-smarthome.com/{engine_id}/api/...`

**Password Encoding:**
```
x-elocs-password = Base64(SHA512(username + password))
```

```python
import hashlib, base64
encoded = base64.b64encode(
    hashlib.sha512((username + password).encode()).digest()
).decode()
```

Both integrations handle encoding automatically - just provide plain text passwords.

### API Endpoints

After authentication, API calls differ by connection type:

| Type | Base URL |
|------|----------|
| Local | `http://{local-ip}/api` |
| Remote | `https://my.evon-smarthome.com/{engine-id}/api` |

The remote relay server proxies all `/api/*` requests to your local Evon system.

### Endpoints

All requests require: `Cookie: token=<token>`

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/login` | POST | Authenticate and get token |
| `/api/instances` | GET | List all device instances |
| `/api/instances/{id}` | GET | Get device details |
| `/api/instances/{id}/{method}` | POST | Call method on device |
| `/api/instances/{id}/{property}` | PUT | Set property value |

**Weather stations.** Two shapes exist. A *local* station (`Apps.WeatherStation`) is wired to
this controller, is part of the apartment instance list and is read with a plain
`GET /api/instances/{id}`. A *proxy* station (`Weather.ProxyStation`) lives on a shared
controller — see the next paragraph. `_discover_weather_sources()` returns one dict per
station, `{"station_id", "name", "home_connect_id", "proxied"}` (`home_connect_id` is `None`
and `proxied` is `False` for a local station); the `connected` / `polling_activated` binary
sensors (`weather_proxy_only`) are created for proxy stations only.

**Reading a shared controller (weather station).** A device on a shared controller
(e.g. a proxy weather station) is not in the apartment instance list. Read it through the
apartment's Home Connect proxy (`Rest.evonHomeConnect.evonHomeConnect`) by POSTing to
`/api/instances/{home_connect_id}/Get` with body `["{path}", {}, false]`, where `{path}`
is `/instances` (to list the shared controller) or `/instances/{id}` (one instance). The
remote payload is nested at `response.data.Data.data`. `EvonApi.get_via_home_connect()`
wraps this. See AGENTS.md → "Weather Station (local and proxy)" for the full field list.
A station whose reads fail keeps its last values for up to `STALE_DATA_UNAVAILABLE_AFTER`
(600 s); after that its entities are unavailable until the next successful read.

### Device Classes

| Class Name | Type | Controllable |
|------------|------|--------------|
| `SmartCOM.Light.LightDim` | Dimmable light | Yes |
| `SmartCOM.Light.Light` | Relay output (processed as **on/off light**) | Yes |
| `SmartCOM.Light.DynamicRGBWLight` | RGBW light | Yes |
| `SmartCOM.Light.LightGroup` | Light group | Yes |
| `SmartCOM.Blind.Blind` | Blind/shutter | Yes |
| `SmartCOM.Blind.BlindGroup` | Blind group | Yes |
| `SmartCOM.Clima.ClimateControl` | Climate control | Yes |
| `Heating.ClimateControlUniversal` | Universal climate (substring match) | Yes |
| `Base.ehThermostat` | Season mode | Yes |
| `System.HomeState` | Home state | Yes |
| `Heating.BathroomRadiator` | Bathroom heater | Yes |
| `SmartCOM.Switch` | Physical wall button (Taster) — event entity, NOT a relay | No (event entity, WS-only) |
| `Energy.SmartMeter*` | Smart meter | No (sensor) |
| `System.Location.AirQuality` | Air quality | No (sensor) |
| `SmartCOM.Clima.Valve` | Climate valve | No (sensor) |
| `Apps.WeatherStation` | Weather station wired to this controller | No (sensor, poll-only via a plain instance GET) |
| `Weather.ProxyStation` | Weather station on a shared controller | No (sensor, poll-only via the Home Connect proxy) |
| `Rest.evonHomeConnect.evonHomeConnect` | Home Connect proxy to a shared controller | No (gateway; read via its `Get` method) |
| `Security.Door` | Security Door | Yes (open-door button via the linked intercom's `SwitchOnFor`) |
| `Security.Intercom.2N.Intercom2N` | 2N Intercom | Yes (`SwitchOnFor` door opener, see `EvonApi.open_intercom_door()`) |
| `Security.Intercom.2N.Intercom2NCam` | 2N Camera | Yes (image request) |
| `System.Location.Room` | Room/area | No |

### Light Methods

| Canonical Method | HTTP API Name | Parameters | Description |
|--------|--------|------------|-------------|
| `SwitchOn` | `AmznTurnOn` | - | Turn light on |
| `SwitchOff` | `AmznTurnOff` | - | Turn light off |
| `BrightnessSetScaled` | `AmznSetBrightness` | `[brightness]` (0-100, clamped) | Set brightness |

The codebase uses WS-native names (left column) as canonical names. The HTTP translation is handled automatically by `get_http_method_name()` / `CANONICAL_TO_HTTP_METHOD`.

**Important**: Read `ScaledBrightness` property for actual brightness, not `Brightness`.

### WebSocket Control Methods

The integration supports WebSocket-based control for faster response times. WS-native method names are the canonical names used throughout the codebase. When the HTTP fallback is needed, `get_http_method_name()` (Python) or `CANONICAL_TO_HTTP_METHOD` (TypeScript) translates them automatically.

**Lights (via WebSocket):**
| Canonical Method | Parameters | HTTP Fallback Name | Notes |
|-----------|------------|-----------------|-------|
| `SwitchOn` | `[]` | `AmznTurnOn` | Explicit on - PREFERRED |
| `SwitchOff` | `[]` | `AmznTurnOff` | Explicit off - PREFERRED |
| `BrightnessSetScaled` | `[brightness, transition_ms]` | `AmznSetBrightness` | transition=0 for instant |
| `SetColorTemp` (→ `SetValue ColorTemp`) | `[kelvin]` | `SetColorTemp` (HTTP fallback is attempted; not verified on hardware) | Color temperature for RGBW lights |

**RGBW Color Temperature:** DynamicRGBWLight devices support color temperature via the `ColorTemp` property (in Kelvin). The `MinColorTemperature` and `MaxColorTemperature` properties define the supported range. Home Assistant converts between Kelvin and mireds internally.

**Blinds (via WebSocket):**
| Canonical Method | Parameters | HTTP Fallback Name | Notes |
|-----------|------------|-----------------|-------|
| `Open` | `[]` | `Open` | Move up |
| `Close` | `[]` | `Close` | Move down |
| `Stop` | `[]` | `Stop` | Stop movement |
| `MoveToPosition` | `[angle, position]` | `AmznSetPercentage`/`SetAngle` | **Angle comes FIRST!** |

**Traps and wire format:** `Switch([bool])` toggles inconsistently, `AmznTurnOn`/`AmznTurnOff` and `SetValue IsOn` are acknowledged without driving the hardware, and `SetValue Position` updates the value without moving the blind — always use the `CallMethod` names in these tables. The request format (`[instanceId.method, params]`, method/property joined to the instance ID with a dot), the verified captures and the full trap list live in [docs/WEBSOCKET_API.md — Device Control via WebSocket](docs/WEBSOCKET_API.md#device-control-via-websocket).

**Climate (via WebSocket):**
| WS Method/Property | Parameters | HTTP Equivalent | Notes |
|--------------------|------------|-----------------|-------|
| `CallMethod WriteCurrentSetTemperature` | `[value]` | `WriteCurrentSetTemperature` | ✅ Verified working (NOT SetValue!) |
| `CallMethod WriteDayMode` | `[]` | `WriteDayMode` | ✅ Comfort preset |
| `CallMethod WriteNightMode` | `[]` | `WriteNightMode` | ✅ Eco preset |
| `CallMethod WriteFreezeMode` | `[]` | `WriteFreezeMode` | ✅ Away preset |

**Alternative Climate Control Methods (from Evon webapp):**
- `SetValue ModeSaved = 2/3/4` (heating) or `5/6/7` (cooling) for presets
- `CallMethod IncreaseSetTemperature([])` / `DecreaseSetTemperature([])` for ±0.5°C
- `CallMethod Base.ehThermostat.AllDayMode/AllNightMode/AllFreezeMode([])` for global preset changes

**Relay Outputs:** Relay modules (`SmartCOM.Light.Light`) are exposed as on/off light entities and use `SwitchOn`/`SwitchOff` via WebSocket CallMethod, same as dimmable lights. HTTP fallback translates these to `AmznTurnOn`/`AmznTurnOff`. Note: physical wall buttons (`SmartCOM.Switch`) are event-only entities and have no control mappings.

**Fallback:** When WebSocket control fails or is unavailable, the integration automatically falls back to HTTP API.

### Blind Methods

| Canonical Method | HTTP API Name | Parameters | Description |
|--------|--------|------------|-------------|
| `Open` | `Open` | - | Move blind up |
| `Close` | `Close` | - | Move blind down |
| `Stop` | `Stop` | - | Stop movement |
| `SetPosition` | `AmznSetPercentage` | `[position]` (0-100) | Set position |
| `SetAngle` | `SetAngle` | `[angle]` (0-100) | Set tilt angle |

**Critical**: `MoveUp` and `MoveDown` do NOT exist - use `Open` and `Close`.

**Position convention**: Evon uses 0=open, 100=closed. Home Assistant uses the opposite (0=closed, 100=open).

**Tilt/Angle convention**: Same inversion applies. Evon uses 0=open (horizontal), 100=closed (blocking). Home Assistant uses 0=closed, 100=open.

### Climate Methods

| Method | Parameters | Description |
|--------|------------|-------------|
| `WriteDayMode` | - | Set comfort preset |
| `WriteNightMode` | - | Set eco preset |
| `WriteFreezeMode` | - | Set away/protection preset |
| `WriteCurrentSetTemperature` | `[temp]` | Set target temperature |

### Climate Properties

| Property | Description |
|----------|-------------|
| `ActualTemperature` | Current room temperature |
| `SetTemperature` | Target temperature |
| `SetValueComfortHeating` | Comfort mode temperature |
| `SetValueEnergySavingHeating` | Eco mode temperature |
| `SetValueFreezeProtection` | Protection temperature |
| `ModeSaved` | Current preset (values differ by season) |
| `CoolingMode` | Whether in cooling mode |
| `IsOn` | Whether actively heating/cooling |

**ModeSaved values by Season Mode:**

| Preset | Heating | Cooling |
|--------|---------|---------|
| away | 2 | 5 |
| eco | 3 | 6 |
| comfort | 4 | 7 |

### Season Mode

Controls global heating/cooling for the entire house.

**Read:**
```
GET /api/instances/Base.ehThermostat
→ IsCool: false = heating, true = cooling
```

**Set:**
```
PUT /api/instances/Base.ehThermostat/IsCool
Content-Type: application/json
Body: {"value": false}  // HEATING
Body: {"value": true}   // COOLING
```

### Home State Methods

| Method | Parameters | Description |
|--------|------------|-------------|
| `Activate` | - | Activate this home state |

**Properties**: `Active` (bool), `Name` (string)

**State IDs**: `HomeStateAtHome`, `HomeStateNight`, `HomeStateWork`, `HomeStateHoliday`

### Bathroom Radiator

| Method | Parameters | Description |
|--------|------------|-------------|
| `SwitchOneTime` | - | Turn on for the configured duration (`EnableForMins`); used by `turn_on_bathroom_radiator` in `api.py`. Idempotent — calling while on restarts the timer |
| `Switch` | - | Toggle on/off. Used for **off** (`turn_off_bathroom_radiator`) only after a state check, because `SwitchOff` is acknowledged but has no effect on radiators |

**Properties**: `Output` (state), `NextSwitchPoint` (minutes remaining), `EnableForMins` (duration)

### Scene Methods

| Method | Parameters | Description |
|--------|------------|-------------|
| `Execute` | - | Execute the scene |

**Properties**: `Name` (string), `CanExecute` (bool)

**Class**: `System.SceneApp`

### Camera Methods (2N Intercom)

| Method | Parameters | Description |
|--------|------------|-------------|
| `SetValue ImageRequest` | `true` | Request new image capture |

**Properties**: `Image` (string - path to JPEG on Evon server)

**Class**: `Security.Intercom.2N.Intercom2NCam`

**2N Camera Capabilities:**
- Frame rate: 1-10 fps for streaming mode
- Resolutions: 160×120, 176×144, 320×240, 352×272, 352×288, 640×480, 1280×960
- Historical buffer: 30 seconds (`time` parameter: -30 to 0)
- Image format: JPEG

**Image Fetch:** After requesting an image via WebSocket (`ImageRequest=True`), the camera waits for the `Image` property to update via a `ValuesChanged` event (up to `CAMERA_IMAGE_UPDATE_TIMEOUT` seconds), then fetches the JPEG via HTTP with token authentication. This event-driven approach replaces the previous blind sleep and ensures the image is ready before fetching.

**Recordings:** `camera_recorder.py` writes MP4s to `hass.config.media_dirs["local"]/evon_recordings` (`/media/evon_recordings` on HAOS/Docker, `<config>/media/evon_recordings` on venv installs), resolved by `recordings.py` — `recordings_dir()`, `legacy_recordings_dir()` and `prepare_recordings_dir()`, which creates the folder and moves files once from the pre-1.23.0 `<config>/media/evon_recordings` location (blocking; run in an executor at setup). Files are served by the authenticated `EvonRecordingsView` (`recordings_view.py`, `/evon/recordings/{filename}`) — only recorder-named files (`[\w-]+_YYYYMMDD_HHMMSS.mp4`), as `video/mp4` with `X-Content-Type-Options: nosniff`, path checks in the executor — and browsable via `media_source`. A recording refuses to start without PyAV/Pillow or with less than 1 GiB free; the recorder claims `RecordingState.STARTING` before its first await, so overlapping starts produce one recording and a stop during the start cancels it. The capture loop is a `hass.async_create_background_task`; the encode runs in a tracked task of its own (`hass.async_create_task`, which HA does not cancel before the STOP event — `_finalize_task`, awaited through `asyncio.shield`), so cancelling the capture loop during an auto-stop cannot abort it half-way. On `EVENT_HOMEASSISTANT_STOP` (HA cancels background tasks just before firing it, and never unloads entries at shutdown) `_async_register_hass_stop()` first calls `_async_save_active_recordings()`, which runs `EvonCameraRecorder.async_shutdown()` for every non-idle recorder (STARTING → the start gives up; RECORDING → stop and encode the buffered frames; PROCESSING → wait for the running encode) under `RECORDING_SHUTDOWN_TIMEOUT` (20 s, then a warning and shutdown continues), then stops the coordinator and the WebSocket. The camera does not offer `CameraEntityFeature.ON_OFF` (a snapshot camera has nothing to switch). The Lovelace card is served at `/evon/evon-camera-recording-card.js` and must be added as a dashboard resource manually (only the static path is registered).

### Smart Meter Properties

| Property | Unit | Description |
|----------|------|-------------|
| `PowerActual` | W | Current power consumption (HTTP API); via WebSocket, computed from `P1 + P2 + P3` |
| `P1`, `P2`, `P3` | W | Active power per phase (WebSocket only, summed for total power) |
| `Energy` | kWh | Total energy consumption (missing → `None`/unknown, never 0) |
| `Energy24h` | kWh | Rolling 24-hour energy (can decrease) |
| `EnergyDataDay` | kWh | Today's consumption data |
| `EnergyDataMonth` | kWh[] | Array of daily values (rolling 31-day window, last = yesterday) |
| `EnergyDataYear` | kWh[] | Array of monthly values (rolling 12-month window, last = previous month) |
| `UL1N` | V | Voltage phase L1 |
| `UL2N` | V | Voltage phase L2 |
| `UL3N` | V | Voltage phase L3 |
| `IL1` | A | Current phase L1 |
| `IL2` | A | Current phase L2 |
| `IL3` | A | Current phase L3 |
| `Frequency` | Hz | Grid frequency |
| `FeedIn` | W | Power fed to grid (HTTP API only; no WS subscription or sensor entity) |
| `FeedInEnergy` | kWh | Total energy fed to grid (missing → `None`/unknown, never 0) |

**Note**: For HA Energy Dashboard, use `Energy` (total_increasing), not `Energy24h` which is a rolling window.

### Calculated Energy Sensors

**Energy Today** and **Energy This Month** are computed in `coordinator/__init__.py` (`_calculate_energy_today_and_month()`) on every refresh: today from HA long-term statistics of `sensor.*_energy_total` (one batched `statistics_during_period()` call, run on the **recorder's** executor via `get_recorder_instance(hass).async_add_executor_job`), this month from Evon's `EnergyDataMonth` plus today. Stored as `energy_today_calculated` / `energy_this_month_calculated` in the meter data (sensors report 0.0 until first calculated); details in [docs/ENERGY_STATISTICS.md](docs/ENERGY_STATISTICS.md).

### Air Quality Properties

| Property | Unit | Description |
|----------|------|-------------|
| `CO2Value` | ppm | CO2 concentration (-999 if no sensor) |
| `Humidity` | % | Relative humidity |
| `HealthIndex` | - | Overall air quality index |
| `CO2Index` | - | CO2 quality index |
| `HumidityIndex` | - | Humidity quality index |

**Note:** Air quality devices (`System.Location.AirQuality`) may exist without physical sensors connected. A `CO2Value` of `-999` indicates no CO2 sensor is installed. The integration only creates sensors when valid data is available.

---

## Known Limitations

### Physical Buttons (`SmartCOM.Switch`)

Physical wall buttons (Taster) are exposed as **event entities** via WebSocket. They fire `ValuesChanged` events with `IsOn = True` on press and `IsOn = False` on release.

**Press type detection** is implemented in the standalone `ButtonPressDetector` class (`coordinator/button_press.py`):
- **Single press**: quick press/release, no second press within the configurable double-click delay (default 0.8s)
- **Double press**: two presses within the double-click delay window
- **Long press**: hold ≥1.5s (fires immediately on release; a hold of exactly the threshold counts as long)

The double-click delay is user-configurable via integration options (0.2–1.4s). Lower values make single-press detection faster but increase the risk of missing double-presses.

**Important notes:**
- Buttons are **WebSocket-only** — no HTTP polling fallback (polling is ineffective for momentary presses)
- The processor creates entities from the `/instances` list but ongoing state comes exclusively from WebSocket
- Button presses fire `evon_button_press` bus events and update event entities
- Device triggers are available for automation (single/double/long press per button)
- The `ButtonPressDetector` is a standalone class with no HA dependencies, making it directly testable
- The Evon controller sends **4 different WS patterns** for double-press (all handled):
  - `True, True, False` — second True without intervening False (coalesced release)
  - `True, False, False` — second False without intervening True (coalesced press)
  - `True, False, True, False` — standard 4-event pattern (rare)
  - `False, True, False` — controller swallows first True, delivers only first release + second press-release
- Every press-down cancels the pending single/double timer (it is re-armed on the release), so a second click held past the window is still one double press; a repeated release within the window after a long press is ignored (no phantom single press); a click before a long hold is reported before the long press; a lost release is recovered by a 10 s fallback (`STALE_PRESS_TIMEOUT`)
- An unfinished first press has no timer. A new press at least 10 s later replaces it. An uninterrupted hold can still end in a long press after 10 s.
- The button press handler processes **every** live WS event to catch coalesced patterns. A released subscription snapshot clears an unfinished first press without firing a click.

See `docs/WEBSOCKET_API.md` for detailed WebSocket subscription data and timing measurements.

### Security Doors & Intercoms

Like lights and physical buttons, **security doors and intercoms also expose real-time events** via WebSocket:

| Device | Instance Example | Key Properties |
|--------|------------------|----------------|
| Entry Door | `Door7586` | `IsOpen`, `DoorIsOpen`, `CallInProgress` |
| 2N Intercom | `Intercom2N1000` | `DoorBellTriggered`, `DoorOpenTriggered`, `IsDoorOpen` |
| Doorbell Button | `Intercom2N1000.DoorSwitch` | `IsOn` (pressed state) |

These can be monitored in real-time using `RegisterValuesChanged`. See `ws-security-door.mjs` for a test implementation and `docs/WEBSOCKET_API.md` for full property documentation.

**Integration Features (v1.14.0+):**
- **Security Door Sensors**: Binary sensors for door open/closed state and call in progress
- **Intercom Sensors**: Binary sensors for door state and connection status
- **Doorbell Events**: Home Assistant event `evon_doorbell` fired on doorbell press (False→True transition only)
  - Event data: `device_id`, `name`
  - Use in automations to trigger notifications, announcements, or camera snapshots
  - Deduplication: only fires on state transition (not on repeated True values from WebSocket)
- **Physical Button Events** *(v1.19.0)*: Event entities for wall buttons (Taster) with press type detection
  - Event data: `device_id`, `name`, `press_type` (single_press, double_press, long_press)
  - Bus event `evon_button_press` for automations
  - Device triggers available for each press type per button
  - WebSocket-only (requires real-time updates enabled)

---

## Code Quality

### Linting

```bash
# Python
ruff check custom_components/evon/ tests/
ruff format custom_components/evon/ tests/

# TypeScript
npm run lint
npm run lint:fix
```

### Pre-commit Check

```bash
ruff check custom_components/evon/ tests/ && ruff format --check custom_components/evon/ tests/ && npm run lint
```

### CI Pipelines

| Workflow | File | Trigger | What it does |
|----------|------|---------|-------------|
| **CI** | `ci.yml` | Push to `main`, PRs, `v*` tags | Read-only `GITHUB_TOKEN`, actions pinned by commit SHA, ruff/pip-audit from `requirements-lint.txt`. Lint (ruff, eslint; mypy advisory-only via `continue-on-error`), build TS + MCP tests + `npm audit` on Node.js 24 and 26 (`check-latest`), run tests (Python 3.14 on Ubuntu + macOS), MCP tests (`npm run test:mcp`), pip-audit security scanning (advisory-only), npm audit security scanning, HACS validation, hassfest validation (also on `v*` tags), Codecov upload (`--cov-fail-under=76`) |
| **CodeQL** | `codeql.yml` | Push, PR, weekly | Security scanning for Python and JavaScript/TypeScript vulnerabilities (jobs get `security-events: write`, everything else read-only) |
| **Renovate** | `renovate.json` | Every weekend (Europe/Vienna) | Dependency update PRs grouped by ecosystem, 3-day `minimumReleaseAge`, patch automerge, GitHub Actions digest-pinned; holds: TypeScript majors (until typescript-eslint supports TS 7), `@types/node <25`, Node majors in the CI matrix, the CI `python` github-actions dep; Dependency Dashboard is issue #21 |

---

## Development Guidelines

### Adding New Device Types

1. Add device class constant to `const.py`
2. Create a processor in `coordinator/processors/` (e.g., `new_device.py`)
3. Export processor from `coordinator/processors/__init__.py`
4. Call processor in `coordinator/__init__.py` `_async_update_data()`
   - Map the class in `ws_mappings.CLASS_TO_TYPE` (or `get_entity_type()`): the poll fetches details only for named instances of mapped classes (`select_instances_for_detail_fetch`), so an unmapped class gets no data even without WebSocket support
5. Create platform file or extend existing one — set `_entity_type` class attribute on the entity class (data is accessed via `self._get_data()` which calls `coordinator.get_entity_data()`)
6. Use `EntityData` descriptors for simple properties (see "Entity Data Descriptor" below)
7. Register platform in `__init__.py` PLATFORMS list
8. Add API methods to `api.py` if needed
9. Add tests in `tests/test_new_device.py`

### Entity Best Practices

- Set `_entity_type` class attribute to the entity type constant (e.g., `ENTITY_TYPE_LIGHTS`)
- Use `self._get_data()` to access coordinator data (replaces direct `coordinator.get_entity_data()` calls)
- Use `EntityData` descriptors for simple read-only properties (see below)
- Use `EntityDescription` for configuration
- Set appropriate `entity_category`
- Rely on `EvonEntity.available`: it is False while the coordinator failed **or** (for an entity with `_entity_type`) the coordinator reports no data for this instance; override it only for entities with their own availability rule (e.g. the image snapshots)
- Use `HomeAssistantError` for service call errors
- Include `evon_id` in extra state attributes
- Implement optimistic updates for responsive UI

### Entity Data Descriptor

The `EntityData` descriptor in `base_entity.py` eliminates boilerplate `@property` methods that simply read a key from coordinator data. Use it for simple properties:

```python
from .base_entity import EntityData, EvonEntity
from .const import ENTITY_TYPE_VALVES

class EvonValveSensor(EvonEntity, BinarySensorEntity):
    _entity_type = ENTITY_TYPE_VALVES

    # Simple descriptor — replaces a 5-line @property method
    is_on = EntityData("is_open", default=False)

    # With transform
    current_humidity = EntityData("humidity", transform=lambda v: int(v))
```

When `_get_data()` returns `None` (entity not found), the descriptor returns `None` (unknown) — and the entity is unavailable anyway, so HA does not read the state. When data exists but the key is missing, it returns `default`. For properties with complex logic (optimistic state, computed values), use regular `@property` methods with `self._get_data()`.

### Optimistic Updates Pattern

```python
# In __init__
self._optimistic_is_on: bool | None = None

# In property
@property
def is_on(self) -> bool:
    self._clear_optimistic_state_if_expired()
    if self._optimistic_is_on is not None:
        return self._optimistic_is_on
    data = self._get_data()
    if data:
        return data.get("is_on", False)
    return False

# In action
async def async_turn_on(self, **kwargs):
    self._optimistic_is_on = True
    self._set_optimistic_timestamp()
    self.async_write_ha_state()
    try:
        await self._api.turn_on_switch(self._instance_id)
    except EvonApiError:
        # Drops ALL optimistic fields + the timestamp and writes the device state
        # (clearing only this field would orphan an earlier unconfirmed one).
        self._rollback_optimistic_state()
        raise
    # v1.22+: arm a 5s fallback HTTP recheck; any WS event for this entity cancels it.
    self._schedule_post_command_recheck()

# In coordinator update
def _handle_coordinator_update(self):
    self._cancel_post_command_recheck_if_data_changed()
    # Comparison-clear runs BEFORE the quiesce early-return so a confirming
    # WS event lifts the entity out of quiesce promptly.
    if self._optimistic_is_on is not None:
        data = self._get_data()
        if data:
            actual_is_on = data.get("is_on", False)
            if actual_is_on == self._optimistic_is_on:
                self._optimistic_is_on = None
                self._optimistic_state_set_at = None
    # Suppress async_write_ha_state during the 5s quiesce window to prevent
    # attribute flicker from intermediate WS values.
    if (
        self._optimistic_state_set_at is not None
        and time.monotonic() - self._optimistic_state_set_at < POST_COMMAND_QUIESCE_PERIOD
    ):
        return
    super()._handle_coordinator_update()

# On entity removal — cancel any pending recheck timer
async def async_will_remove_from_hass(self):
    self._cleanup_post_command_recheck()
    await super().async_will_remove_from_hass()
```

### Light Animation Timing

Evon dimmable lights use hardware-level animations for smooth transitions. This affects how the integration handles state updates:

**Fade Animation Characteristics:**
- **Fade-out duration**: ~2.2-2.3 seconds (fixed ramp rate, independent of starting brightness)
- **Fade-in duration**: Similar timing, ramping from 0% to target
- **Update frequency**: WebSocket sends brightness updates every ~200ms during animation
- **Brightness steps**: 1-3% per update

**Problem:** During fade animations, WebSocket sends intermediate brightness values (e.g., 87% → 80% → 60% → 40% → 20% → 0% during fade-out). If these intermediate values reach the UI via `async_write_ha_state()`, users see:
- Jerky brightness slider animation during turn-on
- Light appearing "on" momentarily after turn-off command
- Incorrect brightness level when rapidly toggling

**Solution (v1.22+):** The `POST_COMMAND_QUIESCE_PERIOD` constant (5 seconds) defines a window after control actions with two distinct effects:

1. **Comparison-clear runs on every update** — even during the quiesce window. If the incoming WS data matches optimistic, optimistic is cleared and the entity exits quiesce immediately. If it doesn't match (intermediate fade frame), optimistic is preserved.
2. **`async_write_ha_state()` is suppressed during quiesce** — only if optimistic state remains active. This prevents `extra_state_attributes` from re-rendering the intermediate `brightness` value mid-fade.

```python
# const.py
POST_COMMAND_QUIESCE_PERIOD = 5.0  # Covers fade (~2.3s) + safety margin

# light.py
def _handle_coordinator_update(self) -> None:
    self._cancel_post_command_recheck_if_data_changed()

    # Comparison-clear ALWAYS runs (so matching WS clears optimistic ASAP)
    data = self._get_data()
    if data:
        # ... compare actual vs optimistic, clear if they match ...
        if all_cleared:
            self._optimistic_state_set_at = None

    # Suppress async_write_ha_state during quiesce to prevent attribute flicker
    if (
        self._optimistic_state_set_at is not None
        and time.monotonic() - self._optimistic_state_set_at < POST_COMMAND_QUIESCE_PERIOD
    ):
        return
    super()._handle_coordinator_update()
```

**Additional Safeguards:**
- `_last_brightness`: Remembers last known brightness for optimistic turn-on display. Only saved when no optimistic state is active (prevents corruption from animation values).
- `OPTIMISTIC_STATE_TIMEOUT` (30s): Final backstop — clears stale optimistic state if no event ever confirms or contradicts it (e.g., Evon went unreachable mid-fade).
- **Scheduled HTTP recheck**: Each command also arms a 5s recheck timer (`_schedule_post_command_recheck`). Any WS event for the entity cancels it; if none arrives, the timer fires `async_request_refresh()` as a self-healing fallback. See `base_entity.py` for the helpers.

### Config Entry Lifecycle

- **Login errors** (`EvonApi.login()`): a 429/5xx reply and a login timeout raise `EvonConnectionError` (retry later, `ConfigEntryNotReady` / failed poll), never `EvonAuthError` (reauth). Of several requests rejected with the same token only the first logs in again. The config, reauth and reconfigure flows show `rate_limited` for an `EvonRateLimitError`, not `invalid_auth`.
- **Late setup failure**: everything after the first refresh runs in `_async_finish_setup()`; on an exception `_async_rollback_setup()` unloads the platforms, stops the coordinator and WebSocket, closes the API, removes the `hass.data` entry and unregisters the services when no entry is left.
- **Reconfigure / reauth** reload the entry exactly once (`entry.update_listeners` is read before `async_update_entry()`).
- **Host normalisation** (`normalize_host()`): lower-case scheme and host, only `http`/`https`, no path, default port dropped. Duplicate detection also compares existing local entries' canonical host; stored `unique_id`s are never rewritten.
- **Orphaned devices** can be deleted from the UI (`async_remove_config_entry_device`) while the entry is loaded, if none of the device's identifiers is reported by the coordinator, it is not the hub and none of its entities has a live state.
- **Admin-only services**: `refresh` and `reconnect_websocket` are registered with `homeassistant.helpers.service.async_register_admin_service` (a non-admin user gets `Unauthorized`; calls without a user, i.e. automations and scripts, still run). Its default schema accepts no fields, matching `services.yaml`. Unregistering uses the same `hass.services.async_remove()` as every other service.
- **Services** `set_home_state` / `set_season_mode` validate their input with `vol` schemas. The bulk services (`_bulk_api_call`, `_bulk_entity_call`), `set_home_state` and `set_season_mode` count their API calls in a `_ServiceOutcome`: each failure is logged as a warning, and when **every** attempted call failed (across all entries and devices) the service raises `HomeAssistantError` after the loop. Partial failure succeeds; a service that attempted nothing (no entries, no devices) succeeds. In `all_lights_off` a failed `SwitchAllOff` group command counts as a failed call, so it raises unless a per-light fallback call succeeds. `start_recording` / `stop_recording` raise `ServiceValidationError` for an entity that is not an Evon camera (`_get_camera_entity_or_raise()`). Service handlers skip the forced full poll while the WebSocket is connected (`_async_refresh_unless_ws()`), except `set_season_mode` (the season flag is not pushed).
- **Device triggers** validate the event config with `event_trigger.TRIGGER_SCHEMA` before `async_attach_trigger` (unvalidated, they never fired).
- **Recorder**: `EvonEntity._unrecorded_attributes` holds `websocket_connected`; subclasses extend it with `|` (HA does not merge it across subclasses).

---

## Repairs Integration

| Repair | Trigger | Severity | Auto-clear |
|--------|---------|----------|------------|
| Connection failed | 3 consecutive failures | Error | Yes (on reconnect) |
| WebSocket disconnected | WS connection lost | Warning | Yes (on reconnect) |
| Stale entities | Orphaned entities removed | Warning | Dismissible |
| Relay migrated to light | Relay switch→light migration | Warning | Dismissible |
| Re-authentication required | `ConfigEntryAuthFailed` raised | N/A | Yes (on successful reauth) |

**Cached data while the controller is unreachable.** A failed poll returns the last
successful data, so entities stay available through short outages. Once there has been no
fresh data for `STALE_DATA_UNAVAILABLE_AFTER` (600 s) — fresh meaning a successful poll, or
the WebSocket being connected, whose pushes keep the data current — the poll raises
`UpdateFailed` and every entity turns unavailable until the next successful poll. The
first poll without any cached data fails as before (`ConfigEntryNotReady` at setup).

Key files: `const.py` (constants), `coordinator/__init__.py` (connection tracking, auth errors), `__init__.py` (entity/migration repairs, cleanup on removal), `repairs.py` (fix flows via `async_create_fix_flow` — HA discovers them only in this module), `config_flow.py` (reauth flow)

---

## Logging Guidelines

- Use `error` when the operation failed and user intervention or data loss is likely.
- Use `warning` for recoverable issues where the system will retry or fallback.
- Use `debug` for transient retries, protocol details, and high-volume state updates.
- Log exceptions with `exc_info=True` to preserve stack traces.

## WebSocket Error Handling Policy

The WebSocket loop favors availability over strict failure handling. It catches expected network
errors (timeouts, disconnects, client errors) and retries with backoff. Only `CancelledError`
terminates the loop. Keep a broad catch as a last-resort safety net, but prefer explicit exception
types for diagnostics.

---

## Testing

### Manual API Testing

```bash
# Login and get token
curl -X POST http://EVON_HOST/login \
  -H "x-elocs-username: USERNAME" \
  -H "x-elocs-password: BASE64_SHA512_HASH"

# List devices
curl http://EVON_HOST/api/instances \
  -H "Cookie: token=TOKEN"
```

### WebSocket Testing

```bash
# Monitor a security door / 2N intercom / doorbell input in real time
node ws-security-door.mjs [doorId] [intercomId]
```

`ws-security-door.mjs` needs `EVON_HOST`, `EVON_USERNAME` and `EVON_PASSWORD` in `.env` (plain or pre-encoded like the MCP server; `EVON_PASSWORD_ENCODED=true|false` overrides the auto-detection) or `EVON_TOKEN`. Without arguments it watches the reference system's `Door7586`, `Intercom2N1000` and `Intercom2N1000.DoorSwitch`; pass your own instance IDs.

`ws-switch-listener.mjs` is a **historical** experiment (pre-February 2026): it needs `EVON_TOKEN` (browser: Developer Tools → Application → Cookies → `token`) and its `switches` mode subscribes to `Base.bSwitchUniversal`, not to `SmartCOM.Switch` (the wall buttons the integration uses, which do fire `IsOn` events).

### Unit Tests

**Python 3.14 is required.** The tests run on `pytest-homeassistant`, Home Assistant
core's own test package (it replaced `pytest-homeassistant-custom-component`, which
stopped at HA 2026.10 and is officially broken since November 2026). Each release pins
the exact Home Assistant version it matches (`pytest-homeassistant==2026.11.1` →
`homeassistant==2026.11.1`) and needs Python >= 3.14.2; on an older interpreter the
install fails with `No matching distribution found for pytest-homeassistant` — that is
the version floor doing its job, not a broken requirements file.

Test-setup rules that come from the package (all in `pytest.ini` / `tests/conftest.py`):
- `addopts = -p no:respx` — HA >= 2026.11 aliases `httpx` to `httpx2` on import and fails
  if `httpx` was imported first, which respx's pytest plugin does.
- `hass` defaults to the shared, uncopied `tests/testing_config` and `media_dirs["local"]`
  is hard-coded to `tests/testing_config/media`. `conftest.py` overrides
  `hass_config_dir` with a fresh temp dir and points `media_dirs` into it, so the
  recordings folder the integration creates at setup never lands in the repo.
- Network sockets are blocked (`pytest-socket`): an entry set up in a test needs
  `http_only: True` in its options (or a patched `EvonWsClient`), otherwise the WebSocket
  client tries to connect and the run logs `A test tried to use socket.socket`.

```bash
python3.14 -m venv .venv
source .venv/bin/activate
pip install -r requirements-test.txt
pytest -v
```

Tests are in `tests/`. With `requirements-test.txt` installed nothing is skipped — CI runs the full suite.
The `requires_ha_test_framework` markers only skip HA-dependent tests in ad-hoc runs without Home
Assistant installed.

### MCP Server Tests

```bash
npm run build
npm run test:mcp
```

These tests run against the compiled `dist/` output and mock network calls.

### Test Coverage

```bash
pytest --cov=custom_components/evon --cov-report=term-missing
```

Test files:
- `test_api.py` - API client tests
- `test_ws_client.py` - WebSocket client tests (includes metrics tests)
- `test_ws_mappings.py` - WebSocket property mapping tests
- `test_config_flow.py` / `test_config_flow_unit.py` - Configuration flow tests
- `test_coordinator.py` - Coordinator and getter method tests
- `test_diagnostics.py` - Diagnostics export tests
- `test_light.py`, `test_cover.py`, `test_climate.py` - Platform tests
- `test_sensor.py`, `test_switch.py`, `test_select.py` - Entity tests
- `test_binary_sensor.py`, `test_button.py` - Additional entity tests
- `test_event.py` - Doorbell event entity tests
- `test_button_events.py` - Physical button event entity and press detection tests
- `test_camera.py`, `test_image.py` - Camera and image platform tests
- `test_camera_recorder.py` - Camera recording tests (lifecycle, encoding, duration, PIL context manager)
- `test_base_entity.py` - Base entity and optimistic state tests (`requires_ha_test_framework`)
- `test_constants.py` - Constants validation tests
- `test_device_trigger.py` - Device trigger tests (including safe dict access)
- `test_processors.py` - Data processor tests (all processors, cooling mode temp ranges, edge cases)
- `test_services.py` - Service handler tests
- `test_statistics.py` - Energy statistics import tests (daily, monthly, rate limiting, StatisticMeanType compat)
- `test_instance_id_extraction.py` - Instance ID extraction from unique_id tests
- `test_ws_control.py` - WebSocket control mappings tests (method translation, HTTP fallback)
- `test_diagnostics_unit.py` - Diagnostics unit tests (no HA dependency)
- `test_cover_unit.py` - Cover entity unit tests (no HA dependency)
- `test_binary_sensor_unit.py` - Binary sensor unit tests (no HA dependency)
- `test_brightness_edges.py` - Brightness edge case tests
- `test_bulk_service_failures.py` - Bulk service failure handling tests
- `test_camera_mp4.py` - Camera MP4 recording tests
- `test_concurrent_updates.py` - Concurrent WS + HTTP update tests
- `test_coordinator_energy.py` - Energy statistics coordinator tests
- `test_coordinator_ws_cow.py` - WS copy-on-write coordinator tests
- `test_energy_rollover.py` - Energy meter rollover tests
- `test_optimistic_state.py` - Optimistic state update tests
- `test_options_flow.py` - Options flow integration tests
- `test_options_flow_handler.py` - Options flow handler unit tests
- `test_reconnect_delay.py` - WebSocket reconnect delay tests
- `test_recording_services.py` - Recording service tests
- `test_recordings_paths.py` - Recordings folder resolution and legacy migration tests (`recordings.py`, no HA dependency)
- `test_recordings_view.py` - Authenticated recordings HTTP view tests
- `test_repairs.py` - Repair fix flow tests (pins that HA discovers fix flows from `repairs.py`)
- `test_select_unit.py` - Select entity unit tests (no HA dependency)
- `test_sensor_unit.py` - Sensor entity unit tests (no HA dependency)
- `test_service_invalid_params.py` - Service invalid parameter tests
- `test_stale_entities.py` - Stale entity cleanup tests
- `test_ws_reconnect.py` - WebSocket reconnect tests
- `test_weather.py` - Weather station (local `Apps.WeatherStation` discovery/poll, proxy read, discovery/back-off, processor, entities, stations added after setup)
- `test_poll_prefetch.py` - Safety-net poll: detail prefetch selection, WS-mapped keys, poll-correction diagnostics
- `test_translations.py` - Translation consistency tests (all 10 languages in lock-step with `en.json`, same `{placeholder}` names in every string; source checks that entity names use `translation_key` and every raised `translation_key` exists in `exceptions` with matching placeholders; no HA dependency)
- `tests-mcp/` - MCP server tests (`api-client`, `api-relogin`, `helpers`, `index`, `registry`, `stdio`, `tools`, `ws-client` `.test.js`; `helpers.test.js` covers instance-ID validation and the device-class check of the control tools; `api-relogin.test.js` drives the re-login after `302 → /login` / 401 against a real loopback HTTP server; `tools.test.js` runs every tool and resource handler against a stubbed Evon HTTP API, incl. the `call_method` allow-list and the TS/Python method-map parity); `stdio.test.js` pins the dotenv-quiet fix (no `injecting env` line on stdout). `card.test.js` tests the Lovelace card JS in a `node:vm` context with DOM stand-ins

Run `pytest tests/ --collect-only -q | tail -1` to see the current test count (1980 Python + 92 Node tests at the 1.25.0 release, 2026-12-06); CI enforces `--cov-fail-under=76`.

Coverage reports are uploaded to [Codecov](https://codecov.io/gh/milanorszagh/evon-smart-home-homeassistant-integration) on every CI run.

---

## Deploy Workflow

### Setup

1. Copy `.env.example` to `.env` with your HA IP
2. Configure SSH on Home Assistant (Terminal & SSH add-on)
3. Add your public key to authorized_keys — the scripts use the key named by `HA_SSH_KEY` in `.env` (default `~/.ssh/claude_code`)

### Commands

| Command | Description |
|---------|-------------|
| `./scripts/ha-deploy.sh` | Deploy integration to HA |
| `./scripts/ha-deploy.sh restart` | Deploy and restart HA |
| `./scripts/ha-logs.sh` | Fetch evon-related logs |

---

## Version Compatibility

- Home Assistant: 2026.11.0+ (pinned by `hacs.json`; hassfest does not allow the
  key in `manifest.json`). 2026.11 is the first release with the climate
  `native_*` temperature properties (`native_current_temperature`,
  `native_target_temperature`, `_attr_native_temperature_unit`), repair issues
  tied to a config entry (`config_entry_id=`) and
  `async_unload_platforms_or_raise`.
- Python: 3.14+ (HA 2026.x requires >=3.14.2). The floor on `pytest-homeassistant`
  (`>=2026.11.0`, the integration's minimum HA from `hacs.json`) makes an older
  interpreter fail the install outright rather than silently resolving to an ancient
  HA release — which is what the old `pytest-homeassistant-custom-component` once did,
  leaving the suite testing HA 2025.1.4. Do not lower that floor, and raise it together
  with the minimum HA version.
- Node.js (MCP): 24.22.1+ (`engines`, the October 2026 security release). CI runs the
  TypeScript job on Node.js 24 (the floor) and 26 (current LTS) with `check-latest: true`,
  so every run gets the newest patch rather than whatever the runner image cached.
  `@types/node` stays on the floor's major so the type-checker cannot green-light APIs the
  oldest supported runtime does not have

---

## Dependency Management

Dependencies are kept up to date via [Renovate](https://docs.renovatebot.com/). Configuration is in `renovate.json`:

- **Schedule**: `every weekend` (Europe/Vienna timezone)
- **Grouping**: npm deps, npm devDeps, pip deps, and GitHub Actions are grouped into separate PRs
- **Automerge**: Patch-level updates automerge when CI passes
- **Labels**: All dependency PRs get the `dependencies` label
- **Holds**: TypeScript major updates are disabled until typescript-eslint supports TS 7 (minors/patches still flow); `@types/node` is held `<25` to match the Node 24 runtime floor; Node majors in the CI matrix are disabled — change them by hand together with `engines`; the CI `python` github-actions dependency is disabled — bump it by hand together with the HA floor
- **Dashboard**: Renovate's Dependency Dashboard is issue #21

---

## Contributing

1. Fork the repository
2. Create feature branch
3. Follow existing code patterns
4. Run linting before committing
5. Test on actual Evon hardware if possible
6. Update documentation for API changes
7. Submit pull request

## License

MIT License - see LICENSE file
