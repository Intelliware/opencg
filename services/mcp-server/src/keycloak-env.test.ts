// split-keycloak-env: the bundled Keycloak's secrets are refused in this service's
// environment outside dev and test, and warned about inside them.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  ConfigError,
  KEYCLOAK_ONLY_VARIABLES,
  devOnlyVariables,
  keycloakOnlyWarning,
  loadConfig,
} from "./config.js";

function exampleNames(): string[] {
  const text = readFileSync(new URL("../../../.env.keycloak.example", import.meta.url), "utf8");
  const names = new Set<string>();
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line || line.startsWith("#") || !line.includes("=")) continue;
    names.add((line.replace(/^export\s+/, "").split("=")[0] ?? "").trim());
  }
  return [...names].sort();
}

function message(env: Record<string, string>): string {
  try {
    loadConfig(env);
  } catch (err) {
    expect(err).toBeInstanceOf(ConfigError);
    return (err as Error).message;
  }
  throw new Error("loadConfig did not throw");
}

describe("Keycloak-only secrets", () => {
  it("lists exactly the names in .env.keycloak.example", () => {
    expect([...KEYCLOAK_ONLY_VARIABLES].sort()).toEqual(exampleNames());
  });

  it("refuses them outside dev and test, naming the variable and the migration section, never the value", () => {
    for (const environment of [undefined, "staging", "production"]) {
      const env: Record<string, string> = { OPENCG__KEYCLOAK__DB_PASSWORD: "real-looking-secret-123" };
      if (environment) env.OPENCG__ENVIRONMENT = environment;
      const msg = message(env);
      expect(msg).toMatch(/OPENCG__KEYCLOAK__DB_PASSWORD/);
      expect(msg).toMatch(/Moving Keycloak secrets to \.env\.keycloak/);
      expect(msg).not.toMatch(/real-looking-secret-123/);
    }
  });

  it("reports a moved dev-only value only with the migration message", () => {
    const msg = message({ OPENCG__ENVIRONMENT: "production", OPENCG__SMOKE__CLIENT_SECRET: "dev-only-smoke-secret" });
    expect(msg).toMatch(/Moving Keycloak secrets/);
    expect(msg).not.toMatch(/publicly known/);
    expect(devOnlyVariables({ OPENCG__SMOKE__CLIENT_SECRET: "dev-only-x" })).toEqual([]);
  });

  it("ignores an empty value", () => {
    expect(() =>
      loadConfig({ OPENCG__ENVIRONMENT: "production", OPENCG__KEYCLOAK__ADMIN_PASSWORD: "" }),
    ).not.toThrow();
  });

  it("only warns in dev and test, without the value", () => {
    for (const environment of ["dev", "test"]) {
      const env = { OPENCG__ENVIRONMENT: environment, OPENCG__IDP__BOB_PASSWORD: "dev-only-bob" };
      expect(() => loadConfig(env)).not.toThrow();
      const warning = keycloakOnlyWarning(env);
      expect(warning).toMatch(/OPENCG__IDP__BOB_PASSWORD/);
      expect(warning).not.toMatch(/dev-only-bob/);
    }
    expect(keycloakOnlyWarning({ OPENCG__ENVIRONMENT: "dev" })).toBeNull();
  });

  it("returns no warning outside dev and test, where loadConfig refuses instead", () => {
    for (const environment of ["staging", "production", undefined]) {
      const env = { OPENCG__ENVIRONMENT: environment, OPENCG__IDP__BOB_PASSWORD: "dev-only-bob" };
      expect(keycloakOnlyWarning(env)).toBeNull();
    }
  });

  it("names both example files in the dev-only message", () => {
    const msg = message({ OPENCG__ENVIRONMENT: "production", OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET: "dev-only-x" });
    expect(msg).toMatch(/\.env\.example/);
    expect(msg).toMatch(/\.env\.keycloak\.example/);
  });
});
