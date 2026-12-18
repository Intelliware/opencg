import { readFileSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

import { KEYCLOAK_ONLY_VARIABLES, authMode, keycloakOnlyWarning, oidcSettings, startupProblems } from "./config";

const OIDC = {
  OPENCG__AUTH__MODE: "oidc",
  OPENCG__AUTH__OIDC__ISSUER: "http://localhost:8380/realms/opencg",
  OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET: "s",
  OPENCG__ADMIN_UI__PUBLIC_URL: "http://localhost:3300",
};

describe("authMode", () => {
  it("defaults to none", () => {
    expect(authMode({})).toBe("none");
    expect(authMode({ OPENCG__AUTH__MODE: " " })).toBe("none");
  });

  it("rejects an unknown mode", () => {
    expect(() => authMode({ OPENCG__AUTH__MODE: "basic" })).toThrow(/OPENCG__AUTH__MODE/);
  });
});

describe("oidcSettings", () => {
  it("applies the documented defaults and defaults the internal URL to the issuer", () => {
    const s = oidcSettings({ OPENCG__AUTH__OIDC__ISSUER: "http://idp/realms/x/" });
    expect(s).toMatchObject({
      issuer: "http://idp/realms/x",
      internalUrl: "http://idp/realms/x",
      audience: "opencg",
      principalClaim: "preferred_username",
      rolesClaim: "roles",
      tenantClaim: "",
      clientId: "opencg-admin-ui",
    });
  });
});

describe("startupProblems", () => {
  it("accepts default none mode and a complete oidc config", () => {
    expect(startupProblems({})).toEqual([]);
    expect(startupProblems(OIDC)).toEqual([]);
  });

  it.each(["OPENCG__ADMIN_UI__PASSWORD", "OPENCG__MCP__OAUTH_PASSWORD"])(
    "refuses the removed stopgap %s and points to the migration docs",
    (key) => {
      const [problem] = startupProblems({ [key]: "pw" });
      expect(problem).toContain(key);
      expect(problem).toContain("docs/OPERATIONS.md");
    },
  );

  it("refuses dev-only values outside dev and test, naming the variable but not the value", () => {
    const [problem] = startupProblems({ ...OIDC, OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET: "dev-only-admin-ui-secret" });
    expect(problem).toContain("OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET");
    expect(problem).not.toContain("dev-only-admin-ui-secret");
  });

  it.each(["dev", "test"])("accepts dev-only values when OPENCG__ENVIRONMENT=%s", (environment) => {
    expect(
      startupProblems({ ...OIDC, OPENCG__ENVIRONMENT: environment, OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET: "dev-only-x" }),
    ).toEqual([]);
  });

  it("refuses an unknown mode", () => {
    expect(startupProblems({ OPENCG__AUTH__MODE: "open" })[0]).toContain("OPENCG__AUTH__MODE");
  });

  it("refuses none mode on a non-loopback bind address", () => {
    const [problem] = startupProblems({ OPENCG__BIND_ADDRESS: "0.0.0.0" });
    expect(problem).toContain("OPENCG__AUTH__MODE");
    expect(problem).toContain("OPENCG__BIND_ADDRESS");
    expect(startupProblems({ OPENCG__BIND_ADDRESS: "127.0.0.1" })).toEqual([]);
  });

  it("refuses oidc mode without an issuer, an explicitly empty audience or the client settings", () => {
    const problems = startupProblems({ OPENCG__AUTH__MODE: "oidc", OPENCG__AUTH__OIDC__AUDIENCE: "" });
    expect(problems.join("\n")).toContain("OPENCG__AUTH__OIDC__ISSUER");
    expect(problems.join("\n")).toContain("OPENCG__AUTH__OIDC__AUDIENCE");
    expect(problems.join("\n")).toContain("OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET");
    expect(problems.join("\n")).toContain("OPENCG__ADMIN_UI__PUBLIC_URL");
  });
});

describe("Keycloak-only secrets (split-keycloak-env)", () => {
  function exampleNames(): string[] {
    const text = readFileSync(path.resolve(__dirname, "../../../../../.env.keycloak.example"), "utf8");
    const names = new Set<string>();
    for (const raw of text.split("\n")) {
      const line = raw.trim();
      if (!line || line.startsWith("#") || !line.includes("=")) continue;
      names.add((line.replace(/^export\s+/, "").split("=")[0] ?? "").trim());
    }
    return [...names].sort();
  }

  it("lists exactly the names in .env.keycloak.example", () => {
    expect([...KEYCLOAK_ONLY_VARIABLES].sort()).toEqual(exampleNames());
  });

  it.each([undefined, "staging", "production"])(
    "refuses them when OPENCG__ENVIRONMENT=%s, naming the variable and the section, never the value",
    (environment) => {
      const env: Record<string, string> = { ...OIDC, OPENCG__KEYCLOAK__DB_PASSWORD: "real-looking-secret-123" };
      if (environment) env.OPENCG__ENVIRONMENT = environment;
      const problems = startupProblems(env);
      expect(problems).toHaveLength(1);
      expect(problems[0]).toContain("OPENCG__KEYCLOAK__DB_PASSWORD");
      expect(problems[0]).toContain("Moving Keycloak secrets to .env.keycloak");
      expect(problems.join(" ")).not.toContain("real-looking-secret-123");
    },
  );

  it("reports a moved dev-only value once, and other dev-only values separately", () => {
    const problems = startupProblems({
      ...OIDC,
      OPENCG__ENVIRONMENT: "production",
      OPENCG__KEYCLOAK__DB_PASSWORD: "dev-only-keycloak-db",
      OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET: "dev-only-admin-ui-secret",
    });
    expect(problems).toHaveLength(2);
    const [migration, devOnly] = problems;
    expect(migration).toContain("OPENCG__KEYCLOAK__DB_PASSWORD");
    expect(migration).toContain("Moving Keycloak secrets");
    expect(devOnly).toContain("OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET");
    expect(devOnly).not.toContain("OPENCG__KEYCLOAK__DB_PASSWORD");
    expect(devOnly).toContain(".env.example");
    expect(devOnly).toContain(".env.keycloak.example");
    expect(problems.join(" ")).not.toMatch(/dev-only-keycloak-db|dev-only-admin-ui-secret/);
  });

  it("ignores an empty value", () => {
    expect(startupProblems({ ...OIDC, OPENCG__ENVIRONMENT: "production", OPENCG__IDP__BOB_PASSWORD: "" })).toEqual([]);
  });

  it.each(["dev", "test"])("only warns when OPENCG__ENVIRONMENT=%s", (environment) => {
    const env = { ...OIDC, OPENCG__ENVIRONMENT: environment, OPENCG__SMOKE__CLIENT_SECRET: "dev-only-s" };
    expect(startupProblems(env)).toEqual([]);
    const warning = keycloakOnlyWarning(env);
    expect(warning).toContain("OPENCG__SMOKE__CLIENT_SECRET");
    expect(warning).not.toContain("dev-only-s");
    expect(keycloakOnlyWarning({ ...OIDC, OPENCG__ENVIRONMENT: environment })).toBeNull();
  });

  it("does not warn outside dev and test, where startupProblems refuses instead", () => {
    expect(keycloakOnlyWarning({ OPENCG__SMOKE__CLIENT_SECRET: "x" })).toBeNull();
  });
});
