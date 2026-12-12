/**
 * A short ID to quote for an error with no server digest: enough to find the
 * console line, short enough to read out. randomUUID exists only in secure
 * contexts, and an air-gapped deployment may serve the admin UI over plain
 * HTTP on an internal host name, so it falls back to getRandomValues.
 */
export function generateReference(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID().slice(0, 8);
  return Array.from(crypto.getRandomValues(new Uint8Array(4)), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
