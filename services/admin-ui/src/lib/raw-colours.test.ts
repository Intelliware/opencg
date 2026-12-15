/**
 * The no-raw-colour rule runs over every string, not just className, because
 * about half of the colours it replaced lived in helper return values, status
 * objects and canvas constants. These fixtures run the real eslint.config.mjs,
 * so the selectors and the scope exclusions are both covered.
 */
import { ESLint } from "eslint";
import { beforeAll, describe, expect, it } from "vitest";

let eslint: ESLint;

beforeAll(() => {
  eslint = new ESLint({ cwd: process.cwd() });
});

async function colourErrors(code: string, filePath = "src/components/Fixture.tsx") {
  const [result] = await eslint.lintText(code, { filePath });
  return result.messages.filter((m) => m.ruleId === "no-restricted-syntax");
}

const MUST_FAIL: Array<[string, string]> = [
  ["a className", 'export const a = <span className="text-emerald-600" />;'],
  ["a dark variant", 'export const a = <span className="dark:text-emerald-400" />;'],
  ["a stacked variant", 'export const a = <span className="dark:hover:bg-red-50" />;'],
  ["a helper return value", 'export function f() { return "text-amber-600"; }'],
  ["a status object", 'export const s = { className: "border-indigo-200" };'],
  ["a canvas hex constant", 'export const c = { confirmed: "#10b981" };'],
  ["a short hex", 'export const c = "#f00";'],
  ["a hex in an arbitrary value", 'export const a = <span className="bg-[#10b981]" />;'],
  ["a template chunk", "export const a = `text-rose-500 ${x}`;"],
];

const MUST_PASS: Array<[string, string]> = [
  ["a semantic token class", 'export const a = <span className="text-success-fg" />;'],
  ["a chart token", 'export const a = <span className="fill-chart-1" />;'],
  ["an anchor", 'export const href = "#run-now";'],
  ["an id selector", 'export const sel = "#run-now-repo-url";'],
  ["an issue number in a sentence", 'export const note = "see #418 for the hydration fix";'],
  ["a fragment href in a template", "export const h = `/ingestion#run-now?x=${x}`;"],
  ["a word that contains a palette name", 'export const a = <span className="text-foreground" />;'],
  ["a non-colour utility with digits", 'export const a = <span className="grid-cols-3 gap-2" />;'],
];

describe("the no-raw-colour lint rule", () => {
  it.each(MUST_FAIL)("rejects %s", async (_label, code) => {
    expect(await colourErrors(code)).not.toHaveLength(0);
  });

  it.each(MUST_PASS)("allows %s", async (_label, code) => {
    expect(await colourErrors(code)).toHaveLength(0);
  });

  it.each([
    ["vendored primitives", "src/components/ui/badge.tsx"],
    ["stories", "src/components/Fixture.stories.tsx"],
    ["tests", "src/components/Fixture.test.tsx"],
  ])("does not check %s", async (_label, filePath) => {
    expect(await colourErrors('export const a = "text-emerald-600";', filePath)).toHaveLength(0);
  });
});
