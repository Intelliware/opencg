// Unit test for e2e/dotenv.ts (run by vitest, not Playwright: no .spec/.test suffix).
// The cases are the ones recorded from `docker compose config` in phase 0b and
// tested for scripts/keycloak-env.sh in scripts/tests/test_keycloak_env.py.
import { describe, expect, it } from "vitest";

import { parseEnvFile } from "./dotenv";

describe("parseEnvFile", () => {
  it.each([
    ["A=plain", "plain"],
    ["export A=exported", "exported"],
    ["   A=indented", "indented"],
    ["export  A = spaced eq", "spaced eq"],
    ['A="dq value"', "dq value"],
    ["A='sq value'", "sq value"],
    ['A="a\\"b"', 'a"b'],
    ["A=crlf\r", "crlf"],
    ["A=val # comment", "val"],
    ["A=x#y", "x#y"],
    ["A= spaced ", "spaced"],
    ["A=", ""],
    ['A=""', ""],
    ["A=''", ""],
    ["A=a=b", "a=b"],
  ])("%j gives %j", (line, value) => {
    expect(parseEnvFile(`${line}\n`).A).toBe(value);
  });

  it("lets the last assignment win and skips comments", () => {
    const env = parseEnvFile("A=first\n# A=commented\n  # A=indented comment\nA=second\nB=other\n");
    expect(env).toEqual({ A: "second", B: "other" });
  });
});
