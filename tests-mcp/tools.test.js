// Behaviour of every MCP tool and resource handler against a stubbed Evon HTTP API.
//
// The stub records each request (method, path, JSON body), so the tests assert what
// would reach the controller: canonical method names translated to the HTTP names
// (SwitchOn -> AmznTurnOn, ...), Evon's position convention without inversion, etc.
import test from "node:test";
import assert from "node:assert/strict";

// dist/config.js reads the env once, at first import.
process.env.EVON_HOST = "http://evon.test";
process.env.EVON_USERNAME = "user";
process.env.EVON_PASSWORD = "pass";
delete process.env.EVON_PASSWORD_ENCODED;

const INSTANCES = [
  { ID: "SC1_M01.Light1", ClassName: "SmartCOM.Light.LightDim", Name: "Kitchen", Group: "" },
  { ID: "SC1_M01.Light2", ClassName: "SmartCOM.Light.Light", Name: "Hall relay", Group: "" },
  { ID: "SmartCOM.Light.LightDim", ClassName: "SmartCOM.Light.LightDim", Name: "", Group: "" },
  { ID: "SC1_M09.Blind1", ClassName: "SmartCOM.Blind.Blind", Name: "Living blind", Group: "" },
  { ID: "SC1_M09.Blind2", ClassName: "SmartCOM.Blind.Blind", Name: "Bedroom blind", Group: "" },
  { ID: "ClimateControlUniversal1", ClassName: "Heating.ClimateControlUniversal", Name: "Living", Group: "" },
  { ID: "Clima2", ClassName: "SmartCOM.Clima.ClimateControl", Name: "Bath", Group: "" },
  { ID: "HomeStateAtHome", ClassName: "System.HomeState", Name: "At home", Group: "" },
  { ID: "HomeStateNight", ClassName: "System.HomeState", Name: "Night", Group: "" },
  { ID: "System.HomeStateTemplate", ClassName: "System.HomeState", Name: "Template", Group: "" },
  { ID: "BathroomRadiator1", ClassName: "Heating.BathroomRadiator", Name: "Towel rail", Group: "" },
  { ID: "Intercom2N1000.DoorSwitch", ClassName: "Base.bSwitch", Name: "Doorbell button", Group: "" },
  { ID: "Door1", ClassName: "Security.Door", Name: "Front door", Group: "" },
  { ID: "TempSensor1", ClassName: "Sensor.Temperature", Name: "Outdoor temperature", Group: "" },
  { ID: "Motion1", ClassName: "Sensor.MotionDetector", Name: "Hall motion", Group: "" },
];

const DETAILS = {
  "SC1_M01.Light1": { Name: "Kitchen", IsOn: true, ScaledBrightness: 60 },
  "SC1_M01.Light2": { Name: "Hall relay", IsOn: false, ScaledBrightness: 0 },
  "SC1_M09.Blind1": { Name: "Living blind", Position: 20, Angle: 40, IsMoving: false },
  "SC1_M09.Blind2": { Name: "Bedroom blind", Position: 80, Angle: 0, IsMoving: false },
  ClimateControlUniversal1: { Name: "Living", SetTemperature: 22, ActualTemperature: 21 },
  Clima2: { Name: "Bath", SetTemperature: 24, ActualTemperature: 22.6 },
  HomeStateAtHome: { Name: "At home", Active: false },
  HomeStateNight: { Name: "Night", Active: true },
  BathroomRadiator1: { Name: "Towel rail", Output: false, NextSwitchPoint: -1, EnableForMins: 30 },
};

const api = {
  requests: [],
  // (id, method, body) => Response | undefined; undefined = 200 OK
  onMethod: null,
  details: structuredClone(DETAILS),
  // instance IDs whose detail GET answers 500
  failDetails: new Set(),
  reset() {
    this.requests = [];
    this.onMethod = null;
    this.details = structuredClone(DETAILS);
    this.failDetails = new Set();
  },
  /** POSTed method calls as "Instance/Method" with their bodies. */
  calls() {
    return this.requests.filter((r) => r.method === "POST").map((r) => ({ path: r.path, body: r.body }));
  },
};

function json(data, status = 200) {
  return new Response(JSON.stringify({ statusCode: status, statusText: "OK", data }), {
    status,
    headers: { "content-type": "application/json" },
  });
}

global.fetch = async (url, options = {}) => {
  const path = new URL(String(url)).pathname;
  if (path === "/login") {
    return new Response("", { status: 200, headers: { "x-elocs-token": "tok" } });
  }
  const method = options.method ?? "GET";
  const body = options.body !== undefined ? JSON.parse(options.body) : undefined;
  api.requests.push({ method, path, body });
  const rest = path.replace(/^\/api/, "");
  if (rest === "/instances") return json(INSTANCES);
  if (rest === "/apps") return json([{ fullName: "App.One", autoStart: true }]);
  const m = /^\/instances\/([^/]+)(?:\/([^/]+))?$/.exec(rest);
  if (m && method === "GET" && !m[2]) {
    if (api.failDetails.has(m[1])) return new Response("", { status: 500 });
    return m[1] in api.details ? json(api.details[m[1]]) : new Response("", { status: 404 });
  }
  if (m && method === "GET" && m[2]) {
    return json(api.details[m[1]]?.[m[2]] ?? null);
  }
  if (m && method === "POST") {
    const custom = await api.onMethod?.(m[1], m[2], body);
    if (custom) return custom;
    return json(null);
  }
  return new Response("", { status: 404 });
};

class FakeServer {
  constructor() {
    this.tools = new Map();
    this.resources = new Map();
  }
  tool(name, description, schema, handler) {
    this.tools.set(name, { description, schema, handler });
  }
  resource(uri, description, handler) {
    this.resources.set(uri, { description, handler });
  }
}

const { registerAllTools } = await import(new URL("../dist/tools/index.js", import.meta.url).href);
const { registerAllResources } = await import(new URL("../dist/resources/index.js", import.meta.url).href);
const server = new FakeServer();
registerAllTools(server);
registerAllResources(server);

async function callTool(name, args = {}) {
  const result = await server.tools.get(name).handler(args);
  return result.content[0].text;
}

async function readResource(uri) {
  const result = await server.resources.get(uri).handler(new URL(uri));
  return JSON.parse(result.contents[0].text);
}

test.beforeEach(() => api.reset());

// ---------------------------------------------------------------------------
// Bathroom radiators: "on" is the idempotent SwitchOneTime; Switch toggles and is
// only sent for "off" when the radiator is on, or for an explicit toggle.
// ---------------------------------------------------------------------------

test("bathroom_radiator_control on sends SwitchOneTime when the radiator is off", async () => {
  await callTool("bathroom_radiator_control", { radiator_id: "BathroomRadiator1", action: "on" });
  assert.deepEqual(api.calls(), [{ path: "/api/instances/BathroomRadiator1/SwitchOneTime", body: [] }]);
});

test("bathroom_radiator_control on never toggles a radiator that is already on", async () => {
  api.details.BathroomRadiator1.Output = true;
  await callTool("bathroom_radiator_control", { radiator_id: "BathroomRadiator1", action: "on" });
  const methods = api.calls().map((c) => c.path.split("/").pop());
  assert.ok(!methods.includes("Switch"), `Switch must not be sent for "on", got ${methods}`);
  assert.deepEqual(methods, ["SwitchOneTime"]);
});

test("bathroom_radiator_control off toggles only when the radiator is on", async () => {
  api.details.BathroomRadiator1.Output = true;
  await callTool("bathroom_radiator_control", { radiator_id: "BathroomRadiator1", action: "off" });
  assert.deepEqual(api.calls(), [{ path: "/api/instances/BathroomRadiator1/Switch", body: [] }]);

  api.reset();
  const text = await callTool("bathroom_radiator_control", { radiator_id: "BathroomRadiator1", action: "off" });
  assert.deepEqual(api.calls(), [], "already off: nothing sent");
  assert.match(text, /already off/);
});

test("bathroom_radiator_control toggle sends Switch", async () => {
  await callTool("bathroom_radiator_control", { radiator_id: "BathroomRadiator1", action: "toggle" });
  assert.deepEqual(api.calls(), [{ path: "/api/instances/BathroomRadiator1/Switch", body: [] }]);
});

test("list_bathroom_radiators shows NextSwitchPoint (minutes) as M:SS", async () => {
  api.details.BathroomRadiator1 = { Name: "Towel rail", Output: true, NextSwitchPoint: 29.5, EnableForMins: 30 };
  let [radiator] = JSON.parse(await callTool("list_bathroom_radiators"));
  assert.equal(radiator.timeRemaining, "29:30");
  assert.equal(radiator.timeRemainingMins, 29.5);
  assert.equal(radiator.isOn, true);

  api.details.BathroomRadiator1.NextSwitchPoint = 0;
  [radiator] = JSON.parse(await callTool("list_bathroom_radiators"));
  assert.equal(radiator.timeRemaining, null);
  assert.equal(radiator.timeRemainingMins, null);
});

// ---------------------------------------------------------------------------
// evon://summary
// ---------------------------------------------------------------------------

test("evon://summary counts lights on, open blinds, average temperature, home state, radiators", async () => {
  const summary = await readResource("evon://summary");
  assert.deepEqual(summary, {
    homeState: "Night",
    lights: { total: 2, on: 1 },
    blinds: { total: 2, open: 1 },
    climate: { total: 2, averageTemperature: 21.8 },
    bathroomRadiators: { total: 1, on: 0 },
  });
  // Details are read through the shared helpers, one GET per device.
  const detailGets = api.requests.filter((r) => r.method === "GET" && r.path.startsWith("/api/instances/"));
  assert.equal(detailGets.length, 2 + 2 + 2 + 2 + 1);
});

test("evon://summary treats failed reads and missing temperatures as unknown", async () => {
  api.failDetails.add("SC1_M09.Blind2"); // closed blind whose read fails
  api.failDetails.add("SC1_M01.Light1"); // the only light that is on
  api.failDetails.add("SC1_M09.Blind1");
  delete api.details.Clima2.ActualTemperature;
  const summary = await readResource("evon://summary");
  assert.deepEqual(summary.lights, { total: 2, on: 0 });
  assert.deepEqual(summary.blinds, { total: 2, open: 0 }, "a failed read is not an open blind");
  assert.equal(summary.climate.averageTemperature, 21, "a missing temperature is not 0 °C");
});

// ---------------------------------------------------------------------------
// Input schemas: the controller takes whole percentages (HA always sends ints).
// ---------------------------------------------------------------------------

const { z } = await import("zod");

function accepts(toolName, args) {
  return z.object(server.tools.get(toolName).schema).safeParse(args).success;
}

test("brightness, position and angle must be whole numbers 0-100 (MCP-9)", () => {
  assert.ok(accepts("light_control", { light_id: "L", action: "brightness", brightness: 40 }));
  assert.ok(!accepts("light_control", { light_id: "L", action: "brightness", brightness: 37.5 }));
  assert.ok(!accepts("light_control", { light_id: "L", action: "brightness", brightness: 101 }));
  for (const tool of ["blind_control", "blind_control_all"]) {
    const base = tool === "blind_control" ? { blind_id: "B" } : {};
    assert.ok(accepts(tool, { ...base, action: "position", position: 30 }), tool);
    assert.ok(!accepts(tool, { ...base, action: "position", position: 12.3 }), tool);
    assert.ok(!accepts(tool, { ...base, action: "angle", angle: 50.5 }), tool);
    assert.ok(!accepts(tool, { ...base, action: "angle", angle: -1 }), tool);
  }
  // Temperatures keep their fraction (21.5 °C is a normal setpoint).
  assert.ok(accepts("climate_control", { climate_id: "C", action: "set_temperature", temperature: 21.5 }));
  assert.ok(!accepts("climate_control", { climate_id: "C", action: "set_temperature", temperature: 41 }));
});

test("call_method params are a short list of scalars (MCP-8)", () => {
  assert.ok(accepts("call_method", { instance_id: "L", method: "BrightnessSetScaled", params: [40, 0] }));
  assert.ok(accepts("call_method", { instance_id: "L", method: "SwitchOn" }));
  assert.ok(!accepts("call_method", { instance_id: "L", method: "SwitchOn", params: [{ nested: { deep: 1 } }] }));
  assert.ok(!accepts("call_method", { instance_id: "L", method: "SwitchOn", params: [[1, 2]] }));
  assert.ok(!accepts("call_method", { instance_id: "L", method: "SwitchOn", params: [1, 2, 3, 4, 5] }));
});

// ---------------------------------------------------------------------------
// call_method: per device kind, only the documented working methods (MCP-7).
// ---------------------------------------------------------------------------

test("call_method sends documented methods per device kind, translated to HTTP names", async () => {
  const cases = [
    ["SC1_M01.Light1", "SwitchOn", undefined, "/api/instances/SC1_M01.Light1/AmznTurnOn", []],
    ["SC1_M01.Light1", "SwitchOff", undefined, "/api/instances/SC1_M01.Light1/AmznTurnOff", []],
    ["SC1_M01.Light1", "BrightnessSetScaled", [40], "/api/instances/SC1_M01.Light1/AmznSetBrightness", [40]],
    ["SC1_M09.Blind1", "SetPosition", [30], "/api/instances/SC1_M09.Blind1/AmznSetPercentage", [30]],
    ["SC1_M09.Blind1", "SetAngle", [50], "/api/instances/SC1_M09.Blind1/SetAngle", [50]],
    ["SC1_M09.Blind1", "Open", undefined, "/api/instances/SC1_M09.Blind1/Open", []],
    ["SC1_M09.Blind1", "Close", undefined, "/api/instances/SC1_M09.Blind1/Close", []],
    ["SC1_M09.Blind1", "Stop", undefined, "/api/instances/SC1_M09.Blind1/Stop", []],
    ["ClimateControlUniversal1", "WriteDayMode", undefined, "/api/instances/ClimateControlUniversal1/WriteDayMode", []],
    ["ClimateControlUniversal1", "WriteNightMode", undefined, "/api/instances/ClimateControlUniversal1/WriteNightMode", []],
    ["Clima2", "WriteFreezeMode", undefined, "/api/instances/Clima2/WriteFreezeMode", []],
    ["Clima2", "WriteCurrentSetTemperature", [21.5], "/api/instances/Clima2/WriteCurrentSetTemperature", [21.5]],
    ["BathroomRadiator1", "SwitchOneTime", undefined, "/api/instances/BathroomRadiator1/SwitchOneTime", []],
    ["BathroomRadiator1", "Switch", undefined, "/api/instances/BathroomRadiator1/Switch", []],
  ];
  for (const [instance_id, method, params, path, body] of cases) {
    api.reset();
    await callTool("call_method", { instance_id, method, params });
    assert.deepEqual(api.calls(), [{ path, body }], `${instance_id}.${method}`);
  }
});

test("call_method refuses methods that are not documented for the device kind", async () => {
  const refused = [
    ["SC1_M01.Light1", "Switch"], // TRAP #2: may toggle
    ["SC1_M01.Light1", "SetValue"],
    ["SC1_M01.Light1", "AmznTurnOn"],
    ["SC1_M01.Light1", "GetValue"],
    ["SC1_M01.Light1", "Toggle"],
    ["SC1_M01.Light1", "WriteDayMode"],
    ["SC1_M09.Blind1", "MoveUp"],
    ["SC1_M09.Blind1", "MoveToPosition"], // WebSocket only
    ["SC1_M09.Blind1", "SwitchOn"],
    ["Clima2", "SetTemperature"],
    ["BathroomRadiator1", "SwitchOnFor"],
    ["BathroomRadiator1", "SwitchOff"],
  ];
  for (const [instance_id, method] of refused) {
    api.reset();
    await assert.rejects(callTool("call_method", { instance_id, method }), /not allowed/, `${instance_id}.${method}`);
    assert.deepEqual(api.calls(), [], `nothing sent for ${instance_id}.${method}`);
  }
});

test("call_method refuses non-device instances even with an allowed method name", async () => {
  for (const [instance_id, method] of [
    ["Intercom2N1000.DoorSwitch", "SwitchOn"],
    ["Door1", "Open"],
    ["HomeStateNight", "SwitchOn"],
    ["SmartCOM.Light.LightDim", "SwitchOn"], // unnamed template
  ]) {
    api.reset();
    await assert.rejects(callTool("call_method", { instance_id, method }), /cannot be controlled|Unknown instance/, instance_id);
    assert.deepEqual(api.calls(), [], `nothing sent to ${instance_id}`);
  }
  await assert.rejects(callTool("call_method", { instance_id: "HomeStateNight", method: "SwitchOnFor", params: ["2"] }));
  await assert.rejects(callTool("call_method", { instance_id: "SC1_M01.Light1", method: "SwitchOn/../x" }));
  assert.deepEqual(api.calls(), []);
});

// ---------------------------------------------------------------------------
// light_control_all: one Base.ehLight group command. The per-light fallback only
// runs when the controller provably rejected the group command (an HTTP error
// reply); after a timeout the command may already be executing (AGENTS.md Note #6).
// ---------------------------------------------------------------------------

test("light_control_all sends one Base.ehLight group command", async () => {
  await callTool("light_control_all", { action: "off" });
  assert.deepEqual(api.calls(), [{ path: "/api/instances/Base.ehLight/SwitchAllOff", body: [] }]);
  api.reset();
  await callTool("light_control_all", { action: "on" });
  assert.deepEqual(api.calls(), [{ path: "/api/instances/Base.ehLight/SwitchAllOn", body: [] }]);
});

test("light_control_all falls back to per-light commands when the group command is rejected", async () => {
  api.onMethod = (id) => (id === "Base.ehLight" ? new Response("", { status: 404 }) : undefined);
  const text = await callTool("light_control_all", { action: "off" });
  assert.deepEqual(api.calls().map((c) => c.path).sort(), [
    "/api/instances/Base.ehLight/SwitchAllOff",
    "/api/instances/SC1_M01.Light1/AmznTurnOff",
    "/api/instances/SC1_M01.Light2/AmznTurnOff",
  ]);
  assert.match(text, /Kitchen: success/);
  assert.match(text, /Hall relay: success/);
});

test("light_control_all does not re-send per light after the group command timed out", async () => {
  api.onMethod = (id) => {
    if (id === "Base.ehLight") throw Object.assign(new Error("This operation was aborted"), { name: "AbortError" });
    return undefined;
  };
  await assert.rejects(callTool("light_control_all", { action: "off" }), /timeout/i);
  assert.deepEqual(api.calls().map((c) => c.path), ["/api/instances/Base.ehLight/SwitchAllOff"]);
});

// ---------------------------------------------------------------------------
// Bulk commands: the controller executes a session's commands one after another
// (AGENTS.md Note #6), so the MCP server keeps at most 2 in flight, like HA.
// ---------------------------------------------------------------------------

test("controlAllDevices keeps at most 2 commands in flight and reports every device", async () => {
  const { controlAllDevices } = await import(new URL("../dist/helpers.js", import.meta.url).href);
  let inFlight = 0;
  let maxInFlight = 0;
  api.onMethod = async (id) => {
    inFlight += 1;
    maxInFlight = Math.max(maxInFlight, inFlight);
    await new Promise((r) => setTimeout(r, 10));
    inFlight -= 1;
    return id === "D3" ? new Response("", { status: 500 }) : undefined;
  };
  const devices = ["D1", "D2", "D3", "D4", "D5", "D6"].map((ID) => ({ ID, Name: `Dev ${ID}`, ClassName: "x", Group: "" }));
  const results = await controlAllDevices(devices, "SwitchOff");
  assert.equal(maxInFlight, 2);
  assert.equal(results.length, 6);
  assert.deepEqual(results.map((r) => r.split(":")[0]), devices.map((d) => d.Name), "results keep device order");
  assert.match(results[2], /^Dev D3: failed \(.*500/);
  assert.equal(results.filter((r) => r.endsWith(": success")).length, 5);
  assert.deepEqual(new Set(api.calls().map((c) => c.path)), new Set(devices.map((d) => `/api/instances/${d.ID}/AmznTurnOff`)));
});

// ---------------------------------------------------------------------------
// Control tools: what reaches the controller
// ---------------------------------------------------------------------------

test("light_control on/off/brightness send AmznTurnOn, AmznTurnOff, AmznSetBrightness [n]", async () => {
  await callTool("light_control", { light_id: "SC1_M01.Light1", action: "on" });
  await callTool("light_control", { light_id: "SC1_M01.Light1", action: "off" });
  await callTool("light_control", { light_id: "SC1_M01.Light1", action: "brightness", brightness: 40 });
  assert.deepEqual(api.calls(), [
    { path: "/api/instances/SC1_M01.Light1/AmznTurnOn", body: [] },
    { path: "/api/instances/SC1_M01.Light1/AmznTurnOff", body: [] },
    { path: "/api/instances/SC1_M01.Light1/AmznSetBrightness", body: [40] },
  ]);
  await assert.rejects(callTool("light_control", { light_id: "SC1_M01.Light1", action: "brightness" }), /brightness parameter is required/);
  await assert.rejects(callTool("light_control", { light_id: "SC1_M09.Blind1", action: "on" }), /cannot be controlled/);
});

test("light_control toggle reads IsOn and sends the opposite", async () => {
  await callTool("light_control", { light_id: "SC1_M01.Light1", action: "toggle" }); // on -> off
  await callTool("light_control", { light_id: "SC1_M01.Light2", action: "toggle" }); // off -> on
  assert.deepEqual(api.calls().map((c) => c.path), [
    "/api/instances/SC1_M01.Light1/AmznTurnOff",
    "/api/instances/SC1_M01.Light2/AmznTurnOn",
  ]);
});

test("blind_control: up/down/stop are Open/Close/Stop, position is AmznSetPercentage without inversion", async () => {
  for (const action of ["up", "down", "stop"]) {
    await callTool("blind_control", { blind_id: "SC1_M09.Blind1", action });
  }
  await callTool("blind_control", { blind_id: "SC1_M09.Blind1", action: "position", position: 30 });
  await callTool("blind_control", { blind_id: "SC1_M09.Blind1", action: "angle", angle: 70 });
  assert.deepEqual(api.calls(), [
    { path: "/api/instances/SC1_M09.Blind1/Open", body: [] },
    { path: "/api/instances/SC1_M09.Blind1/Close", body: [] },
    { path: "/api/instances/SC1_M09.Blind1/Stop", body: [] },
    { path: "/api/instances/SC1_M09.Blind1/AmznSetPercentage", body: [30] },
    { path: "/api/instances/SC1_M09.Blind1/SetAngle", body: [70] },
  ]);
  await assert.rejects(callTool("blind_control", { blind_id: "SC1_M09.Blind1", action: "position" }), /position parameter is required/);
  await assert.rejects(callTool("blind_control", { blind_id: "SC1_M09.Blind1", action: "angle" }), /angle parameter is required/);
});

test("blind_control_all sends the command to every blind", async () => {
  const text = await callTool("blind_control_all", { action: "position", position: 100 });
  assert.deepEqual(api.calls().map((c) => [c.path, c.body]).sort(), [
    ["/api/instances/SC1_M09.Blind1/AmznSetPercentage", [100]],
    ["/api/instances/SC1_M09.Blind2/AmznSetPercentage", [100]],
  ]);
  assert.match(text, /Set 2 blinds to position \(100\)/);
});

test("climate_control presets and temperature use the Write* methods", async () => {
  await callTool("climate_control", { climate_id: "ClimateControlUniversal1", action: "comfort" });
  await callTool("climate_control", { climate_id: "ClimateControlUniversal1", action: "eco" });
  await callTool("climate_control", { climate_id: "Clima2", action: "away" });
  await callTool("climate_control", { climate_id: "Clima2", action: "set_temperature", temperature: 21.5 });
  assert.deepEqual(api.calls(), [
    { path: "/api/instances/ClimateControlUniversal1/WriteDayMode", body: [] },
    { path: "/api/instances/ClimateControlUniversal1/WriteNightMode", body: [] },
    { path: "/api/instances/Clima2/WriteFreezeMode", body: [] },
    { path: "/api/instances/Clima2/WriteCurrentSetTemperature", body: [21.5] },
  ]);
  api.reset();
  await assert.rejects(callTool("climate_control", { climate_id: "Clima2", action: "set_temperature" }), /temperature parameter is required/);
  assert.deepEqual(api.calls(), []);
});

test("climate_control_all sets the preset in every room", async () => {
  await callTool("climate_control_all", { action: "eco" });
  assert.deepEqual(api.calls().map((c) => c.path).sort(), [
    "/api/instances/Clima2/WriteNightMode",
    "/api/instances/ClimateControlUniversal1/WriteNightMode",
  ]);
});

test("set_home_state activates the home-state instance", async () => {
  await callTool("set_home_state", { state: "night" });
  await callTool("set_home_state", { state: "at_home" });
  assert.deepEqual(api.calls(), [
    { path: "/api/instances/HomeStateNight/Activate", body: [] },
    { path: "/api/instances/HomeStateAtHome/Activate", body: [] },
  ]);
});

// ---------------------------------------------------------------------------
// Read-only tools and resources
// ---------------------------------------------------------------------------

test("list tools return the devices with their state", async () => {
  assert.deepEqual(JSON.parse(await callTool("list_lights")), [
    { id: "SC1_M01.Light1", name: "Kitchen", isOn: true, brightness: 60 },
    { id: "SC1_M01.Light2", name: "Hall relay", isOn: false, brightness: 0 },
  ]);
  assert.deepEqual(JSON.parse(await callTool("list_blinds")), [
    { id: "SC1_M09.Blind1", name: "Living blind", position: 20, angle: 40, isMoving: false },
    { id: "SC1_M09.Blind2", name: "Bedroom blind", position: 80, angle: 0, isMoving: false },
  ]);
  assert.deepEqual(JSON.parse(await callTool("list_climate")), [
    { id: "ClimateControlUniversal1", name: "Living", setTemperature: 22, actualTemperature: 21 },
    { id: "Clima2", name: "Bath", setTemperature: 24, actualTemperature: 22.6 },
  ]);
  const homeStates = await callTool("list_home_states");
  assert.match(homeStates, /^Current home state: Night/);
  assert.ok(!homeStates.includes("System.HomeStateTemplate"), "System.* templates are skipped");
  assert.deepEqual(api.calls(), [], "listing sends no commands");
});

test("list_sensors filters sensor-like classes and by type", async () => {
  assert.deepEqual(JSON.parse(await callTool("list_sensors")).map((s) => s.ID), ["TempSensor1", "Motion1"]);
  assert.deepEqual(JSON.parse(await callTool("list_sensors", { type: "motion" })).map((s) => s.ID), ["Motion1"]);
});

test("generic read tools: list_apps, list_instances, get_instance, get_property", async () => {
  assert.deepEqual(JSON.parse(await callTool("list_apps")), [{ fullName: "App.One", autoStart: true }]);
  assert.deepEqual(JSON.parse(await callTool("list_instances", { filter: "blind" })).map((i) => i.ID), ["SC1_M09.Blind1", "SC1_M09.Blind2"]);
  assert.equal(JSON.parse(await callTool("list_instances")).length, INSTANCES.length);
  assert.deepEqual(JSON.parse(await callTool("get_instance", { instance_id: "SC1_M01.Light1" })), DETAILS["SC1_M01.Light1"]);
  assert.equal(JSON.parse(await callTool("get_property", { instance_id: "SC1_M09.Blind1", property: "Position" })), 20);
  assert.deepEqual(api.requests.find((r) => r.path.endsWith("/Position")), { method: "GET", path: "/api/instances/SC1_M09.Blind1/Position", body: undefined });
  await assert.rejects(callTool("get_instance", { instance_id: "../apps" }), /Invalid instance ID/);
  await assert.rejects(callTool("get_property", { instance_id: "SC1_M09.Blind1", property: "a/b" }), /Invalid instance ID/);
});

test("per-type resources return the same data as the list tools", async () => {
  assert.deepEqual(await readResource("evon://lights"), JSON.parse(await callTool("list_lights")));
  assert.deepEqual(await readResource("evon://blinds"), JSON.parse(await callTool("list_blinds")));
  assert.deepEqual(await readResource("evon://climate"), JSON.parse(await callTool("list_climate")));
  assert.deepEqual(await readResource("evon://bathroom_radiators"), JSON.parse(await callTool("list_bathroom_radiators")));
  const homeState = await readResource("evon://home_state");
  assert.equal(homeState.current, "Night");
  assert.equal(homeState.currentId, "HomeStateNight");
  assert.deepEqual(homeState.available.map((s) => s.id), ["HomeStateAtHome", "HomeStateNight"]);
});

test("every registered tool and resource is exercised by this file", async () => {
  const { readFile } = await import("node:fs/promises");
  const source = await readFile(new URL(import.meta.url), "utf8");
  for (const name of server.tools.keys()) {
    assert.ok(source.includes(`callTool("${name}"`) || source.includes(`accepts("${name}"`), `tool ${name} has no handler test`);
  }
  for (const uri of server.resources.keys()) {
    assert.ok(source.includes(`readResource("${uri}")`), `resource ${uri} has no handler test`);
  }
});
