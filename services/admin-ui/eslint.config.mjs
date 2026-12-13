// ESLint flat config for the admin UI. Next 16 ships native flat configs in
// eslint-config-next, so no FlatCompat shim is needed.
import coreWebVitals from "eslint-config-next/core-web-vitals";
import typescript from "eslint-config-next/typescript";

// Colour lives in the semantic tokens in globals.css (design D3). About half
// of the raw colours this replaced were not in a className at all, but in
// helper return strings, status objects and canvas constants, so every string
// literal and template chunk is checked, not just JSX attributes.
const PALETTE = "slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose";
const UTILITY = "text|bg|border|ring|fill|stroke|from|to|via|outline|decoration|divide|placeholder|caret|accent|shadow";
/** `text-emerald-600`, `dark:hover:bg-red-50`. */
const PALETTE_CLASS = `\\b(?:[a-z-]+:)*(?:${UTILITY})-(?:${PALETTE})-\\d{2,3}\\b`;
/** A whole literal that is a hex colour, so `#run-now` and `#418` are safe. */
const HEX_LITERAL = "^#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$";
/** A hex inside an arbitrary Tailwind value, `bg-[#10b981]`. */
const HEX_ARBITRARY = "\\[#[0-9a-fA-F]{3,8}\\]";

const PALETTE_MESSAGE =
  "Raw Tailwind palette colour class. Use a semantic token instead (text-fg-muted, bg-success-subtle, text-danger-fg, …). See design D3.";
const HEX_MESSAGE =
  "Hex colour literal. Use a semantic token instead: a Tailwind token class, or getComputedStyle on the CSS variable for canvas code. See design D3.";

const noRawColours = [PALETTE_CLASS, HEX_LITERAL, HEX_ARBITRARY].flatMap((pattern) => {
  const message = pattern === PALETTE_CLASS ? PALETTE_MESSAGE : HEX_MESSAGE;
  return [
    { selector: `Literal[value=/${pattern}/]`, message },
    { selector: `TemplateElement[value.raw=/${pattern}/]`, message },
  ];
});

const config = [
  {
    ignores: [".next/**", "storybook-static/**", "playwright-report/**", "test-results/**", "next-env.d.ts"],
  },
  ...coreWebVitals,
  ...typescript,
  {
    // Vendored primitives are upstream shadcn/ui code and read the tokens
    // through the shadcn aliases; stories and tests may name a colour to show
    // or assert one.
    files: ["src/**/*.{ts,tsx}"],
    ignores: ["src/components/ui/**", "src/**/*.stories.tsx", "src/**/*.test.{ts,tsx}"],
    rules: { "no-restricted-syntax": ["error", ...noRawColours] },
  },
  {
    // Node scripts run with plain `node`, outside the Next build.
    files: ["scripts/**/*.cjs"],
    rules: { "@typescript-eslint/no-require-imports": "off" },
  },
];

export default config;
