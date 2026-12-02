// Unit test for e2e/dotenv.ts (run by vitest, not Playwright: no .spec/.test suffix).
// The cases are the ones recorded from `docker compose config` in phase 0b and
// tested for scripts/keycloak-env.sh in scripts/tests/test_keycloak_env.py.
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { parseEnvFile, settingFrom } from "./dotenv";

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
    // Compose keeps a comment that directly follows `=` and spaces as the value.
    ["A= # comment", "# comment"],
    ["A=#val", "#val"],
  ])("%j gives %j", (line, value) => {
    expect(parseEnvFile(`${line}\n`).A).toBe(value);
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
  });

  it("re-reads .env.keycloak on every call", () => {
    const setting = settingFrom(root, {});
    expect(setting("SECRET")).toBe("");
    writeFileSync(path.join(root, ".env.keycloak"), "SECRET=created-later\n");
    expect(setting("SECRET")).toBe("created-later");
  });
});
