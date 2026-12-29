import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// Built from parts so this file doesn't match itself.
const CALL = "prompt" + "(";

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sources(path);
    return /\.(ts|tsx)$/.test(entry.name) ? [path] : [];
  });
}

describe("the admin UI", () => {
  it("never asks for input with the browser's prompt dialog", () => {
    const offenders = sources(join(process.cwd(), "src")).filter((path) => readFileSync(path, "utf8").includes(CALL));
    expect(offenders).toEqual([]);
  });
});
