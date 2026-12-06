/**
 * Constants for Evon Smart Home MCP Server
 */

// HTTP API device classes (used by api-client.ts)
export const DEVICE_CLASSES = {
  // LIGHT_DIM covers dimmable lights only (SmartCOM.Light.LightDim).
  // Relay lights (SmartCOM.Light.Light), RGBW (SmartCOM.Light.DynamicRGBWLight),
  // and light groups (SmartCOM.Light.LightGroup) are handled by filterLightDevices().
  LIGHT_DIM: "SmartCOM.Light.LightDim",
  LIGHT_RELAY: "SmartCOM.Light.Light",
  LIGHT_RGBW: "SmartCOM.Light.DynamicRGBWLight",
  LIGHT_GROUP: "SmartCOM.Light.LightGroup",
  // Group object whose SwitchAllOff/SwitchAllOn the web app's "all lights" buttons call
  LIGHT_ALL: "Base.ehLight",
  BLIND: "SmartCOM.Blind.Blind",
  BLIND_GROUP: "SmartCOM.Blind.BlindGroup",
  CLIMATE: "SmartCOM.Clima.ClimateControl",
  CLIMATE_UNIVERSAL: "ClimateControlUniversal",
  HOME_STATE: "System.HomeState",
  BATHROOM_RADIATOR: "Heating.BathroomRadiator",
} as const;

// WebSocket API device classes (used by ws-client.ts)
// These may differ slightly from HTTP API classes
export const WS_DEVICE_CLASSES = {
  // Lights
  LIGHT: "Base.bLight",
  LIGHT_DIM: "SmartCOM.Light.LightDim",
  LIGHT_RGBW: "SmartCOM.Light.DynamicRGBWLight",
  LIGHT_GROUP: "SmartCOM.Light.LightGroup",

  // Blinds
  BLIND: "Base.bBlind",
  BLIND_SMARTCOM: "SmartCOM.Blind.Blind",
  BLIND_GROUP: "SmartCOM.Blind.BlindGroup",

  // Climate
  CLIMATE: "SmartCOM.Clima.ClimateControl",

  // Home State
  HOME_STATE: "System.HomeState",

  // Heating
  BATHROOM_RADIATOR: "Heating.BathroomRadiator",

  // Inputs
  SWITCH: "Base.bSwitch", // Legacy — not used by MCP server or HA integration
  SWITCH_UNIVERSAL: "Base.bSwitchUniversal",

  // Rooms/Areas
  ROOM: "System.Room",
  AREA: "System.Area",
} as const;

export const BLIND_METHODS = {
  up: { method: "Open", params: [] as unknown[] },
  down: { method: "Close", params: [] as unknown[] },
  stop: { method: "Stop", params: [] as unknown[] },
} as const;

export const CLIMATE_METHODS = {
  comfort: "WriteDayMode",
  eco: "WriteNightMode",
  away: "WriteFreezeMode",
  set_temperature: "WriteCurrentSetTemperature",
} as const;

export const HOME_STATE_IDS = {
  at_home: "HomeStateAtHome",
  holiday: "HomeStateHoliday",
  night: "HomeStateNight",
  work: "HomeStateWork",
} as const;

/**
 * Canonical (WS-native) method names → HTTP API method names.
 * Only the 4 names that differ between WS and HTTP are listed.
 */
export const CANONICAL_TO_HTTP_METHOD: Record<string, string> = {
  SwitchOn: "AmznTurnOn",
  SwitchOff: "AmznTurnOff",
  BrightnessSetScaled: "AmznSetBrightness",
  SetPosition: "AmznSetPercentage",
} as const;

// Resource URIs for MCP resource registration
export const RESOURCE_URIS = {
  LIGHTS: "evon://lights",
  BLINDS: "evon://blinds",
  CLIMATE: "evon://climate",
  HOME_STATE: "evon://home_state",
  BATHROOM_RADIATORS: "evon://bathroom_radiators",
  SUMMARY: "evon://summary",
} as const;

export const API_TIMEOUT_MS = 10000;
// Commands kept in flight by the *_all tools. The controller executes a session's
// requests one after another (AGENTS.md Note #6); more in flight only makes the tail
// of a batch time out. Same value as the HA integration's WS_CONTROL_MAX_IN_FLIGHT.
export const BULK_CONTROL_MAX_IN_FLIGHT = 2;
// WebSocket liveness (issue #12): ping every WS_HEARTBEAT_INTERVAL_MS, terminate
// the socket when no pong arrives within WS_PONG_TIMEOUT_MS, then try a single
// reconnect after WS_HEARTBEAT_RECONNECT_DELAY_MS. Matches the HA integration's
// 30s aiohttp heartbeat.
export const WS_HEARTBEAT_INTERVAL_MS = 30000;
export const WS_PONG_TIMEOUT_MS = 10000;
export const WS_HEARTBEAT_RECONNECT_DELAY_MS = 1000;
// MCP server uses a longer TTL (27 days) since it starts fresh each session.
// The HA integration uses 1 hour (see api.py TOKEN_TTL_SECONDS) because it
// maintains a persistent connection and can re-login cheaply.
export const TOKEN_VALIDITY_DAYS = 27;
