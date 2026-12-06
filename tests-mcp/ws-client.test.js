import test from "node:test";
import assert from "node:assert/strict";

const WS_CLIENT_URL = new URL("../dist/ws-client.js", import.meta.url);

// dist/config.js reads the env once, at first import; getWsClient() needs a host.
process.env.EVON_HOST = "http://localhost:9999";

async function importFresh(url) {
  const href = url.href + `?v=${Date.now()}-${Math.random()}`;
  return import(href);
}

test("T-H2: sequenceId resets to 1 after reconnect", async () => {
  const { EvonWsClient } = await importFresh(WS_CLIENT_URL);
  const client = new EvonWsClient("http://localhost:9999");
  assert.equal(client["sequenceId"], 1, "starts at 1");
  client["sequenceId"] = 500;
  assert.equal(client["sequenceId"], 500, "incremented");
  client["resetConnectionState"]();
  assert.equal(client["sequenceId"], 1, "reset to 1 after reconnect");
});

test("T-H3: resubscribeAll builds correct subscription list from Map", async () => {
  const { EvonWsClient } = await importFresh(WS_CLIENT_URL);
  const client = new EvonWsClient("http://localhost:9999");
  const callback = () => {};
  client["subscriptions"].set("light_1", callback);
  client["subscriptions"].set("blind_2", callback);
  const calls = [];
  client["call"] = async (method, args) => { calls.push({ method, args }); return null; };
  await client["resubscribeAll"]();
  assert.equal(calls.length, 1, "one RegisterValuesChanged call");
  assert.equal(calls[0].method, "RegisterValuesChanged");
  const [enable, subs, flag1, flag2] = calls[0].args;
  assert.equal(enable, true);
  assert.equal(flag1, true);
  assert.equal(flag2, true);
  const instanceIds = subs.map(s => s.Instanceid).sort();
  assert.deepEqual(instanceIds, ["blind_2", "light_1"]);
  for (const sub of subs) { assert.deepEqual(sub.Properties, []); }
});

test("T-H3: resubscribeAll is a no-op when no subscriptions exist", async () => {
  const { EvonWsClient } = await importFresh(WS_CLIENT_URL);
  const client = new EvonWsClient("http://localhost:9999");
  let callCount = 0;
  client["call"] = async () => { callCount++; return null; };
  await client["resubscribeAll"]();
  assert.equal(callCount, 0, "no call made when no subscriptions");
});

test("T-H4: disconnect during connect rejects connectPromise", async () => {
  const { EvonWsClient } = await importFresh(WS_CLIENT_URL);
  const client = new EvonWsClient("http://localhost:9999");
  client["login"] = () => new Promise(resolve => setTimeout(() => resolve("token"), 50));
  const connectPromise = client.connect();
  client.disconnect();
  await assert.rejects(connectPromise, /aborted/i);
});

test("T-H4: disconnectRequested flag resets on next connect", async () => {
  const { EvonWsClient } = await importFresh(WS_CLIENT_URL);
  const client = new EvonWsClient("http://localhost:9999");
  client["disconnectRequested"] = true;
  let flagDuringConnect;
  client["performConnect"] = async () => {
    flagDuringConnect = client["disconnectRequested"];
    throw new Error("stop here");
  };
  try { await client.connect(); } catch { /* Expected */ }
  assert.equal(flagDuringConnect, false, "flag reset at start of connect()");
});

// ---------------------------------------------------------------------------
// Liveness: ping/pong heartbeat (issue #12)
// ---------------------------------------------------------------------------

const CONSTANTS_URL = new URL("../dist/constants.js", import.meta.url);

function fakeSocket() {
  const handlers = {};
  return {
    readyState: 1, // WebSocket.OPEN
    pings: 0,
    terminated: 0,
    on(event, cb) { handlers[event] = cb; return this; },
    ping() { this.pings++; },
    terminate() { this.terminated++; this.readyState = 3; },
    close() { this.readyState = 3; },
    removeAllListeners() {},
    emit(event, ...args) { handlers[event]?.(...args); },
  };
}

async function heartbeatFixture(t) {
  t.mock.timers.enable({ apis: ["setInterval", "setTimeout"] });
  const { EvonWsClient } = await importFresh(WS_CLIENT_URL);
  const { WS_HEARTBEAT_INTERVAL_MS, WS_PONG_TIMEOUT_MS, WS_HEARTBEAT_RECONNECT_DELAY_MS } = await import(CONSTANTS_URL.href);
  const client = new EvonWsClient("http://localhost:9999");
  const ws = fakeSocket();
  client["ws"] = ws;
  client["connected"] = true;
  return { client, ws, WS_HEARTBEAT_INTERVAL_MS, WS_PONG_TIMEOUT_MS, WS_HEARTBEAT_RECONNECT_DELAY_MS };
}

test("T-L1: heartbeat pings on every interval while connected", async (t) => {
  const { client, ws, WS_HEARTBEAT_INTERVAL_MS } = await heartbeatFixture(t);
  client["startHeartbeat"]();
  t.mock.timers.tick(WS_HEARTBEAT_INTERVAL_MS);
  assert.equal(ws.pings, 1);
  ws.emit("pong");
  t.mock.timers.tick(WS_HEARTBEAT_INTERVAL_MS);
  assert.equal(ws.pings, 2);
  client["stopHeartbeat"]();
});

test("T-L2: a missing pong terminates the socket and marks the client disconnected", async (t) => {
  const { client, ws, WS_HEARTBEAT_INTERVAL_MS, WS_PONG_TIMEOUT_MS } = await heartbeatFixture(t);
  client["startHeartbeat"]();
  t.mock.timers.tick(WS_HEARTBEAT_INTERVAL_MS);
  assert.equal(ws.terminated, 0, "no terminate before the pong grace period");
  t.mock.timers.tick(WS_PONG_TIMEOUT_MS);
  assert.equal(ws.terminated, 1, "terminated after the pong grace period");
  assert.equal(client.isConnected(), false);
  client["stopHeartbeat"]();
});

test("T-L3: a pong within the grace period keeps the connection alive", async (t) => {
  const { client, ws, WS_HEARTBEAT_INTERVAL_MS, WS_PONG_TIMEOUT_MS } = await heartbeatFixture(t);
  client["startHeartbeat"]();
  t.mock.timers.tick(WS_HEARTBEAT_INTERVAL_MS);
  ws.emit("pong");
  t.mock.timers.tick(WS_PONG_TIMEOUT_MS);
  assert.equal(ws.terminated, 0);
  assert.equal(client.isConnected(), true);
  client["stopHeartbeat"]();
});

test("T-L4: disconnect() stops the heartbeat", async (t) => {
  const { client, ws, WS_HEARTBEAT_INTERVAL_MS } = await heartbeatFixture(t);
  client["startHeartbeat"]();
  client.disconnect();
  t.mock.timers.tick(WS_HEARTBEAT_INTERVAL_MS * 3);
  assert.equal(ws.pings, 0);
});

test("T-L5: after a heartbeat failure the client reconnects once", async (t) => {
  const { client, ws, WS_HEARTBEAT_INTERVAL_MS, WS_PONG_TIMEOUT_MS, WS_HEARTBEAT_RECONNECT_DELAY_MS } = await heartbeatFixture(t);
  let reconnects = 0;
  client["connect"] = async () => { reconnects++; };
  client["startHeartbeat"]();
  // Tick step by step: node:test mock timers do not run a timer that is
  // scheduled from inside a callback nested two levels deep within one tick().
  t.mock.timers.tick(WS_HEARTBEAT_INTERVAL_MS);
  t.mock.timers.tick(WS_PONG_TIMEOUT_MS);
  assert.equal(ws.terminated, 1);
  t.mock.timers.tick(WS_HEARTBEAT_RECONNECT_DELAY_MS);
  assert.equal(reconnects, 1, "one reconnect attempt after the grace period");
});

test("T-L6: no reconnect after a heartbeat failure when disconnect() was requested", async (t) => {
  const { client, ws, WS_HEARTBEAT_INTERVAL_MS, WS_PONG_TIMEOUT_MS, WS_HEARTBEAT_RECONNECT_DELAY_MS } = await heartbeatFixture(t);
  let reconnects = 0;
  client["connect"] = async () => { reconnects++; };
  client["startHeartbeat"]();
  t.mock.timers.tick(WS_HEARTBEAT_INTERVAL_MS);
  client["disconnectRequested"] = true;
  t.mock.timers.tick(WS_PONG_TIMEOUT_MS);
  assert.equal(ws.terminated, 1, "half-open socket is still torn down");
  t.mock.timers.tick(WS_HEARTBEAT_RECONNECT_DELAY_MS);
  assert.equal(reconnects, 0, "no reconnect when disconnect was requested");
  client["stopHeartbeat"]();
});

// ---------------------------------------------------------------------------
// Light helpers must use the CallMethods the controller actually acts on
// (SwitchOn / SwitchOff / BrightnessSetScaled), not SetValue property writes,
// which are acknowledged but do not drive the hardware (see docs/WEBSOCKET_API.md).
// ---------------------------------------------------------------------------

async function lightFixture() {
  const { EvonWsClient } = await importFresh(WS_CLIENT_URL);
  const client = new EvonWsClient("http://localhost:9999");
  const calls = [];
  client["callMethod"] = async (instanceId, method, params) => { calls.push({ instanceId, method, params }); return null; };
  client["setValue"] = async () => { throw new Error("setValue must not be used for light control"); };
  return { client, calls };
}

test("T-L7: setLightOn uses CallMethod SwitchOn / SwitchOff", async () => {
  const { client, calls } = await lightFixture();
  await client.setLightOn("SC1_M01.Light1", true);
  await client.setLightOn("SC1_M01.Light1", false);
  assert.deepEqual(calls.map((c) => c.method), ["SwitchOn", "SwitchOff"]);
  assert.deepEqual(calls[0].params ?? [], []);
});

test("T-L8: setLightBrightness uses CallMethod BrightnessSetScaled [level, 0] and clamps 0-100", async () => {
  const { client, calls } = await lightFixture();
  await client.setLightBrightness("SC1_M01.Light1", 75);
  await client.setLightBrightness("SC1_M01.Light1", 250);
  await client.setLightBrightness("SC1_M01.Light1", -5);
  assert.deepEqual(calls.map((c) => c.method), ["BrightnessSetScaled", "BrightnessSetScaled", "BrightnessSetScaled"]);
  assert.deepEqual(calls.map((c) => c.params), [[75, 0], [100, 0], [0, 0]]);
});

// ---------------------------------------------------------------------------
// Wire protocol and pending-request lifecycle against a real loopback WebSocket
// server (the ws package's WebSocketServer); the HTTP login is stubbed.
// ---------------------------------------------------------------------------

const { WebSocketServer } = await import("ws");
const { once } = await import("node:events");

const USER_DATA = { ID: "u1", Name: "User", ClassName: "System.User", Authorization: [] };

function sendConnected(sock) {
  sock.send(JSON.stringify(["Connected", {}, { _userData: USER_DATA }]));
}

function reply(sock, request, result = null) {
  sock.send(JSON.stringify(["Callback", { sequenceId: request.sequenceId, methodName: request.methodName, args: [result] }]));
}

async function startWsServer(t, onConnection) {
  const wss = new WebSocketServer({ port: 0, host: "127.0.0.1" });
  await once(wss, "listening");
  const sockets = [];
  wss.on("connection", (sock) => {
    sockets.push(sock);
    onConnection(sock, sockets.length - 1);
  });
  t.after(() => {
    for (const s of sockets) s.terminate();
    wss.close();
  });
  return { host: `http://127.0.0.1:${wss.address().port}`, sockets };
}

async function wsClientFor(t, host) {
  const { EvonWsClient } = await importFresh(WS_CLIENT_URL);
  const client = new EvonWsClient(host);
  client["login"] = async () => "tok";
  t.after(() => client.disconnect());
  return client;
}

function within(ms, promise, label) {
  return Promise.race([
    promise,
    new Promise((_, reject) => setTimeout(() => reject(new Error(`${label}: not settled within ${ms}ms`)), ms).unref()),
  ]);
}

test("WS: CallMethod is sent as instance.Method inside a CallWithReturn envelope and resolved by its Callback", async (t) => {
  const received = [];
  const { host } = await startWsServer(t, (sock) => {
    sendConnected(sock);
    sock.on("message", (data) => {
      const msg = JSON.parse(data.toString());
      received.push(msg);
      reply(sock, msg.request, "done");
    });
  });
  const client = await wsClientFor(t, host);
  await client.callMethod("SC1_M09.Blind2", "MoveToPosition", [30, 50]);
  assert.deepEqual(received, [
    {
      methodName: "CallWithReturn",
      request: { args: ["SC1_M09.Blind2.MoveToPosition", [30, 50]], methodName: "CallMethod", sequenceId: 1 },
    },
  ]);
  assert.equal(client["pendingRequests"].size, 0);
});

test("WS: connect() resolves on the Connected frame, not on an earlier message (MCP-15)", async (t) => {
  const { host } = await startWsServer(t, (sock) => {
    // An event before the handshake frame must not count as "connected".
    sock.send(JSON.stringify(["Event", { methodName: "ValuesChanged", args: [{ table: {} }] }]));
    setTimeout(() => sendConnected(sock), 100);
  });
  const client = await wsClientFor(t, host);
  await within(3000, client.connect(), "connect");
  assert.deepEqual(client.getUserData(), USER_DATA, "Connected frame was processed before connect() resolved");
});

test("WS: a close before the Connected frame rejects connect() right away (MCP-15)", async (t) => {
  const { host } = await startWsServer(t, (sock) => sock.close());
  const client = await wsClientFor(t, host);
  await within(3000, assert.rejects(client.connect(), /closed/i), "connect");
});

test("WS: a socket close rejects every pending request", async (t) => {
  const { host } = await startWsServer(t, (sock) => {
    sendConnected(sock);
    sock.on("message", () => setTimeout(() => sock.close(), 20));
  });
  const client = await wsClientFor(t, host);
  await client.connect();
  await within(3000, assert.rejects(client.callMethod("SC1_M01.Light1", "SwitchOn"), /closed/i), "pending call");
  assert.equal(client["pendingRequests"].size, 0);
});

test("WS: a request without a Callback times out and is removed from the pending map", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { EvonWsClient } = await importFresh(WS_CLIENT_URL);
  const { API_TIMEOUT_MS } = await import(CONSTANTS_URL.href);
  const client = new EvonWsClient("http://localhost:9999");
  const sent = [];
  client["ws"] = { readyState: 1, send: (m) => sent.push(JSON.parse(m)) };
  client["connected"] = true;
  const pending = client["callWithReturn"]("CallMethod", ["X.Open", []]);
  assert.equal(client["pendingRequests"].size, 1);
  t.mock.timers.tick(API_TIMEOUT_MS);
  await assert.rejects(pending, /WebSocket call timeout: CallMethod/);
  assert.equal(client["pendingRequests"].size, 0);
  assert.equal(sent[0].request.sequenceId, 1);
});

test("WS: events of a replaced socket do not touch the new socket's state (MCP-14)", async (t) => {
  let releaseSecond;
  const secondAnswered = new Promise((r) => { releaseSecond = r; });
  const { host, sockets } = await startWsServer(t, (sock, index) => {
    sendConnected(sock);
    sock.on("message", (data) => {
      const msg = JSON.parse(data.toString());
      if (index === 0) {
        reply(sock, msg.request);
      } else {
        // Hold the reply until the test releases it.
        secondAnswered.then(() => reply(sock, msg.request, "second"));
      }
    });
  });
  const client = await wsClientFor(t, host);
  await client.connect();
  const first = client["ws"];

  // Force a reconnect (e.g. after a heartbeat failure) while socket A is still open.
  client["connected"] = false;
  await client.connect();
  assert.notEqual(client["ws"], first, "a new socket was created");
  const call = client["call"]("CallMethod", ["SC1_M01.Light1.SwitchOn", []]);

  // The old socket now closes (late closing handshake) and sends a stray Callback
  // with the same sequence id as the new request.
  const strayCallback = JSON.stringify(["Callback", { sequenceId: 1, methodName: "CallMethod", args: ["stale"] }]);
  first.emit("message", Buffer.from(strayCallback));
  sockets[0].terminate();
  await new Promise((r) => setTimeout(r, 100));

  assert.equal(client.isConnected(), true, "old socket's close must not mark the client disconnected");
  assert.equal(client["pendingRequests"].size, 1, "the new socket's pending request survives");
  releaseSecond();
  assert.equal(await within(3000, call, "new request"), "second");
});

// ---------------------------------------------------------------------------
// Convenience wrappers
// ---------------------------------------------------------------------------

async function singletonWithStubs({ values = {} } = {}) {
  const mod = await importFresh(WS_CLIENT_URL);
  const client = mod.getWsClient();
  const calls = [];
  client.connect = async () => {};
  client.callMethod = async (instanceId, method, params = []) => { calls.push({ instanceId, method, params }); };
  client.getPropertyValues = async (subs) => {
    const out = {};
    for (const s of subs) if (values[s.Instanceid]) out[s.Instanceid] = values[s.Instanceid];
    return out;
  };
  return { mod, calls };
}

test("wsControlBlind keeps the current tilt when only a position is given (MCP-16)", async () => {
  const { mod, calls } = await singletonWithStubs({ values: { B1: { Position: 70, Angle: 40 } } });
  await mod.wsControlBlind("B1", { position: 30 });
  await mod.wsControlBlind("B1", { angle: 10 });
  await mod.wsControlBlind("B1", { position: 5, angle: 60 });
  assert.deepEqual(calls.map((c) => [c.method, c.params]), [
    ["MoveToPosition", [40, 30]],
    ["MoveToPosition", [10, 70]],
    ["MoveToPosition", [60, 5]],
  ]);
});

test("wsControlBlind refuses to guess when the current value cannot be read (MCP-16)", async () => {
  const { mod, calls } = await singletonWithStubs({ values: {} });
  await assert.rejects(mod.wsControlBlind("B1", { position: 30 }), /current angle/i);
  assert.deepEqual(calls, []);
});

test("wsControlBathroomRadiator off toggles only a radiator that is on", async () => {
  let { mod, calls } = await singletonWithStubs({ values: { R1: { Output: false } } });
  await mod.wsControlBathroomRadiator("R1", { on: false });
  assert.deepEqual(calls, [], "Switch on a radiator that is off would turn it on");

  ({ mod, calls } = await singletonWithStubs({ values: { R1: { Output: true } } }));
  await mod.wsControlBathroomRadiator("R1", { on: false });
  assert.deepEqual(calls.map((c) => c.method), ["Switch"]);

  ({ mod, calls } = await singletonWithStubs({ values: { R1: { Output: true } } }));
  await mod.wsControlBathroomRadiator("R1", { on: true });
  assert.deepEqual(calls.map((c) => c.method), ["SwitchOneTime"]);
});
