// Env-only config loader for the TS MCP server (the source of truth is
// opencg.yaml consumed by the Python services; the MCP server reads the same
// variables). `loadConfig` also runs the startup safety checks of
// add-identity-and-opa (design D1, D1a, D12): any unsafe combination throws a
// `ConfigError` naming the variable, and `index.ts` exits non-zero with it.

import { readFileSync } from "node:fs";

export type AuthMode = "none" | "oidc";
export type Environment = "dev" | "test" | "staging" | "production";

export interface OidcConfig {
  /** Public issuer, checked against `iss` and advertised in resource metadata. */
  issuer: string;
  /** Where discovery and JWKS are fetched from; defaults to the issuer. */
  internalUrl: string | null;
  audience: string;
  principalClaim: string;
  /** Dotted path, e.g. `roles` or `realm_access.roles`. */
  rolesClaim: string;
  /** Empty → the configured tenant. */
  tenantClaim: string | null;
}

export interface ApiKeyEntry {
  name: string;
  /** Lowercase hex SHA-256 of the full raw key, including its `ock_` prefix. */
  key_sha256: string;
  principal: string;
  roles: string[];
}

export interface McpConfig {
  tenant: string;
  /** Stub identity: used in `none` mode and for the legacy HTTP token. */
  identity: { principal: string; roles: string[] };
  pipelineUrl: string;
  port: number;
  /** Public base URL (e.g. the ngrok HTTPS URL), used in resource metadata. */
  publicUrl: string;
  environment: Environment;
  authMode: AuthMode;
  /** Set only in `oidc` mode. */
  oidc: OidcConfig | null;
  /** Named API keys (accepted only in `dev`). */
  apiKeys: ApiKeyEntry[];
  /** Legacy dev-only API key `mcp-http-token`. null = not configured. */
  httpToken: string | null;
  /** Bearer credential for the stdio transport in `oidc` mode. */
  stdioToken: string | null;
  /** `opencg/lookup_graph` is offered (OPENCG__MCP__GRAPH_LOOKUP, default on). */
  graphLookup: boolean;
}

export const MIGRATION_DOC = "the migration section of docs/OPERATIONS.md";

export class ConfigError extends Error {}

const ENVIRONMENTS: readonly Environment[] = ["dev", "test", "staging", "production"];
const LOOPBACK = new Set(["127.0.0.1", "::1", "localhost", "[::1]"]);

type Env = NodeJS.ProcessEnv;

function str(env: Env, name: string): string {
  return (env[name] ?? "").trim();
}

function withDefault(env: Env, name: string, fallback: string): string {
  return str(env, name) || fallback;
}

/**
 * A strict on/off switch: unset or empty gives `fallback`; `true` or `false` in
 * any case; anything else refuses to start, so a typo can't leave a tool on.
 */
function bool(env: Env, name: string, fallback: boolean): boolean {
  const value = str(env, name).toLowerCase();
  if (value === "") return fallback;
  if (value === "true") return true;
  if (value === "false") return false;
  throw new ConfigError(`${name} must be true or false (got ${JSON.stringify(env[name])})`);
}

function csv(value: string): string[] {
  return value
    .split(",")
    .map((r) => r.trim())
    .filter(Boolean);
}

/** Parse an `OPENCG__AUTH__API_KEYS_FILE` JSON array of `{name, key_sha256, principal, roles}`. */
export function parseApiKeys(raw: string, source = "OPENCG__AUTH__API_KEYS_FILE"): ApiKeyEntry[] {
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    throw new ConfigError(`${source}: not valid JSON`);
  }
  if (!Array.isArray(data)) throw new ConfigError(`${source}: expected a JSON array`);
  return data.map((item: unknown, i) => {
    const e = (item ?? {}) as Record<string, unknown>;
    const name = typeof e.name === "string" ? e.name.trim() : "";
    const hash = typeof e.key_sha256 === "string" ? e.key_sha256.trim().toLowerCase() : "";
    const principal = typeof e.principal === "string" ? e.principal.trim() : "";
    const roles = Array.isArray(e.roles) ? e.roles.filter((r): r is string => typeof r === "string") : null;
    if (!name || !principal || roles === null || !/^[0-9a-f]{64}$/.test(hash)) {
      throw new ConfigError(
        `${source}: entry ${i} must have name, principal, roles[] and a 64-hex key_sha256`,
      );
    }
    return { name, key_sha256: hash, principal, roles };
  });
}

export const DEV_ONLY_PREFIX = "dev-only-";

/**
 * The bundled Keycloak's secrets (split-keycloak-env). They live in `.env.keycloak`,
 * which no openCG service receives; one in this service's environment means `.env`
 * still holds it. Must equal the names in `.env.keycloak.example` (a test checks).
 */
export const KEYCLOAK_ONLY_VARIABLES: readonly string[] = [
  "OPENCG__DEMO__PASSWORD",
  "OPENCG__IDP__ALICE_PASSWORD",
  "OPENCG__IDP__BOB_PASSWORD",
  "OPENCG__IDP__CAROL_PASSWORD",
  "OPENCG__IDP__DAVE_PASSWORD",
  "OPENCG__KEYCLOAK__ADMIN_PASSWORD",
  "OPENCG__KEYCLOAK__DB_PASSWORD",
  "OPENCG__SMOKE_ACME__CLIENT_SECRET",
  "OPENCG__SMOKE_LEGAL__CLIENT_SECRET",
  "OPENCG__SMOKE_PRUNE__CLIENT_SECRET",
  "OPENCG__SMOKE_READER__CLIENT_SECRET",
  "OPENCG__SMOKE__CLIENT_SECRET",
];
export const KEYCLOAK_ENV_MIGRATION_DOC =
  "docs/OPERATIONS.md, section 'Moving Keycloak secrets to .env.keycloak'";

/**
 * openCG/Keycloak variables still holding a published `dev-only-*` value. The
 * Keycloak-only variables are left to `keycloakOnlyVariables`.
 */
export function devOnlyVariables(env: Env): string[] {
  return Object.entries(env)
    .filter(
      ([k, v]) =>
        (k.startsWith("OPENCG__") || k.startsWith("KC_")) &&
        !KEYCLOAK_ONLY_VARIABLES.includes(k) &&
        (v ?? "").trim().startsWith(DEV_ONLY_PREFIX),
    )
    .map(([k]) => k)
    .sort();
}

/** Bundled-Keycloak secrets set (non-empty) in this service's environment. */
export function keycloakOnlyVariables(env: Env): string[] {
  return KEYCLOAK_ONLY_VARIABLES.filter((k) => (env[k] ?? "").trim().length > 0).sort();
}

/** The refusal or warning text for Keycloak-only variables. Names only, never values. */
export function keycloakOnlyMessage(names: string[], environment: string): string {
  const action =
    environment === "dev" || environment === "test"
      ? "Allowed only because OPENCG__ENVIRONMENT is dev or test"
      : "Refusing to start";
  return (
    `${names.join(", ")} reached this service, which never uses them: they are the bundled ` +
    `Keycloak's secrets and belong in .env.keycloak, which only Keycloak and Postgres read, ` +
    `not in .env. Without the bundled Keycloak, delete these lines from .env; with it, move them ` +
    `to .env.keycloak. ${action} (OPENCG__ENVIRONMENT=${environment}). ` +
    `See ${KEYCLOAK_ENV_MIGRATION_DOC}.`
  );
}

/**
 * The startup warning for Keycloak-only secrets in dev and test, or null.
 * `loadConfig` refuses them outside dev and test. Names only, never values.
 */
export function keycloakOnlyWarning(env: Env = process.env): string | null {
  const environment = withDefault(env, "OPENCG__ENVIRONMENT", "production");
  if (environment !== "dev" && environment !== "test") return null;
  const names = keycloakOnlyVariables(env);
  return names.length > 0 ? keycloakOnlyMessage(names, environment) : null;
}

export function loadConfig(env: Env = process.env): McpConfig {
  // D12: removed stopgap settings must not silently turn a deployment open.
  if (str(env, "OPENCG__MCP__OAUTH_PASSWORD")) {
    throw new ConfigError(
      `OPENCG__MCP__OAUTH_PASSWORD is set, but the stopgap shared-password OAuth gate was removed. ` +
        `Unset it and configure OPENCG__AUTH__MODE=oidc with your IdP; see ${MIGRATION_DOC}.`,
    );
  }

  const rawMode = withDefault(env, "OPENCG__AUTH__MODE", "none");
  if (rawMode !== "none" && rawMode !== "oidc") {
    throw new ConfigError(`OPENCG__AUTH__MODE must be "none" or "oidc", got "${rawMode}"`);
  }
  const authMode: AuthMode = rawMode;

  const rawEnv = withDefault(env, "OPENCG__ENVIRONMENT", "production");
  if (!(ENVIRONMENTS as readonly string[]).includes(rawEnv)) {
    throw new ConfigError(
      `OPENCG__ENVIRONMENT must be one of ${ENVIRONMENTS.join(", ")}, got "${rawEnv}"`,
    );
  }
  const environment = rawEnv as Environment;

  // split-keycloak-env: the bundled Keycloak's secrets belong in .env.keycloak. Before
  // the dev-only check, so a moved variable gets the migration message. Dev and test
  // only warn (keycloakOnlyWarning, logged by index.ts).
  if (environment !== "dev" && environment !== "test") {
    const moved = keycloakOnlyVariables(env);
    if (moved.length > 0) throw new ConfigError(keycloakOnlyMessage(moved, environment));
  }

  // Review fix: `.env.example` and `.env.keycloak.example` ship publicly known
  // `dev-only-*` values; refuse them outside dev and test. Names only, never the values.
  if (environment !== "dev" && environment !== "test") {
    const leaked = devOnlyVariables(env);
    if (leaked.length > 0) {
      throw new ConfigError(
        `${leaked.join(", ")} still set to the publicly known "${DEV_ONLY_PREFIX}*" value from ` +
          `.env.example or .env.keycloak.example, but OPENCG__ENVIRONMENT=${environment}. ` +
          `Set real secrets, or OPENCG__ENVIRONMENT=dev for local use.`,
      );
    }
  }

  const bindAddress = str(env, "OPENCG__BIND_ADDRESS");
  if (authMode === "none" && bindAddress && !LOOPBACK.has(bindAddress.toLowerCase())) {
    throw new ConfigError(
      `OPENCG__AUTH__MODE=none with OPENCG__BIND_ADDRESS=${bindAddress} would expose an ` +
        `unauthenticated server; bind to loopback or set OPENCG__AUTH__MODE=oidc`,
    );
  }

  let oidc: OidcConfig | null = null;
  if (authMode === "oidc") {
    const issuer = str(env, "OPENCG__AUTH__OIDC__ISSUER");
    if (!issuer) throw new ConfigError("OPENCG__AUTH__MODE=oidc requires OPENCG__AUTH__OIDC__ISSUER");
    // AUDIENCE defaults to `opencg` only when unset; set-but-empty is refused.
    const audience =
      env.OPENCG__AUTH__OIDC__AUDIENCE === undefined ? "opencg" : str(env, "OPENCG__AUTH__OIDC__AUDIENCE");
    if (!audience) throw new ConfigError("OPENCG__AUTH__MODE=oidc requires OPENCG__AUTH__OIDC__AUDIENCE");
    oidc = {
      issuer,
      internalUrl: str(env, "OPENCG__AUTH__OIDC__INTERNAL_URL") || null,
      audience,
      principalClaim: withDefault(env, "OPENCG__AUTH__OIDC__PRINCIPAL_CLAIM", "preferred_username"),
      rolesClaim: withDefault(env, "OPENCG__AUTH__OIDC__ROLES_CLAIM", "roles"),
      tenantClaim: str(env, "OPENCG__AUTH__OIDC__TENANT_CLAIM") || null,
    };
  }

  // D1a: API keys and the legacy HTTP token exist only in `dev`.
  const keysFile = str(env, "OPENCG__AUTH__API_KEYS_FILE");
  let apiKeys: ApiKeyEntry[] = [];
  if (keysFile) {
    if (environment !== "dev") {
      throw new ConfigError(
        `OPENCG__AUTH__API_KEYS_FILE is set but API keys are allowed only when OPENCG__ENVIRONMENT=dev ` +
          `(current: ${environment}); unset it or use the IdP's client-credentials grant`,
      );
    }
    let raw: string;
    try {
      raw = readFileSync(keysFile, "utf8");
    } catch {
      throw new ConfigError(`OPENCG__AUTH__API_KEYS_FILE: cannot read ${keysFile}`);
    }
    apiKeys = parseApiKeys(raw);
  }
  const httpToken = str(env, "OPENCG__MCP__HTTP_TOKEN") || null;
  if (httpToken && environment !== "dev") {
    throw new ConfigError(
      `OPENCG__MCP__HTTP_TOKEN is set but it is accepted only when OPENCG__ENVIRONMENT=dev ` +
        `(current: ${environment}); unset it and use the IdP's client-credentials grant, see ${MIGRATION_DOC}`,
    );
  }

  const port = withDefault(env, "OPENCG__MCP__PORT", "8080");
  return {
    tenant: withDefault(env, "OPENCG__TENANT", "default"),
    identity: {
      principal: withDefault(env, "OPENCG__IDENTITY__PRINCIPAL", "local-dev"),
      roles: csv(withDefault(env, "OPENCG__IDENTITY__ROLES", "admin,reader")),
    },
    pipelineUrl: withDefault(env, "OPENCG__PIPELINE__URL", "http://pipeline:8000"),
    port: Number(port),
    publicUrl: (str(env, "OPENCG__MCP__PUBLIC_URL") || `http://localhost:${port}`).replace(/\/+$/, ""),
    environment,
    authMode,
    oidc,
    apiKeys,
    httpToken,
    stdioToken: str(env, "OPENCG__MCP__STDIO_TOKEN") || null,
    graphLookup: bool(env, "OPENCG__MCP__GRAPH_LOOKUP", true),
  };
}
