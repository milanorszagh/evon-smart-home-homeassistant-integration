/**
 * Configuration and password encoding for Evon Smart Home MCP Server
 */

import { config } from "dotenv";
import { createHash } from "crypto";

// Load environment variables from .env file. quiet: true is mandatory — this is
// a stdio MCP server, and dotenv's "injected env ..." message would otherwise be
// the first bytes on stdout, corrupting the JSON-RPC stream (tests-mcp/stdio.test.js).
config({ quiet: true });

/**
 * Encode password for Evon API.
 * The x-elocs-password is computed as: Base64(SHA512(username + password))
 */
export function encodePassword(username: string, password: string): string {
  const combined = username + password;
  // codeql[js/insufficient-password-hash] Evon API protocol requires Base64(SHA512(user+pass)) — not password storage
  return createHash("sha512").update(combined, "utf8").digest("base64");
}

/**
 * Check if a password looks like it's already encoded.
 * Encoded passwords are Base64-encoded SHA512 hashes: 64 bytes = 88 base64
 * chars (valid base64 alphabet + padding "==").
 * Set EVON_PASSWORD_ENCODED=true to force treating the password as pre-encoded.
 */
export function isPasswordEncoded(password: string): boolean {
  return /^[A-Za-z0-9+/]{86}==$/.test(password);
}

// Environment configuration — read lazily so importing this module for
// utility functions (e.g. in tests) doesn't throw when env vars are unset.
/**
 * Normalise EVON_HOST: trim, drop trailing slashes (a trailing "/" would produce
 * "//api/..." paths) and require an http:// or https:// scheme. Returns undefined
 * when unset; throws on a value without a scheme.
 */
export function normalizeEvonHost(raw: string | undefined): string | undefined {
  const value = raw?.trim();
  if (!value) {
    return undefined;
  }
  if (!/^https?:\/\//i.test(value)) {
    throw new Error("EVON_HOST must start with http:// or https:// (e.g., http://192.168.1.x).");
  }
  return value.replace(/\/+$/, "");
}

let evonHostError: Error | null = null;
export const EVON_HOST = ((): string | undefined => {
  try {
    return normalizeEvonHost(process.env.EVON_HOST);
  } catch (error) {
    evonHostError = error as Error;
    return undefined;
  }
})();
export const EVON_USERNAME = process.env.EVON_USERNAME || "";

const EVON_PASSWORD_RAW = process.env.EVON_PASSWORD || "";
/**
 * Whether EVON_PASSWORD was set at all. EVON_PASSWORD below is the encoded value, and
 * the hash of an empty password is a valid-looking 88-character string, so a missing
 * password can only be detected here.
 */
export const EVON_PASSWORD_SET = EVON_PASSWORD_RAW.length > 0;
const forceEncoded = process.env.EVON_PASSWORD_ENCODED === "true";
const forceRaw = process.env.EVON_PASSWORD_ENCODED === "false";
export const EVON_PASSWORD =
  forceEncoded ? EVON_PASSWORD_RAW
  : forceRaw ? encodePassword(EVON_USERNAME, EVON_PASSWORD_RAW)
  : isPasswordEncoded(EVON_PASSWORD_RAW) ? EVON_PASSWORD_RAW
  : encodePassword(EVON_USERNAME, EVON_PASSWORD_RAW);

/**
 * Return EVON_HOST, throwing if it's unset. Call this before making API
 * requests rather than validating at import time.
 */
export function requireEvonHost(): string {
  if (evonHostError) {
    throw evonHostError;
  }
  if (!EVON_HOST) {
    throw new Error(
      "EVON_HOST environment variable is not set. " +
        "Set it to your Evon system URL (e.g., http://192.168.1.x).",
    );
  }
  return EVON_HOST;
}
