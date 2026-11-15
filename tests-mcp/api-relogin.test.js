// Re-login after an expired token, against a real loopback HTTP server.
//
// The controller answers an API call with an expired token with `302 Location: /login`
// (AGENTS.md, verified 2026-11-02). Node's fetch follows redirects by default and turns
// the call into `GET /login` (200, HTML), so only a real server shows whether the client
// actually sees the 302. A fetch stub would only test the stub.
import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";

const state = {
  logins: 0,
  apiPaths: [],
  // token value -> number of API calls still answered with a redirect
  expired: new Set(),
  htmlOnce: false,
  // When set, every redirect after the first is answered this many ms later, so a
  // second rejected request arrives after the first one's re-login has finished.
  staggerExpiredMs: 0,
  expiredAnswered: 0,
};

const server = http.createServer((req, res) => {
  if (req.url === "/login" && req.method === "POST") {
    state.logins += 1;
    res.writeHead(200, { "x-elocs-token": `t${state.logins}` });
    res.end();
    return;
  }
  if (req.url === "/login") {
    // What the controller serves when a browser follows the redirect
    res.writeHead(200, { "content-type": "text/html" });
    res.end("<html>login</html>");
    return;
  }
  state.apiPaths.push(req.url);
  const token = /token=([^;]+)/.exec(req.headers.cookie ?? "")?.[1];
  if (state.expired.has(token)) {
    const delay = state.expiredAnswered++ > 0 ? state.staggerExpiredMs : 0;
    setTimeout(() => {
      res.writeHead(302, { location: "/login" });
      res.end();
    }, delay);
    return;
  }
  if (state.htmlOnce) {
    state.htmlOnce = false;
    res.writeHead(200, { "content-type": "text/html" });
    res.end("<html>login</html>");
    return;
  }
  res.writeHead(200, { "content-type": "application/json" });
  res.end(JSON.stringify({ statusCode: 200, statusText: "OK", data: { token } }));
});

await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const { port } = server.address();

// dist/config.js reads the env once, at first import. The trailing slash is deliberate
// (MCP-13): it must not produce `//api/...` request paths.
process.env.EVON_HOST = `http://127.0.0.1:${port}/`;
process.env.EVON_USERNAME = "user";
process.env.EVON_PASSWORD = "pass";
delete process.env.EVON_PASSWORD_ENCODED;

const { apiRequest } = await import(new URL("../dist/api-client.js", import.meta.url).href);

test.after(() => server.close());

test("an expired token (302 -> /login) triggers one re-login and the request is retried", async () => {
  const first = await apiRequest("/instances/A");
  assert.deepEqual(first.data, { token: "t1" });
  assert.equal(state.logins, 1);

  state.expired.add("t1");
  const second = await apiRequest("/instances/A");
  assert.deepEqual(second.data, { token: "t2" }, "retried with the fresh token");
  assert.equal(state.logins, 2, "exactly one re-login");

  // The fresh token sticks: no further login for the next call.
  const third = await apiRequest("/instances/B");
  assert.deepEqual(third.data, { token: "t2" });
  assert.equal(state.logins, 2);
});

test("request paths do not contain a double slash when EVON_HOST ends with /", () => {
  assert.ok(state.apiPaths.length > 0);
  for (const p of state.apiPaths) {
    assert.ok(p.startsWith("/api/instances/"), `unexpected request path ${p}`);
  }
});

test("a non-JSON reply clears the cached token so the next call logs in again", async () => {
  const loginsBefore = state.logins;
  state.htmlOnce = true;
  await assert.rejects(apiRequest("/instances/C"), /Invalid JSON response/);
  const next = await apiRequest("/instances/C");
  assert.equal(state.logins, loginsBefore + 1, "the next call re-logged in");
  assert.deepEqual(next.data, { token: `t${loginsBefore + 1}` });
});

test("two requests rejected with the same old token cause one re-login, not two", async () => {
  // Bulk commands keep two requests in flight. The second rejection must not throw
  // away the token the first one just obtained (REVIEW-D4, same rule as NET-7).
  const seed = await apiRequest("/instances/E");
  const oldToken = seed.data.token;
  const loginsBefore = state.logins;
  state.expired.add(oldToken);
  state.expiredAnswered = 0;
  state.staggerExpiredMs = 200;
  try {
    const [a, b] = await Promise.all([apiRequest("/instances/E1"), apiRequest("/instances/E2")]);
    assert.equal(state.logins, loginsBefore + 1, "exactly one re-login for both requests");
    assert.deepEqual(a.data, b.data, "both retried with the same fresh token");
  } finally {
    state.staggerExpiredMs = 0;
    state.expired.delete(oldToken);
  }
});

test("a redirect after the re-login is an authentication failure, not a JSON error", async () => {
  // Every token the server will hand out is treated as expired.
  for (let i = 1; i <= 10; i++) state.expired.add(`t${i}`);
  await assert.rejects(apiRequest("/instances/D"), /Authentication failed after token refresh/);
  state.expired.clear();
});
