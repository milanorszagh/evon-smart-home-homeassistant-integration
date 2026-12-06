// Input validation used by the MCP tools before IDs reach URLs and control calls.
import test from "node:test";
import assert from "node:assert/strict";

const HELPERS_URL = new URL("../dist/helpers.js", import.meta.url);

// dist/config.js reads these once, when helpers.js (via api-client.js) is first
// imported, so they must be set before the first test imports anything. Locally a
// developer .env hides a missing value; CI has none.
process.env.EVON_HOST = "http://example.com";
process.env.EVON_USERNAME = "user";
process.env.EVON_PASSWORD = "pass";

test("sanitizeId accepts real Evon IDs", async () => {
  const { sanitizeId } = await import(HELPERS_URL);
  for (const id of ["SC1_M01.Light3", "Intercom2N1000.Cam", "BathroomRadiator9506", "Base.ehThermostat", "a-b_c.D9"]) {
    assert.equal(sanitizeId(id), id);
  }
});

test("sanitizeId rejects traversal and URL metacharacters", async () => {
  const { sanitizeId } = await import(HELPERS_URL);
  for (const id of ["", ".", "..", "...", "a..b", ".a", "a.", "../apps", "a/b", "a%2e", "a?b", "a#b", "a b", "x".repeat(129)]) {
    assert.throws(() => sanitizeId(id), /Invalid instance ID/, `expected ${JSON.stringify(id)} to be rejected`);
  }
});

test("deviceKindOf maps controllable classes and nothing else", async () => {
  const { deviceKindOf } = await import(HELPERS_URL);
  assert.equal(deviceKindOf("SmartCOM.Light.LightDim"), "light");
  assert.equal(deviceKindOf("SmartCOM.Light.Light"), "light");
  assert.equal(deviceKindOf("SmartCOM.Blind.BlindGroup"), "blind");
  assert.equal(deviceKindOf("Heating.ClimateControlUniversal"), "climate");
  assert.equal(deviceKindOf("Heating.BathroomRadiator"), "radiator");
  for (const cls of ["Base.bSwitch", "Security.Intercom.2N.Intercom2N", "Security.Door", "System.HomeState", "Logic.Timer"]) {
    assert.equal(deviceKindOf(cls), null, cls);
  }
});

test("deviceKindOf covers every controllable class", async () => {
  const { deviceKindOf } = await import(HELPERS_URL);
  assert.equal(deviceKindOf("SmartCOM.Light.DynamicRGBWLight"), "light");
  assert.equal(deviceKindOf("SmartCOM.Light.LightGroup"), "light");
  assert.equal(deviceKindOf("SmartCOM.Blind.Blind"), "blind");
  assert.equal(deviceKindOf("SmartCOM.Clima.ClimateControl"), "climate");
  assert.equal(deviceKindOf("ClimateControlUniversal"), "climate");
});

test("climate class match is a substring match like the HA integration (MCP-10)", async () => {
  // AGENTS.md Architecture Decision #11: `ClimateControlUniversal in class_name`
  const { deviceKindOf, filterClimateDevices } = await import(HELPERS_URL);
  assert.equal(deviceKindOf("Heating.ClimateControlUniversal.V2"), "climate");
  const instances = [
    { ID: "C1", ClassName: "Heating.ClimateControlUniversal.V2", Name: "Living", Group: "" },
    { ID: "C2", ClassName: "SmartCOM.Clima.ClimateControl", Name: "Bath", Group: "" },
    { ID: "C3", ClassName: "Heating.ClimateControlUniversal", Name: "", Group: "" },
    { ID: "V1", ClassName: "SmartCOM.Clima.Valve", Name: "Valve", Group: "" },
  ];
  assert.deepEqual(filterClimateDevices(instances).map((i) => i.ID), ["C1", "C2"]);
});

test("requireDevice refuses intercom sub-instances, wrong kinds, templates and unknown IDs", async () => {
  const instances = [
    { ID: "SC1_M01.Light3", ClassName: "SmartCOM.Light.LightDim", Name: "Kitchen", Group: "" },
    { ID: "Intercom2N1000.DoorSwitch", ClassName: "Base.bSwitch", Name: "Doorbell button", Group: "" },
    { ID: "SmartCOM.Light.LightDim", ClassName: "SmartCOM.Light.LightDim", Name: "", Group: "" },
  ];
  const originalFetch = global.fetch;
  global.fetch = async (url) => {
    if (String(url).endsWith("/login")) {
      return new Response("", { status: 200, headers: { "x-elocs-token": "t" } });
    }
    return new Response(JSON.stringify({ statusCode: 200, statusText: "OK", data: instances }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  };
  try {
    const { requireDevice } = await import(HELPERS_URL + `?v=${Date.now()}`);
    assert.equal((await requireDevice("SC1_M01.Light3", ["light"])).ID, "SC1_M01.Light3");
    await assert.rejects(requireDevice("Intercom2N1000.DoorSwitch", ["light", "blind", "climate", "radiator"]), /cannot be controlled/);
    await assert.rejects(requireDevice("SC1_M01.Light3", ["radiator"]), /cannot be controlled/);
    await assert.rejects(requireDevice("SmartCOM.Light.LightDim", ["light"]), /Unknown instance/);
    await assert.rejects(requireDevice("Nope", ["light"]), /Unknown instance/);
    await assert.rejects(requireDevice("..", ["light"]), /Invalid instance ID/);
  } finally {
    global.fetch = originalFetch;
  }
});

async function withInstancesReply(body, fn) {
  const originalFetch = global.fetch;
  global.fetch = async (url) => {
    if (String(url).endsWith("/login")) {
      return new Response("", { status: 200, headers: { "x-elocs-token": "t" } });
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
  };
  try {
    const helpers = await import(HELPERS_URL + `?v=${Date.now()}-${Math.random()}`);
    await fn(helpers);
  } finally {
    global.fetch = originalFetch;
  }
}

test("getInstances rejects a reply without a data array with a clear error (MCP-6)", async () => {
  for (const body of [{ statusCode: 200, statusText: "OK" }, { statusCode: 200, data: { not: "a list" } }]) {
    await withInstancesReply(body, async ({ getInstances, fetchLightsWithState }) => {
      await assert.rejects(getInstances(), /Unexpected response shape from \/instances/);
      await assert.rejects(fetchLightsWithState(), /Unexpected response shape from \/instances/);
    });
  }
});

test("getInstances accepts a bare JSON array as the instance list", async () => {
  const list = [{ ID: "SC1_M01.Light3", ClassName: "SmartCOM.Light.LightDim", Name: "Kitchen", Group: "" }];
  await withInstancesReply(list, async ({ getInstances }) => {
    assert.deepEqual(await getInstances(), list);
  });
});
