// Unit test for e2e/dotenv.ts (run by vitest, not Playwright: no .spec/.test suffix).
// The cases are the ones recorded from `docker compose config` in phase 0b and
// tested for scripts/keycloak-env.sh in scripts/tests/test_keycloak_env.py.
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { EnvFileError, parseEnvFile, settingFrom } from "./dotenv";

interface ComposeCase {
  name: string;
  files: string[];
  shell: Record<string, string>;
  variable: string;
  expected: string | null;
  unset?: boolean;
}

// Values Docker Compose itself resolved (scripts/tests/fixtures/generate_compose_env_cases.py).
const COMPOSE_CASES: ComposeCase[] = JSON.parse(
  readFileSync(path.resolve(__dirname, "../../../scripts/tests/fixtures/compose-env-cases.json"), "utf8"),
).cases;

describe("parseEnvFile matches Docker Compose", () => {
  it.each(COMPOSE_CASES.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    const resolve = () => {
      let earlier: Record<string, string> = {};
      let last: Record<string, string> = {};
      for (const body of c.files) {
        last = parseEnvFile(`${body}\n`, c.shell, earlier);
        earlier = { ...earlier, ...last };
      }
      return last[c.variable];
    };
    if (c.unset) expect(resolve()).toBeUndefined();
    else if (c.expected === null) expect(resolve).toThrow(EnvFileError);
    else expect(resolve()).toBe(c.expected);
  });

  it("never puts a value in an error", () => {
    for (const c of COMPOSE_CASES.filter((x) => x.expected === null && !x.unset)) {
      try {
        for (const body of c.files) parseEnvFile(`${body}\n`, c.shell);
      } catch (err) {
        expect(String(err)).not.toContain("dummy-secret");
      }
    }
  });
});

describe("parseEnvFile", () => {
  it.each([
    ["A=plain", "plain"],
    ["export A=exported", "exported"],
    ["   A=indented", "indented"],
    ["export  A = spaced eq", "spaced eq"],
    ['A="dq value"', "dq value"],
    ["A='sq value'", "sq value"],
    ['A="a\\"b"', 'a"b'],
    ['A="a\\\\b"', "a\\b"],
    ["A=crlf\r", "crlf"],
    ["A=val # comment", "val"],
    ["A=x#y", "x#y"],
    ["A= spaced ", "spaced"],
    ["A=", ""],
    ['A=""', ""],
    ["A=''", ""],
    ["A=a=b", "a=b"],
    ["A='it\\'s'", "it's"],
    // Compose keeps a comment that directly follows `=` and spaces as the value.
    ["A= # comment", "# comment"],
    ["A=#val", "#val"],
  ])("%j gives %j", (line, value) => {
    expect(parseEnvFile(`${line}\n`).A).toBe(value);
  });

  it("never finds a variable on Object.prototype", () => {
    const env = parseEnvFile("A=${constructor:-fb}|${toString-unset}|${__proto__:+set}\nhasOwnProperty\n", {});
    expect(env.A).toBe("fb|unset|");
    expect(Object.hasOwn(env, "hasOwnProperty")).toBe(false);
    expect(parseEnvFile("B=$constructor.\n", {}).B).toBe(".");
  });

  it("lets the last assignment win and skips comments", () => {
    const env = parseEnvFile("A=first\n# A=commented\n  # A=indented comment\nA=second\nB=other\n");
    expect(env).toEqual({ A: "second", B: "other" });
  });
});

describe("settingFrom", () => {
  let root: string;
  beforeEach(() => {
    root = mkdtempSync(path.join(tmpdir(), "e2e-dotenv-"));
  });
  afterEach(() => {
    rmSync(root, { recursive: true, force: true });
  });

  it("reads the environment, then .env.keycloak, then .env, then the fallback", () => {
    writeFileSync(path.join(root, ".env"), 'BOTH=env\nENV_ONLY="env only"\nSHELL_EMPTY=env\n');
    writeFileSync(path.join(root, ".env.keycloak"), "export BOTH=kc\nSHELL_WINS=kc\n");
    const setting = settingFrom(root, { SHELL_WINS: "shell", SHELL_EMPTY: "" });
    expect(setting("SHELL_WINS")).toBe("shell");
    expect(setting("BOTH")).toBe("kc");
    expect(setting("ENV_ONLY")).toBe("env only");
    expect(setting("SHELL_EMPTY")).toBe("env");
    expect(setting("MISSING", "fallback")).toBe("fallback");
    expect(setting("constructor", "fallback")).toBe("fallback");
  });

  it("reads .env.keycloak after .env, so it can refer to .env's variables", () => {
    writeFileSync(path.join(root, ".env"), "BASE=from-env\n");
    writeFileSync(path.join(root, ".env.keycloak"), "SECRET=${BASE:-x}-kc\n");
    expect(settingFrom(root, {})("SECRET")).toBe("from-env-kc");
  });

  it("re-reads .env.keycloak on every call", () => {
    const setting = settingFrom(root, {});
    expect(setting("SECRET")).toBe("");
    writeFileSync(path.join(root, ".env.keycloak"), "SECRET=created-later\n");
    expect(setting("SECRET")).toBe("created-later");
  });
});
