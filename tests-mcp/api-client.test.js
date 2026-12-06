import test from "node:test";
import assert from "node:assert/strict";

const CONFIG_URL = new URL("../dist/config.js", import.meta.url);
const API_CLIENT_URL = new URL("../dist/api-client.js", import.meta.url);

async function importFresh(url) {
  const href = url.href + `?v=${Date.now()}-${Math.random()}`;
  return import(href);
}

test("encodePassword produces base64 hash and isPasswordEncoded detects it", async () => {
  const { encodePassword, isPasswordEncoded } = await importFresh(CONFIG_URL);
  const encoded = encodePassword("user", "pass");
  assert.equal(encoded.length, 88);
  assert.ok(isPasswordEncoded(encoded));
});

test("isPasswordEncoded rejects plain passwords and near-misses", async () => {
  const { isPasswordEncoded } = await importFresh(CONFIG_URL);
  for (const value of ["", "pass", "a".repeat(88), "a".repeat(86) + "=", "a".repeat(87) + "=="]) {
    assert.equal(isPasswordEncoded(value), false, JSON.stringify(value));
  }
});

test("normalizeEvonHost strips trailing slashes and requires an http(s) scheme (MCP-13)", async () => {
  const { normalizeEvonHost } = await importFresh(CONFIG_URL);
  assert.equal(normalizeEvonHost("http://192.168.1.10/"), "http://192.168.1.10");
  assert.equal(normalizeEvonHost("https://evon.example:8443//"), "https://evon.example:8443");
  assert.equal(normalizeEvonHost(" http://192.168.1.10 "), "http://192.168.1.10");
  assert.equal(normalizeEvonHost("HTTP://192.168.1.10"), "HTTP://192.168.1.10");
  assert.equal(normalizeEvonHost(undefined), undefined);
  assert.equal(normalizeEvonHost(""), undefined);
  for (const bad of ["192.168.1.10", "ftp://host", "ws://host"]) {
    assert.throws(() => normalizeEvonHost(bad), /EVON_HOST must start with http:\/\/ or https:\/\//, bad);
  }
});

test("login caches token until expiry", async () => {
  process.env.EVON_HOST = "http://example.com";
  process.env.EVON_USERNAME = "user";
  process.env.EVON_PASSWORD = "pass";

  const originalFetch = global.fetch;
  let fetchCalls = 0;
  global.fetch = async () => {
    fetchCalls += 1;
    return new Response("", {
      status: 200,
      headers: { "x-elocs-token": "token-1" },
    });
  };

  try {
    const { login } = await importFresh(API_CLIENT_URL);
    const first = await login();
    const second = await login();
    assert.equal(first, "token-1");
    assert.equal(second, "token-1");
    assert.equal(fetchCalls, 1);
  } finally {
    global.fetch = originalFetch;
  }
});

test("apiRequest retries once after auth failure", async () => {
  process.env.EVON_HOST = "http://example.com";
  process.env.EVON_USERNAME = "user";
  process.env.EVON_PASSWORD = "pass";

  const originalFetch = global.fetch;
  let apiCalls = 0;
  global.fetch = async (url) => {
    if (url.endsWith("/login")) {
      return new Response("", {
        status: 200,
        headers: { "x-elocs-token": "token-2" },
      });
    }

    apiCalls += 1;
    if (apiCalls === 1) {
      return new Response("", { status: 401 });
    }

    return new Response(JSON.stringify({ statusCode: 200, statusText: "OK", data: { ok: true } }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  };

  try {
    const { apiRequest } = await importFresh(API_CLIENT_URL);
    const result = await apiRequest("/instances/TestDevice");
    assert.deepEqual(result, { statusCode: 200, statusText: "OK", data: { ok: true } });
    assert.equal(apiCalls, 2);
  } finally {
    global.fetch = originalFetch;
  }
});

test("login deduplicates concurrent calls into single fetch", async () => {
  process.env.EVON_HOST = "http://example.com";
  process.env.EVON_USERNAME = "user";
  process.env.EVON_PASSWORD = "pass";

  const originalFetch = global.fetch;
  let loginCalls = 0;
  global.fetch = async () => {
    loginCalls += 1;
    // Small delay to simulate network latency
    await new Promise((r) => setTimeout(r, 10));
    return new Response("", {
      status: 200,
      headers: { "x-elocs-token": "dedup-token" },
    });
  };

  try {
    const { login } = await importFresh(API_CLIENT_URL);
    // Fire 3 concurrent login calls
    const [t1, t2, t3] = await Promise.all([login(), login(), login()]);
    assert.equal(t1, "dedup-token");
    assert.equal(t2, "dedup-token");
    assert.equal(t3, "dedup-token");
    // Only one actual fetch should have been made
    assert.equal(loginCalls, 1);
  } finally {
    global.fetch = originalFetch;
  }
});

test("apiRequest throws on invalid JSON response", async () => {
  process.env.EVON_HOST = "http://example.com";
  process.env.EVON_USERNAME = "user";
  process.env.EVON_PASSWORD = "pass";

  const originalFetch = global.fetch;
  global.fetch = async (url) => {
    if (url.endsWith("/login")) {
      return new Response("", {
        status: 200,
        headers: { "x-elocs-token": "token-json" },
      });
    }
    // Return non-JSON response
    return new Response("not json", { status: 200 });
  };

  try {
    const { apiRequest } = await importFresh(API_CLIENT_URL);
    await assert.rejects(
      () => apiRequest("/bad-endpoint"),
      (err) => {
        assert.ok(err.message.includes("Invalid JSON response"));
        assert.ok(err.message.includes("/bad-endpoint"));
        return true;
      }
    );
  } finally {
    global.fetch = originalFetch;
  }
});

test("callMethod wraps error with instance and method context", async () => {
  process.env.EVON_HOST = "http://example.com";
  process.env.EVON_USERNAME = "user";
  process.env.EVON_PASSWORD = "pass";

  const originalFetch = global.fetch;
  global.fetch = async (url) => {
    if (url.endsWith("/login")) {
      return new Response("", {
        status: 200,
        headers: { "x-elocs-token": "token-err" },
      });
    }
    return new Response("", { status: 500 });
  };

  try {
    const { callMethod } = await importFresh(API_CLIENT_URL);
    await assert.rejects(
      () => callMethod("SC1_M01.Light1", "SwitchOn", []),
      (err) => {
        assert.ok(err.message.includes("SwitchOn"));
        assert.ok(err.message.includes("SC1_M01.Light1"));
        return true;
      }
    );
  } finally {
    global.fetch = originalFetch;
  }
});

// Cross-language contract: the MCP server and the HA integration translate the same
// canonical (WS-native) method names to the same HTTP names. Parsing the Python file
// text is the pragmatic way to compare them without a Python runtime.
test("CANONICAL_TO_HTTP_METHOD matches WS_TO_HTTP_METHOD in custom_components/evon/ws_control.py", async () => {
  const { readFile } = await import("node:fs/promises");
  const { CANONICAL_TO_HTTP_METHOD } = await import(new URL("../dist/constants.js", import.meta.url).href);
  const py = await readFile(new URL("../custom_components/evon/ws_control.py", import.meta.url), "utf8");
  const block = /^WS_TO_HTTP_METHOD[^=]*=\s*\{([^}]*)\}/m.exec(py);
  assert.ok(block, "WS_TO_HTTP_METHOD dict not found in ws_control.py");
  const pyMap = Object.fromEntries([...block[1].matchAll(/"([^"]+)"\s*:\s*"([^"]+)"/g)].map((m) => [m[1], m[2]]));
  assert.ok(Object.keys(pyMap).length > 0, "no entries parsed from WS_TO_HTTP_METHOD");
  assert.deepEqual({ ...CANONICAL_TO_HTTP_METHOD }, pyMap);
});

test("callMethod translates canonical names in the URL and sends the params as the body", async () => {
  process.env.EVON_HOST = "http://example.com";
  process.env.EVON_USERNAME = "user";
  process.env.EVON_PASSWORD = "pass";

  const originalFetch = global.fetch;
  const seen = [];
  global.fetch = async (url, options = {}) => {
    if (String(url).endsWith("/login")) {
      return new Response("", { status: 200, headers: { "x-elocs-token": "tok" } });
    }
    seen.push({ path: new URL(String(url)).pathname, method: options.method, body: JSON.parse(options.body) });
    return new Response(JSON.stringify({ statusCode: 200, statusText: "OK", data: null }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  };
  try {
    const { callMethod } = await importFresh(API_CLIENT_URL);
    await callMethod("SC1_M01.Light1", "SwitchOn");
    await callMethod("SC1_M01.Light1", "BrightnessSetScaled", [40]);
    await callMethod("SC1_M09.Blind1", "SetPosition", [30]);
    await callMethod("SC1_M09.Blind1", "SetAngle", [50]);
    assert.deepEqual(seen, [
      { path: "/api/instances/SC1_M01.Light1/AmznTurnOn", method: "POST", body: [] },
      { path: "/api/instances/SC1_M01.Light1/AmznSetBrightness", method: "POST", body: [40] },
      { path: "/api/instances/SC1_M09.Blind1/AmznSetPercentage", method: "POST", body: [30] },
      { path: "/api/instances/SC1_M09.Blind1/SetAngle", method: "POST", body: [50] },
    ]);
  } finally {
    global.fetch = originalFetch;
  }
});
