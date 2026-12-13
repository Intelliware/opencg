// Auth settings for the admin UI, read from the same OPENCG__AUTH__* variables
// as every other openCG service (design D1, D3, D6).

export type AuthMode = "none" | "oidc";

type Env = Record<string, string | undefined>;

const MODES: readonly AuthMode[] = ["none", "oidc"];
const LOOPBACK = new Set(["127.0.0.1", "::1", "localhost"]);
const REMOVED_STOPGAPS = ["OPENCG__ADMIN_UI__PASSWORD", "OPENCG__MCP__OAUTH_PASSWORD"] as const;
const MIGRATION_DOC = "the migration section of docs/OPERATIONS.md";
// `.env.example` and `.env.keycloak.example` ship publicly known `dev-only-*` values;
// refused outside dev and test.
const DEV_ONLY_PREFIX = "dev-only-";
const DEV_ONLY_ENVIRONMENTS = new Set(["dev", "test"]);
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

function keycloakOnlyVariables(env: Env): string[] {
  return KEYCLOAK_ONLY_VARIABLES.filter((k) => value(env, k) !== undefined).sort();
}

function keycloakOnlyMessage(names: string[], environment: string): string {
  const action = DEV_ONLY_ENVIRONMENTS.has(environment)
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
 * `startupProblems` refuses them outside dev and test. Names only, never values.
 */
export function keycloakOnlyWarning(env: Env = process.env): string | null {
  const environment = value(env, "OPENCG__ENVIRONMENT") ?? "production";
  if (!DEV_ONLY_ENVIRONMENTS.has(environment)) return null;
  const names = keycloakOnlyVariables(env);
  return names.length > 0 ? keycloakOnlyMessage(names, environment) : null;
}

function value(env: Env, key: string): string | undefined {
  const raw = env[key];
  if (raw === undefined) return undefined;
  const trimmed = raw.trim();
  return trimmed.length > 0 ? trimmed : undefined;
}

/**
 * `OPENCG__ENVIRONMENT`, where unset means `production`: a forgotten line fails
 * safe. Dev-only features are allowed in named environments, never denied in one.
 */
export function deploymentEnvironment(env: Env = process.env): string {
  return value(env, "OPENCG__ENVIRONMENT") ?? "production";
}

/** True in the environments where dev-only features and secrets are allowed. */
export function isDevEnvironment(env: Env = process.env): boolean {
  return DEV_ONLY_ENVIRONMENTS.has(deploymentEnvironment(env));
}

/** `OPENCG__AUTH__MODE`, default `none`. Throws on an unknown value. */
export function authMode(env: Env = process.env): AuthMode {
  const mode = value(env, "OPENCG__AUTH__MODE") ?? "none";
  if (!(MODES as readonly string[]).includes(mode)) {
    throw new Error(`OPENCG__AUTH__MODE must be "oidc" or "none", got "${mode}"`);
  }
  return mode as AuthMode;
}

export interface OidcSettings {
  /** Public issuer: checked against `iss`, base of browser redirects. */
  issuer: string;
  /** Where server-side code reaches the issuer (discovery, token, JWKS). */
  internalUrl: string;
  audience: string;
  principalClaim: string;
  rolesClaim: string;
  /** Claim holding the caller's tenant; empty when the deployment sets none (display only). */
  tenantClaim: string;
  clientId: string;
  clientSecret?: string;
  /** The admin UI's own public origin, e.g. http://localhost:3300. */
  publicUrl: string;
  scope: string;
}

function stripSlash(url: string): string {
  return url.replace(/\/+$/, "");
}

export function oidcSettings(env: Env = process.env): OidcSettings {
  const issuer = stripSlash(value(env, "OPENCG__AUTH__OIDC__ISSUER") ?? "");
  return {
    issuer,
    internalUrl: stripSlash(value(env, "OPENCG__AUTH__OIDC__INTERNAL_URL") ?? issuer),
    audience: value(env, "OPENCG__AUTH__OIDC__AUDIENCE") ?? "opencg",
    principalClaim: value(env, "OPENCG__AUTH__OIDC__PRINCIPAL_CLAIM") ?? "preferred_username",
    rolesClaim: value(env, "OPENCG__AUTH__OIDC__ROLES_CLAIM") ?? "roles",
    tenantClaim: value(env, "OPENCG__AUTH__OIDC__TENANT_CLAIM") ?? "",
    clientId: value(env, "OPENCG__ADMIN_UI__OIDC__CLIENT_ID") ?? "opencg-admin-ui",
    clientSecret: value(env, "OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET"),
    publicUrl: stripSlash(value(env, "OPENCG__ADMIN_UI__PUBLIC_URL") ?? "http://localhost:3000"),
    scope: "openid profile email",
  };
}

export function valkeyUrl(env: Env = process.env): string {
  return value(env, "OPENCG__VALKEY__URL") ?? "redis://valkey:6379/0";
}

/** The redirect URI registered with the IdP. */
export function callbackUrl(settings: OidcSettings): string {
  return `${settings.publicUrl}/api/auth/callback`;
}

/**
 * Configuration the admin UI refuses to start with (design D1, D12). Each
 * message names the offending variable.
 */
export function startupProblems(env: Env = process.env): string[] {
  const problems: string[] = [];
  for (const key of REMOVED_STOPGAPS) {
    if (value(env, key) !== undefined) {
      problems.push(
        `${key} is set, but the shared-password stopgap was removed. Unset it and follow the ` +
          `steps in ${MIGRATION_DOC}.`,
      );
    }
  }
  const environment = deploymentEnvironment(env);
  if (!isDevEnvironment(env)) {
    // split-keycloak-env: Keycloak-only secrets get the migration message, and only it.
    const moved = keycloakOnlyVariables(env);
    if (moved.length > 0) problems.push(keycloakOnlyMessage(moved, environment));
    const leaked = Object.keys(env)
      .filter(
        (k) =>
          (k.startsWith("OPENCG__") || k.startsWith("KC_")) &&
          !KEYCLOAK_ONLY_VARIABLES.includes(k) &&
          (value(env, k) ?? "").startsWith(DEV_ONLY_PREFIX),
      )
      .sort();
    if (leaked.length > 0) {
      problems.push(
        `${leaked.join(", ")} still set to the publicly known "${DEV_ONLY_PREFIX}*" value from .env.example ` +
          `or .env.keycloak.example, but OPENCG__ENVIRONMENT=${environment}. Set real secrets, or ` +
          `OPENCG__ENVIRONMENT=dev for local use.`,
      );
    }
  }
  let mode: AuthMode;
  try {
    mode = authMode(env);
  } catch (error) {
    problems.push((error as Error).message);
    return problems;
  }
  if (mode === "none") {
    const bind = value(env, "OPENCG__BIND_ADDRESS");
    if (bind !== undefined && !LOOPBACK.has(bind)) {
      problems.push(
        `OPENCG__AUTH__MODE=none with OPENCG__BIND_ADDRESS=${bind}: the unauthenticated admin UI ` +
          "may only bind to a loopback address. Use OPENCG__AUTH__MODE=oidc or a loopback bind.",
      );
    }
    return problems;
  }
  if (value(env, "OPENCG__AUTH__OIDC__ISSUER") === undefined) {
    problems.push("OPENCG__AUTH__MODE=oidc requires OPENCG__AUTH__OIDC__ISSUER.");
  }
  if (env.OPENCG__AUTH__OIDC__AUDIENCE !== undefined && value(env, "OPENCG__AUTH__OIDC__AUDIENCE") === undefined) {
    problems.push("OPENCG__AUTH__MODE=oidc requires a non-empty OPENCG__AUTH__OIDC__AUDIENCE.");
  }
  if (value(env, "OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET") === undefined) {
    problems.push("OPENCG__AUTH__MODE=oidc requires OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET.");
  }
  if (value(env, "OPENCG__ADMIN_UI__PUBLIC_URL") === undefined) {
    problems.push("OPENCG__AUTH__MODE=oidc requires OPENCG__ADMIN_UI__PUBLIC_URL (the callback base).");
  }
  return problems;
}
