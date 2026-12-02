/**
 * The design tokens are the one place colour is decided, so they are checked
 * here rather than on screen. Axe only sees the states a test happens to
 * render; this reads globals.css directly and covers every pair in both
 * themes, including hover surfaces and states no story shows.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// vitest runs from the package root. Comments go first so they cannot swallow
// the declaration that follows them.
const CSS = readFileSync(join(process.cwd(), "src/app/globals.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

const DECLARATION = /--([\w-]+)\s*:\s*([^;]+);/g;

/** Declarations of one selector, merged across every block that uses it. */
function block(selector: string): Record<string, string> {
  const out: Record<string, string> = {};
  const needle = `${selector} {`;
  for (let at = CSS.indexOf(needle); at !== -1; at = CSS.indexOf(needle, at + 1)) {
    const body = CSS.slice(at + needle.length, CSS.indexOf("}", at));
    for (const [, name, value] of body.matchAll(DECLARATION)) {
      out[name] = value.trim();
    }
  }
  return out;
}

const HSL = /^-?[\d.]+\s+[\d.]+%\s+[\d.]+%$/;

/** Resolves `var(--other)` aliases to the triplet they point at. */
function resolve(name: string, vars: Record<string, string>, seen = new Set<string>()): string | null {
  const raw = vars[name];
  if (raw === undefined || seen.has(name)) return null;
  const alias = /^var\(--([\w-]+)\)$/.exec(raw);
  if (alias) return resolve(alias[1], vars, new Set(seen).add(name));
  return HSL.test(raw) ? raw : null;
}

function colourTokens(vars: Record<string, string>): string[] {
  return Object.keys(vars)
    .filter((name) => resolve(name, vars) !== null)
    .sort();
}

const light = block(":root");
const dark = { ...light, ...block(".dark") };

// --- WCAG 2.2 contrast -----------------------------------------------------

function channels(triplet: string): [number, number, number] {
  const [h, s, l] = triplet.split(/\s+/).map((part) => Number.parseFloat(part));
  const sat = s / 100;
  const lum = l / 100;
  const c = (1 - Math.abs(2 * lum - 1)) * sat;
  const hp = h / 60;
  const x = c * (1 - Math.abs((hp % 2) - 1));
  const m = lum - c / 2;
  const [r, g, b] = (
    [
      [c, x, 0],
      [x, c, 0],
      [0, c, x],
      [0, x, c],
      [x, 0, c],
      [c, 0, x],
    ] as const
  )[Math.min(Math.floor(hp), 5)];
  return [r + m, g + m, b + m];
}

function relativeLuminance(triplet: string): number {
  const [r, g, b] = channels(triplet).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(theme: Record<string, string>, fg: string, bg: string): number {
  const a = resolve(fg, theme);
  const b = resolve(bg, theme);
  if (a === null) throw new Error(`token --${fg} is not defined`);
  if (b === null) throw new Error(`token --${bg} is not defined`);
  const [hi, lo] = [relativeLuminance(a), relativeLuminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

/** Surfaces that text and controls sit on. `bg-subtle` is also the neutral
 *  hover surface (`--accent`), so text keeps its ratio while hovered. */
const SURFACES = ["bg", "bg-subtle", "panel", "elevated"];

/** [foreground, backgrounds, minimum ratio, why]. */
const PAIRS: Array<[string, string[], number, string]> = [
  // Body text
  ["fg", SURFACES, 4.5, "primary text"],
  ["fg-muted", SURFACES, 4.5, "secondary text"],
  ["fg-subtle", SURFACES, 4.5, "tertiary text"],
  ["fg-dimmed", SURFACES, 4.5, "tombstoned and unsupported rows"],
  ["fg-on-brand", ["brand", "brand-hover"], 4.5, "text on a brand surface"],
  ["success-fg", [...SURFACES, "success-subtle"], 4.5, "success text"],
  ["warning-fg", [...SURFACES, "warning-subtle"], 4.5, "warning text"],
  ["danger-fg", [...SURFACES, "danger-subtle"], 4.5, "danger text"],
  ["info-fg", [...SURFACES, "info-subtle"], 4.5, "info text"],
  // Boundaries, focus and meaningful non-text
  ["border-strong", ["bg", "panel"], 3, "input outline"],
  ["ring", ["bg", "bg-subtle", "panel"], 3, "focus indicator"],
  ["brand", ["bg", "panel"], 3, "brand icons and large text"],
  ["success", ["bg", "panel"], 3, "status dot"],
  ["warning", ["bg", "panel"], 3, "status dot"],
  ["danger", ["bg", "panel"], 3, "status dot"],
  ["info", ["bg", "panel"], 3, "status dot"],
  ["chart-1", ["bg", "panel"], 3, "chart series"],
  ["chart-2", ["bg", "panel"], 3, "chart series"],
  ["chart-3", ["bg", "panel"], 3, "chart series"],
  ["chart-4", ["bg", "panel"], 3, "chart series"],
  ["chart-5", ["bg", "panel"], 3, "chart series"],
];

const THEMES: Array<[string, Record<string, string>]> = [
  ["light", light],
  ["dark", dark],
];

describe("design tokens", () => {
  it("defines every colour token in both themes", () => {
    expect(colourTokens(dark)).toEqual(colourTokens(light));
  });

  it("defines the shape, spacing, elevation, motion and type tokens", () => {
    for (const name of [
      "radius-sm",
      "radius",
      "radius-lg",
      "space-1",
      "space-8",
      "shadow-1",
      "shadow-3",
      "duration-fast",
      "duration-base",
      "ease-out",
      "text-xs",
      "text-xl",
    ]) {
      expect(light[name], `--${name} is missing`).toBeDefined();
    }
  });

  it("keeps the hover surface neutral rather than branded", () => {
    for (const [name, theme] of THEMES) {
      expect(resolve("accent", theme), `${name}: --accent`).toBe(resolve("bg-subtle", theme));
      expect(resolve("accent", theme), `${name}: --accent`).not.toBe(resolve("brand", theme));
    }
  });
});

describe.each(THEMES)("contrast in the %s theme", (themeName, theme) => {
  const cases = PAIRS.flatMap(([fg, backgrounds, min, why]) =>
    backgrounds.map((bg) => [`${fg} on ${bg} (${why})`, fg, bg, min] as const),
  );

  it.each(cases)("%s", (_label, fg, bg, min) => {
    const ratio = contrast(theme, fg, bg);
    expect(
      ratio,
      `${themeName}: --${fg} on --${bg} is ${ratio.toFixed(2)}:1, needs ${min}:1`,
    ).toBeGreaterThanOrEqual(min);
  });
});
