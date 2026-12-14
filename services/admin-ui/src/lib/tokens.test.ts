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

/**
 * Drops every `@media` block, matching braces so nested rules go with it.
 * The reduced-motion block redeclares `:root` tokens as 0ms; read as part of
 * the base theme, it would overwrite them.
 */
function withoutMediaBlocks(css: string): string {
  let out = "";
  let at = 0;
  for (let start = css.indexOf("@media", at); start !== -1; start = css.indexOf("@media", at)) {
    out += css.slice(at, start);
    let depth = 0;
    let i = css.indexOf("{", start);
    for (; i < css.length; i++) {
      if (css[i] === "{") depth++;
      else if (css[i] === "}" && --depth === 0) break;
    }
    at = i + 1;
  }
  return out + css.slice(at);
}

/** Declarations of one selector, merged across its top-level blocks only. */
function tokensOf(css: string, selector: string): Record<string, string> {
  const top = withoutMediaBlocks(css);
  const out: Record<string, string> = {};
  const needle = `${selector} {`;
  for (let at = top.indexOf(needle); at !== -1; at = top.indexOf(needle, at + 1)) {
    const body = top.slice(at + needle.length, top.indexOf("}", at));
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

/** Colour tokens one theme defines and the other does not, in both directions. */
function parityGaps(css: string): { missingFromDark: string[]; onlyInDark: string[] } {
  const lightNames = colourTokens(tokensOf(css, ":root"));
  const darkNames = colourTokens(tokensOf(css, ".dark"));
  return {
    missingFromDark: lightNames.filter((name) => !darkNames.includes(name)),
    onlyInDark: darkNames.filter((name) => !lightNames.includes(name)),
  };
}

const light = tokensOf(CSS, ":root");
// On its own, not spread over :root: a token .dark leaves out must show up
// as missing rather than quietly inherit the light value.
const dark = tokensOf(CSS, ".dark");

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

const COMMUNITY_TOKENS = Array.from({ length: 8 }, (_, i) => `community-${i + 1}`);

/** [foreground, backgrounds, minimum ratio, why]. */
const PAIRS: Array<[string, string[], number, string]> = [
  // Body text
  ["fg", SURFACES, 4.5, "primary text"],
  ["fg-muted", SURFACES, 4.5, "secondary text"],
  ["fg-subtle", SURFACES, 4.5, "tertiary text"],
  ["fg-dimmed", SURFACES, 4.5, "tombstoned and unsupported rows"],
  ["fg-on-brand", ["brand", "brand-hover"], 4.5, "text on a brand surface"],
  ["destructive-foreground", ["destructive"], 4.5, "text on a destructive button or badge"],
  ["success-fg", [...SURFACES, "success-subtle"], 4.5, "success text"],
  ["warning-fg", [...SURFACES, "warning-subtle"], 4.5, "warning text"],
  ["danger-fg", [...SURFACES, "danger-subtle"], 4.5, "danger text"],
  ["info-fg", [...SURFACES, "info-subtle"], 4.5, "info text"],
  // Boundaries, focus and meaningful non-text
  // The shortcuts dialog's switch sits on a bg-subtle panel inside an
  // elevated dialog; inputs sit on the page and on panels.
  ["border-strong", ["bg", "bg-subtle", "panel", "elevated"], 3, "input outline and switch track"],
  ["fg-muted", ["bg-subtle"], 3, "switch thumb, off, on its track"],
  ["fg-on-brand", ["brand"], 3, "switch thumb, on, on its track"],
  // elevated is the menu and palette surface; bg-subtle is the focused item
  // the ring is drawn inside.
  ["ring", ["bg", "bg-subtle", "panel", "elevated"], 3, "focus indicator"],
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
  // Graph communities: each fill against the map's surface, and the colour
  // that reads on it (legend chip text, node border).
  ...COMMUNITY_TOKENS.flatMap((n): Array<[string, string[], number, string]> => [
    [n, ["bg", "panel"], 3, "community fill on the map surface"],
    [`${n}-fg`, [n], 3, "community label and border on its fill"],
  ]),
];

const THEMES: Array<[string, Record<string, string>]> = [
  ["light", light],
  ["dark", dark],
];

describe("design tokens", () => {
  it("defines every colour token in both themes", () => {
    expect(parityGaps(CSS)).toEqual({ missingFromDark: [], onlyInDark: [] });
  });

  it("notices when .dark leaves a token out", () => {
    const dropped = CSS.replace(/(\.dark\s*\{[^}]*?)--warning-fg\s*:[^;]+;/, "$1");
    expect(dropped).not.toBe(CSS);
    expect(parityGaps(dropped).missingFromDark).toEqual(["warning-fg"]);
  });

  it("reads the base theme without the reduced-motion overrides", () => {
    expect(light["duration-fast"]).toBe("120ms");
    expect(light["duration-base"]).toBe("180ms");
    // ...which still exist, inside their media query.
    expect(CSS).toMatch(/@media \(prefers-reduced-motion: reduce\)\s*\{\s*:root\s*\{[^}]*--duration-fast:\s*0ms/);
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
