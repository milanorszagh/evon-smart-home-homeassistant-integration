import test from "node:test";
import assert from "node:assert/strict";

// Lives in its own file: index.test.js force-exits its process after 100 ms
// (importing index.js starts the MCP server), which would cut this test short.
test("stdout stays clean at startup even when a .env file is present (stdio JSON-RPC stream)", async () => {
  // dotenv logs "injecting env (N) from .env" unless quiet; on stdout that would
  // corrupt the MCP stdio transport. Spawn the real server in a temp cwd with a
  // .env file and assert nothing reaches stdout before the first request.
  const { spawn } = await import("node:child_process");
  const { mkdtemp, writeFile } = await import("node:fs/promises");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");

  const cwd = await mkdtemp(join(tmpdir(), "evon-mcp-"));
  await writeFile(join(cwd, ".env"), "SOME_VAR=value\n");

  const child = spawn(process.execPath, [new URL("../dist/index.js", import.meta.url).pathname], {
    cwd,
    env: { ...process.env, EVON_HOST: "http://example.com", EVON_USERNAME: "user", EVON_PASSWORD: "pass" },
    stdio: ["pipe", "pipe", "pipe"],
  });
  let stdout = "";
  let stderr = "";
  child.stdout.on("data", (chunk) => { stdout += chunk; });
  child.stderr.on("data", (chunk) => { stderr += chunk; });
  await new Promise((resolve) => setTimeout(resolve, 1500));
  child.kill("SIGTERM");
  await new Promise((resolve) => child.on("exit", resolve));

  assert.match(stderr, /running on stdio/, "server started");
  assert.equal(stdout, "", `stdout must carry only JSON-RPC, got: ${JSON.stringify(stdout)}`);
});

// A missing credential must stop the server at startup with a clear message. The
// password is hashed before use, and the hash of an empty password is still a valid
// 88-character value, so the check has to look at the raw variable (MCP-2).
async function startWithEnv(overrides) {
  const { spawn } = await import("node:child_process");
  const { mkdtemp } = await import("node:fs/promises");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");

  // Empty cwd: no developer .env can fill in the missing variable.
  const cwd = await mkdtemp(join(tmpdir(), "evon-mcp-env-"));
  const env = { ...process.env, EVON_HOST: "http://example.com", EVON_USERNAME: "user", EVON_PASSWORD: "pass" };
  delete env.EVON_PASSWORD_ENCODED;
  for (const [key, value] of Object.entries(overrides)) {
    if (value === undefined) delete env[key];
    else env[key] = value;
  }
  const child = spawn(process.execPath, [new URL("../dist/index.js", import.meta.url).pathname], {
    cwd,
    env,
    stdio: ["pipe", "pipe", "pipe"],
  });
  let stderr = "";
  child.stderr.on("data", (chunk) => { stderr += chunk; });
  const killer = setTimeout(() => child.kill("SIGKILL"), 5000);
  const code = await new Promise((resolve) => child.on("exit", (c) => resolve(c)));
  clearTimeout(killer);
  return { code, stderr };
}

for (const variable of ["EVON_PASSWORD", "EVON_USERNAME", "EVON_HOST"]) {
  test(`startup fails with exit code 1 when ${variable} is unset`, async () => {
    const { code, stderr } = await startWithEnv({ [variable]: undefined });
    assert.equal(code, 1, `expected exit code 1, stderr: ${stderr}`);
    assert.match(stderr, new RegExp(variable));
    assert.doesNotMatch(stderr, /running on stdio/);
  });
}

test("startup fails when EVON_HOST has no http(s) scheme (MCP-13)", async () => {
  const { code, stderr } = await startWithEnv({ EVON_HOST: "192.168.1.10" });
  assert.equal(code, 1, `expected exit code 1, stderr: ${stderr}`);
  assert.match(stderr, /EVON_HOST must start with http:\/\/ or https:\/\//);
});

test("startup fails when EVON_PASSWORD is empty", async () => {
  const { code, stderr } = await startWithEnv({ EVON_PASSWORD: "" });
  assert.equal(code, 1, `expected exit code 1, stderr: ${stderr}`);
  assert.match(stderr, /EVON_PASSWORD/);
});
