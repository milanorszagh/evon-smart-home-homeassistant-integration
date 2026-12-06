/**
 * API client for Evon Smart Home
 */

import { EVON_USERNAME, EVON_PASSWORD, requireEvonHost } from "./config.js";
import { API_TIMEOUT_MS, CANONICAL_TO_HTTP_METHOD, TOKEN_VALIDITY_DAYS } from "./constants.js";
import { performLogin } from "./auth.js";
import type { ApiResponse } from "./types.js";

/** The controller answered with an HTTP error status, i.e. it received and rejected the request. */
export class ApiHttpError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiHttpError";
  }
}

/** True when `error` (or one of its causes) is an HTTP error reply from the controller. */
export function isHttpRejection(error: unknown): boolean {
  for (let e: unknown = error; e instanceof Error; e = e.cause) {
    if (e instanceof ApiHttpError) return true;
  }
  return false;
}

let currentToken: string | null = null;
let tokenExpiry: number = 0;
let pendingLogin: Promise<string> | null = null;

export async function login(): Promise<string> {
  if (currentToken && Date.now() < tokenExpiry - 60000) {
    return currentToken;
  }

  // Deduplicate concurrent login calls
  if (pendingLogin) {
    return pendingLogin;
  }

  pendingLogin = doLogin();
  try {
    return await pendingLogin;
  } finally {
    pendingLogin = null;
  }
}

/** Forget the cached token, but only if it is still the one that was rejected. */
function dropToken(rejected: string): void {
  if (currentToken === rejected) {
    currentToken = null;
  }
}

async function doLogin(): Promise<string> {
  const token = await performLogin(requireEvonHost(), EVON_USERNAME, EVON_PASSWORD);
  currentToken = token;
  tokenExpiry = Date.now() + TOKEN_VALIDITY_DAYS * 24 * 60 * 60 * 1000;
  return token;
}

/**
 * True when the controller rejected the token. An expired token is answered with
 * `302 Location: /login` (AGENTS.md, verified 2026-11-02), a bad one with 401. The
 * fetches run with `redirect: "manual"`: fetch would otherwise follow the 302, turn the
 * call into `GET /login` and hand back the login page with status 200.
 */
function isAuthRejection(response: Response): boolean {
  return response.status === 401 || (response.status >= 300 && response.status < 400);
}

async function fetchApi(endpoint: string, method: string, body: unknown, token: string): Promise<Response> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), API_TIMEOUT_MS);
  try {
    return await fetch(`${requireEvonHost()}/api${endpoint}`, {
      method,
      headers: {
        Cookie: `token=${token}`,
        "Content-Type": "application/json",
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
      redirect: "manual",
    });
  } catch (error: unknown) {
    if (error instanceof Error && error.name === "AbortError") {
      throw new Error(`API request timeout after ${API_TIMEOUT_MS}ms: ${endpoint}`, { cause: error });
    }
    throw error;
  } finally {
    clearTimeout(timeoutId);
  }
}

export async function apiRequest<T>(
  endpoint: string,
  method: "GET" | "POST" | "PUT" = "GET",
  body?: unknown
): Promise<ApiResponse<T>> {
  let usedToken = await login();
  let response = await fetchApi(endpoint, method, body, usedToken);

  // Token expired or rejected: drop it, log in once and retry with a fresh timeout.
  // Only drop the token this request was sent with: with two requests in flight the
  // other one may already have logged in again, and its fresh token must survive.
  if (isAuthRejection(response)) {
    dropToken(usedToken);
    usedToken = await login();
    response = await fetchApi(endpoint, method, body, usedToken);

    // Detect re-auth failure after retry (prevents infinite retry loops)
    if (isAuthRejection(response)) {
      dropToken(usedToken);
      throw new Error(`Authentication failed after token refresh: ${endpoint}`);
    }
  }

  if (!response.ok) {
    throw new ApiHttpError(`API request failed: ${response.status}`, response.status);
  }

  let json: unknown;
  try {
    json = await response.json();
  } catch {
    // A login page or other non-JSON body usually means the session is gone; do not
    // keep reusing the cached token for the rest of its (long) lifetime.
    dropToken(usedToken);
    throw new Error(`Invalid JSON response from ${endpoint}`);
  }

  // Basic runtime shape validation
  if (json === null || typeof json !== "object") {
    throw new Error(
      `Unexpected response shape from ${endpoint}: expected an object or array, got ${typeof json}`
    );
  }
  if (Array.isArray(json)) {
    // Every caller reads `.data`; wrap a bare list instead of returning `undefined` there.
    return { statusCode: response.status, statusText: response.statusText, data: json as T };
  }
  if (!("data" in json) && !("statusCode" in json)) {
    throw new Error(
      `Unexpected response shape from ${endpoint}: missing expected properties (data, statusCode)`
    );
  }

  return json as ApiResponse<T>;
}

export async function callMethod(
  instanceId: string,
  methodName: string,
  params: unknown[] = []
): Promise<ApiResponse<unknown>> {
  // Translate canonical WS-native name to HTTP API name
  const httpMethod = CANONICAL_TO_HTTP_METHOD[methodName] ?? methodName;
  try {
    return await apiRequest(`/instances/${instanceId}/${httpMethod}`, "POST", params);
  } catch (error) {
    if (error instanceof Error) {
      throw new Error(`${methodName} on ${instanceId}: ${error.message}`, { cause: error });
    }
    throw error;
  }
}
