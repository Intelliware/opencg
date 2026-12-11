import type { Config } from "tailwindcss";
import defaultTheme from "tailwindcss/defaultTheme";
import plugin from "tailwindcss/plugin";
import tailwindcssAnimate from "tailwindcss-animate";
import headlessuiTailwind from "@headlessui/tailwindcss";

/** A semantic colour token, usable with Tailwind's alpha syntax. */
const token = (name: string) => `hsl(var(--${name}) / <alpha-value>)`;

const config: Config = {
  darkMode: "class",
  content: [
    "./src/**/*.{ts,tsx}",
    "./.storybook/**/*.{ts,tsx}",
    "./node_modules/@tremor/**/*.{js,ts,jsx,tsx}",
    "../../node_modules/@tremor/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    container: {
      center: true,
      padding: "1.5rem",
      screens: { "2xl": "1400px" },
    },
    extend: {
      fontFamily: {
        sans: ["var(--font-sans)", ...defaultTheme.fontFamily.sans],
      },
      spacing: {
        1: "var(--space-1)",
        2: "var(--space-2)",
        3: "var(--space-3)",
        4: "var(--space-4)",
        5: "var(--space-5)",
        6: "var(--space-6)",
        7: "var(--space-7)",
        8: "var(--space-8)",
      },
      colors: {
        // Semantic tokens
        surface: {
          DEFAULT: token("bg"),
          subtle: token("bg-subtle"),
          panel: token("panel"),
          elevated: token("elevated"),
          overlay: token("overlay"),
        },
        fg: {
          DEFAULT: token("fg"),
          muted: token("fg-muted"),
          subtle: token("fg-subtle"),
          dimmed: token("fg-dimmed"),
          "on-brand": token("fg-on-brand"),
        },
        brand: {
          DEFAULT: token("brand"),
          hover: token("brand-hover"),
          subtle: token("brand-subtle"),
        },
        success: {
          DEFAULT: token("success"),
          fg: token("success-fg"),
          subtle: token("success-subtle"),
        },
        warning: {
          DEFAULT: token("warning"),
          fg: token("warning-fg"),
          subtle: token("warning-subtle"),
        },
        danger: {
          DEFAULT: token("danger"),
          fg: token("danger-fg"),
          subtle: token("danger-subtle"),
        },
        info: {
          DEFAULT: token("info"),
          fg: token("info-fg"),
          subtle: token("info-subtle"),
        },
        // Tremor 3.18.7's getColorClassNames emits shade-less classes for a
        // colour outside Tailwind's base palette, e.g. `fill-chart-1`, so the
        // chart series are flat colours rather than a nested scale.
        "chart-1": token("chart-1"),
        "chart-2": token("chart-2"),
        "chart-3": token("chart-3"),
        "chart-4": token("chart-4"),
        "chart-5": token("chart-5"),

        // shadcn aliases — the variables themselves alias the tokens above
        // `border-strong` is the 3:1 outline token; without this key,
        // `border-border-strong` would generate no CSS at all.
        border: { DEFAULT: token("border"), strong: token("border-strong") },
        input: token("input"),
        ring: token("ring"),
        background: token("background"),
        foreground: token("foreground"),
        primary: {
          DEFAULT: token("primary"),
          foreground: token("primary-foreground"),
        },
        secondary: {
          DEFAULT: token("secondary"),
          foreground: token("secondary-foreground"),
        },
        destructive: {
          DEFAULT: token("destructive"),
          foreground: token("destructive-foreground"),
        },
        muted: {
          DEFAULT: token("muted"),
          foreground: token("muted-foreground"),
        },
        accent: {
          DEFAULT: token("accent"),
          foreground: token("accent-foreground"),
        },
        popover: {
          DEFAULT: token("popover"),
          foreground: token("popover-foreground"),
        },
        card: {
          DEFAULT: token("card"),
          foreground: token("card-foreground"),
        },
        // Tremor reads the same tokens, so its charts follow the theme. Both
        // the light and the dark key point at the variable, which already
        // carries the right value for the active theme.
        tremor: {
          brand: {
            faint: token("brand-subtle"),
            muted: token("brand-subtle"),
            subtle: token("brand"),
            DEFAULT: token("brand"),
            emphasis: token("brand-hover"),
            inverted: token("fg-on-brand"),
          },
          background: {
            muted: token("bg-subtle"),
            subtle: token("bg-subtle"),
            DEFAULT: token("panel"),
            emphasis: token("fg-muted"),
          },
          border: { DEFAULT: token("border") },
          ring: { DEFAULT: token("border") },
          content: {
            subtle: token("fg-subtle"),
            DEFAULT: token("fg-muted"),
            emphasis: token("fg"),
            strong: token("fg"),
            inverted: token("bg"),
          },
        },
        "dark-tremor": {
          brand: {
            faint: token("brand-subtle"),
            muted: token("brand-subtle"),
            subtle: token("brand"),
            DEFAULT: token("brand"),
            emphasis: token("brand-hover"),
            inverted: token("fg-on-brand"),
          },
          background: {
            muted: token("bg-subtle"),
            subtle: token("bg-subtle"),
            DEFAULT: token("panel"),
            emphasis: token("fg-muted"),
          },
          border: { DEFAULT: token("border") },
          ring: { DEFAULT: token("border") },
          content: {
            subtle: token("fg-subtle"),
            DEFAULT: token("fg-muted"),
            emphasis: token("fg"),
            strong: token("fg"),
            inverted: token("bg"),
          },
        },
      },
      boxShadow: {
        1: "var(--shadow-1)",
        2: "var(--shadow-2)",
        3: "var(--shadow-3)",
        "tremor-input": "var(--shadow-1)",
        "tremor-card": "var(--shadow-2)",
        "tremor-dropdown": "var(--shadow-3)",
        "dark-tremor-input": "var(--shadow-1)",
        "dark-tremor-card": "var(--shadow-2)",
        "dark-tremor-dropdown": "var(--shadow-3)",
      },
      borderRadius: {
        sm: "var(--radius-sm)",
        md: "var(--radius)",
        lg: "var(--radius-lg)",
        "tremor-small": "var(--radius-sm)",
        "tremor-default": "var(--radius)",
        "tremor-full": "9999px",
      },
      // Mapped so tailwindcss-animate, which reads its duration from these
      // classes, cannot exceed the 200 ms interaction budget even where a
      // vendored primitive still names a number.
      transitionDuration: {
        DEFAULT: "var(--duration-fast)",
        fast: "var(--duration-fast)",
        base: "var(--duration-base)",
        150: "var(--duration-fast)",
        200: "var(--duration-base)",
        300: "var(--duration-base)",
        500: "var(--duration-base)",
      },
      transitionTimingFunction: {
        DEFAULT: "var(--ease-out)",
        out: "var(--ease-out)",
      },
      fontSize: {
        "tremor-label": ["var(--text-xs)", { lineHeight: "1rem" }],
        "tremor-default": ["var(--text-base)", { lineHeight: "1.25rem" }],
        "tremor-title": ["1.125rem", { lineHeight: "1.75rem" }],
        "tremor-metric": ["1.875rem", { lineHeight: "2.25rem" }],
      },
      keyframes: {
        "accordion-down": {
          from: { height: "0" },
          to: { height: "var(--radix-accordion-content-height)" },
        },
        "accordion-up": {
          from: { height: "var(--radix-accordion-content-height)" },
          to: { height: "0" },
        },
        // Ambient loading motion. One slow cycle, never a flash: capping it at
        // the 200 ms interaction budget would pulse above 5 Hz, which WCAG
        // 2.3.1 (Three Flashes) forbids.
        shimmer: {
          "0%, 100%": { opacity: "1" },
          "50%": { opacity: "0.45" },
        },
      },
      animation: {
        "accordion-down": "accordion-down 0.2s ease-out",
        "accordion-up": "accordion-up 0.2s ease-out",
        shimmer: "shimmer 1.6s ease-in-out infinite",
      },
    },
  },
  // Tremor builds its class names at runtime, so the chart series colours are
  // never in the source. Only the five chart tokens need safelisting now that
  // authored code may not use raw palette colours at all.
  safelist: [
    {
      pattern: /^(bg|text|border|ring|stroke|fill)-chart-[1-5]$/,
      variants: ["hover", "data-[selected]"],
    },
  ],
  plugins: [
    tailwindcssAnimate,
    headlessuiTailwind,
    // `mac:` styles apply once layout.tsx's inline script has marked <html>
    // with the client's platform, before hydration (design D6).
    plugin(({ addVariant }) => addVariant("mac", 'html[data-platform="mac"] &')),
  ],
};

export default config;
